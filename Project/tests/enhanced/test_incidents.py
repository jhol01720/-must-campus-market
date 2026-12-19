"""Incidents use real sessions, native publish attempts and a restartable campus database."""

import asyncio
import sqlite3
from uuid import uuid4
from pathlib import Path
import time
import struct

import pytest
from gateway.protocol import MarketError, field
from test_campus_architecture import Campus, listing, post, success

pytestmark = pytest.mark.asyncio


async def test_independent_public_sources_no_penalty_and_rate_limit(
    tmp_path, monkeypatch
):
    env = Campus(tmp_path)
    clock = tmp_path / "clock"
    clock.write_text("1800000000")
    monkeypatch.setenv("MCM_MOVE_CLOCK_FILE", str(clock))
    monkeypatch.setenv("MCM_CASE_STAFF_IDS", "22,25")
    monkeypatch.setenv("MCM_INCIDENT_LIMIT", "2")
    async with env.run():
        seller, first, second, staff = [
            await env.sign_in(n) for n in ("seller", "first", "second", "staff")
        ]
        success(await post(seller, "/items", listing()))
        data = {"item_id": 1, "fact_key": "appearance", "note": "外观不像预想"}
        filed = success(await post(first, "/incidents", data, "public-first"))
        assert success(await post(first, "/incidents", data, "public-first")) == filed
        assert (
            await post(
                first, "/incidents", {**data, "note": "different"}, "public-first"
            )
        ).status_code == 409
        other = success(
            await post(second, "/incidents", {**data, "note": "看到的是同一张照片"})
        )
        assert (
            other["case_id"] == filed["case_id"]
            and other["event_id"] != filed["event_id"]
        )
        assert (await staff.get("/api/incidents/1")).status_code == 403
        queue = success(await staff.get("/api/support/cases"))["cases"]
        assert queue[0]["source_count"] == 2
        assert (
            await post(
                seller, "/incidents/1/actions", {"action": "claim", "version": 2}
            )
        ).status_code in (403, 404)
        claim = success(
            await post(staff, "/incidents/1/actions", {"action": "claim", "version": 2})
        )
        detail = success(await staff.get("/api/incidents/1"))
        assert detail["source_count"] == 2 and len(detail["events"]) == 3
        assert (await first.get("/api/incidents/1/export")).status_code == 403
        success(
            await post(
                staff,
                "/incidents/1/actions",
                {
                    "action": "decide",
                    "version": claim["version"],
                    "outcome": "none",
                    "basis": "主观感受不足以认定",
                    "note": "不采取限制",
                },
            )
        )
        success(await post(seller, "/items", listing(title="still allowed")))
        success(await post(first, "/incidents", {**data, "fact_key": "other"}))
        limited = await post(first, "/incidents", {**data, "fact_key": "third"})
        assert limited.status_code == 429 and limited.json()["retry_at"] == 1800000600
        clock.write_text("1800000600")
        success(await post(first, "/incidents", {**data, "fact_key": "third"}))


