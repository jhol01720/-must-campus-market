"""Review regressions at the shared native after-sale and case desk boundary."""

import pytest

from test_campus_architecture import Campus, listing, post, success

pytestmark = pytest.mark.asyncio
REMEDY = "/trades/1/after-sale"


async def completed_order(env):
    seller, buyer, staff = [
        await env.sign_in(name) for name in ("seller", "buyer", "staff")
    ]
    success(await post(seller, "/items", listing()))
    success(await post(buyer, "/items/1/offers", {"price_cents": 3800}))
    for peer in (buyer, seller):
        success(await post(peer, "/offers/1/agree"))
    success(await post(buyer, "/trades/1/complete"))
    return seller, buyer, staff


async def remedy(peer, action, version, note, key=None):
    return success(
        await post(peer, REMEDY, dict(action=action, version=version, note=note), key)
    )


async def act(peer, cid, action, version, **fields):
    return success(
        await post(
            peer,
            f"/incidents/{cid}/actions",
            dict(action=action, version=version, **fields),
        )
    )


async def test_renewed_escalation_queues_new_round_and_preserves_original_decision(
    tmp_path, monkeypatch
):
    monkeypatch.setenv("MCM_CASE_STAFF_IDS", "24,25")
    env = Campus(tmp_path)
    async with env.run():
        seller, buyer, staff = await completed_order(env)
        second_staff = await env.sign_in("reviewer")
        await remedy(buyer, "open", 0, "设备容量不符")
        await remedy(buyer, "escalate", 1, "请核对设备")
        q = success(await staff.get("/api/support/cases"))["cases"][0]
        cid = q["case_id"]
        claim = await act(staff, cid, "claim", q["version"])
        reply = await act(
            seller, cid, "reply", claim["version"], note="我已核实标注有误"
        )
        await act(
            staff,
            cid,
            "decide",
            reply["version"],
            note="限发并更正容量",
            basis="实物与说明不符",
            target_id=22,
            outcome="ban_publish",
            until=2100000000,
            evidence_ids=[reply["event_id"]],
        )
        await remedy(seller, "propose", 2, "现提议退十元")
        first = await remedy(buyer, "escalate", 3, "新方案没有谈妥", "second-round")
        assert first["state"] == "review"
        assert (
            await remedy(buyer, "escalate", 3, "新方案没有谈妥", "second-round")
            == first
        )
        queued = success(await second_staff.get("/api/support/cases"))["cases"]
        assert len(queued) == 1 and queued[0]["state"] == "queued"
        new = queued[0]["case_id"]
        assert new != cid and not queued[0]["assigned_to"]
        original = success(await buyer.get(f"/api/incidents/{cid}"))
        assert (original["state"], original["effect"]) == ("decided", "ban_publish")
        archived = success(await staff.get(f"/api/incidents/{cid}"))
        assert [entry["version"] for entry in archived["after_sale"]] == [1, 2]
        await act(seller, cid, "appeal", original["version"], note="请独立复查初次限发")
        await act(second_staff, new, "claim", queued[0]["version"])
        scope = success(await second_staff.get(f"/api/incidents/{new}"))
        assert [entry["version"] for entry in scope["after_sale"]] == [1, 2, 3, 4]
        assert success(await second_staff.get("/api/support/cases/1"))["version"] == 4
        assert (
            await post(seller, "/items", listing(title="仍限发"))
        ).status_code == 403
    env.offset += 61
    async with env.run():
        buyer = await env.sign_in("buyer", "login")
        assert (
            await remedy(buyer, "escalate", 3, "新方案没有谈妥", "second-round")
            == first
        )
        assert success(await buyer.get(f"/api/incidents/{new}"))["assigned_to"] == 25
        assert success(await buyer.get(f"/api/incidents/{cid}"))["state"] == "appealed"


