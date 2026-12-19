"""Public wanted posts and private responses through HTTP and a real campus C server."""

import asyncio
import sqlite3
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from test_campus_architecture import ROOT, Campus, catalog, listing, post, success

pytestmark = pytest.mark.asyncio


async def private_wish(buyer, keywords="教材"):
    return success(
        await post(buyer, "/wishes", {"keywords": keywords, "max_price": 4850})
    )["rule_id"]


async def publish(buyer, rid, title="求一本课本", **fields):
    return success(
        await post(buyer, "/wanted", {"rule_id": rid, "title": title, **fields})
    )["post_id"]


async def feed(client, **params):
    return success(await client.get("/api/wanted", params=params))["posts"]


async def test_bb03_09_areas_and_explicit_public_fields(tmp_path):
    async with Campus(tmp_path).run() as env:
        buyer, seller = await env.sign_in("buyer"), await env.sign_in("seller")
        rid = await private_wish(buyer)
        assert await feed(seller) == []
        assert success(await seller.get("/api/inbox"))["wishes"] == []
        assert (
            await post(seller, "/wanted", {"rule_id": rid, "title": "冒用"})
        ).status_code in (403, 404)
        first = await publish(buyer, rid, title="课程书", area="macau")
        second = await publish(
            buyer,
            await private_wish(buyer, "图册"),
            title="图册",
            condition="可有笔记",
            area="both",
            budget_cents=3800,
        )
        for area, expected in [
            ("zhuhai", [second]),
            ("macau", [second, first]),
            ("all", [second, first]),
        ]:
            rows = await feed(seller, area=area)
            assert [r["id"] for r in rows] == expected
        assert await feed(seller, mine=True) == []
        assert [r["id"] for r in await feed(buyer, mine=True)] == [second, first]
        assert success(await seller.get(f"/api/wanted/{first}")) == {
            "id": first,
            "title": "课程书",
            "own": False,
            "status": "open",
            "area": "macau",
        }
        assert success(await seller.get(f"/api/wanted/{second}")) == {
            "id": second,
            "title": "图册",
            "own": False,
            "status": "open",
            "area": "both",
            "condition": "可有笔记",
            "budget_cents": 3800,
        }
        third = await publish(buyer, await private_wish(buyer, "风扇"), title="小风扇")
        assert third in [r["id"] for r in await feed(seller)]
        assert third not in [r["id"] for r in await feed(seller, area="macau")]
        assert third not in [r["id"] for r in await feed(seller, area="zhuhai")]
        iid = success(await post(seller, "/items", listing()))["item_id"]
        inbox = success(await buyer.get("/api/inbox"))
        assert [r["item_id"] for r in inbox["notices"]] == [iid]
        assert inbox["wishes"][0]["max_price"] == 4850
        assert success(await seller.get("/api/inbox"))["notices"] == []