async def test_order_evidence_decision_replay_actual_native_guard_and_revoke(
    tmp_path, monkeypatch
):
    env = Campus(tmp_path)
    monkeypatch.setenv("MCM_CASE_STAFF_IDS", "24")
    async with env.run():
        seller, buyer, staff, other = [
            await env.sign_in(n) for n in ("seller", "buyer", "staff", "other")
        ]
        success(await post(seller, "/items", listing()))
        success(await post(buyer, "/items/1/offers", {"price_cents": 3800}))
        for client in (seller, buyer):
            success(await post(client, "/offers/1/agree"))
        success(await post(buyer, "/trades/1/complete"))
        data = {"trade_id": 1, "fact_key": "capacity", "note": "512 GB 承诺"}
        assert (await post(other, "/incidents", data)).status_code == 404
        filed = success(await post(buyer, "/incidents", data, "case-order"))
        assert (
            success(await buyer.get("/api/incidents/1/export"))["terms"]["price_cents"]
            == 3800
        )
        assert (await other.get("/api/incidents/1")).status_code == 404

        async def act(who, action, v, **extra):
            return success(
                await post(
                    who, "/incidents/1/actions", dict(action=action, version=v, **extra)
                )
            )

        await act(staff, "claim", 1)
        await act(staff, "request_evidence", 2, note="请核对容量", target_id=22)
        response = await act(seller, "reply", 3, note="序列号相同，盘上标 256 GB")
        decision = dict(
            action="decide",
            version=4,
            outcome="ban_publish",
            target_id=22,
            until=2100000000,
            evidence_ids=[filed["event_id"], response["event_id"]],
            basis="承诺与实物不符",
            note="核对了双方提交的同件信息",
        )
        with sqlite3.connect(env.database) as db:
            before = [
                db.execute("SELECT count(*) FROM " + table).fetchone()[0]
                for table in (
                    "incident_event",
                    "incident_notice",
                    "case_mail",
                    "incident_receipt",
                )
            ]
            db.execute(
                "CREATE TRIGGER incident_fault BEFORE INSERT ON incident_receipt BEGIN SELECT RAISE(ABORT,'fault'); END"
            )
        failed = await post(staff, "/incidents/1/actions", decision, "one-decision")
        assert failed.json()["code"] == 9999
        with sqlite3.connect(env.database) as db:
            assert before == [
                db.execute("SELECT count(*) FROM " + table).fetchone()[0]
                for table in (
                    "incident_event",
                    "incident_notice",
                    "case_mail",
                    "incident_receipt",
                )
            ]
            assert db.execute(
                "SELECT version,effect FROM incident WHERE id=1"
            ).fetchone() == (4, 0)
            db.execute("DROP TRIGGER incident_fault")
        success(await post(seller, "/items", listing(title="rollback publication")))
        result = success(
            await post(staff, "/incidents/1/actions", decision, "one-decision")
        )
        assert (
            success(await post(staff, "/incidents/1/actions", decision, "one-decision"))
            == result
        )
        blocked = await post(seller, "/items", listing(title="restricted"))
        assert blocked.status_code == 403
        assert blocked.json()["publication_limit"] == {
            "case_id": 1,
            "until": 2100000000,
        }
        assert (
            "暂时不能新发布" in blocked.json()["detail"]
            and "申诉" in blocked.json()["detail"]
        )
        peer = next(
            s.peer for s in env.app.state.sessions.values() if s.peer.user_id == 22
        )
        from test_move_batch import batch_payload, item_body

        now = int(time.time())
        legacy = (
            field("listed disk", 64) + field("serial A", 256) + struct.pack("!I", 3800)
        )
        photo_ref = success(
            await seller.post(
                "/api/images",
                files={
                    "file": (
                        "book.jpg",
                        (Path(__file__).parent / "fixtures/book.jpg").read_bytes(),
                        "image/jpeg",
                    )
                },
            )
        )["ref"]
        row = item_body("new disk", ref=field(photo_ref, 33))
        batch = batch_payload(
            uuid4().bytes, 2, now + 3600, [(now, now + 1800)], [(2, row)]
        )
        from test_wanted import private_wish, publish

        wid = await publish(buyer, await private_wish(buyer))
        requests = [
            (0x73, uuid4().bytes + struct.pack("!IIB", wid, 0, 2) + row),
            (0x10, legacy),
            (0x31, row),
            (0x61, uuid4().bytes + bytes([2]) + row),
            (0x78, batch),
        ]
        for opcode, payload in requests:
            with pytest.raises(MarketError) as native:
                await peer.call(opcode, payload)
            assert native.value.code == 2004
        assert await publish(seller, await private_wish(seller))
        assert (
            await post(staff, "/incidents/1/actions", {**decision, "version": 3})
        ).status_code == 409
        await act(seller, "appeal", 5, note="复核同件证据")
        await act(
            staff, "review", 6, outcome="revoke", basis="反证成立", note="立即解除"
        )
        assert await peer.call(0x10, legacy)
        assert await peer.call(0x78, batch)
        success(await post(seller, "/items", listing(title="released")))
        rows = success(await seller.get("/api/case-notices"))["notices"]
        assert {r["kind"] for r in rows} >= {
            "request_evidence",
            "decide",
            "review",
            "release",
        }
        event = rows[0]["event_id"]
        success(await post(seller, f"/case-notices/{event}/read"))
        assert success(await seller.get("/api/case-notices"))["notices"][0]["read_at"]
    env.offset += 61
    async with env.run():
        seller = await env.sign_in("seller", "login")
        detail = success(await seller.get("/api/incidents/1/export"))
        assert detail["state"] == "reviewed" and any(
            e["kind"] == "review" and e["single_review"] for e in detail["events"]
        )
        staff = await env.sign_in("staff", "login")
        assert (
            success(await post(staff, "/incidents/1/actions", decision, "one-decision"))
            == result
        )
        assert [e["kind"] for e in detail["events"]].count("decide") == 1


