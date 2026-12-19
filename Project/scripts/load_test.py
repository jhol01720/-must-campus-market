"""Load test. All services, identities, media and databases are local fixtures."""

import argparse
import asyncio
import csv
import gzip
import hashlib
import json
import math
import os
from pathlib import Path
import platform
import sqlite3
import statistics
import subprocess
import sys
import tempfile
import time
import traceback
import uuid
from collections import Counter
from contextlib import closing
from datetime import datetime, timezone

import httpx

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "tests"), str(ROOT / "tests/enhanced")]
# Importing gateway.app constructs its module-level app immediately.
BOOT = tempfile.TemporaryDirectory(prefix="mcm-load-import-")
os.environ.update(
    MCM_CAMPUS_DB=str(Path(BOOT.name) / "unused.db"),
    MCM_MEDIA_DIR=str(Path(BOOT.name) / "media"),
    MCM_CASE_STAFF_IDS="",
    MCM_CASE_STAFF_EMAILS="",
    MCM_C_HOST="127.0.0.1",
)
from test_campus_architecture import SERVER, Campus, listing, post, success  # noqa: E402
from gateway.protocol import MarketError, Peer  # noqa: E402


class LoadCampus(Campus):
    async def client(self):
        # Each identity represents a separate student. Keep the per-source OTP policy active.
        index = getattr(self, "client_count", 0) + 1
        self.client_count = index
        transport = httpx.ASGITransport(
            app=self.app, client=(f"127.0.0.{index}", 12345)
        )
        return await self.stack.enter_async_context(
            httpx.AsyncClient(
                transport=transport,
                base_url="http://testserver",
                headers={"x-mcm-client": "web"},
            )
        )


def write(path, obj):
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n")


def sha256(file):
    return hashlib.sha256(file.read_bytes()).hexdigest()


def fingerprints():
    paths = [
        SERVER,
        ROOT / "bin/mcm-server",
        Path(__file__),
        ROOT / "scripts/capacity_test.py",
        ROOT / "tests/enhanced/test_campus_architecture.py",
        ROOT / "tests/transaction_support.py",
        *sorted((ROOT / "gateway").glob("*.py")),
    ]
    return {os.path.relpath(p, ROOT): sha256(p) for p in paths}


def percentiles(latencies):
    values = sorted(latencies)
    return (
        {
            f"p{p}_ms": round(values[math.ceil(len(values) * p / 100) - 1], 3)
            for p in (50, 95, 99)
        }
        if values
        else {}
    )


async def resources(pid, start, rows):
    while True:
        proc = await asyncio.create_subprocess_exec(
            "ps",
            "-o",
            "pid=,pcpu=,rss=",
            "-p",
            f"{os.getpid()},{pid}",
            stdout=asyncio.subprocess.PIPE,
        )
        stdout, _ = await proc.communicate()
        if proc.returncode:
            raise RuntimeError("ps sampling failed")
        for line in stdout.splitlines():
            process, cpu, rss = line.split()
            rows.append(
                {
                    "s": round(time.monotonic() - start, 3),
                    "process": "C" if int(process) == pid else "ASGI+load",
                    "cpu_pct": float(cpu),
                    "rss_kib": int(rss),
                }
            )
        await asyncio.sleep(1)


async def prepare(clients, cycles):
    threads, offers = [], {}
    for start in range(0, len(clients), 4):
        seller, buyer = clients[start : start + 2]
        desk = success(await post(seller, "/items", listing()))
        ids = []
        for member in clients[start + 1 : start + 4]:
            inquiry = success(await post(member, f"/items/{desk['item_id']}/inquiry"))
            ids.append(inquiry["offer_id"])
        threads.extend([ids[0], *ids])
        for cycle in range(cycles):
            item = success(await post(seller, "/items", listing("zhuhai", "交接教材")))
            offer = success(
                await post(
                    buyer, f"/items/{item['item_id']}/offers", {"price_cents": 3800}
                )
            )
            agree = f"/offers/{offer['offer_id']}/agree"
            success(await post(seller, agree, {"version": 0}))
            offers[start + 1, cycle] = agree
    return threads, offers


