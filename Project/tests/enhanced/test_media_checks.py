"""Step six queue behavior through authenticated HTTP against the real C service."""

import asyncio

import pytest
from test_campus_architecture import Campus, post, success
from test_evidence_media import upload

pytestmark = pytest.mark.asyncio


async def finished(client, ref, count):
    for _ in range(100):
        data = success(await client.get(f"/api/media/{ref}/checks"))
        if len(data["detection"]) == count and data["detection"][-1]["state"] not in (
            "pending",
            "running",
        ):
            return data
        await asyncio.sleep(0.05)
    pytest.fail("The detection attempt never finished")


async def test_failed_worker_retries_once_and_history_survives_restart(
    tmp_path, monkeypatch
):
    monkeypatch.setenv("MCM_DETECTION_PYTHON", str(tmp_path / "missing-detector"))
    env = Campus(tmp_path)
    async with env.run():
        seller, visitor = [await env.sign_in(name) for name in ("seller", "visitor")]
        ref = (await upload(seller, "book.jpg"))["ref"]
        route = f"/api/media/{ref}/checks"
        assert (await visitor.get(route)).status_code == 403
        first = (await finished(seller, ref, 1))["detection"][0]
        assert first["state"] == "failed" and first["reason"]
        retry = success(
            await post(seller, route[4:] + "/retry", {"kind": "detection"}, "retry-1")
        )
        assert (
            success(
                await post(
                    seller, route[4:] + "/retry", {"kind": "detection"}, "retry-1"
                )
            )
            == retry
        )
        second = (await finished(seller, ref, 2))["detection"]
        assert second[0] == first
        assert second[1]["id"] == retry["id"] != first["id"]
    env.offset += 65
    async with env.run():
        seller = await env.sign_in("seller", "login")
        assert (await finished(seller, ref, 2))["detection"] == second


async def test_slow_worker_allows_same_session_requests(tmp_path, monkeypatch):
    executable = tmp_path / "slow-worker"
    executable.write_text("#!/bin/sh\nsleep 5\n")
    executable.chmod(0o700)
    monkeypatch.setenv("MCM_DETECTION_PYTHON", str(executable))
    monkeypatch.setenv("MCM_DETECTION_TIMEOUT", "2")
    env = Campus(tmp_path)
    async with env.run():
        seller = await env.sign_in("seller")
        buyer = await env.sign_in("buyer")
        ref = (await upload(seller, "book.jpg"))["ref"]
        for _ in range(50):
            row = success(await seller.get(f"/api/media/{ref}/checks"))["detection"][-1]
            if row["state"] == "running":
                break
            await asyncio.sleep(0.02)
        assert row["state"] == "running"
        item = success(
            await asyncio.wait_for(
                post(
                    seller,
                    "/items",
                    {
                        "title": "台灯",
                        "city": "zhuhai",
                        "price_cents": 4000,
                        "images": [ref],
                        "description": "开关正常",
                    },
                ),
                1,
            )
        )
        oid = success(await post(buyer, f"/items/{item['item_id']}/inquiry"))[
            "offer_id"
        ]
        message = success(
            await asyncio.wait_for(
                post(seller, f"/offers/{oid}/messages", {"text": "正在核查，仍可聊"}), 1
            )
        )
        assert message["id"] > 0
        assert (
            success(await seller.get(f"/api/media/{ref}/checks"))["detection"][-1][
                "state"
            ]
            == "running"
        )
        assert "超时" in (await finished(seller, ref, 1))["detection"][-1]["reason"]


async def test_retry_receipt_precedes_file_health_and_binds_operation_kind(
    tmp_path, monkeypatch
):
    monkeypatch.setenv("MCM_DETECTION_PYTHON", str(tmp_path / "no-model"))
    env = Campus(tmp_path)
    async with env.run():
        client = await env.sign_in("seller")
        ref = (await upload(client, "book.jpg"))["ref"]
        path = f"/media/{ref}/checks/retry"
        original = success(await post(client, path, {"kind": "source"}, "review"))
        assert (
            await post(client, path, {"kind": "detection"}, "review")
        ).status_code == 409
        (tmp_path / "media" / (ref + ".source")).unlink()
        assert (
            success(await post(client, path, {"kind": "source"}, "review")) == original
        )
        assert (
            await post(client, path, {"kind": "source"}, "new-review")
        ).status_code == 409