async def test_bb10_two_responses_one_private_thread_and_one_38_order(tmp_path):
    async with Campus(tmp_path).run() as env:
        buyer, a, b = [
            await env.sign_in(name) for name in ("buyer", "seller_a", "seller_b")
        ]
        wid = await publish(buyer, await private_wish(buyer))
        base = f"/wanted/{wid}"
        responses = base + "/responses"
        a_item = success(await post(a, "/items", listing(title="教材 A")))["item_id"]
        b_item = success(await post(b, "/items", listing(title="教材 B")))["item_id"]
        assert (await post(b, responses, {"item_id": a_item})).status_code in (403, 404)
        ar = success(await post(a, responses, {"item_id": a_item}, "respond-a"))
        br = success(await post(b, responses, {"item_id": b_item}, "respond-b"))
        for client, expected in [(buyer, [br, ar]), (a, [ar]), (b, [br])]:
            rows = success(await client.get("/api" + responses))["responses"]
            assert [r["id"] for r in rows] == [r["response_id"] for r in expected]
            assert all(r["offer_id"] == 0 for r in rows)
        assert success(await buyer.get("/api/exchanges"))["outgoing"] == []
        chat = f"{responses}/{ar['response_id']}/chat"
        assert (await post(b, chat)).status_code in (403, 404)
        selected = success(await post(buyer, chat, key="pick-a"))
        oid = selected["offer_id"]
        assert oid and success(await post(buyer, chat)) == selected
        thread = f"/offers/{oid}"
        success(await post(buyer, thread + "/messages", {"text": "38 可以吗？"}))
        view = "/api" + thread + "/conversation"
        conversation = success(await a.get(view))
        assert [m["text"] for m in conversation["messages"]] == ["38 可以吗？"]
        assert conversation["price_cents"] == 0 and conversation["trade_id"] == 0
        assert (await b.get(view)).status_code in (403, 404)
        assert success(await a.get("/api/exchanges"))["incoming"][0]["offer_id"] == oid
        success(
            await post(buyer, thread + "/price", {"price_cents": 3800, "version": 0})
        )
        assert (
            success(await post(buyer, thread + "/agree", {"version": 1}))["trade_id"]
            == 0
        )
        assert a_item in [r["item_id"] for r in await catalog(a)]
        assert success(await buyer.get("/api/exchanges"))["trades"] == []
        tid = success(await post(a, thread + "/agree", {"version": 1}))["trade_id"]
        assert (
            tid
            and success(await buyer.get(f"/api/trades/{tid}/terms"))["price_cents"]
            == 3800
        )
        assert [
            r["trade_id"] for r in success(await buyer.get("/api/exchanges"))["trades"]
        ] == [tid]
        assert b_item in [r["item_id"] for r in await catalog(b)]
        second = await publish(
            buyer, await private_wish(buyer, "书架"), title="求小书架"
        )
        assert (
            await post(a, f"/wanted/{second}/responses", {"item_id": a_item})
        ).status_code == 409
        assert (
            await post(buyer, f"/wanted/{second}/responses/{ar['response_id']}/chat")
        ).status_code == 404
        assert (await post(b, base + "/close", {"status": "found"})).status_code in (
            403,
            404,
        )
        success(await post(buyer, base + "/close", {"status": "found"}, "closed"))
        assert success(await b.get("/api" + base))["status"] == "found"
        stale_item = success(await post(b, "/items", listing(title="另一本教材")))[
            "item_id"
        ]
        assert (await post(b, responses, {"item_id": stale_item})).status_code == 409
        assert success(await post(b, responses, {"item_id": b_item}, "respond-b")) == br
        assert success(await post(buyer, chat)) == selected
        assert success(await a.get(view))["trade_id"] == tid
        assert success(await buyer.get("/api/wanted-operations/pick-a")) == selected
        assert (await b.get("/api/wanted-operations/pick-a")).status_code in (403, 404)


async def test_lost_photo_response_reconciles_after_restart(tmp_path, monkeypatch):
    env = Campus(tmp_path)
    key = "photo-response-lost"
    async with env.run():
        buyer, seller = await env.sign_in("buyer"), await env.sign_in("seller")
        wid = await publish(buyer, await private_wish(buyer))
        path = f"/wanted/{wid}/responses"
        with (ROOT / "tests/enhanced/fixtures/book.jpg").open("rb") as image:
            ref = success(
                await seller.post(
                    "/api/images", files={"file": ("book.jpg", image, "image/jpeg")}
                )
            )["ref"]
        payload = {"item": {**listing(), "images": [ref]}}
        peer = next(
            s.peer for s in env.app.state.sessions.values() if s.username == "seller"
        )
        read = peer.reader.readexactly
        calls = 0

        async def lose_committed_response(count):
            nonlocal calls
            data = await read(count)
            calls += 1
            if calls == 2:
                raise asyncio.IncompleteReadError(b"", count)
            return data

        monkeypatch.setattr(peer.reader, "readexactly", lose_committed_response)
        result = await post(seller, path, payload, key)
        assert result.status_code == 503 and result.json()["uncertain"] is True
    env.offset += 61
    async with env.run():
        buyer, seller = (
            await env.sign_in("buyer", "login"),
            await env.sign_in("seller", "login"),
        )
        receipt_path = "/api/wanted-operations/" + key
        assert (await buyer.get(receipt_path)).status_code in (403, 404)
        receipt = success(await seller.get(receipt_path))
        assert receipt == {
            "post_id": wid,
            "item_id": receipt["item_id"],
            "response_id": receipt["response_id"],
            "offer_id": 0,
        }
        assert receipt["item_id"] > 0 and receipt["response_id"] > 0
        assert (await buyer.get("/api/images/" + ref)).is_success
        env.app.state.media.path(ref).unlink()
        assert success(await post(seller, path, payload, key)) == receipt
        success(await post(seller, "/logout"))
        env.offset += 61
        seller = await env.sign_in("seller", "login")
        changed = {"item": {**payload["item"], "title": "不同的教材"}}
        assert (await post(seller, path, changed, key)).status_code == 409
        [item] = await catalog(buyer)
        assert item["item_id"] == receipt["item_id"] and item["images"] == [ref]
        assert len(success(await buyer.get("/api" + path))["responses"]) == 1
        assert len(success(await buyer.get("/api/inbox"))["notices"]) == 1


