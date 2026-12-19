"""Owner inventory transitions and entry into a wanted response from an existing order."""

import asyncio
import sqlite3
import struct
from contextlib import closing

import pytest

from transaction_support import Server
from test_campus_architecture import (
    Campus,
    SERVER,
    LOOPBACK,
    catalog,
    listing,
    post,
    success,
)
from test_wanted import private_wish, publish
from test_wanted_native import ticket_peer


async def responded(buyer, seller, item):
    post_id = await publish(buyer, await private_wish(buyer))
    path = f"/wanted/{post_id}/responses"
    row = success(await post(seller, path, {"item_id": item}))
    return f"{path}/{row['response_id']}/chat"


async def pending(buyer, seller, iid):
    oid = success(await post(buyer, f"/items/{iid}/inquiry"))["offer_id"]
    success(await post(seller, f"/offers/{oid}/agree-listed", {"version": 0}))
    return oid


@pytest.mark.asyncio
@pytest.mark.parametrize("closed", ["open", "found", "withdrawn", "expired"])
@pytest.mark.parametrize("complete", [False, True], ids=["reserved", "completed"])
async def test_response_reenters_normal_product_order_only_for_its_buyer(
    tmp_path, complete, closed
):
    async with Campus(tmp_path).run() as env:
        buyer, seller, other = [
            await env.sign_in(name) for name in ("buyer", "seller", "other")
        ]
        iid = success(await post(seller, "/items", listing()))["item_id"]
        own_chat = await responded(buyer, seller, iid)
        other_chat = await responded(other, seller, iid)
        success(await post(other, f"/items/{iid}/inquiry"))
        oid = await pending(buyer, seller, iid)
        success(await post(buyer, f"/offers/{oid}/messages", {"text": "明天下午交收"}))
        tid = success(await post(buyer, f"/offers/{oid}/agree", {"version": 1}))[
            "trade_id"
        ]
        if complete:
            success(await post(buyer, f"/trades/{tid}/complete"))
        own_path = own_chat.rsplit("/", 2)[0]
        other_path = other_chat.rsplit("/", 2)[0]
        if closed == "expired":
            with sqlite3.connect(env.database) as db:
                db.execute("UPDATE wanted_post SET deadline='2000-01-01'")
        elif closed != "open":
            for path, owner in ((own_path, buyer), (other_path, other)):
                success(
                    await post(
                        owner, path.replace("/responses", "/close"), {"status": closed}
                    )
                )
        for reader in (buyer, seller):
            [row] = success(await reader.get("/api" + own_path))["responses"]
            assert row["offer_id"] == oid
        [row] = success(await other.get("/api" + other_path))["responses"]
        assert row["offer_id"] == 0
        selected = success(await post(buyer, own_chat))
        assert selected["offer_id"] == oid
        view = success(await buyer.get(f"/api/offers/{oid}/conversation"))
        assert view["trade_id"] == tid and view["messages"][0]["text"] == "明天下午交收"
        assert success(await post(buyer, own_chat)) == selected
        assert (await post(other, other_chat)).status_code == 409
        assert (await post(seller, f"/items/{iid}/unlist")).status_code == 409
        with sqlite3.connect(env.database) as db:
            assert db.execute("SELECT count(*) FROM conversation").fetchone() == (2,)


@pytest.mark.asyncio
async def test_selected_product_order_remains_linked_after_cancel_and_restart(tmp_path):
    env = Campus(tmp_path)
    async with env.run():
        buyer, seller = [await env.sign_in(name) for name in ("buyer", "seller")]
        iid = success(await post(seller, "/items", listing()))["item_id"]
        choose = await responded(buyer, seller, iid)
        responses = "/api" + choose.rsplit("/", 2)[0]
        oid = await pending(buyer, seller, iid)
        tid = success(await post(buyer, f"/offers/{oid}/agree", {"version": 1}))[
            "trade_id"
        ]
        [projected] = success(await buyer.get(responses))["responses"]
        assert projected["offer_id"] == oid
        bound = success(await post(buyer, choose))
        assert bound["offer_id"] == oid
        success(await post(buyer, f"/trades/{tid}/cancel"))
        [cancelled] = success(await buyer.get(responses))["responses"]
        assert cancelled == projected

    env.offset += 61
    async with env.run():
        buyer = await env.sign_in("buyer", "login")
        [restored] = success(await buyer.get(responses))["responses"]
        assert restored == projected
        assert success(await post(buyer, choose)) == bound
        view = success(await buyer.get(f"/api/offers/{oid}/conversation"))
        assert (view["trade_id"], view["trade_state"]) == (tid, 4)