async def test_report_jobs_recovered_after_registration_before_enqueue(
    tmp_path, monkeypatch
):
    import sqlite3
    from contextlib import closing

    monkeypatch.setenv("MCM_DETECTION_PYTHON", str(tmp_path / "no-model"))
    env = Campus(tmp_path)
    async with env.run():
        client = await env.sign_in("seller")
        ref = (await upload(client, "book.jpg"))["ref"]
    # Recreate the durable state of an upload registered by C before its first
    # detection row was created. Keep its verified source file and C ownership.
    with closing(sqlite3.connect(tmp_path / "media" / "checks.sqlite3")) as db, db:
        db.execute("DELETE FROM run WHERE ref=? AND kind='detection'", (ref,))
    env.offset += 65
    async with env.run():
        client = await env.sign_in("seller", "login")
        history = await finished(client, ref, 1)
        assert history["detection"][0]["reason"] and len(history["source"]) == 1


async def test_worker_survives_database_startup_order(tmp_path):
    from contextlib import closing, suppress
    import sqlite3
    from gateway.media import MediaStore
    from gateway.media_checks import MediaChecks

    checks = MediaChecks(
        MediaStore(tmp_path / "media"), tmp_path / "late.sqlite3", "127.0.0.1", 1
    )
    checks.initialize()
    worker = asyncio.create_task(checks.run())
    try:
        await asyncio.sleep(0.1)
        assert not worker.done(), (
            "gateway may start shortly before the C database exists"
        )
        with closing(sqlite3.connect(checks.database)) as db, db:
            db.execute("CREATE TABLE media_asset(ref TEXT PRIMARY KEY)")
            db.execute("CREATE TABLE media_retired(ref TEXT PRIMARY KEY)")
        checks.wake.set()
        await asyncio.sleep(0.1)
        assert not worker.done()
    finally:
        worker.cancel()
        with suppress(asyncio.CancelledError, sqlite3.OperationalError):
            await worker


async def test_recovery_removes_reports_only_for_retired_drafts(tmp_path, monkeypatch):
    import sqlite3
    from contextlib import closing

    monkeypatch.setenv("MCM_DETECTION_PYTHON", str(tmp_path / "missing"))
    env = Campus(tmp_path)
    async with env.run():
        client = await env.sign_in("seller")
        retired = (await upload(client, "book.jpg"))["ref"]
        kept = (await upload(client, "ssd-256.jpg"))["ref"]
        await finished(client, retired, 1)
        success(
            await client.delete(
                "/api/images/" + retired, headers={"x-operation-id": "discard"}
            )
        )
    async with env.run():
        for _ in range(20):
            with closing(sqlite3.connect(tmp_path / "media" / "checks.sqlite3")) as db:
                refs = {r[0] for r in db.execute("SELECT ref FROM run")}
            if retired not in refs:
                break
            await asyncio.sleep(0.05)
        assert kept in refs and retired not in refs


async def test_invalid_worker_output_is_a_retryable_failure(tmp_path, monkeypatch):
    runner = tmp_path / "invalid-output"
    runner.write_text("#!/bin/sh\nprintf '[]'\n")
    runner.chmod(0o700)
    monkeypatch.setenv("MCM_DETECTION_PYTHON", str(runner))
    env = Campus(tmp_path)
    async with env.run():
        client = await env.sign_in("seller")
        ref = (await upload(client, "book.jpg"))["ref"]
        first = (await finished(client, ref, 1))["detection"][0]
        assert first["state"] == "failed" and "输出" in first["reason"]
        # A second job must still run on the same worker after the malformed reply.
        runner.write_text("#!/bin/sh\nprintf 'not-json'\n")
        success(
            await post(
                client, f"/media/{ref}/checks/retry", {"kind": "detection"}, "next"
            )
        )
        assert (await finished(client, ref, 2))["detection"][1]["state"] == "failed"


async def test_gateway_shutdown_stops_checker_after_inner_cancel_is_consumed(tmp_path, monkeypatch):
    from gateway.media_checks import MediaChecks

    processing = asyncio.Event()
    consumed = asyncio.Event()
    monkeypatch.setattr(MediaChecks, "ready", lambda self: (None, [1]))

    async def finish_report(self, number):
        # A nested operation handles the first cancellation while finishing.
        # The queue must still observe the gateway shutdown before waiting again.
        processing.set()
        try:
            await asyncio.Future()
        except asyncio.CancelledError:
            consumed.set()

    monkeypatch.setattr(MediaChecks, "publish_if_ready", finish_report)
    env = Campus(tmp_path)
    async with asyncio.timeout(2):
        async with env.run():
            await processing.wait()
    assert consumed.is_set()