async def test_withdraw_and_respond_race_has_a_single_serial_outcome(tmp_path):
    async with Campus(tmp_path).run() as env:
        buyer, seller = await env.sign_in("buyer"), await env.sign_in("seller")
        wid = await publish(buyer, await private_wish(buyer))
        path = f"/wanted/{wid}"
        item = success(await post(seller, "/items", listing()))["item_id"]
        response, closed = await asyncio.gather(
            post(seller, path + "/responses", {"item_id": item}, "racing-response"),
            post(buyer, path + "/close", {"status": "withdrawn"}, "withdrawn"),
        )
        assert success(closed)["post_id"] == wid
        assert success(await buyer.get("/api" + path))["status"] == "withdrawn"
        assert wid not in [r["id"] for r in await feed(seller)]
        assert [r["status"] for r in await feed(buyer, mine=True)] == ["withdrawn"]
        rows = success(await buyer.get("/api" + path + "/responses"))["responses"]
        receipt = await seller.get("/api/wanted-operations/racing-response")
        if response.is_success:
            assert [r["id"] for r in rows] == [response.json()["response_id"]]
            assert success(receipt) == response.json()
        else:
            assert (
                response.status_code == 409
                and rows == []
                and receipt.status_code == 404
            )
        extra = success(await post(seller, "/items", listing(title="其他教材")))[
            "item_id"
        ]
        assert (
            await post(seller, path + "/responses", {"item_id": extra})
        ).status_code == 409
        assert (
            await post(buyer, path + "/close", {"status": "found"})
        ).status_code == 409


async def test_deadline_includes_today_and_expired_thread_survives(tmp_path):
    async with Campus(tmp_path).run() as env:
        buyer, seller = await env.sign_in("buyer"), await env.sign_in("seller")
        rid = await private_wish(buyer)
        today = datetime.now(ZoneInfo("Asia/Macau")).date()
        yesterday = (today - timedelta(days=1)).isoformat()
        assert (
            await post(
                buyer,
                "/wanted",
                {"rule_id": rid, "title": "教材", "deadline": yesterday},
            )
        ).status_code == 422
        wid = await publish(buyer, rid, deadline=today.isoformat())
        path = f"/wanted/{wid}"
        assert success(await seller.get("/api" + path))["status"] == "open"
        item = success(await post(seller, "/items", listing()))["item_id"]
        reply = success(await post(seller, path + "/responses", {"item_id": item}))
        open_chat = path + f"/responses/{reply['response_id']}/chat"
        chosen = success(await post(buyer, open_chat))
        # Advance this real persisted deadline across midnight without changing the host clock.
        with sqlite3.connect(env.database) as db:
            db.execute("UPDATE wanted_post SET deadline=? WHERE id=?", (yesterday, wid))
        assert success(await seller.get("/api" + path))["status"] == "expired"
        assert await feed(seller) == []
        assert [r["status"] for r in await feed(buyer, mine=True)] == ["expired"]
        other = success(await post(seller, "/items", listing()))["item_id"]
        assert (
            await post(seller, path + "/responses", {"item_id": other})
        ).status_code == 409
        assert success(await post(buyer, open_chat)) == chosen


