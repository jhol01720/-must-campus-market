"""Private handoff proposals across HTTP, native TCP, UDP and durable order state."""

import asyncio
import os
import socket
import sqlite3
import struct
import zlib
from contextlib import closing

import pytest

from gateway.protocol import MarketError, field
from transaction_support import Server
from test_after_sale import participant
from test_campus_architecture import Campus, LOOPBACK, SERVER, listing, post, success

pytestmark = pytest.mark.asyncio
FIRST = dict(area="macau_campus", place="图书馆南门 A 点", time="2028-02-29T18:00")
SECOND = dict(area="macau_offcampus", place="公园东门 B 点", time="2028-03-01T09:30")


async def reserve(seller, buyer):
    iid = success(await post(seller, "/items", listing("zhuhai")))["item_id"]
    oid = success(await post(buyer, f"/items/{iid}/inquiry"))["offer_id"]
    thread = f"/offers/{oid}"
    success(await post(buyer, thread + "/messages", {"text": "38 可以吗"}))
    success(await post(buyer, thread + "/price", {"price_cents": 3800, "version": 0}))
    success(await post(buyer, thread + "/agree", {"version": 1}))
    tid = success(await post(seller, thread + "/agree", {"version": 1}))["trade_id"]
    return iid, thread, f"/trades/{tid}"


def set_fields(version, fields):
    return {"action": "set", "version": version, **fields}


def confirm(version):
    return {"action": "confirm", "version": version}


def expected(version, fields, buyer=False, seller=False, place=True, time=True):
    return dict(version=version, **fields, buyer_confirmed=buyer, seller_confirmed=seller,
                changed_place=place, changed_time=time)


async def test_private_meeting_reflects_each_revision_and_keeps_frozen_terms(tmp_path):
    async with Campus(tmp_path).run() as env:
        seller, buyer, other_buyer, visitor = [await env.sign_in(name)
                                               for name in ("seller", "buyer", "buyer2", "visitor")]
        iid, thread, order = await reserve(seller, buyer)
        _, _, other_order = await reserve(seller, other_buyer)
        path = order + "/meeting"
        terms = success(await buyer.get("/api" + order + "/terms"))
        assert terms["price_cents"] == 3800
        assert (terms["item"]["price_cents"], terms["item"]["city"]) == (4000, "zhuhai")
        assert success(await seller.get("/api" + path)) == expected(
            0, dict(area=None, place="", time=""), place=False, time=False)
        assert (await post(buyer, path, confirm(0))).status_code == 409
        assert success(await post(buyer, path, set_fields(0, FIRST))) == expected(1, FIRST)
        assert success(await post(seller, path, confirm(1))) == expected(1, FIRST, seller=True)
        assert success(await post(buyer, path, confirm(1))) == expected(1, FIRST, True, True)
        # Unchanged submissions do not invalidate the two consents.
        assert success(await post(buyer, path, set_fields(1, FIRST))) == expected(1, FIRST, True, True)
        assert success(await post(seller, path, set_fields(1, SECOND))) == expected(2, SECOND)
        for data in (confirm(1), set_fields(1, FIRST)):
            stale = await post(buyer, path, data)
            assert (stale.status_code, stale.json().get("code")) == (409, 2005)
        assert success(await buyer.get("/api" + path)) == expected(2, SECOND)
        assert success(await post(buyer, path, confirm(2))) == expected(2, SECOND, buyer=True)
        assert success(await post(seller, path, confirm(2))) == expected(2, SECOND, True, True)
        for client in (other_buyer, visitor):
            assert (await client.get("/api" + path)).status_code == 404
            for data in (set_fields(2, FIRST), confirm(2)):
                assert (await post(client, path, data)).status_code == 404
            for public in (f"/items/{iid}", "/catalog", "/inbox", "/exchanges"):
                response = await client.get("/api" + public)
                success(response)
                assert all(value not in response.text for value in (
                    SECOND["place"], SECOND["time"], '"changed_place"', '"changed_time"', '"meeting"'
                ))
        other_path = other_order + "/meeting"
        assert success(await other_buyer.get("/api" + other_path))["version"] == 0
        third = {**FIRST, "area": "zhuhai", "place": "横琴书店前台"}
        assert success(await post(other_buyer, other_path, set_fields(0, third))) == expected(1, third)
        assert success(await seller.get("/api" + other_path)) == expected(1, third)
        assert success(await buyer.get("/api" + path)) == expected(2, SECOND, True, True)
        assert success(await buyer.get("/api" + order + "/terms")) == terms
        state = success(await buyer.get("/api" + thread + "/conversation"))
        assert (state["trade_state"], state["version"], state["price_cents"]) == (2, 1, 3800)
        assert [m["text"] for m in state["messages"]] == ["38 可以吗"]
        trades = success(await buyer.get("/api/exchanges"))["trades"]
        assert [(t["state"], t["price_cents"]) for t in trades] == [(2, 3800)]


