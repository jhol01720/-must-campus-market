"""Durable owner decisions on private wishes after buying an item."""

import asyncio
import sqlite3

import pytest

from test_campus_architecture import Campus, listing, post, success
from test_wanted import publish

pytestmark = pytest.mark.asyncio


async def wish(client, words="教材", ceiling=0):
    body = {"keywords": words, "max_price": ceiling}
    return success(await post(client, "/wishes", body))["rule_id"]


async def prompts(client):
    return success(await client.get("/api/wish-prompts"))["prompts"]


async def reserve(buyer, seller, iid, price=3800):
    oid = success(await post(buyer, f"/items/{iid}/inquiry"))["offer_id"]
    path = f"/offers/{oid}"
    success(await post(buyer, path + "/price", {"price_cents": price, "version": 0}))
    success(await post(buyer, path + "/agree", {"version": 1}))
    return success(await post(seller, path + "/agree", {"version": 1}))["trade_id"]


async def decide(buyer, tid, rid, decision):
    return await post(buyer, f"/wish-prompts/{tid}/{rid}", {"decision": decision})


async def test_manual_cancel_releases_quota_and_repairs_shared_notices(tmp_path):
    env = Campus(tmp_path)
    async with env.run():
        buyer, seller = await env.sign_in("buyer"), await env.sign_in("seller")
        keep = await wish(buyer, "折痕")
        for i in range(14):
            await wish(buyer, f"无关 {i}")
        rid = await wish(buyer)
        wid = await publish(buyer, rid)
        assert not (await post(buyer, "/wishes", {"keywords": "名额已满"})).is_success
        iid = success(await post(seller, "/items", listing()))["item_id"]
        success(await post(seller, "/items", {**listing(), "description": "无字迹"}))
        path = f"/wishes/{rid}/cancel"
        assert (await post(seller, path)).status_code in (403, 404)
        assert success(await post(buyer, path)) == {"rule_id": rid}
        assert success(await seller.get(f"/api/wanted/{wid}"))["status"] == "open"
        inbox = success(await buyer.get("/api/inbox"))
        assert rid not in [w["rule_id"] for w in inbox["wishes"]]
        assert [(n["item_id"], n["rules"]) for n in inbox["notices"]] == [(iid, [keep])]
    env.offset += 61
    async with env.run():
        buyer, seller = (
            await env.sign_in("buyer", "login"),
            await env.sign_in("seller", "login"),
        )
        assert success(await post(buyer, path)) == {"rule_id": rid}
        assert (await post(seller, path)).status_code in (403, 404)
        assert await wish(buyer, "新教材") > rid
        assert success(await buyer.get(f"/api/wanted/{wid}"))["status"] == "open"


async def test_purchase_matches_final_price_paused_and_linked_wishes(tmp_path):
    env = Campus(tmp_path)
    async with env.run():
        buyer, seller = await env.sign_in("buyer"), await env.sign_in("seller")
        iid = success(
            await post(seller, "/items", listing(title="TCP 教材", price=5000))
        )["item_id"]
        rid = await wish(buyer, "tcp 折痕", 4000)
        paused = await wish(buyer, "教材")
        success(await post(buyer, f"/wishes/{paused}", {"enabled": False}))
        linked = await wish(buyer, "操作系统", 500)
        wid = await publish(buyer, linked)
        success(await post(seller, f"/wanted/{wid}/responses", {"item_id": iid}))
        await wish(buyer, "教材", 3799)
        await wish(buyer, "教材 蓝色")
        await wish(seller, "教材")
        tid = await reserve(buyer, seller, iid)
        assert await prompts(buyer) == []
        assert (await post(seller, f"/trades/{tid}/complete")).status_code == 403
        success(await post(buyer, f"/trades/{tid}/complete"))
        expected = [
            dict(trade_id=tid, item_id=iid, title="TCP 教材", rule_id=r, keywords=k)
            for r, k in [(rid, "tcp 折痕"), (paused, "教材"), (linked, "操作系统")]
        ]
        assert await prompts(buyer) == expected
        assert await prompts(seller) == []
        assert (await decide(seller, tid, rid, "cancel")).status_code in (403, 404)
        success(await decide(buyer, tid, rid, "keep"))
        success(await decide(buyer, tid, linked, "cancel"))
        success(await post(buyer, f"/wishes/{paused}/cancel"))
        await wish(buyer, "TCP")
        success(await post(buyer, f"/trades/{tid}/complete"))
        assert await prompts(buyer) == []
    env.offset += 61
    async with env.run():
        buyer = await env.sign_in("buyer", "login")
        assert await prompts(buyer) == []
        for r, d in [(rid, "keep"), (linked, "cancel"), (paused, "cancel")]:
            assert success(await decide(buyer, tid, r, d)) == dict(
                trade_id=tid, rule_id=r, decision=d
            )
            assert (
                await decide(buyer, tid, r, "keep" if d == "cancel" else "cancel")
            ).status_code == 409
        ids = [w["rule_id"] for w in success(await buyer.get("/api/inbox"))["wishes"]]
        assert rid in ids and linked not in ids and paused not in ids
        assert success(await buyer.get(f"/api/wanted/{wid}"))["status"] == "open"