async def phase(
    env, clients, threads, offers, *, seconds, period, offset, samples, resource_rows
):
    start = time.monotonic()
    monitor = asyncio.create_task(
        resources(env.server.process.pid, start, resource_rows)
    )
    deltas, active = [], Counter()

    async def one(i, cycle):
        client = clients[i]
        thread = f"/offers/{threads[i]}"
        valid = True

        async def measured(label, request, validate=None):
            nonlocal valid
            before = time.monotonic()
            status, error, body = 0, "", {}
            try:
                async with asyncio.timeout(5):
                    response = await request
                status = response.status_code
                body = response.json()
                if not response.is_success or (validate and not validate(body)):
                    error = str(body)[:220]
            except Exception as exc:
                error = f"{type(exc).__name__}: {exc}"
            elapsed = time.monotonic() - before
            samples.append(
                (
                    i,
                    cycle,
                    label,
                    round(before - start, 6),
                    round(elapsed * 1000, 3),
                    status,
                    error,
                )
            )
            valid &= not bool(error)
            return body

        await measured(
            "catalog",
            client.get("/api/catalog?city=macau&limit=2"),
            lambda b: bool(b["items"]),
        )
        await measured(
            "conversation",
            client.get("/api" + thread + "/conversation"),
            lambda b: "messages" in b,
        )
        key = str(uuid.uuid4())
        message = {"text": f"我会按时交接 {i}/{cycle}"}
        saved = await measured(
            "chat",
            post(client, thread + "/messages", message, key),
            lambda b: bool(b["id"]),
        )
        await measured(
            "chat_retry",
            post(client, thread + "/messages", message, key),
            lambda b: saved == b,
        )
        if (i, cycle) in offers:
            key = str(uuid.uuid4())
            agree = offers[i, cycle]
            saved = await measured(
                "reserve",
                post(client, agree, {"version": 0}, key),
                lambda b: b["trade_id"] > 0,
            )
            await measured(
                "reserve_retry",
                post(client, agree, {"version": 0}, key),
                lambda b: saved == b,
            )
            tid = saved.get("trade_id", 0)
            await measured(
                "complete",
                post(client, f"/trades/{tid}/complete"),
                lambda b: b["state"] == 3,
            )
        if valid:
            active[i] += 1

    try:
        for cycle in range(math.ceil(seconds / period)):
            deadline = start + cycle * period
            await asyncio.sleep(max(0, deadline - time.monotonic()))
            await asyncio.gather(*(one(i, offset + cycle) for i in range(len(clients))))
            deltas.append(round(time.monotonic() - deadline, 3))
        await asyncio.sleep(max(0, start + seconds - time.monotonic()))
    finally:
        monitor.cancel()
        (outcome,) = await asyncio.gather(monitor, return_exceptions=True)
        if isinstance(outcome, Exception):
            raise outcome
    return time.monotonic() - start, deltas, dict(active)


async def mixed(env, count, args, dest):
    dest.mkdir()
    profile = {"session_limit": 64} if count > 24 else {}
    async with env.run(**profile):
        clients = [await env.sign_in(f"student{i}") for i in range(count)]
        warm = math.ceil(args.warmup / args.period)
        measured_cycles = math.ceil(args.duration / args.period)
        cycles = warm + measured_cycles
        threads, offers = await prepare(clients, cycles)
        report = {}
        for label, secs, offset in [
            ("warmup", args.warmup, 0),
            ("measure", args.duration, warm),
        ]:
            samples, usage = [], []
            elapsed, times, active = await phase(
                env,
                clients,
                threads,
                offers,
                seconds=secs,
                period=args.period,
                offset=offset,
                samples=samples,
                resource_rows=usage,
            )
            with gzip.open(dest / f"{label}.csv.gz", "wt") as fp:
                writer = csv.writer(fp)
                writer.writerow(
                    (
                        "user",
                        "cycle",
                        "operation",
                        "start_s",
                        "latency_ms",
                        "status",
                        "error",
                    )
                )
                writer.writerows(samples)
            write(dest / f"{label}-resources.json", usage)
            errors = [s for s in samples if s[6]]
            good = len(samples) - len(errors)
            stats = dict(
                requests=len(samples),
                success=good,
                elapsed_s=round(elapsed, 3),
                rps=round(good / elapsed, 3),
                timeout=sum("timeout" in s[6].lower() or s[5] == 504 for s in errors),
                rejected=sum(400 <= s[5] < 500 for s in errors),
                statuses=dict(Counter(s[5] for s in samples)),
                failed_operations=dict(Counter(s[2] for s in errors)),
                successful_cycles_by_user=active,
                burst_end_s=times,
                scheduled_cycles=math.ceil(secs / args.period),
                **percentiles([s[4] for s in samples]),
            )
            for role in ("C", "ASGI+load"):
                rows = [r for r in usage if r["process"] == role]
                stats[role] = {
                    "rss_peak_kib": max(r["rss_kib"] for r in rows),
                    "cpu_mean_pct": round(
                        statistics.mean(r["cpu_pct"] for r in rows), 2
                    ),
                }
            stats["sustained_users"] = sum(
                n == stats["scheduled_cycles"] for n in active.values()
            )
            report[label] = stats
        with closing(sqlite3.connect(env.database)) as db:
            orders, items, completed = db.execute(
                "SELECT count(*), count(distinct c.item), count(p.completed_at) FROM order_terms t "
                "JOIN conversation c ON c.id=t.thread JOIN order_promise p ON p.trade=t.id"
            ).fetchone()
            (messages,) = db.execute("SELECT count(*) FROM message").fetchone()
        stats = report["measure"]
        expected = count // 4 * cycles
        report.update(
            clients=count,
            admitted=len(clients),
            gateway_session_limit=profile.get("session_limit", 24),
            committed=orders,
            completed=completed,
            unique_traded_items=items,
            duplicate_orders=orders - items,
            expected_trades=expected,
            chat_rows=messages,
            expected_chat_rows=count * cycles,
            passed=(
                orders == items == completed == expected
                and messages == count * cycles
                and stats["success"] / stats["requests"] >= 0.99
                and stats["p95_ms"] <= 1000
                and max(stats["burst_end_s"]) <= args.period
                and stats["sustained_users"] == count
            ),
        )
        write(dest / "summary.json", report)
        print(
            dest.name,
            stats["sustained_users"],
            stats["requests"],
            stats["p95_ms"],
            report["passed"],
            flush=True,
        )
        return report["passed"]