async def test_timed_unlist_lifts_at_boundary_and_respects_seller_withdrawal(
    tmp_path, monkeypatch
):
    env = Campus(tmp_path)
    now = 1810000000
    clock = tmp_path / "clock"
    clock.write_text(str(now))
    monkeypatch.setenv("MCM_MOVE_CLOCK_FILE", str(clock))
    monkeypatch.setenv("MCM_CASE_STAFF_IDS", "24")
    async with env.run():
        seller, buyer, staff = [
            await env.sign_in(n) for n in ("seller", "buyer", "staff")
        ]
        for iid in (1, 2):
            success(await post(seller, "/items", listing(title=f"test {iid}")))
            if iid == 1:
                success(await post(buyer, "/items/1/offers", {"price_cents": 3800}))
                for c in (seller, buyer):
                    success(await post(c, "/offers/1/agree"))
                success(await post(buyer, "/trades/1/cancel"))
                success(await post(seller, "/trades/1/relist"))
            photo = (Path(__file__).parent / "fixtures/book.jpg").read_bytes()
            ref = success(
                await buyer.post(
                    "/api/images", files={"file": ("photo.jpg", photo, "image/jpeg")}
                )
            )["ref"]
            report = success(
                await post(
                    buyer,
                    "/incidents",
                    {
                        "item_id": iid,
                        "fact_key": "incorrect listing",
                        "note": "商品影像误导",
                        "media": [ref],
                    },
                )
            )
            path = f"/incidents/{iid}/actions"
            success(await post(staff, path, dict(action="claim", version=1)))
            success(
                await post(
                    staff,
                    path,
                    dict(
                        action="decide",
                        version=2,
                        outcome="unlist",
                        target_id=22,
                        note="已核验图片",
                        basis="物品标注与实物有冲突",
                        until=now + 60,
                        evidence_ids=[report["event_id"]],
                    ),
                )
            )
            assert success(await seller.get(f"/api/items/{iid}"))["state"] == 4
        assert (await post(seller, "/trades/1/relist")).status_code in (403, 409)
        success(await post(seller, "/items/2/unlist"))
        clock.write_text(str(now + 60))
        assert success(await seller.get("/api/items/1"))["state"] == 1
        assert success(await seller.get("/api/items/2"))["state"] == 4
        detail = success(await buyer.get("/api/incidents/1"))
        assert detail["events"][-1]["kind"] == "release" and detail["effect"] == "none"


async def test_waiting_reminder_does_not_adjudicate_and_duplicate_claim_has_no_weight(
    tmp_path, monkeypatch
):
    env = Campus(tmp_path)
    clock = tmp_path / "now"
    t = 1810000000
    clock.write_text(str(t))
    monkeypatch.setenv("MCM_MOVE_CLOCK_FILE", str(clock))
    monkeypatch.setenv("MCM_CASE_STAFF_IDS", "24")
    async with env.run():
        seller, buyer, staff = [
            await env.sign_in(n) for n in ("seller", "buyer", "staff")
        ]
        success(await post(seller, "/items", listing()))
        success(await post(buyer, "/items/1/offers", {"price_cents": 3800}))
        for c in (buyer, seller):
            success(await post(c, "/offers/1/agree"))
        report = success(
            await post(
                buyer,
                "/incidents",
                dict(trade_id=1, fact_key="未获回应", note="声称已经付款"),
            )
        )
        path = "/incidents/1/actions"
        success(await post(staff, path, dict(action="claim", version=1)))
        own = success(
            await post(
                buyer, path, dict(action="reply", version=2, note="我仍认为已经付款")
            )
        )
        deny = await post(
            staff,
            path,
            dict(
                action="decide",
                version=3,
                note="单方陈述",
                basis="沉默",
                outcome="ban_publish",
                target_id=22,
                until=t + 300000,
                evidence_ids=[report["event_id"], own["event_id"]],
            ),
        )
        assert deny.status_code == 409
        success(
            await post(
                staff,
                path,
                dict(action="request_evidence", version=3, note="请回应", target_id=22),
            )
        )
        clock.write_text(str(t + 172800))
        # Deadlines also enqueue mail while neither participant polls the app.
        for _ in range(20):
            with sqlite3.connect(env.database) as db:
                if db.execute(
                    "SELECT count(*) FROM incident_event WHERE kind='reminder'"
                ).fetchone()[0]:
                    break
            await asyncio.sleep(0.1)
        else:
            pytest.fail("the idle campus server did not enqueue the deadline")
        for _ in range(2):
            detail = success(await buyer.get("/api/incidents/1"))
            assert (
                detail["state"] == "awaiting_evidence"
                and [e["kind"] for e in detail["events"]].count("reminder") == 1
            )
        success(await post(seller, "/items", listing(title="still available")))