async def test_purchase_and_decision_storage_failures_roll_back(tmp_path):
    async with Campus(tmp_path).run() as env:
        buyer, seller = await env.sign_in("buyer"), await env.sign_in("seller")
        rid = await wish(buyer)
        iid = success(await post(seller, "/items", listing()))["item_id"]
        tid = await reserve(buyer, seller, iid)

        def sql(statement):
            with sqlite3.connect(env.database) as db:
                db.execute(statement)

        sql(
            "CREATE TRIGGER test_fail BEFORE INSERT ON wish_prompt BEGIN SELECT RAISE(ABORT,'fail'); END"
        )
        assert not (await post(buyer, f"/trades/{tid}/complete")).is_success
        assert await prompts(buyer) == []
        assert success(await buyer.get("/api/exchanges"))["trades"][0]["state"] == 2
        sql("DROP TRIGGER test_fail")
        success(await post(buyer, f"/trades/{tid}/complete"))
        sql(
            "CREATE TRIGGER test_fail BEFORE INSERT ON core BEGIN SELECT RAISE(ABORT,'fail'); END"
        )
        assert not (await decide(buyer, tid, rid, "cancel")).is_success
        assert [p["rule_id"] for p in await prompts(buyer)] == [rid]
        assert success(await buyer.get("/api/inbox"))["wishes"][0]["rule_id"] == rid
        sql("DROP TRIGGER test_fail")
        results = await asyncio.gather(
            decide(buyer, tid, rid, "keep"), decide(buyer, tid, rid, "cancel")
        )
        assert sorted(result.status_code for result in results) == [200, 409]
        winning = next(
            result.json()["decision"] for result in results if result.is_success
        )
        assert (await decide(buyer, tid, rid, winning)).is_success
        assert await prompts(buyer) == []


async def test_pending_survives_restart_and_drains_in_completion_order(
    tmp_path, monkeypatch
):
    env = Campus(tmp_path)
    async with env.run():
        buyer, seller = await env.sign_in("buyer"), await env.sign_in("seller")
        rules = [await wish(buyer) for _ in range(12)]
        trades = []
        for _ in range(2):
            item = success(await post(seller, "/items", listing()))
            trades.append(await reserve(buyer, seller, item["item_id"]))
        for tid in reversed(trades):
            success(await post(buyer, f"/trades/{tid}/complete"))
        first, second = reversed(trades)
        rows = await prompts(buyer)
        assert [(p["trade_id"], p["rule_id"]) for p in rows] == (
            [(first, r) for r in rules] + [(second, r) for r in rules[:8]]
        )
        peer = next(
            s.peer for s in env.app.state.sessions.values() if s.username == "buyer"
        )
        receive = peer.reader.readexactly

        async def timeout_after_commit(n):
            body = await receive(n)
            if n == 9:
                raise TimeoutError
            return body

        monkeypatch.setattr(peer.reader, "readexactly", timeout_after_commit)
        result = await decide(buyer, first, rules[0], "keep")
        assert result.status_code == 503 and result.json()["uncertain"] is True
    env.offset += 61
    async with env.run():
        buyer = await env.sign_in("buyer", "login")
        assert (
            success(await decide(buyer, first, rules[0], "keep"))["decision"] == "keep"
        )
        # Manual cancellation closes the outstanding second prompt, preserving the first receipt.
        success(await post(buyer, f"/wishes/{rules[0]}/cancel"))
        assert (
            success(await decide(buyer, second, rules[0], "cancel"))["decision"]
            == "cancel"
        )
        assert (
            success(await decide(buyer, first, rules[0], "keep"))["decision"] == "keep"
        )
        remaining = []
        while rows := await prompts(buyer):
            for p in rows:
                pair = p["trade_id"], p["rule_id"]
                remaining.append(pair)
                success(await decide(buyer, *pair, "keep"))
        assert remaining == [(t, r) for t in (first, second) for r in rules[1:]]