async def test_concurrent_edits_partial_changes_retries_and_restart(tmp_path):
    env = Campus(tmp_path)
    async with env.run():
        seller, buyer = [await env.sign_in(n) for n in ("seller", "buyer")]
        _, _, order = await reserve(seller, buyer)
        path = order + "/meeting"
        edits = await asyncio.gather(post(buyer, path, set_fields(0, FIRST)),
                                     post(seller, path, set_fields(0, SECOND)))
        assert sorted(r.status_code for r in edits) == [200, 409]
        winner = FIRST if edits[0].is_success else SECOND
        new_time = {**winner, "time": "2028-06-01T20:10"}
        assert success(await post(buyer, path, set_fields(1, new_time))) == expected(2, new_time, place=False)
        new_area = {**new_time, "area": "zhuhai"}
        assert success(await post(seller, path, set_fields(2, new_area))) == expected(3, new_area, time=False)
        saved = expected(3, new_area, seller=True, time=False)
        for _ in range(2):
            assert success(await post(seller, path, confirm(3))) == saved
        # An actual disk-layer rejection cannot leave either principal a phantom update.
        with closing(sqlite3.connect(env.database)) as db, db:
            db.execute("CREATE TRIGGER reject_edit BEFORE UPDATE ON meeting "
                       "BEGIN SELECT RAISE(ABORT,'forced write failure'); END")
        assert (await post(buyer, path, confirm(3))).is_error
        assert success(await buyer.get("/api" + path)) == saved
    env.offset += 61
    async with env.run():
        for name in ("buyer", "seller"):
            client = await env.sign_in(name, "login")
            assert success(await client.get("/api" + path)) == saved


@pytest.mark.parametrize("who", ["buyer", "seller"])
async def test_cancel_revokes_both_confirmations_and_requires_seller_relist(tmp_path, who):
    async with Campus(tmp_path).run() as env:
        seller, buyer = [await env.sign_in(n) for n in ("seller", "buyer")]
        iid, thread, order = await reserve(seller, buyer)
        path = order + "/meeting"
        success(await post(buyer, path, set_fields(0, FIRST)))
        success(await post(seller, path, confirm(1)))
        success(await post(buyer, path, confirm(1)))
        actor = buyer if who == "buyer" else seller
        # Failure in the meeting update also rolls back the order and catalog changes.
        with closing(sqlite3.connect(env.database)) as db, db:
            db.execute("CREATE TRIGGER reject_cancel BEFORE UPDATE ON meeting "
                       "BEGIN SELECT RAISE(ABORT,'forced cancellation failure'); END")
        assert (await post(actor, order + "/cancel")).is_error
        assert success(await buyer.get("/api" + path)) == expected(1, FIRST, True, True)
        assert success(await buyer.get("/api" + thread + "/conversation"))["trade_state"] == 2
        with closing(sqlite3.connect(env.database)) as db, db:
            db.execute("DROP TRIGGER reject_cancel")
        assert success(await post(actor, order + "/cancel"))["state"] == 4
        assert success(await seller.get("/api" + path)) == expected(1, FIRST)
        assert success(await buyer.get("/api" + thread + "/conversation"))["trade_state"] == 4
        assert (await post(buyer, path, confirm(1))).status_code == 409
        assert (await post(seller, path, set_fields(1, SECOND))).status_code == 409
        assert (await post(buyer, thread + "/agree", {"version": 1})).status_code == 409
        assert (await post(buyer, order + "/relist")).status_code == 403
        assert success(await post(seller, order + "/relist")) == {"item_id": iid, "state": 1}