async def test_negotiation_reminder_archive_reopen_escalation_same_case(
    tmp_path, monkeypatch
):
    env = Campus(tmp_path)
    clock = tmp_path / "now"
    t = 1810000000
    clock.write_text(str(t))
    monkeypatch.setenv("MCM_MOVE_CLOCK_FILE", str(clock))
    monkeypatch.setenv("MCM_INCIDENT_ARCHIVE", "180000")
    monkeypatch.setenv("MCM_CASE_STAFF_IDS", "24")
    async with env.run():
        seller, buyer, staff = [
            await env.sign_in(n) for n in ("seller", "buyer", "staff")
        ]
        success(await post(seller, "/items", listing()))
        success(await post(buyer, "/items/1/offers", {"price_cents": 3800}))
        for c in (buyer, seller):
            success(await post(c, "/offers/1/agree"))
        success(await post(buyer, "/trades/1/complete"))
        path = "/trades/1/after-sale"
        success(
            await post(
                buyer, path, dict(action="open", version=0, note="退货涉及同一件物品")
            )
        )
        rows = success(await buyer.get("/api/incidents?trade_id=1"))["cases"]
        assert len(rows) == 1 and rows[0]["state"] == "negotiating"
        assert success(await staff.get("/api/support/cases"))["cases"] == []
        cid = rows[0]["case_id"]
        clock.write_text(str(t + 180000))
        detail = success(await seller.get(f"/api/incidents/{cid}"))
        assert detail["state"] == "archived" and "reminder" in [
            e["kind"] for e in detail["events"]
        ]
        update = success(
            await post(
                seller,
                f"/incidents/{cid}/actions",
                dict(action="evidence", version=detail["version"], note="补上连续记录"),
            )
        )
        assert update["state"] == "negotiating"
        success(
            await post(
                buyer, path, dict(action="escalate", version=1, note="请核对记录")
            )
        )
        queue = success(await staff.get("/api/support/cases"))["cases"]
        assert len(queue) == 1 and queue[0]["case_id"] == cid
        assert "fact_key" not in queue[0] and "buyer_id" not in queue[0]
        success(
            await post(
                staff,
                f"/incidents/{cid}/actions",
                dict(action="claim", version=queue[0]["version"]),
            )
        )
        detail = success(await staff.get(f"/api/incidents/{cid}"))
        success(
            await post(
                staff,
                f"/incidents/{cid}/actions",
                dict(
                    action="decide",
                    version=detail["version"],
                    note="保留原协商方案",
                    basis="双方陈述",
                    outcome="none",
                ),
            )
        )
        assert success(await buyer.get("/api" + path))["decision"] == "保留原协商方案"


async def test_original_staff_endpoint_closes_linked_queue_and_notifies(
    tmp_path, monkeypatch
):
    env = Campus(tmp_path)
    monkeypatch.setenv("MCM_CASE_STAFF_IDS", "24")
    async with env.run():
        seller, buyer, staff = [
            await env.sign_in(n) for n in ("seller", "buyer", "staff")
        ]
        success(await post(seller, "/items", listing()))
        success(await post(buyer, "/items/1/offers", {"price_cents": 3800}))
        for c in (buyer, seller):
            success(await post(c, "/offers/1/agree"))
        success(await post(buyer, "/trades/1/complete"))
        for version, action in enumerate(("open", "escalate")):
            success(
                await post(
                    buyer,
                    "/trades/1/after-sale",
                    dict(action=action, version=version, note="旧版入口"),
                )
            )
        success(await post(staff, "/support/cases/1/claim"))
        assert success(await staff.get("/api/incidents/1"))["assigned_to"] == 24
        note = "保留意见" * 240
        success(
            await post(staff, "/support/cases/1/decision", dict(version=2, note=note))
        )
        assert (
            success(await buyer.get("/api/incidents/1"))["events"][-1]["note"] == note
        )
        assert success(await staff.get("/api/support/cases"))["cases"] == []