async def boundaries(env, dest):
    async with env.run():
        standing = [await env.sign_in(f"student{i}") for i in range(23)]
        admissions = []

        async def census(tried, status):
            responses = await asyncio.gather(*(c.get("/api/catalog") for c in standing))
            admissions.append(
                {
                    "attempted": tried,
                    "verify_status": status,
                    "session_count": len(env.app.state.sessions),
                    "catalog_statuses": [r.status_code for r in responses],
                }
            )
            assert len(env.app.state.sessions) == len(standing)
            assert all(r.is_success for r in responses)

        await census(23, 200)
        standing.append(await env.sign_in("student23"))
        await census(24, 200)
        extra = await env.client()
        ticket = await env.challenge(extra, "student24", "register")
        refused = await post(extra, "/auth/verify", ticket)
        assert refused.status_code == 429
        await census(25, refused.status_code)
        success(await post(standing.pop(), "/logout"))
        success(await post(extra, "/auth/verify", ticket))
        standing.append(extra)
        await census(24, 200)
        write(dest / "sessions.json", admissions)

    # All authenticated catalog reads below go straight over persistent real TCP connections.
    with tempfile.TemporaryDirectory() as temp:
        tcp = LoadCampus(Path(temp))
        async with tcp.run(session_limit=64):
            clients = [await tcp.sign_in(f"reader{i}") for i in range(64)]
            seller = clients[0]
            item_id = success(await post(seller, "/items", listing()))["item_id"]
            peers = [s.peer for s in tcp.app.state.sessions.values()]
            records = []
            for cycle in range(8):
                start = time.monotonic()

                async def read(i, peer):
                    before = time.monotonic()
                    items = await peer.records("items")
                    assert [r["item_id"] for r in items] == [item_id]
                    return [cycle, i, round((time.monotonic() - before) * 1000, 3)]

                records.extend(
                    await asyncio.gather(*(read(i, p) for i, p in enumerate(peers)))
                )
                await asyncio.sleep(max(0, 1 - (time.monotonic() - start)))
            write(
                dest / "tcp-catalog.json",
                {
                    "authenticated": len(peers),
                    "cycles": 8,
                    "period_s": 1,
                    "samples": records,
                    **percentiles([r[2] for r in records]),
                },
            )
            outside = []
            try:
                # Extra unauthenticated connections answer the gateway's database-identity query.
                for _ in range(64):
                    r, w = await asyncio.open_connection("127.0.0.1", tcp.server.port)
                    peer = Peer(r, w)
                    outside.append(peer)
                    assert len(await peer.call(0x69)) == 16
                r, w = await asyncio.open_connection("127.0.0.1", tcp.server.port)
                excess = Peer(r, w)
                try:
                    await excess.call(0x69)
                except MarketError as exc:
                    assert exc.code == 503 and excess.closed
                    reason = str(exc)
                else:
                    raise AssertionError("129th connection unexpectedly answered")
                finally:
                    await excess.close()
                successes = await asyncio.gather(
                    *(p.call(0x69) for p in peers + outside)
                )
                assert all(len(v) == 16 for v in successes)
                await outside.pop().close()
                r, w = await asyncio.open_connection("127.0.0.1", tcp.server.port)
                recovered = Peer(r, w)
                outside.append(recovered)
                assert len(await recovered.call(0x69)) == 16
                write(
                    dest / "tcp-slots.json",
                    {
                        "workload_catalog_connections": 64,
                        "identity_probe_connections": 64,
                        "responding_at_128": len(successes),
                        "129th_error": reason,
                        "after_release": True,
                    },
                )
            finally:
                await asyncio.gather(*(p.close() for p in outside))