async def test_order_without_meeting_can_complete_and_use_original_after_sale(tmp_path):
    env = Campus(tmp_path)
    async with env.run():
        seller, buyer = [await env.sign_in(n) for n in ("seller", "buyer")]
        _, thread, order = await reserve(seller, buyer)
    # Reopen a disposable copy of the previous schema with a real reserved order.
    with closing(sqlite3.connect(env.database)) as db, db:
        db.executescript("DROP TABLE safety_access; DROP TABLE safety_report; DROP TABLE meeting;")
    env.offset += 61
    async with env.run():
        seller, buyer = [await env.sign_in(n, "login") for n in ("seller", "buyer")]
        assert success(await buyer.get("/api" + order + "/meeting"))["version"] == 0
        assert success(await post(buyer, order + "/complete"))["state"] == 3
        assert (await post(seller, order + "/meeting", set_fields(0, FIRST))).status_code == 409
        success(await post(buyer, thread + "/messages", {"text": "收到后发现有缺页"}))
        state = success(await seller.get("/api" + thread + "/conversation"))
        assert state["messages"][-1]["text"] == "收到后发现有缺页"
        case = success(await post(buyer, order + "/after-sale",
                                  {"action": "open", "version": 0, "note": "缺页"}))
        assert case["state"] == "open"
        assert success(await seller.get("/api" + order + "/after-sale")) == case


async def test_native_validation_and_udp_privacy(tmp_path):
    db = tmp_path / "campus.sqlite3"
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as udp:
        udp.bind(("127.0.0.1", 0))
        udp.settimeout(0.4)
        with Server(SERVER, tmp_path, udp.getsockname()[1], extra_args=[*LOOPBACK, "--database", db]) as server:
            seller, buyer, visitor = [await participant(server.port, db, n) for n in ("seller", "buyer", "other")]
            try:
                from native_upload import async_upload_ref
                ref = await async_upload_ref(db,seller)
                await seller.call(0x61, os.urandom(16) + bytes([2]) + field("public book", 64)
                                  + field("used", 256) + struct.pack("!IB", 4000,1) + ref + bytes(66))
                first = udp.recv(512)
                assert first[:6] == b"MCU3\x01\x01" and len(first) == 100
                tid = struct.pack("!I", 1)
                await buyer.call(0x50, struct.pack("!II", 1, 3800))
                await buyer.call(0x51, tid)
                await seller.call(0x51, tid)
                # The course reservation frame includes the buyer and privately negotiated amount.
                with pytest.raises(TimeoutError):
                    udp.recv(512)
                valid = struct.pack("!IIBB", 1, 0, 1, 2) + field("private gate", 256) + b"2028-02-29T18:30"
                for bad in (valid[:-1], valid[:9] + bytes([0]) + valid[10:],
                            valid[:10] + bytes(256) + valid[266:],
                            valid[:10] + field("　　", 256) + valid[266:],
                            valid[:10] + field("  ", 256) + valid[266:],
                            valid[:10] + bytes([0xff]) + valid[11:],
                            valid[:-16] + b"2027-02-29T08:00", valid[:-16] + b"2028-12-32T08:00",
                            valid[:-16] + b"2028-12-31T24:00"):
                    with pytest.raises(MarketError) as error:
                        await buyer.call(0x6B, bad)
                    assert error.value.code == 1001
                for opcode, payload in ((0x6A, tid), (0x6B, valid)):
                    with pytest.raises(MarketError) as error:
                        await visitor.call(opcode, payload)
                    assert error.value.code == 2001
                await buyer.call(0x6B, valid)
                await seller.call(0x6B, struct.pack("!IIB", 1, 1, 2))
                await buyer.call(0x54, tid)
                with pytest.raises(TimeoutError):
                    udp.recv(512)
            finally:
                for peer in (seller, buyer, visitor):
                    await peer.close()