async def test_new_remedy_after_escalation_needs_two_fresh_confirmations(tmp_path):
    env = Campus(tmp_path)
    async with env.run():
        seller, buyer = [await env.sign_in(n) for n in ("seller", "buyer")]
        success(await post(seller, "/items", listing()))
        success(await post(buyer, "/items/1/offers", {"price_cents": 3800}))
        for c in (buyer, seller):
            success(await post(c, "/offers/1/agree"))
        success(await post(buyer, "/trades/1/complete"))
        url = "/trades/1/after-sale"
        actions = [
            (buyer, "open", "退款"),
            (seller, "propose", "退 20"),
            (buyer, "agree", ""),
            (seller, "resolve", ""),
            (buyer, "escalate", "未收到"),
            (seller, "propose", "退 10"),
            (buyer, "agree", ""),
            (buyer, "resolve", ""),
        ]
        for v, (c, action, note) in enumerate(actions):
            result = success(
                await post(c, url, dict(action=action, note=note, version=v))
            )
            if v == 5:
                assert result["confirmations"] == 0
        assert result["state"] == "agreed" and result["confirmations"] == 2
        result = success(await post(seller, url, dict(action="resolve", version=8)))
        assert result["state"] == "resolved" and result["confirmations"] == 3
        history = success(await buyer.get("/api/incidents/1/export"))["after_sale"]
        assert [event["confirmations"] for event in history] == [
            0,
            0,
            0,
            1,
            1,
            0,
            0,
            2,
            3,
        ]


async def test_uninvolved_review_and_required_evidence_while_appealed(
    tmp_path, monkeypatch
):
    env = Campus(tmp_path)
    monkeypatch.setenv("MCM_CASE_STAFF_IDS", "22,24,25")
    async with env.run():
        seller, first, staff, reviewer = [
            await env.sign_in(n) for n in ("seller", "first", "staff", "reviewer")
        ]
        success(await post(seller, "/items", listing()))
        report = success(
            await post(
                first,
                "/incidents",
                dict(item_id=1, fact_key="标注不清", note="吊牌说明"),
            )
        )
        url = "/incidents/1/actions"
        success(await post(staff, url, dict(action="claim", version=1)))
        # Handling a public listing prevents becoming another source on that same case.
        assert (
            await post(
                staff,
                "/incidents",
                dict(item_id=1, fact_key="标注不清", note="申请作为来源"),
            )
        ).status_code == 403
        assert (
            await post(
                reviewer,
                url,
                dict(action="notify", version=2, target_id=22, note="无权通知"),
            )
        ).status_code == 403
        success(
            await post(
                staff,
                url,
                dict(
                    action="decide",
                    version=2,
                    outcome="none",
                    note="已核对说明",
                    basis="现有材料",
                ),
            )
        )
        success(
            await post(seller, url, dict(action="appeal", version=3, note="请求复核"))
        )
        assert (
            await post(staff, url, dict(action="claim", version=4))
        ).status_code == 403
        success(await post(reviewer, url, dict(action="claim", version=4)))
        success(
            await post(
                reviewer,
                url,
                dict(
                    action="request_evidence",
                    version=5,
                    target_id=22,
                    note="补充原始说明",
                ),
            )
        )
        ack = success(
            await post(
                seller, url, dict(action="evidence", version=6, note="以下为原始说明")
            )
        )
        assert ack["state"] == "appealed"
        success(
            await post(
                reviewer,
                url,
                dict(
                    action="review",
                    version=7,
                    outcome="uphold",
                    basis="原始标注",
                    note="维持说明",
                ),
            )
        )
        detail = success(await reviewer.get("/api/incidents/1"))
        assert (
            not detail["events"][-1]["single_review"]
            and detail["events"][0]["event_id"] == report["event_id"]
        )


