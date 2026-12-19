"""S01, S04 and H03 in one order, through the same role APIs as the web UI."""
import json

import pytest

from test_campus_architecture import Campus, listing, post, success
from test_evidence_media import upload


@pytest.mark.asyncio
async def test_512_gb_claim_to_released_restriction(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("MCM_CASE_STAFF_IDS", "24")
    async with Campus(tmp_path).run() as env:
        seller, buyer, staff, other = [
            await env.sign_in(name) for name in ("seller", "buyer", "staff", "other")
        ]
        product = listing("zhuhai", "硬盘 A-023", 4000)
        product["description"] = "A-023，承诺容量 512 GB。"
        iid = success(await post(seller, "/items", product))["item_id"]
        oid = success(await post(buyer, f"/items/{iid}/offers", {"price_cents": 3800}))["offer_id"]
        thread = f"/offers/{oid}"
        success(await post(seller, thread + "/agree"))
        tid = success(await post(buyer, thread + "/agree"))["trade_id"]
        success(await post(buyer, f"/trades/{tid}/complete"))
        evidence = (await upload(buyer, "case-a-capacity.mp4"))["ref"]
        success(await post(buyer, thread + "/attachments", {"ref": evidence}))
        case = success(await post(buyer, "/incidents", {
            "trade_id": tid, "fact_key": "capacity", "note": "A-023 实收 256 GB",
            "media": [evidence],
        }))
        cid = case["case_id"]
        route = f"/incidents/{cid}"
        async def act(actor, action, version, **fields):
            return success(await post(actor, route + "/actions", {
                "action": action, "version": version, **fields,
            }))

        assert (await other.get("/api" + route)).status_code == 404
        assert (await other.get(f"/api/media/{evidence}/play")).status_code == 403
        claim = await act(staff, "claim", case["version"])
        response = await act(seller, "reply", claim["version"], note="同一台 A-023，复测 256 GB")
        reviewed = success(await staff.get("/api" + route))
        assert reviewed["terms"]["item"]["description"] == product["description"]
        assert reviewed["terms"]["price_cents"] == 3800
        assert reviewed["events"][0]["media"] == [evidence]
        assert (await staff.get(f"/api/media/{evidence}/play?case_id={cid}",
                                headers={"Range": "bytes=0-15"})).status_code == 206
        decision = await act(staff, "decide", response["version"], outcome="ban_publish",
                             target_id=22, duration_seconds=3600, basis="规格不符",
                             evidence_ids=[case["event_id"], response["event_id"]],
                             note="核对了成交时的 512 GB、案内视频和双方说明")
        denied = await post(seller, "/items", listing(title="受限时试发"))
        assert denied.status_code == 403
        appeal = await act(seller, "appeal", decision["version"], note="已改正，请复核")
        await act(staff, "review", appeal["version"], outcome="revoke", basis="已改正",
                  note="解除该项限制")
        restored = success(await post(seller, "/items", listing(title="解除后发布")))
        deliveries = {}
        for name, actor in (("buyer", buyer), ("seller", seller)):
            notices = success(await actor.get("/api/case-notices"))["notices"]
            kinds = [r["kind"] for r in notices if r["case_id"] == cid]
            assert {"decide", "review"} <= set(kinds)
            deliveries[name] = kinds
        with capsys.disabled():
            print("DISPUTE_CASE " + json.dumps({
                "item": iid, "order": tid, "case": cid, "snapshot": reviewed["terms"]["item"]["description"],
                "price_cents": 3800, "evidence": evidence, "outsider": 403,
                "staff_range_status": 206, "active_restriction_status": denied.status_code,
                "restored_item": restored["item_id"], "notifications": deliveries,
            }, ensure_ascii=False))