async def test_upgrade_requeues_previously_accepted_renewal_once(tmp_path, monkeypatch):
    import sqlite3

    env = Campus(tmp_path)
    monkeypatch.setenv("MCM_CASE_STAFF_IDS", "24,25")
    new_note = "第二轮介入专属说明"
    async with env.run():
        seller, buyer, staff = await completed_order(env)
        await env.sign_in("reviewer")
        await remedy(buyer, "open", 0, "退款")
        await remedy(buyer, "escalate", 1, "初次介入")
        success(await post(staff, "/support/cases/1/claim"))
        await remedy(seller, "propose", 2, "替代方案")
        success(
            await post(
                staff, "/support/cases/1/decision", dict(version=2, note="初次处理意见")
            )
        )

        # Construct the prior release's reachable state using intact native receipt bytes.
        # Its projector appended the renewed escalation to the already decided incident.
        with sqlite3.connect(env.database) as db:
            actor, wire, result = db.execute(
                "SELECT actor,input,result FROM case_event WHERE version=2"
            ).fetchone()
            wire, result = bytearray(wire), bytearray(result)
            wire[4:8] = (3).to_bytes(4, "big")
            wire[9:25] = bytes(range(16))
            result[4:8] = (4).to_bytes(4, "big")
            wire[25:] = result[16:] = new_note.encode().ljust(256, b"\0")
            db.execute(
                "INSERT INTO case_event(trade,version,actor,nonce,input,result) VALUES(1,4,?,?,?,?)",
                (actor, wire[9:25], wire, result),
            )
            db.execute("UPDATE incident SET version=version+1")
            eid = db.execute(
                "INSERT INTO incident_event(case_id,version,kind,actor,note,target,created,state) SELECT id,version,'escalate',?,?,seller,unixepoch(),state FROM incident",
                (actor, new_note),
            ).lastrowid
            db.execute("INSERT INTO incident_notice VALUES(?,22,12345)", (eid,))
            db.execute("UPDATE incident_negotiation SET escalation_version=4")
            before = db.execute("SELECT count(*) FROM incident_notice").fetchone()[0]

    for _ in range(2):
        env.offset += 61
        async with env.run():
            staff = await env.sign_in("staff", "login")
            queue = success(await staff.get("/api/support/cases"))["cases"]
            assert (
                len(queue) == 1
                and queue[0]["case_id"] != 1
                and queue[0]["state"] == "queued"
            )
            with sqlite3.connect(env.database) as db:
                assert (
                    db.execute(
                        "SELECT count(*) FROM incident WHERE trade=1"
                    ).fetchone()[0]
                    == 2
                )
                assert (
                    db.execute("SELECT count(*) FROM incident_notice").fetchone()[0]
                    == before
                )
                assert (
                    db.execute(
                        "SELECT decision FROM case_assignment WHERE version=2"
                    ).fetchone()[0]
                    == "初次处理意见"
                )
    env.offset += 61
    async with env.run():
        staff, reviewer, seller, buyer = [
            await env.sign_in(n, "login")
            for n in ("staff", "reviewer", "seller", "buyer")
        ]
        old = success(await staff.get("/api/incidents/1"))
        assert new_note not in [e["note"] for e in old["events"] + old["after_sale"]]
        assert "替代方案" in [e["note"] for e in old["after_sale"]]
        new = queue[0]["case_id"]
        await act(reviewer, new, "claim", queue[0]["version"])
        assert (await staff.get(f"/api/incidents/{new}")).status_code == 403
        assert (await reviewer.get("/api/incidents/1")).status_code == 403
        current = success(await reviewer.get(f"/api/incidents/{new}"))
        assert new_note in [e["note"] for e in current["events"]]
        for party in (buyer, seller):
            history = success(await party.get("/api/incidents/1"))["events"]
            assert any(e["event_id"] == eid and e["note"] == new_note for e in history)
        notices = success(await seller.get("/api/case-notices"))["notices"]
        assert any(n["event_id"] == eid and n["read_at"] == 12345 for n in notices)


@pytest.mark.parametrize("escalated_before_restart", [True, False])
async def test_upgrade_keeps_reopened_return_in_its_renewed_intervention(
    tmp_path, monkeypatch, escalated_before_restart
):
    import sqlite3

    monkeypatch.setenv("MCM_CASE_STAFF_IDS", "24,25")
    env = Campus(tmp_path)
    async with env.run():
        seller, buyer, staff = await completed_order(env)
        await env.sign_in("reviewer")
        await remedy(buyer, "open", 0, "容量疑问")
        await remedy(buyer, "escalate", 1, "请求核实")
        success(await post(staff, "/support/cases/1/claim"))
        await remedy(seller, "propose", 2, "同意退款")
        await remedy(buyer, "agree", 3, "")
        await remedy(seller, "resolve", 4, "")
        await remedy(buyer, "resolve", 5, "")
        success(
            await post(
                staff, "/support/cases/1/decision", dict(version=2, note="第一轮处理")
            )
        )
        await remedy(buyer, "return", 6, "新轮退回申请")
        if escalated_before_restart:
            await remedy(buyer, "escalate", 7, "新轮介入说明")
    with sqlite3.connect(env.database) as db:
        # Recreate the old projector, which appended both receipts to the closed case.
        db.execute("DELETE FROM incident_past_negotiation")
        db.execute(
            "UPDATE incident_negotiation SET case_id=1,escalation_version=CASE WHEN escalation_version=0 THEN 2 ELSE escalation_version END WHERE case_id=2"
        )
        db.execute(
            "UPDATE incident_event SET case_id=1,state=3,version=version+(SELECT version FROM incident WHERE id=1) WHERE case_id=2"
        )
        db.execute(
            "UPDATE incident SET version=(SELECT max(version) FROM incident_event WHERE case_id=1) WHERE id=1"
        )
        db.execute("DELETE FROM incident_source WHERE case_id=2")
        db.execute("DELETE FROM incident WHERE id=2")
    env.offset += 61
    async with env.run():
        staff, reviewer = [await env.sign_in(n, "login") for n in ("staff", "reviewer")]
        archived = success(await staff.get("/api/incidents/1"))
        assert [e["version"] for e in archived["after_sale"]] == list(range(1, 7))
        assert "新轮退回申请" not in [e["note"] for e in archived["events"]]
        if not escalated_before_restart:
            assert success(await reviewer.get("/api/support/cases"))["cases"] == []
            buyer = await env.sign_in("buyer", "login")
            await remedy(buyer, "escalate", 7, "新轮介入说明")
        row = success(await reviewer.get("/api/support/cases"))["cases"][0]
        await act(reviewer, row["case_id"], "claim", row["version"])
        events = success(await reviewer.get(f"/api/incidents/{row['case_id']}"))[
            "events"
        ]
        assert [(e["kind"], e["note"]) for e in events[:2]] == [
            ("return", "新轮退回申请"),
            ("escalate", "新轮介入说明"),
        ]