async def test_storage_failure_rolls_back_item_notice_response_and_chat(tmp_path):
    async with Campus(tmp_path).run() as env:
        buyer, seller, guest = [
            await env.sign_in(name) for name in ("buyer", "seller", "guest")
        ]
        wid = await publish(buyer, await private_wish(buyer))
        with (ROOT / "tests/enhanced/fixtures/book.jpg").open("rb") as image:
            ref = success(
                await seller.post(
                    "/api/images", files={"file": ("book.jpg", image, "image/jpeg")}
                )
            )["ref"]
        payload = {"item": {**listing(), "images": [ref]}}
        path = f"/wanted/{wid}/responses"
        assert (await post(guest, path, payload)).status_code == 403
        assert (await post(seller, path, {"item": listing()})).status_code == 422
        assert (await guest.get("/api/images/" + ref)).status_code in (403, 404)

        def fail_receipts():
            with sqlite3.connect(env.database) as db:
                db.execute(
                    "CREATE TRIGGER test_refuse_receipt BEFORE INSERT ON wanted_receipt "
                    "BEGIN SELECT RAISE(ABORT,'simulated failure'); END"
                )

        def recover():
            with sqlite3.connect(env.database) as db:
                db.execute("DROP TRIGGER test_refuse_receipt")

        fail_receipts()
        assert (await post(seller, path, payload, "retriable-photo")).status_code >= 400
        assert await catalog(seller, scope="mine") == []
        assert success(await buyer.get("/api" + path))["responses"] == []
        assert success(await buyer.get("/api/inbox"))["notices"] == []
        assert (await guest.get("/api/images/" + ref)).status_code in (403, 404)
        assert (
            await seller.get("/api/wanted-operations/retriable-photo")
        ).status_code == 404
        recover()
        result = success(await post(seller, path, payload, "retriable-photo"))
        assert [r["item_id"] for r in await catalog(buyer)] == [result["item_id"]]
        assert (await guest.get("/api/images/" + ref)).is_success
        assert [
            r["item_id"] for r in success(await buyer.get("/api/inbox"))["notices"]
        ] == [result["item_id"]]

        chat = f"{path}/{result['response_id']}/chat"
        fail_receipts()
        assert (await post(buyer, chat, key="retriable-chat")).status_code >= 400
        assert success(await buyer.get("/api/exchanges"))["outgoing"] == []
        assert success(await buyer.get("/api" + path))["responses"][0]["offer_id"] == 0
        assert (
            await buyer.get("/api/wanted-operations/retriable-chat")
        ).status_code == 404
        recover()
        chosen = success(await post(buyer, chat, key="retriable-chat"))
        assert [
            r["offer_id"]
            for r in success(await buyer.get("/api/exchanges"))["outgoing"]
        ] == [chosen["offer_id"]]


async def test_invalid_publication_and_body_shapes_have_no_side_effects(tmp_path):
    async with Campus(tmp_path).run() as env:
        buyer = await env.sign_in("buyer")
        rid = await private_wish(buyer)
        base = {"rule_id": rid, "title": "教材"}
        anonymous = await env.client()
        assert (await anonymous.get("/api/wanted")).status_code == 401
        assert (await buyer.post("/api/wanted", json=base)).status_code == 400
        for changes in (
            {"budget_cents": 0},
            {"title": "📖" * 16},
            {"title": " "},
            {"condition": "x\ny"},
            {"area": "all"},
            {"deadline": "2030-02-30"},
            {"deadline": "20300228"},
            {"max_price": 13},
            {"rule_id": -1},
        ):
            assert (
                await post(buyer, "/wanted", {**base, **changes})
            ).status_code == 422
        assert await feed(buyer) == []
        assert (await buyer.get("/api/wanted/4294967296")).status_code == 422
        assert (
            await buyer.get("/api/wanted", params={"before": -1})
        ).status_code == 422
        wid = await publish(buyer, rid)
        path = f"/wanted/{wid}/responses"
        for response in (
            {},
            {"item_id": 0},
            {"item_id": 1, "item": listing()},
            {"item_id": 1, "seller_id": 1},
        ):
            assert (await post(buyer, path, response)).status_code == 422
        assert success(await buyer.get("/api" + path))["responses"] == []


async def test_post_and_response_pagination_keeps_visibility_and_cursor(tmp_path):
    async with Campus(tmp_path).run() as env:
        buyer, other = await env.sign_in("buyer"), await env.sign_in("other")
        seller = await env.sign_in("seller")
        posts = []
        for index in range(21):
            author = buyer if index % 2 == 0 else other
            title = f"名称 {index}"
            rid = await private_wish(author, title)
            posts.append(await publish(author, rid, title=title, area="both"))

        async def check_pages(client, path, name, expected):
            page = success(await client.get(path))
            ids = [row["id"] for row in page[name]]
            assert len(ids) == 20
            assert page["next_before"] == ids[-1]
            final = success(await client.get(path, params={"before": ids[-1]}))
            assert final["next_before"] == 0
            assert ids + [row["id"] for row in final[name]] == expected

        await check_pages(seller, "/api/wanted", "posts", posts[::-1])
        replies = []
        response_path = f"/wanted/{posts[0]}/responses"
        for index in range(21):
            iid = success(await post(seller, "/items", listing(title=f"图书 {index}")))[
                "item_id"
            ]
            reply = success(await post(seller, response_path, {"item_id": iid}))
            replies.append(reply["response_id"])
        for viewer in (buyer, seller):
            await check_pages(
                viewer, "/api" + response_path, "responses", replies[::-1]
            )
        assert success(await other.get("/api" + response_path)) == {
            "responses": [],
            "next_before": 0,
        }
