"""A safety receipt belongs to the reporting party and cites a frozen handoff version."""

import hashlib
import os
import sqlite3
import struct
import uuid

import pytest
from gateway.protocol import MarketError, field
from test_campus_architecture import Campus, listing, post, success

REPORTS = "/trades/1/safety-reports"
MEETING = "/trades/1/meeting"
QUEUE = "/support/cases"
pytestmark = pytest.mark.asyncio


async def test_pending_handoff_report_and_staff_response(tmp_path, monkeypatch):
    env = Campus(tmp_path)
    monkeypatch.setenv("MCM_CASE_STAFF_IDS", "22,24,25")
    reason = "对方要求我改去无照明的小巷"
    async with env.run():
        seller, buyer, reviewer, other = [
            await env.sign_in(n) for n in ("seller", "buyer", "staff", "other")
        ]
        success(await post(seller, "/items", listing("zhuhai")))
        success(await post(buyer, "/items/1/offers", {"price_cents": 3800}))
        for client in (seller, buyer):
            success(await post(client, "/offers/1/agree"))
        # Begin with a real reserved order before any meeting has been proposed.
        assert success(await buyer.get("/api" + REPORTS)) == {
            "reports": [],
            "next_before": 0,
        }
        initial = success(
            await post(seller, REPORTS, {"version": 0, "reason": "有人催促我提前付款"})
        )
        assert initial["status"] == "queued" and initial["version"] == 0
        assert (
            await post(buyer, REPORTS, {"version": 0, "reason": "   "})
        ).status_code == 422
        proposal = {
            "action": "set",
            "version": 0,
            "area": "macau_offcampus",
            "place": "南门对面",
            "time": "2026-12-05T16:00",
        }
        success(await post(seller, MEETING, proposal))
        stale = await post(buyer, REPORTS, {"version": 0, "reason": reason})
        assert stale.status_code == 409 and stale.json()["code"] == 2005
        assert (await other.get("/api" + REPORTS)).status_code == 404
        outsider = next(
            s.peer for s in env.app.state.sessions.values() if s.peer.user_id == 25
        )
        with pytest.raises(MarketError) as unauthorized:
            await outsider.call(
                0x6E, struct.pack("!II", 1, 1) + os.urandom(16) + field(reason, 256)
            )
        assert unauthorized.value.code == 2001
        key = str(uuid.uuid4())
        data = {"version": 1, "reason": reason}
        receipt = success(await post(buyer, REPORTS, data, key))
        assert receipt["report_id"] != initial["report_id"]
        assert receipt == {
            "report_id": receipt["report_id"],
            "trade_id": 1,
            "version": 1,
            "reason": reason,
            "status": "queued",
            "decision": None,
        }
        assert success(await post(buyer, REPORTS, data, key)) == receipt
        assert success(await post(buyer, REPORTS, data)) == receipt
        assert success(await buyer.get("/api" + REPORTS))["reports"] == [receipt]
        assert success(await seller.get("/api" + REPORTS))["reports"] == [initial]
        assert success(await buyer.get("/api/exchanges"))["trades"][0]["state"] == 2
        assert (await buyer.get("/api/trades/1/after-sale")).status_code == 409
        success(
            await post(
                seller,
                MEETING,
                {**proposal, "version": 1, "place": "北门", "time": "2026-12-06T10:00"},
            )
        )
        success(await post(seller, "/trades/1/cancel"))
        assert (
            await post(buyer, REPORTS, {"version": 2, "reason": "new"})
        ).status_code == 409
        assert success(await seller.get("/api" + QUEUE))["cases"] == []
        assert (await buyer.get("/api" + QUEUE)).status_code == 403
        queue = success(await reviewer.get("/api" + QUEUE))["cases"]
        assert {row["report_id"] for row in queue if row["kind"] == "safety"} == {
            receipt["report_id"],
            initial["report_id"],
        }
        case = f"/support/safety-reports/{receipt['report_id']}"
        assert (await reviewer.get("/api" + case)).status_code == 403
        assert (await post(seller, case + "/claim")).status_code == 404
        success(await post(reviewer, case + "/claim"))
        assert (await post(other, case + "/claim")).status_code == 409
        assert (
            success(await buyer.get("/api" + REPORTS))["reports"][0]["status"]
            == "assigned"
        )
        assert success(await post(buyer, REPORTS, data, key)) == {**receipt, "status": "assigned"}
        detail = success(await reviewer.get("/api" + case))
        assert detail["reason"] == reason and detail["meeting"]["version"] == 1
        assert (
            detail["meeting"]["place"] == proposal["place"]
            and detail["meeting"]["time"] == proposal["time"]
        )
        assert detail["meeting"]["area"] == "macau_offcampus"
        assert (
            await post(other, case + "/decision", {"version": 1, "note": "无权处理"})
        ).status_code == 403
        note = "请在营业中的公共场所交接。"
        success(await post(reviewer, case + "/decision", {"version": 1, "note": note}))
        assert not any(
            row["report_id"] == receipt["report_id"]
            for row in success(await reviewer.get("/api" + QUEUE))["cases"]
        )
        success(await post(seller, "/trades/1/relist"))
    env.offset += 61
    async with env.run():
        buyer = await env.sign_in("buyer", "login")
        assert success(await buyer.get("/api" + REPORTS))["reports"] == [
            {**receipt, "status": "answered", "decision": note}
        ]