async def test_upgrade_existing_decided_order_imports_saved_material_without_renotification(
    tmp_path, monkeypatch
):
    env = Campus(tmp_path)
    monkeypatch.setenv("MCM_CASE_STAFF_IDS", "24")
    async with env.run():
        seller, buyer, staff = [
            await env.sign_in(n) for n in ("seller", "buyer", "staff")
        ]
        success(await post(seller, "/items", listing()))
        success(await post(buyer, "/items/1/offers", {"price_cents": 3800}))
        for c in (buyer, seller):
            success(await post(c, "/offers/1/agree"))
        success(await post(buyer, "/trades/1/complete"))
        for v, action in enumerate(("open", "escalate")):
            success(
                await post(
                    buyer,
                    "/trades/1/after-sale",
                    dict(action=action, version=v, note=f"曾记录 {v}"),
                )
            )
        success(await post(staff, "/support/cases/1/claim"))
        success(
            await post(
                staff, "/support/cases/1/decision", dict(version=2, note="历史意见")
            )
        )
    # Retain all legacy order events/assignments while simulating an upgrade without step-five tables.
    with sqlite3.connect(env.database) as db:
        for (name,) in db.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name LIKE 'incident%'"
        ).fetchall():
            db.execute("DROP TABLE " + name)
        db.execute("DELETE FROM case_mail")
    env.offset += 61
    async with env.run():
        buyer = await env.sign_in("buyer", "login")
        rows = success(await buyer.get("/api/incidents?trade_id=1"))["cases"]
        assert len(rows) == 1 and rows[0]["state"] == "decided"
        detail = success(await buyer.get(f"/api/incidents/{rows[0]['case_id']}/export"))
        assert [e["note"] for e in detail["events"] if e["note"]] == [
            "曾记录 0",
            "曾记录 1",
            "历史意见",
        ]
        assert success(await buyer.get("/api/case-notices"))["notices"] == []
        with sqlite3.connect(env.database) as db:
            assert db.execute("SELECT count(*) FROM case_mail").fetchone()[0] == 0


async def test_staff_scope_sibling_fact_and_revoked_legacy_assignment(
    tmp_path, monkeypatch
):
    env = Campus(tmp_path)
    monkeypatch.setenv("MCM_CASE_STAFF_IDS", "24,25")
    async with env.run():
        seller, buyer, first, second = [
            await env.sign_in(n) for n in ("seller", "buyer", "first", "second")
        ]
        success(await post(seller, "/items", listing()))
        success(await post(buyer, "/items/1/offers", {"price_cents": 3800}))
        for c in (buyer, seller):
            success(await post(c, "/offers/1/agree"))
        success(await post(buyer, "/trades/1/complete"))
        for v, action in enumerate(("open", "escalate")):
            success(
                await post(
                    buyer,
                    "/trades/1/after-sale",
                    dict(action=action, version=v, note="仅供本售后案核验"),
                )
            )
        legacy = "/support/cases/1"
        success(await post(first, legacy + "/claim"))
        success(
            await post(first, legacy + "/decision", dict(version=2, note="历史意见"))
        )
        distinct = success(
            await post(
                buyer,
                "/incidents",
                dict(trade_id=1, fact_key="不同的事项", note="其他争议材料"),
            )
        )
        sibling = f"/incidents/{distinct['case_id']}"
        success(
            await post(second, sibling + "/actions", dict(action="claim", version=1))
        )
        scoped = await second.get("/api" + sibling)
        assert "仅供本售后案核验" not in scoped.text and not success(scoped).get(
            "after_sale"
        )
        case = success(await buyer.get("/api/incidents/1"))
        appealed = success(
            await post(
                buyer,
                "/incidents/1/actions",
                dict(action="appeal", version=case["version"], note="补交反证"),
            )
        )
        assert (await first.get("/api" + legacy)).status_code == 403
        assert (await post(first, legacy + "/claim")).status_code == 403
        assert (
            await post(first, legacy + "/decision", dict(version=2, note="历史意见"))
        ).status_code == 403
        success(
            await post(
                second,
                "/incidents/1/actions",
                dict(action="claim", version=appealed["version"]),
            )
        )
        assert (await first.get("/api" + legacy)).status_code == 403
        assert (
            success(await second.get("/api" + legacy))["events"][0]["note"]
            == "仅供本售后案核验"
        )