@pytest.mark.parametrize("in_appeal", [False, True])
async def test_parties_negotiating_preserves_staff_evidence_deadline(
    tmp_path, monkeypatch, in_appeal
):
    env = Campus(tmp_path)
    clock = tmp_path / "case-clock"
    now = 1810000000
    clock.write_text(str(now))
    monkeypatch.setenv("MCM_MOVE_CLOCK_FILE", str(clock))
    monkeypatch.setenv("MCM_CASE_STAFF_IDS", "24")
    async with env.run():
        seller, buyer, staff = await completed_order(env)
        await remedy(buyer, "open", 0, "容量不符")
        await remedy(buyer, "escalate", 1, "请介入")
        q = success(await staff.get("/api/support/cases"))["cases"][0]
        cid = q["case_id"]
        result = await act(staff, cid, "claim", q["version"])
        if in_appeal:
            result = await act(
                staff,
                cid,
                "decide",
                result["version"],
                note="暂不干预",
                basis="尚需明确容量",
                outcome="none",
            )
            result = await act(
                buyer, cid, "appeal", result["version"], note="有新的容量照片"
            )
        await act(
            staff,
            cid,
            "request_evidence",
            result["version"],
            target_id=23,
            note="请买家补证",
        )
        clock.write_text(str(now + 3600))
        await remedy(seller, "propose", 2, "另提议退 10 元")
        detail = success(await staff.get(f"/api/incidents/{cid}"))
        assert detail["waiting_for"] == 23
        clock.write_text(str(now + 48 * 3600 - 1))

        def get_detail():
            return buyer.get(f"/api/incidents/{cid}")

        assert all(
            e["kind"] != "reminder" for e in success(await get_detail())["events"]
        )
        clock.write_text(str(now + 48 * 3600))
        detail = success(await get_detail())
        assert [e["kind"] for e in detail["events"]].count("reminder") == 1
        await act(buyer, cid, "evidence", detail["version"], note="已核实硬盘容量")
        detail = success(await get_detail())
        assert (
            detail["state"] == ("appealed" if in_appeal else "claimed")
            and not detail["waiting_for"]
        )


async def test_reserved_public_listing_accepts_report_from_another_student(tmp_path):
    env = Campus(tmp_path)
    async with env.run():
        seller, buyer, visitor = [
            await env.sign_in(n) for n in ("seller", "buyer", "visitor")
        ]
        success(await post(seller, "/items", listing()))
        success(await post(buyer, "/items/1/offers", {"price_cents": 3800}))
        for c in (buyer, seller):
            success(await post(c, "/offers/1/agree"))
        assert success(await visitor.get("/api/items/1"))["state"] == 2
        body = dict(item_id=1, fact_key="刊登容量", note="请核实公开规格")
        result = success(await post(visitor, "/incidents", body, "same-public"))
        assert result == success(await post(visitor, "/incidents", body, "same-public"))
        success(await post(buyer, "/trades/1/complete"))
        assert (
            await post(visitor, "/incidents", {**body, "fact_key": "另一个事实"})
        ).status_code == 404
        assert (
            success(await visitor.get(f"/api/incidents/{result['case_id']}"))[
                "source_count"
            ]
            == 1
        )


