"""Fourth-step HTTP contracts against the live MCM1 service and an isolated database."""

import asyncio
import sqlite3
from datetime import datetime, timedelta, timezone

import pytest
from move_out_evidence import active_reservations

from test_campus_architecture import Campus, catalog, listing, post, success

pytestmark = pytest.mark.asyncio
MACAU = timezone(timedelta(hours=8))
START = "2030-06-02T14:00"
END = "2030-06-02T18:00"


def epoch(local):
    return int(datetime.fromisoformat(local).replace(tzinfo=MACAU).timestamp())


@pytest.fixture
def clock(tmp_path, monkeypatch):
    path = tmp_path / "move-clock"
    monkeypatch.setenv("MCM_MOVE_CLOCK_FILE", str(path))

    def advance(value):
        path.write_text(str(value))

    advance(epoch(START) - 3600)
    return advance


def schedule(start=START, end=END):
    return {"deadline": end, "windows": [{"start": start, "end": end}]}


def batch(scene="zhuhai", count=3):
    items = [listing(scene, title) for title in ("台灯", "椅子", "置物架")[:count]]
    items[0].pop("city")
    return {"scene": scene, **schedule(), "items": items}


async def conversation(client, oid):
    return success(await client.get(f"/api/offers/{oid}/conversation"))


async def negotiate(seller, buyer, iid, bid):
    oid = success(await post(buyer, f"/items/{iid}/inquiry"))["offer_id"]
    route = f"/offers/{oid}"
    success(await post(buyer, route + "/messages", {"text": "搬运方便吗？"}))
    success(await post(buyer, route + "/price", {"version": 0, "price_cents": 3800}))
    success(
        await post(
            buyer,
            route + "/pickup",
            {"batch_id": bid, "version": 1, "start": START, "end": END},
        )
    )
    version = (await conversation(buyer, oid))["version"]
    consent = {"version": version, "batch_id": bid}
    assert success(await post(seller, route + "/move-agree", consent))["trade_id"] == 0
    return oid, consent


async def test_m01_batch_filter_replay_and_mixed_locations(tmp_path, clock):
    env = Campus(tmp_path)
    async with env.run():
        seller, buyer = [await env.sign_in(n) for n in ("seller", "buyer")]
        data = batch()
        data["items"][2]["city"] = "macau_campus"
        data["items"][1].update(pricing_mode="expected", price_max_cents=100)
        invalid = await post(seller, "/move-batches", data, "draft1")
        assert invalid.status_code == 422 and "2" in invalid.text
        with sqlite3.connect(env.database) as db:
            assert db.execute("SELECT count(*) FROM catalog").fetchone() == (0,)
        data["items"][1]["price_max_cents"] = 4500
        result = success(await post(seller, "/move-batches", data, "submit1"))
        assert success(await post(seller, "/move-batches", data, "submit1")) == result
        assert success(await seller.get("/api/move-operations/submit1")) == result
        assert (await buyer.get("/api/move-operations/submit1")).status_code == 404
        ids = result["item_ids"]
        assert len(set(ids)) == 3
        details = [success(await buyer.get(f"/api/items/{i}")) for i in ids]
        assert {i["move_out"]["deadline"] for i in details} == {END}
        assert {i["move_out"]["as_of"] for i in details} == {"2030-06-02T13:00"}
        assert {i["move_out"]["batch_id"] for i in details} == {result["batch_id"]}
        for city in ("macau_campus", "macau_offcampus"):
            success(await post(seller, "/move-batches", batch(city, 1)))
        for city, wanted in (("zhuhai", ids[:2]), ("macau", ids[2:])):
            found = {
                i["item_id"]
                for i in await catalog(buyer, city, pickup_date=START[:10], limit=1)
            }
            assert found.intersection(ids) == set(wanted)
        assert not await catalog(buyer, pickup_date="2030-06-03")
        clock(epoch(END))
        assert not await catalog(buyer, pickup_date=START[:10])
        assert success(await buyer.get(f"/api/items/{ids[0]}"))["move_out"]["expired"]
        assert len(await catalog(buyer, "zhuhai", scope="public")) == 2
        reminders = success(await seller.get("/api/move-reminders"))["batch_ids"]
        assert len(reminders) == len(set(reminders)) == 3
        renewal = {
            **schedule("2030-06-03T14:00", "2030-06-03T18:00"),
            "item_ids": [ids[0], ids[2]],
        }
        new = success(
            await post(
                seller, f"/move-batches/{result['batch_id']}/renew", renewal, "renew1"
            )
        )
        assert (
            new["batch_id"] != result["batch_id"]
            and new["item_ids"] == renewal["item_ids"]
        )
        env.offset += 61
    async with env.run():
        seller = await env.sign_in("seller", "login")
        assert success(await seller.get("/api/move-operations/renew1")) == new
        assert (
            success(await seller.get(f"/api/items/{ids[2]}"))["city"] == "macau_campus"
        )
        assert success(await seller.get(f"/api/items/{ids[1]}"))["move_out"]["expired"]