async def test_public_case_notifies_sources_and_seller_for_substantive_followup(
    tmp_path,
):
    env = Campus(tmp_path)
    async with env.run():
        seller, a, b = [await env.sign_in(n) for n in ("seller", "first", "second")]
        success(await post(seller, "/items", listing()))
        data = dict(item_id=1, fact_key="规格标注", note="同一事实")
        success(await post(a, "/incidents", data))
        success(await post(b, "/incidents", data))
        assert len(success(await seller.get("/api/case-notices"))["notices"]) == 1
        body = dict(action="reply", version=2, note="卖家涉及证据的陈述")
        reply = success(
            await post(seller, "/incidents/1/actions", body, "seller-reply")
        )
        success(await post(seller, "/incidents/1/actions", body, "seller-reply"))
        for client in (a, b):
            notices = success(await client.get("/api/case-notices"))["notices"]
            assert [(n["kind"], n["event_id"]) for n in notices] == [
                ("reply", reply["event_id"])
            ]
            scoped = success(await client.get("/api/incidents/1"))
            delivered = next(
                e for e in scoped["events"] if e["event_id"] == reply["event_id"]
            )
            assert delivered["media"] == [] and "涉及证据" not in delivered["note"]
        supplement = success(
            await post(
                a,
                "/incidents/1/actions",
                dict(action="evidence", version=3, note="补充规格标签"),
            )
        )
        assert (
            success(await seller.get("/api/case-notices"))["notices"][0]["event_id"]
            == supplement["event_id"]
        )
        assert not any(
            n["event_id"] == supplement["event_id"]
            for n in success(await b.get("/api/case-notices"))["notices"]
        )


async def test_handoff_and_incident_share_report_quota_with_replays_open(
    tmp_path, monkeypatch
):
    env = Campus(tmp_path)
    clock = tmp_path / "clock"
    now = 1810000000
    clock.write_text(str(now))
    monkeypatch.setenv("MCM_MOVE_CLOCK_FILE", str(clock))
    monkeypatch.setenv("MCM_INCIDENT_LIMIT", "2")
    async with env.run():
        seller, buyer = [await env.sign_in(n) for n in ("seller", "buyer")]
        seller_peer = next(
            s.peer for s in env.app.state.sessions.values() if s.peer.user_id == 22
        )
        await seller_peer.call(
            0x10, field("disk", 64) + field("used", 256) + struct.pack("!I", 4000)
        )
        success(await post(buyer, "/items/1/offers", {"price_cents": 3800}))
        for c in (buyer, seller):
            success(await post(c, "/offers/1/agree"))
        handoff = "/trades/1/safety-reports"
        safety = dict(version=0, reason="约定地方没有照明")
        receipt = success(await post(buyer, handoff, safety, "first-safety"))
        report = dict(trade_id=1, fact_key="另外的订单事实", note="请核对条款")
        filed = success(await post(buyer, "/incidents", report))
        for path, form in (
            (handoff, dict(version=0, reason="新的安全事项")),
            ("/incidents", {**report, "fact_key": "新订单事实"}),
        ):
            limited = await post(buyer, path, form)
            assert (
                limited.status_code == 429 and limited.json()["retry_at"] == now + 600
            )
        assert success(await post(buyer, handoff, safety, "first-safety")) == receipt
        assert success(await post(buyer, handoff, safety)) == receipt
        success(
            await post(
                buyer,
                f"/incidents/{filed['case_id']}/actions",
                dict(action="evidence", version=1, note="补充信息"),
            )
        )
        clock.write_text(str(now + 600))
        success(await post(buyer, handoff, dict(version=0, reason="新的安全事项")))


async def test_cited_server_original_by_target_can_support_scoped_decision(
    tmp_path, monkeypatch
):
    from test_campus_architecture import inquiry

    env = Campus(tmp_path)
    monkeypatch.setenv("MCM_CASE_STAFF_IDS", "24")
    async with env.run():
        seller, buyer, staff = [
            await env.sign_in(n) for n in ("seller", "buyer", "staff")
        ]
        thread = await inquiry(seller, buyer)
        oid = int(thread.split("/")[-1])
        original = success(
            await post(
                seller,
                thread + "/messages",
                {"text": "我把 256 GB 标成了 512 GB，序列号是 A17"},
            )
        )["id"]
        claim = success(
            await post(
                buyer,
                "/incidents",
                dict(
                    conversation_id=oid,
                    fact_key="规格标注",
                    note="引用卖家原话",
                    message_ids=[original],
                ),
            )
        )
        url = f"/incidents/{claim['case_id']}/actions"
        success(await post(staff, url, dict(action="claim", version=1)))
        decision = success(
            await post(
                staff,
                url,
                dict(
                    action="decide",
                    version=2,
                    note="依据同一会话的原始陈述，请更正",
                    basis="序列号及卖家说明一致",
                    outcome="correct",
                    target_id=22,
                    until=2100000000,
                    evidence_ids=[claim["event_id"]],
                ),
            )
        )
        assert decision["state"] == "decided"
        # A correction request has no account-wide publish restriction.
        success(await post(seller, "/items", listing(title="其他商品")))


