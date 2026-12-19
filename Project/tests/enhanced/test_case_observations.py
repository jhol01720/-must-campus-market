"""Buyer receipt, seller receipt, and platform decisions have independent histories."""

import sqlite3

import pytest
from test_campus_architecture import Campus, listing, post, success

pytestmark = pytest.mark.asyncio


async def test_snapshot_survives_current_description_revision_and_removed_catalog_media(
    tmp_path,
):
    from test_evidence_media import upload

    env = Campus(tmp_path)
    async with env.run():
        seller, buyer = [await env.sign_in(name) for name in ("seller", "buyer")]
        images = [(await upload(seller, f))["ref"] for f in ("book.jpg", "ssd-256.mp4")]
        item = success(
            await post(
                seller,
                "/items",
                {
                    **listing(price=4000),
                    "description": "A-023 512 GB",
                    "images": images,
                },
            )
        )
        iid = item["item_id"]
        oid = success(await post(buyer, f"/items/{iid}/offers", {"price_cents": 3800}))[
            "offer_id"
        ]
        for side in (seller, buyer):
            tid = success(await post(side, f"/offers/{oid}/agree"))["trade_id"]
        success(await post(buyer, f"/trades/{tid}/complete"))
        # Sold listings cannot be edited through the ordinary seller UI. Change the live
        # catalogue projection to model a later correction and removal of its media.
        with sqlite3.connect(env.database) as db:
            (old,) = db.execute(
                "SELECT body FROM catalog WHERE id=?", (iid,)
            ).fetchone()
            revised = old[:336].replace(b"512 GB", b"256 GB") + bytes(100)
            db.execute("UPDATE catalog SET body=? WHERE id=?", (revised, iid))
        current = success(await seller.get(f"/api/items/{iid}"))
        assert current["description"] == "A-023 256 GB" and current["images"] == []
    env.offset += 61
    async with env.run():
        buyer = await env.sign_in("buyer", "login")
        snapshot = success(await buyer.get(f"/api/trades/{tid}/terms"))
        assert snapshot["item"]["description"] == "A-023 512 GB"
        assert (
            snapshot["item"]["price_cents"] == 4000 and snapshot["price_cents"] == 3800
        )
        assert snapshot["item"]["images"] == images
        for ref in images:
            assert (await buyer.get(f"/api/media/{ref}/play")).status_code == 200


async def reserve(seller, buyer):
    iid = success(await post(seller, "/items", listing()))["item_id"]
    oid = success(await post(buyer, f"/items/{iid}/offers", {"price_cents": 3800}))[
        "offer_id"
    ]
    for side in (seller, buyer):
        trade = success(await post(side, f"/offers/{oid}/agree"))["trade_id"]
    return trade


async def test_unpaid_cancellation_and_unanswered_payment_claim(tmp_path, monkeypatch):
    env = Campus(tmp_path)
    clock = tmp_path / "clock"
    clock.write_text("1800000000")
    monkeypatch.setenv("MCM_MOVE_CLOCK_FILE", str(clock))
    monkeypatch.setenv("MCM_CASE_STAFF_IDS", "24")
    async with env.run():
        seller, buyer, staff = [
            await env.sign_in(n) for n in ("seller", "buyer", "staff")
        ]
        unpaid = await reserve(seller, buyer)
        assert success(await post(buyer, f"/trades/{unpaid}/cancel"))["state"] == 4
        disputed = await reserve(seller, buyer)
        filed = success(
            await post(
                buyer,
                "/incidents",
                {
                    "trade_id": disputed,
                    "fact_key": "付款后未交货",
                    "note": "买家称已付款，请核实后交接",
                },
            )
        )
        path = "/incidents/" + str(filed["case_id"])
        clock.write_text(str(1800000000 + 86400))
        initial = success(await buyer.get("/api" + path))
        assert initial["state"] == "queued" and not initial["assigned_to"]
        claim = success(
            await post(
                staff,
                path + "/actions",
                {"action": "claim", "version": initial["version"]},
            )
        )
        success(
            await post(
                staff,
                path + "/actions",
                {
                    "action": "request_evidence",
                    "version": claim["version"],
                    "target_id": 22,
                    "note": "请卖家回应是否收到线下款项",
                },
            )
        )
        clock.write_text(str(1800000000 + 3 * 86400))
        record = success(await buyer.get("/api" + path + "/export"))
        assert record["state"] == "awaiting_evidence" and record["waiting_for"] == 22
        assert [e["kind"] for e in record["events"]].count("reminder") == 1
        assert not any(e["kind"] in ("decide", "release") for e in record["events"])
        assert not record["after_sale"]
        assert (
            success(await seller.get("/api/case-notices"))["notices"][0]["read_at"]
            is None
        )
        success(await post(seller, "/items", listing(title="可继续发布")))


@pytest.mark.parametrize("unconfirmed", ["seller", "buyer", None])
async def test_revised_same_version_remedy_and_disputed_offline_performance(
    tmp_path, unconfirmed
):
    env = Campus(tmp_path)
    async with env.run():
        seller, buyer = [await env.sign_in(n) for n in ("seller", "buyer")]
        trade = await reserve(seller, buyer)
        success(await post(buyer, f"/trades/{trade}/complete"))
        path = f"/trades/{trade}/after-sale"

        def act(c, action, version, note=""):
            return post(c, path, {"action": action, "version": version, "note": note})

        success(await act(buyer, "open", 0, "容量不符"))
        success(await act(buyer, "propose", 1, "买家退回硬盘，卖家退 20 MOP"))
        success(await act(seller, "propose", 2, "改为当面收回硬盘并退 10 MOP"))
        assert (await act(buyer, "agree", 2)).status_code == 409
        agreed = success(await act(buyer, "agree", 3))
        assert agreed["state"] == "agreed" and agreed["confirmations"] == 0
        confirmer = buyer if unconfirmed == "seller" else seller
        first = success(await act(confirmer, "resolve", 4))
        assert first["state"] == "agreed" and first["confirmations"] == (
            2 if confirmer is buyer else 1
        )
        if unconfirmed:
            info = success(
                await (buyer if unconfirmed == "buyer" else seller).get("/api" + path)
            )
            assert (
                info["state"] == "agreed"
                and info["confirmations"] == first["confirmations"]
            )
            note = (
                "买家尚未收到退款"
                if unconfirmed == "buyer"
                else "卖家尚未收到退回的物品"
            )
            escalated = success(
                await act(
                    buyer if unconfirmed == "buyer" else seller, "escalate", 5, note
                )
            )
            assert (
                escalated["state"] == "review"
                and escalated["confirmations"] == first["confirmations"]
            )
        else:
            final = success(await act(buyer, "resolve", 5))
            assert final["state"] == "resolved" and final["confirmations"] == 3