@pytest.mark.asyncio
async def test_cancelled_order_does_not_replace_new_product_inquiry(tmp_path):
    env = Campus(tmp_path)
    async with env.run():
        buyer, seller = [await env.sign_in(name) for name in ("buyer", "seller")]
        iid = success(await post(seller, "/items", listing()))["item_id"]
        chat = await responded(buyer, seller, iid)
        first = await pending(buyer, seller, iid)
        tid = success(await post(buyer, f"/offers/{first}/agree", {"version": 1}))[
            "trade_id"
        ]
        success(await post(buyer, f"/trades/{tid}/cancel"))
        assert (await post(buyer, chat)).status_code == 409
        assert (await post(seller, f"/items/{iid}/unlist")).status_code == 409

        async def stock(client):
            detail = success(await client.get(f"/api/items/{iid}"))
            [linked] = success(await client.get("/api/exchanges"))["items"]
            assert linked == detail
            if client is buyer:
                assert "manually_unlisted" not in detail
                return detail["state"], False
            return detail["state"], detail["manually_unlisted"]

        assert await stock(seller) == (4, False)
        success(await post(seller, f"/trades/{tid}/relist"))
        assert await stock(seller) == (1, False)
        second = success(await post(buyer, f"/items/{iid}/inquiry"))["offer_id"]
        assert (
            second != first and success(await post(buyer, chat))["offer_id"] == second
        )
        success(await post(seller, f"/items/{iid}/unlist"))
        assert await stock(seller) == (4, True)
        assert await stock(buyer) == (4, False)
    env.offset += 61
    async with env.run():
        buyer, seller = [
            await env.sign_in(name, "login") for name in ("buyer", "seller")
        ]
        assert (await post(seller, f"/trades/{tid}/relist")).status_code == 409
        assert success(await post(buyer, chat))["offer_id"] == second
        assert (
            success(await buyer.get(f"/api/trades/{tid}/terms"))["conversation_id"]
            == first
        )
        assert await stock(seller) == (4, True)
        assert await stock(buyer) == (4, False)


@pytest.mark.asyncio
async def test_owner_unlist_is_atomic_preserves_chat_and_survives_restart(tmp_path):
    env = Campus(tmp_path)
    async with env.run():
        buyer, seller, stranger = [
            await env.sign_in(name) for name in ("buyer", "seller", "other")
        ]
        iid = success(await post(seller, "/items", listing()))["item_id"]
        chat = await responded(stranger, seller, iid)
        oid = success(await post(buyer, f"/items/{iid}/inquiry"))["offer_id"]
        success(await post(buyer, f"/offers/{oid}/messages", {"text": "照片收到了"}))
        path = f"/items/{iid}/unlist"
        assert (await post(await env.client(), path)).status_code == 401
        assert (await post(stranger, path)).status_code == 403
        assert (await post(seller, path, {"seller_id": 1})).status_code == 422
        with sqlite3.connect(env.database) as db:
            db.execute(
                "CREATE TRIGGER refuse_catalog BEFORE UPDATE ON catalog "
                "BEGIN SELECT RAISE(ABORT,'test'); END"
            )
        assert (await post(seller, path)).status_code >= 400
        assert success(await buyer.get(f"/api/items/{iid}"))["state"] == 1
        with sqlite3.connect(env.database) as db:
            db.execute("DROP TRIGGER refuse_catalog")
        expected = {"item_id": iid, "state": 4}
        assert success(await post(seller, path)) == expected
        assert (await post(stranger, chat)).status_code == 409
        assert await catalog(buyer, scope="public") == []
        assert [row["state"] for row in await catalog(seller, scope="mine")] == [4]
        assert (await post(buyer, f"/items/{iid}/inquiry")).status_code == 409
    env.offset += 61
    async with env.run():
        buyer, seller = [
            await env.sign_in(name, "login") for name in ("buyer", "seller")
        ]
        assert success(await post(seller, path)) == expected
        view = success(await buyer.get(f"/api/offers/{oid}/conversation"))
        assert view["item_state"] == view["offer_state"] == 4
        assert [msg["text"] for msg in view["messages"]] == ["照片收到了"]
        assert success(await buyer.get("/api/exchanges"))["trades"] == []


@pytest.mark.asyncio
async def test_reservation_and_unlist_cannot_both_commit(tmp_path):
    async with Campus(tmp_path).run() as env:
        buyer, seller = [await env.sign_in(name) for name in ("buyer", "seller")]
        iid = success(await post(seller, "/items", listing()))["item_id"]
        oid = await pending(buyer, seller, iid)
        unlisted, agreed = await asyncio.gather(
            post(seller, f"/items/{iid}/unlist"),
            post(buyer, f"/offers/{oid}/agree", {"version": 1}),
        )
        assert sorted([unlisted.status_code, agreed.status_code]) == [200, 409]
        trades = success(await buyer.get("/api/exchanges"))["trades"]
        assert len(trades) == int(agreed.is_success)
        assert success(await seller.get(f"/api/items/{iid}"))["state"] == (
            2 if trades else 4
        )


def test_native_unlist_blocks_old_offer_and_course_mode(tmp_path):
    path = tmp_path / "campus.db"
    with (
        Server(SERVER, tmp_path, extra_args=(*LOOPBACK, "--database", path)) as server,
        closing(sqlite3.connect(path)) as db,
    ):
        seller, buyer = [ticket_peer(server, db, name) for name in ("seller", "buyer")]
        iid = seller.post().item_id
        wire = struct.pack("!I", iid)
        oid = buyer.offer(iid).offer_id
        server.peer().call(0x48, wire, 1002)
        seller.call(0x48, b"", 1001)
        seller.call(0x48, bytes(4), 1001)
        buyer.call(0x48, wire, 2004)
        assert seller.call(0x48, wire) == struct.pack("!IB", iid, 4)
        seller.call(0x65, wire + bytes([2]), 1001)
        seller.call(0x65, wire + bytes([0]), 1001)
        seller.call(0x64, wire + bytes([1]), 1001)
        for peer, marker in ((seller, 1), (buyer, 0)):
            original = peer.call(0x65, wire)
            assert len(original) == 441
            assert peer.call(0x65, wire + bytes([1])) == original + bytes([marker])
        seller.accept(oid, 2003)
        seller.call(0x51, struct.pack("!I", oid), 2003)
        buyer.offer(iid, status=2003)
        assert seller.records("trades") == []
    with Server(SERVER, tmp_path, extra_args=LOOPBACK) as server:
        peer = server.peer("user1")
        peer.call(0x48, struct.pack("!I", peer.post().item_id), 1001)