async def main(args):
    dest = args.output.resolve()
    dest.mkdir(parents=True, exist_ok=True)
    if any(dest.iterdir()):
        raise ValueError(f"output must be an empty directory: {dest}")
    meta = dict(
        utc=datetime.now(timezone.utc).isoformat(),
        platform=platform.platform(),
        python=sys.version,
        cpus=os.cpu_count(),
        c_binary=os.path.relpath(SERVER, ROOT),
        sha256=fingerprints(),
        cwd=str(ROOT),
        gateway="ASGITransport in load process",
        c_host="127.0.0.1",
        default_limit=24,
        isolated_limit=64,
        command=sys.argv,
        warmup_s=args.warmup,
        measure_s=args.duration,
        period_s=args.period,
        repeat=args.repeats,
        mix_per_4_per_cycle=dict(
            catalog=4,
            conversation=4,
            chat=4,
            chat_retry=4,
            reserve=1,
            reserve_retry=1,
            complete=1,
        ),
        criteria=">=99% success; p95<=1000ms; no duplicate or missing trades/messages; all users work every cycle; no burst exceeds period",
    )
    write(dest / "protocol.json", meta)
    passed = True
    if not args.mixed_only:
        with (dest / "history-rerun.log").open("w") as fp:
            ret = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "pytest",
                    "-sv",
                    "tests/enhanced/test_campus_architecture.py",
                    "-k",
                    "mixed_workload",
                ],
                cwd=ROOT,
                stdout=fp,
                stderr=subprocess.STDOUT,
            )
            passed &= ret.returncode == 0
        with tempfile.TemporaryDirectory() as tmp:
            try:
                await boundaries(LoadCampus(Path(tmp)), dest)
            except Exception:
                (dest / "boundaries-error.log").write_text(traceback.format_exc())
                passed = False
    for count in args.levels:
        for run in range(1, args.repeats + 1):
            folder = dest / f"n{count:02d}-r{run}"
            with tempfile.TemporaryDirectory() as tmp:
                try:
                    before = sha256(SERVER)
                    if before != meta["sha256"][meta["c_binary"]]:
                        raise RuntimeError(
                            "C binary changed since the start of the suite"
                        )
                    passed &= await mixed(LoadCampus(Path(tmp)), count, args, folder)
                    after = sha256(SERVER)
                    write(folder / "binary.json", {"before": before, "after": after})
                    if before != after:
                        raise RuntimeError("C binary changed during the load window")
                except Exception:
                    folder.mkdir(exist_ok=True)
                    (folder / "error.log").write_text(traceback.format_exc())
                    print(folder.name, "FAILED (see error.log)", flush=True)
                    passed = False
    write(
        dest / "result.json",
        {
            "passed": passed,
            "skipped": ["history, TCP, admission"] if args.mixed_only else [],
        },
    )
    return passed


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument(
        "--levels", nargs="+", type=int, default=[4, 12, 24, 32, 48, 64, 8]
    )
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--warmup", type=int, default=8)
    parser.add_argument("--duration", type=int, default=40)
    parser.add_argument("--period", type=int, default=8)
    parser.add_argument("--mixed-only", action="store_true")
    args = parser.parse_args()
    if min(args.warmup, args.duration, args.period, args.repeats) < 1 or any(
        n < 4 or n % 4 or n > 64 for n in args.levels
    ):
        parser.error(
            "positive windows/repeats and levels in multiples of 4 (4–64) required"
        )
    sys.exit(0 if asyncio.run(main(args)) else 1)