async def test_campus_authentication_and_wire_shape(tmp_path):
    from gateway.protocol import MarketError

    async with Campus(tmp_path).run() as env:
        guest = await env.client()
        assert (await guest.get("/api/wish-prompts")).status_code == 401
        assert (await post(guest, "/wishes/1/cancel")).status_code == 401
        assert (await decide(guest, 1, 1, "keep")).status_code == 401
        buyer = await env.sign_in("buyer")
        rid = await wish(buyer)
        assert (await decide(buyer, 1, rid, "unknown")).status_code == 422
        assert (
            await post(buyer, f"/wishes/{rid}/cancel", {"owner": 1})
        ).status_code == 422
        peer = next(
            s.peer for s in env.app.state.sessions.values() if s.username == "buyer"
        )
        for cmd, payload in [
            (0x45, b""),
            (0x45, bytes(4)),
            (0x46, bytes(1)),
            (0x47, bytes(9)),
            (0x47, bytes.fromhex("000000010000000103")),
        ]:
            with pytest.raises(MarketError) as error:
                await peer.call(cmd, payload)
            assert error.value.code == 1001
        assert success(await buyer.get("/api/inbox"))["wishes"][0]["rule_id"] == rid


async def test_owner_card_preserves_private_budget_and_history(tmp_path):
    env = Campus(tmp_path)
    async with env.run():
        owner, peer = await env.sign_in("buyer"), await env.sign_in("seller")
        path = "/wish-cards"
        note = "可调亮度\n" + "💡" * 495
        assert len(note) == 500
        private = dict(title="台灯", note=note, city="macau_campus", private_budget=7500)
        assert (await post(owner, path, {**private,"note":note+"灯"})).status_code == 422
        saved = success(await post(owner, path, private, key="card-1"))
        assert success(await post(owner, path, private, key="card-1")) == saved
        card = {**private, **saved, "public": True, "public_budget": 6500}
        success(await post(owner, path, card))
        book = success(await owner.get("/api/wish-cards"))["cards"]
        assert len(book) == 1 and book[0]["private_budget"] == 7500
        wid = book[0]["post_id"]
        shared = success(await peer.get(f"/api/wanted/{wid}"))
        assert shared["budget_cents"] == 6500 and shared["condition"] == note
        assert book[0]["note"] == note
        assert not success(await peer.get(path.replace("/", "/api/", 1)))["cards"]
        assert not (await post(peer, path, {**card, "post_id": wid})).is_success
        assert success(await owner.get("/api/home-summary"))["seeking"] == 1
        success(await post(owner, path, {**card, "post_id": wid, "done": True}))
        assert success(await peer.get(f"/api/wanted/{wid}"))["status"] == "found"
        success(await post(owner, path, {**private, **saved, "post_id": wid, "note": "只给自己看"}))
        assert success(await owner.get("/api/wish-cards"))["cards"][0]["note"] == "只给自己看"
        assert "只给自己看" not in (await peer.get(f"/api/wanted/{wid}")).text


async def test_public_wanted_accepts_text_and_optional_owned_item(tmp_path):
    env = Campus(tmp_path)
    async with env.run():
        owner, peer, stranger = [await env.sign_in(n) for n in ("buyer", "seller", "third")]
        rid = await wish(owner)
        wid = await publish(owner, rid)
        path = f"/wanted/{wid}/notes"
        message = {"message": "可以周五在图书馆交接。"}
        receipt = success(await post(peer, path, message, key="written-response"))
        assert success(await post(peer, path, message, key="written-response")) == receipt
        assert not (await post(owner, path, message)).is_success
        item = success(await post(peer, "/items", listing()))["item_id"]
        assert not (await post(stranger, path, {**message, "item_id": item})).is_success
        success(await post(peer, path, {**message, "item_id": item}))
        rows = success(await owner.get("/api" + path))["notes"]
        assert [n["item_id"] for n in rows] == [0, item]
        assert all(not n["mine"] for n in rows)
        assert not success(await stranger.get("/api" + path))["notes"]
        success(await post(owner, f"/wanted/{wid}/close", {"status": "found"}))
        assert not (await post(peer, path, message)).is_success