async def test_handoff_sources_share_current_fact_case_keep_private_receipts(
    tmp_path, monkeypatch
):
    env = Campus(tmp_path)
    monkeypatch.setenv("MCM_CASE_STAFF_IDS", "24")
    async with env.run():
        seller, buyer, staff, outsider = [
            await env.sign_in(n) for n in ("seller", "buyer", "staff", "outsider")
        ]
        success(await post(seller, "/items", listing()))
        success(await post(buyer, "/items/1/offers", {"price_cents": 3800}))
        for c in (buyer, seller):
            success(await post(c, "/offers/1/agree"))
        path = "/trades/1/safety-reports"
        data = dict(version=0, reason="原交接安全事实")
        first = success(await post(buyer, path, data, "original"))
        same_payload = dict(trade_id=1, fact_key=data["reason"], note=data["reason"])
        first_case = success(
            await post(buyer, "/incidents", same_payload, "modern-first")
        )
        assert first_case["version"] == 1
        assert success(await seller.get("/api" + path))["reports"] == []
        assert success(await seller.get("/api/incidents?trade_id=1"))["cases"] == []
        shared = success(
            await post(
                seller,
                "/incidents",
                dict(trade_id=1, fact_key=data["reason"], note="同一约定的新材料"),
            )
        )
        second = success(await post(seller, path, data))
        assert first["report_id"] != second["report_id"]
        assert (
            await outsider.get(f"/api/incidents/{shared['case_id']}")
        ).status_code == 404
        queue = success(await staff.get("/api/support/cases"))["cases"]
        assert (
            len(queue) == 1
            and queue[0]["source_count"] == 2
            and queue[0]["case_id"] == shared["case_id"]
        )
        old = f"/support/safety-reports/{first['report_id']}"
        success(await post(staff, old + "/claim"))
        view = success(await staff.get(f"/api/incidents/{shared['case_id']}"))
        assert view["handoff"]["version"] == 0 and view["assigned_to"] == 24
        assert len([e for e in view["events"] if e["kind"] == "handoff"]) == 2
        seller_view = success(await seller.get(f"/api/incidents/{shared['case_id']}"))
        assert all(
            e["actor_id"] == 22 for e in seller_view["events"] if e["kind"] == "handoff"
        )
        success(
            await post(
                staff, old + "/decision", dict(version=0, note="已核验原约定与各自材料")
            )
        )
        for client in (buyer, seller):
            assert (
                success(await client.get("/api" + path))["reports"][0]["decision"]
                == "已核验原约定与各自材料"
            )
        success(
            await post(
                seller,
                "/trades/1/meeting",
                dict(
                    action="set",
                    version=0,
                    area="macau_campus",
                    place="门口",
                    time="2026-12-08T10:00",
                ),
            )
        )
        another = success(await post(buyer, path, {**data, "version": 1}))
        assert another["report_id"] not in (first["report_id"], second["report_id"])
        queue = success(await staff.get("/api/support/cases"))["cases"]
        assert len(queue) == 1 and queue[0]["case_id"] != shared["case_id"]
        merged = success(
            await post(
                buyer,
                "/incidents",
                dict(trade_id=1, fact_key=data["reason"], note="新版约定的补充"),
            )
        )
        assert merged["case_id"] == queue[0]["case_id"]
        new_context = success(await post(buyer, "/incidents", same_payload))
        assert new_context["case_id"] == merged["case_id"] != first_case["case_id"]
        assert (
            success(await post(buyer, "/incidents", same_payload, "modern-first"))
            == first_case
        )
        modern = success(
            await post(
                buyer,
                "/incidents",
                dict(trade_id=1, fact_key="其他事实", note="先从新版入口提交"),
            )
        )
        success(await post(seller, path, dict(version=1, reason="其他事实")))
        assert {
            r["case_id"]
            for r in success(await staff.get("/api/support/cases"))["cases"]
        } == {merged["case_id"], modern["case_id"]}
