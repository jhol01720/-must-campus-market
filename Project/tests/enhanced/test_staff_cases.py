import pytest
from test_campus_architecture import Campus, listing, success, post


@pytest.mark.asyncio
async def test_only_assigned_uninvolved_staff_can_record_opinion(tmp_path, monkeypatch):
    env = Campus(tmp_path)
    monkeypatch.setenv("MCM_CASE_STAFF_IDS", "22,24,25")
    async with env.run():
        seller, buyer, staff, second = [
            await env.sign_in(name) for name in ("seller", "buyer", "staff", "reviewer")
        ]
        success(
            await post(
                seller,
                "/items",
                listing(title="book"),
            )
        )
        success(await post(buyer, "/items/1/offers", {"price_cents": 3800}))
        for c in (seller, buyer):
            success(await post(c, "/offers/1/agree"))
        success(await post(buyer, "/trades/1/complete"))
        url = "/trades/1/after-sale"
        success(
            await post(buyer, url, {"action": "open", "version": 0, "note": "缺页"})
        )
        success(
            await post(
                buyer, url, {"action": "escalate", "version": 1, "note": "申请核实"}
            )
        )
        queue = "/support/cases"
        assert success(await seller.get("/api" + queue))["cases"] == []
        assert (await buyer.get("/api" + queue)).status_code == 403
        assert success(await staff.get("/api" + queue))["cases"][0]["trade_id"] == 1
        assert (await staff.get("/api" + queue + "/1")).status_code == 403
        success(await post(staff, queue + "/1/claim"))
        assert (await post(second, queue + "/1/claim")).status_code == 409
        evidence = success(await staff.get("/api" + queue + "/1"))
        assert (
            evidence["price_cents"] == 3800 and evidence["events"][0]["note"] == "缺页"
        )
        note = "双方请在原对话核对书页并确认实际退还情况"
        success(await post(staff, queue + "/1/decision", {"version": 2, "note": note}))
        assert success(await buyer.get("/api" + url))["decision"] == note
        assert success(await buyer.get("/api" + url))["state"] == "review"