@pytest.mark.parametrize("finish_entry,old_flag", [("web", 0), ("native", 0), ("web", 5), ("native", 6)])
async def test_plain_accepted_course_reservation_migrates_to_buyer_handoff(tmp_path, finish_entry, old_flag):
    env = Campus(tmp_path)
    password = "legacy-trade-password"
    with Server(SERVER, tmp_path, extra_args=LOOPBACK) as old:
        seller, buyer = old.peer(), old.peer()
        for peer, name in ((seller, "oldbooks"), (buyer, "oldreader")):
            credentials = field(name, 16) + field(password, 32)
            peer.call(0x60, credentials)
            peer.call(1, credentials)
        item = seller.post(title="旧版教材", price=4000)
        offer = buyer.offer(item.item_id, 3800)
        trade = seller.accept(offer.offer_id)
        tid = struct.pack("!I", trade.trade_id)
        # This course reservation predates enhanced per-offer price consents.
        buyer.call(0x54, tid, status=2002)
        assert trade.state == 2 and not trade.buyer_confirmed and not trade.seller_confirmed
        original = old.snapshot.read_bytes()

    if old_flag:
        # Recreate the SQLite core saved by an earlier server after one party retried.
        async with env.run():
            pass
        with closing(sqlite3.connect(env.database)) as db, db:
            wire = bytearray(db.execute("SELECT body FROM core WHERE id=1").fetchone()[0])
            assert struct.unpack_from("!3I", wire, 12) == (1, 1, 1)
            extension = 48 + 336 + 24 + 28
            assert wire[extension:extension + 20] == bytes(20)
            assert wire[extension + 20] == 0
            wire[extension + 20] = old_flag
            wire[44:48] = bytes(4)
            struct.pack_into("!I", wire, 44, zlib.crc32(wire))
            db.execute("UPDATE core SET body=? WHERE id=1", (wire,))

    async with env.run():
        seller = await env.sign_in("oldbooks", "bind", legacy_password=password)
        buyer = await env.sign_in("oldreader", "bind", legacy_password=password)
        order = f"/trades/{trade.trade_id}"
        thread = f"/offers/{offer.offer_id}"
        absent = success(await buyer.get("/api" + order + "/meeting"))
        assert absent == expected(0, dict(area=None, place="", time=""), place=False, time=False)
        terms = success(await seller.get("/api" + order + "/terms"))
        assert (terms["conversation_id"], terms["price_cents"]) == (offer.offer_id, 3800)
        conversation = "/api" + thread + "/conversation"
        before = success(await buyer.get(conversation))
        assert (before["price_cents"], before["version"], before["trade_id"], before["trade_state"],
                before["buyer_agreed"], before["seller_agreed"]) == (3800, 0, trade.trade_id, 2, False, False)
        retrying_party = buyer if finish_entry == "web" else seller
        assert (await post(retrying_party, thread + "/agree", {"version": 1})).status_code == 409
        retry = success(await post(retrying_party, thread + "/agree", {"version": 0}))
        assert (retry["trade_id"], retry["price_cents"]) == (trade.trade_id, 3800)
        assert success(await seller.get(conversation)) == before
        sessions = {s.username: s.peer for s in env.app.state.sessions.values()}
        retrying_peer = env.app.state.sessions[retrying_party.cookies["mcm_session"]].peer
        await retrying_peer.call(0x51, struct.pack("!I", offer.offer_id))
        assert success(await buyer.get(conversation)) == before
        assert (await post(seller, order + "/complete")).status_code == 403
        if finish_entry == "web":
            assert success(await post(buyer, order + "/complete"))["state"] == 3
        else:
            with pytest.raises(MarketError) as error:
                await sessions["oldbooks"].call(0x23, tid)
            assert error.value.code == 2004
            await sessions["oldreader"].call(0x23, tid)
        state = success(await seller.get("/api" + thread + "/conversation"))
        assert (state["trade_state"], state["price_cents"]) == (3, 3800)
        assert success(await post(buyer, order + "/complete"))["state"] == 3
        success(await post(buyer, thread + "/messages", {"text": "旧订单有缺页"}))
        case = success(await post(buyer, order + "/after-sale",
                                  {"action": "open", "version": 0, "note": "旧订单有缺页"}))
        assert case["state"] == "open" and success(await seller.get("/api" + order + "/after-sale")) == case
    assert old.snapshot.read_bytes() == original