async def test_receipt_pagination_native_retries_and_rollback(tmp_path, monkeypatch):
    monkeypatch.setenv("MCM_INCIDENT_LIMIT", "20")
    env = Campus(tmp_path)
    monkeypatch.setenv("MCM_CASE_STAFF_IDS", "24")
    async with env.run():
        seller, buyer, staff = [
            await env.sign_in(n) for n in ("seller", "buyer", "staff")
        ]
        success(await post(seller, "/items", listing()))
        success(await post(buyer, "/items/1/offers", {"price_cents": 3800}))
        for client in (seller, buyer):
            success(await post(client, "/offers/1/agree"))
        key = str(uuid.uuid4())
        data = {"version": 0, "reason": "交接事项 1"}
        with sqlite3.connect(env.database) as db:
            db.execute(
                "CREATE TRIGGER fail_receipt BEFORE INSERT ON safety_submission BEGIN SELECT RAISE(ABORT,'test'); END"
            )
        failed = await post(buyer, REPORTS, data, key)
        assert failed.json()["code"] == 9999
        assert success(await buyer.get("/api" + REPORTS))["reports"] == []
        assert success(await staff.get("/api" + QUEUE))["cases"] == []
        with sqlite3.connect(env.database) as db:
            db.execute("DROP TRIGGER fail_receipt")
        first = success(await post(buyer, REPORTS, data, key))
        rid = first["report_id"]
        assert rid == 1
        for i in range(2, 17):
            success(
                await post(buyer, REPORTS, {"version": 0, "reason": f"交接事项 {i}"})
            )
        page = success(await buyer.get("/api" + REPORTS))
        assert [r["report_id"] for r in page["reports"]] == list(range(16, 1, -1))
        assert page["next_before"] == 2
        assert success(await buyer.get("/api" + REPORTS, params={"before": 2})) == {
            "reports": [first],
            "next_before": 0,
        }
        success(await post(buyer, "/trades/1/complete"))
        assert (
            await post(buyer, REPORTS, {"version": 0, "reason": "新的交接举报"})
        ).status_code == 409
        assert success(await buyer.get("/api/trades/1/after-sale"))["state"] == "none"
        path = f"/support/safety-reports/{rid}"
        success(await post(staff, path + "/claim"))
        detail = success(await staff.get("/api" + path))
        assert detail["meeting"]["area"] is None and detail["version"] == 0
        note = "📞" * 1000
        success(await post(staff, path + "/decision", {"version": 0, "note": note}))
        repeated = success(
            await post(staff, path + "/decision", {"version": 0, "note": note})
        )
        assert repeated["decision"] == note
        # The initial response was lost. Retry in the original HTTP session after
        # closure and a staff decision; the report now sits beyond the first page.
        recovered = success(await post(buyer, REPORTS, data, key))
        assert recovered == {**first, "status": "answered", "decision": note}
        for path, body in [(REPORTS, {**data, "reason": "另一事项"}), (MEETING, {"action": "confirm", "version": 0})]:
            conflict = await post(buyer, path, body, key)
            assert conflict.status_code == 409
            assert conflict.json()["detail"] == "操作编号已被其他请求使用"
        with sqlite3.connect(env.database) as db:
            assert db.execute(
                "SELECT action FROM safety_access WHERE report=? ORDER BY rowid", (rid,)
            ).fetchall() == [("claim",), ("view",), ("decide",)]
        seller_peer, buyer_peer = [
            next(
                s.peer for s in env.app.state.sessions.values() if s.peer.user_id == uid
            )
            for uid in (22, 23)
        ]
        with pytest.raises(MarketError) as unauthorized:
            await seller_peer.call(0x6D, struct.pack("!IIB", 1, rid, 1))
        assert unauthorized.value.code == 2001
        original = struct.pack("!II", 1, 0) + hashlib.sha256(key.encode()).digest()[:16]
        replay = await buyer_peer.call(0x6E, original + field(data["reason"], 256))
        assert replay[8] == 2 and int.from_bytes(replay[:4], "big") == rid
        with pytest.raises(MarketError) as conflict:
            await buyer_peer.call(0x6E, original + field("changed", 256))
        assert conflict.value.code == 2005
        assert (
            success(await buyer.get("/api" + REPORTS, params={"before": 2}))["reports"][
                0
            ]["decision"]
            == note
        )


@pytest.mark.parametrize("client_kind", ["native", "http"])
async def test_handoff_rejects_blank_or_multiline_text(tmp_path, client_kind):
    async with Campus(tmp_path).run() as env:
        seller, buyer = [await env.sign_in(n) for n in ("seller", "buyer")]
        success(await post(seller, "/items", listing()))
        success(await post(buyer, "/items/1/offers", {"price_cents": 3800}))
        for client in (seller, buyer):
            success(await post(client, "/offers/1/agree"))
        buyer_peer = next(
            s.peer for s in env.app.state.sessions.values() if s.peer.user_id == 23
        )
        for content in ("\u00a0\u2007\u3000", "南\u2028门", "南门\u2029", "\n南门"):
            if client_kind == "native":
                # Construct wire bytes directly so the client cannot mask C validation.
                encoded = content.encode("utf-8").ljust(256, b"\0")
                with pytest.raises(MarketError) as error:
                    await buyer_peer.call(
                        0x6E, struct.pack("!II", 1, 0) + os.urandom(16) + encoded
                    )
                assert error.value.code == 1001
            else:
                assert (
                    await post(buyer, REPORTS, {"version": 0, "reason": content})
                ).status_code == 422
                proposal = {
                    "action": "set",
                    "version": 0,
                    "area": "macau_campus",
                    "place": content,
                    "time": "2026-12-05T16:00",
                }
                assert (await post(buyer, MEETING, proposal)).status_code == 422
        assert success(await buyer.get("/api" + REPORTS))["reports"] == []
        assert success(await buyer.get("/api" + MEETING))["version"] == 0
