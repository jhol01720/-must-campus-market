"""Decision and review deadlines start at the C transaction, including after a retry."""

import pytest

from test_campus_architecture import Campus, listing, post, success
from test_evidence_media import upload


@pytest.mark.asyncio
async def test_duration_starts_at_first_commit_and_replays_after_restart(
    tmp_path, monkeypatch
):
    env = Campus(tmp_path)
    clock = tmp_path / "clock"
    opened = 1_810_000_000
    clock.write_text(str(opened))
    monkeypatch.setenv("MCM_MOVE_CLOCK_FILE", str(clock))
    monkeypatch.setenv("MCM_CASE_STAFF_IDS", "24")
    async with env.run():
        seller, reporter, staff = [
            await env.sign_in(name) for name in ("seller", "reporter", "staff")
        ]
        item = success(await post(seller, "/items", listing()))
        proof = (await upload(reporter, "mug.jpg"))["ref"]
        filed = success(
            await post(
                reporter,
                "/incidents",
                {
                    "item_id": item["item_id"],
                    "fact_key": "描述",
                    "note": "请核对刊登照片",
                    "media": [proof],
                },
            )
        )
        path = f"/incidents/{filed['case_id']}"
        actions = path + "/actions"
        claim = success(
            await post(staff, actions, {"action": "claim", "version": filed["version"]})
        )
        decision = {
            "action": "decide",
            "version": claim["version"],
            "outcome": "correct",
            "target_id": 22,
            "duration_seconds": 3600,
            "basis": "刊登应准确",
            "note": "请限期更正",
            "evidence_ids": [filed["event_id"]],
        }
        committed = opened + 1800
        clock.write_text(str(committed))
        assert (
            await post(staff, actions, {**decision, "until": committed + 1800})
        ).status_code == 422
        receipt = success(await post(staff, actions, decision, "duration:decide"))
        state = success(await seller.get("/api" + path))
        event = next(e for e in state["events"] if e["kind"] == "decide")
        assert (
            event["created"] == committed
            and event["until"] == state["until"] == committed + 3600
        )

    env.offset += 61
    async with env.run():
        staff = await env.sign_in("staff", "login")
        seller = await env.sign_in("seller", "login")
        clock.write_text(str(committed + 60))
        assert (
            success(await post(staff, actions, decision, "duration:decide")) == receipt
        )
        appeal = success(
            await post(
                seller,
                actions,
                {
                    "action": "appeal",
                    "version": receipt["version"],
                    "note": "已改正规格，请缩短期限",
                },
            )
        )
        revision = {
            "action": "review",
            "version": appeal["version"],
            "outcome": "change",
            "replacement": "correct",
            "target_id": 22,
            "duration_seconds": 900,
            "basis": "复查说明与原始照片",
            "note": "缩短改正期限",
            "evidence_ids": [filed["event_id"]],
        }
        revised = committed + 300
        clock.write_text(str(revised))
        reviewed = success(await post(staff, actions, revision, "duration:review"))
        clock.write_text(str(revised + 899))
        assert (
            success(await post(staff, actions, revision, "duration:review")) == reviewed
        )
        state = success(await seller.get("/api" + path))
        assert state["effect"] == "correct" and state["until"] == revised + 900
        clock.write_text(str(revised + 900))
        events = success(await seller.get("/api" + path))["events"]
        assert [
            (e["kind"], e["created"], e["until"])
            for e in events
            if e["kind"] in ("decide", "review", "release")
        ] == [
            ("decide", committed, committed + 3600),
            ("review", revised, revised + 900),
            ("release", revised + 900, 0),
        ]