async def test_upgrade_restores_outstanding_request_without_duplicating_reminder(
    tmp_path, monkeypatch
):
    import sqlite3

    env = Campus(tmp_path)
    clock = tmp_path / "case-clock"
    now = 1810000000
    clock.write_text(str(now))
    monkeypatch.setenv("MCM_MOVE_CLOCK_FILE", str(clock))
    monkeypatch.setenv("MCM_CASE_STAFF_IDS", "24")
    async with env.run():
        seller, buyer, staff = await completed_order(env)
        await remedy(buyer, "open", 0, "容量问题")
        await remedy(buyer, "escalate", 1, "请介入")
        row = success(await staff.get("/api/support/cases"))["cases"][0]
        claim = await act(staff, row["case_id"], "claim", row["version"])
        await act(
            staff,
            row["case_id"],
            "request_evidence",
            claim["version"],
            target_id=23,
            note="请买家补证",
        )
        await remedy(seller, "propose", 2, "协商处理")
    with sqlite3.connect(env.database) as db:
        # This is the persisted projection produced by the old proposal writer.
        db.execute("UPDATE incident SET waiting=0,due=0 WHERE id=1")
    for delta in (48 * 3600 - 1, 48 * 3600, 48 * 3600 + 1):
        env.offset += 61
        clock.write_text(str(now + delta))
        async with env.run():
            buyer = await env.sign_in("buyer", "login")
            d = success(await buyer.get("/api/incidents/1"))
            assert d["waiting_for"] == 23 and d["state"] == "awaiting_evidence"
            assert sum(e["kind"] == "reminder" for e in d["events"]) == int(
                delta >= 48 * 3600
            )


@pytest.mark.parametrize(
    "check", ["queue", "decision", "legacy_projection", "migration"]
)
async def test_first_return_after_renewed_escalation_keeps_real_desk_version(
    tmp_path, monkeypatch, check
):
    import sqlite3
    from gateway.support import CaseDesk

    env = Campus(tmp_path)
    monkeypatch.setenv("MCM_CASE_STAFF_IDS", "24")
    async with env.run():
        seller, buyer, staff = await completed_order(env)
        await remedy(buyer, "open", 0, "容量不符")
        await remedy(buyer, "escalate", 1, "介入")
        success(await post(staff, "/support/cases/1/claim"))
        success(
            await post(
                staff, "/support/cases/1/decision", dict(version=2, note="初轮意见")
            )
        )
        await remedy(seller, "propose", 2, "退十元")
        await remedy(buyer, "escalate", 3, "请核对新方案")
        first = await remedy(buyer, "return", 4, "现登记退货", "first-return")
        assert first["version"] == 5 and first["state"] == "review"
        if check == "queue":
            queue = success(await staff.get("/api/support/cases"))["cases"]
            assert (
                len(queue) == 1
                and queue[0]["kind"] == "incident"
                and queue[0]["trade_id"] == 1
            )
        if check == "decision" or check == "migration":
            success(await post(staff, "/support/cases/1/claim"))
            assert success(await staff.get("/api/support/cases/1"))["version"] == 4
            success(
                await post(
                    staff,
                    "/support/cases/1/decision",
                    dict(version=4, note="本轮实际意见"),
                )
            )
            if check == "decision":
                assert (
                    success(await buyer.get("/api" + REMEDY))["decision"]
                    == "本轮实际意见"
                )
                assert success(await staff.get("/api/support/cases"))["cases"] == []
    if check == "legacy_projection":
        with sqlite3.connect(env.database) as db:
            db.execute("DELETE FROM incident_negotiation")
        # A historical row whose return receipt echoes REVIEW must not shadow v4.
        desk = CaseDesk(env.database, {24})
        legacy = [r for r in desk.list_cases(24)["cases"] if "case_id" not in r]
        assert [r["version"] for r in legacy] == [4]
    if check == "migration":
        with sqlite3.connect(env.database) as db:
            # Earlier desks could have an assignment indexed by the echoed state.
            db.execute("INSERT INTO case_assignment VALUES(1,5,24,'伪介入意见')")
            for (name,) in db.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name LIKE 'incident%'"
            ).fetchall():
                db.execute("DROP TABLE " + name)
        env.offset += 61
        async with env.run():
            buyer = await env.sign_in("buyer", "login")
            assert (
                await remedy(buyer, "return", 4, "现登记退货", "first-return") == first
            )
            cases = success(await buyer.get("/api/incidents?trade_id=1"))["cases"]
            decisions = []
            for c in cases:
                detail = success(await buyer.get(f"/api/incidents/{c['case_id']}"))
                decisions.extend(
                    e["note"] for e in detail["events"] if e["kind"] == "decide"
                )
            assert sorted(decisions) == sorted(["初轮意见", "本轮实际意见"])
            assert (
                success(await buyer.get("/api" + REMEDY))["decision"] == "本轮实际意见"
            )