async def test_m02_two_final_confirmations_and_recovery(tmp_path, clock):
    env = Campus(tmp_path)
    async with env.run():
        seller, a, b = [await env.sign_in(n) for n in ("seller", "buyera", "buyerb")]
        receipt = success(await post(seller, "/move-batches", batch()))
        lamp, chair, shelf = receipt["item_ids"]
        bid = receipt["batch_id"]
        ready = [await negotiate(seller, who, lamp, bid) for who in (a, b)]
        answers = await asyncio.gather(
            *(
                post(who, f"/offers/{oid}/move-agree", consent, "last")
                for who, (oid, consent) in zip((a, b), ready)
            )
        )
        assert sorted(r.status_code for r in answers) == [200, 409]
        win = 0 if answers[0].is_success else 1
        winner, loser = (a, b) if win == 0 else (b, a)
        order = answers[win].json()
        assert order["trade_id"] > 0
        assert [r["trade_id"] for r in active_reservations(env.database, lamp)] == [
            order["trade_id"]
        ]
        oid, consent = ready[win]
        assert (
            success(await post(winner, f"/offers/{oid}/move-agree", consent, "last"))
            == order
        )
        assert success(await winner.get("/api/move-operations/last")) == order
        chair_oid, consent = await negotiate(seller, loser, chair, bid)
        assert (
            success(await post(loser, f"/offers/{chair_oid}/move-agree", consent))[
                "trade_id"
            ]
            != order["trade_id"]
        )
        success(await post(seller, f"/items/{shelf}/unlist"))
        with sqlite3.connect(env.database) as db:
            assert db.execute(
                "SELECT count(*) FROM order_terms t JOIN conversation c ON c.id=t.thread WHERE c.item=?",
                (lamp,),
            ).fetchone() == (1,)
        tid = order["trade_id"]
        meeting = {
            "action": "set",
            "version": 0,
            "area": "macau_offcampus",
            "place": "氹仔服务台",
            "time": "2030-06-02T16:00",
        }
        success(await post(winner, f"/trades/{tid}/meeting", meeting))
        outsider = await env.sign_in("visitor")
        assert (await outsider.get(f"/api/trades/{tid}/meeting")).status_code == 404
        assert (await outsider.get(f"/api/trades/{tid}/terms")).status_code == 404
        assert (await outsider.get(f"/api/offers/{oid}/pickup")).status_code == 404
        for path in (f"/items/{lamp}", "/catalog", "/market", "/exchanges"):
            response = await outsider.get("/api" + path)
            success(response)
            assert meeting["place"] not in response.text
        lamp_detail = success(await loser.get(f"/api/items/{lamp}"))
        assert (lamp_detail["price_cents"], lamp_detail["city"]) == (4000, "zhuhai")
        clock(epoch(END))
        env.offset += 61
    async with env.run():
        winner = await env.sign_in(("buyera", "buyerb")[win], "login")
        assert success(await winner.get("/api/move-operations/last")) == order
        assert success(await post(winner, f"/trades/{tid}/complete"))["state"] == 3
        assert (
            success(await winner.get(f"/api/trades/{tid}/terms"))["conversation_id"]
            == oid
        )
        success(
            await post(
                winner, f"/offers/{oid}/messages", {"text": "收货后发现灯座松动"}
            )
        )
        assert (
            success(
                await post(
                    winner,
                    f"/trades/{tid}/after-sale",
                    {"version": 0, "action": "open", "note": "灯座松动"},
                )
            )["state"]
            == "open"
        )


async def test_m03_absolute_boundary_and_cancelled_order(tmp_path, clock):
    async with Campus(tmp_path).run() as env:
        seller, buyer = [await env.sign_in(n) for n in ("seller", "buyer")]
        receipt = success(await post(seller, "/move-batches", batch()))
        ready = [
            await negotiate(seller, buyer, iid, receipt["batch_id"])
            for iid in receipt["item_ids"]
        ]
        for delta, (oid, consent) in zip((-1, 0, 1), ready):
            clock(epoch(END) + delta)
            answer = await post(buyer, f"/offers/{oid}/move-agree", consent)
            if delta == -1:
                order = success(answer)["trade_id"]
            else:
                assert answer.status_code == 409
        success(await post(buyer, f"/trades/{order}/cancel"))
        assert (await post(seller, f"/trades/{order}/relist")).status_code == 409


async def test_m01_buyer_overlap_is_clipped_in_private_order(tmp_path, clock):
    async with Campus(tmp_path).run() as env:
        seller, buyer = [await env.sign_in(n) for n in ("seller", "buyer")]
        published = success(await post(seller, "/move-batches", batch(count=1)))
        iid = published["item_ids"][0]
        oid = success(await post(buyer, f"/items/{iid}/inquiry"))["offer_id"]
        route = f"/offers/{oid}"
        setup = {"batch_id": published["batch_id"], "version": 0}
        for start, end in (("12:00", "14:00"), ("18:00", "19:00")):
            request = {
                **setup,
                "start": "2030-06-02T" + start,
                "end": "2030-06-02T" + end,
            }
            assert (await post(buyer, route + "/pickup", request)).status_code == 409
        success(
            await post(
                buyer,
                route + "/pickup",
                {**setup, "start": "2030-06-02T16:00", "end": "2030-06-02T19:00"},
            )
        )
        success(
            await post(
                seller, route + "/move-agree", {**setup, "version": 1, "listed": True}
            )
        )
        tid = success(
            await post(buyer, route + "/move-agree", {**setup, "version": 2})
        )["trade_id"]
        terms = success(await buyer.get(f"/api/trades/{tid}/terms"))
        assert terms["pickup"]["windows"] == [{"start": "2030-06-02T16:00", "end": END}]
        meeting = {
            "action": "set",
            "version": 0,
            "area": "macau_campus",
            "place": "澳门校内服务台",
        }
        for invalid in ("2030-06-02T15:59", END):
            assert (
                await post(
                    buyer, f"/trades/{tid}/meeting", {**meeting, "time": invalid}
                )
            ).status_code == 409
        success(
            await post(
                buyer, f"/trades/{tid}/meeting", {**meeting, "time": "2030-06-02T17:00"}
            )
        )
