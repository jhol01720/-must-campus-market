"""Persistent local media checks. C controls access and publishes immutable report IDs."""

import asyncio
import hashlib
import json
import logging
import os
import signal
import sqlite3
import sys
import time
from contextlib import closing
from pathlib import Path
from typing import Annotated, Literal

from fastapi import Depends, HTTPException, Request
from pydantic import BaseModel

from . import media_service
from .protocol import MarketError
from .provenance import SourceConflict, trusted_generation


class RetryCheck(BaseModel):
    kind: Literal["source", "detection"]
    sample_position: Literal["midpoint", "quarter"] = "midpoint"


class MediaChecks:
    def __init__(self, media, database, host, port):
        self.media = media
        self.database = database
        self.host = host
        self.port = port
        self.path = media.root / "checks.sqlite3"
        self.wake = asyncio.Event()

    def connect(self):
        db = sqlite3.connect(self.path, timeout=5)
        db.row_factory = sqlite3.Row
        return db

    def initialize(self):
        with closing(self.connect()) as db, db:
            db.execute("""CREATE TABLE IF NOT EXISTS run(
                id INTEGER PRIMARY KEY AUTOINCREMENT, ref TEXT NOT NULL, kind TEXT NOT NULL, operation TEXT NOT NULL,
                sha256 TEXT NOT NULL, state TEXT NOT NULL, created REAL NOT NULL, result TEXT,
                registered INTEGER NOT NULL DEFAULT 0, position TEXT NOT NULL DEFAULT 'midpoint', UNIQUE(ref,kind,operation))""")
            db.execute(
                "CREATE INDEX IF NOT EXISTS ready_run ON run(registered, state, id)"
            )
            db.execute(
                "UPDATE run SET state='failed',result=? WHERE state='running'",
                (
                    json.dumps(
                        {
                            "state": "failed",
                            "reason": "服务重启中断了本次核查，可重新核查",
                        }
                    ),
                ),
            )

    def enqueue(self, ref, kind, operation, digest, result=None):
        with closing(self.connect()) as db, db:
            db.execute(
                """INSERT INTO run(ref,kind,operation,sha256,state,created,result)
                        VALUES(?,?,?,?,?,?,?) ON CONFLICT(ref,kind,operation) DO NOTHING""",
                (
                    ref,
                    kind,
                    operation,
                    digest,
                    result["state"] if result else "pending",
                    time.time(),
                    json.dumps(result, ensure_ascii=False) if result else None,
                ),
            )
            stored = db.execute(
                "SELECT id,position FROM run WHERE ref=? AND kind=? AND operation=?",
                (ref, kind, operation),
            ).fetchone()
            return stored["id"]

    def retry(self, ref, data, owner, key):
        operation = f"retry:{owner}:{key}"
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            receipt = db.execute(
                "SELECT * FROM run WHERE operation=?", (operation,)
            ).fetchone()
            if receipt:
                if (receipt["ref"], receipt["kind"], receipt["position"]) != (
                    ref,
                    data.kind,
                    data.sample_position,
                ):
                    raise HTTPException(409, "同一操作编号已用于不同的核查请求")
                return receipt["id"]
            try:
                meta = self.media.metadata(ref)
            except ValueError:
                meta = {}
            if not meta.get("original") or not self.media.complete_file(
                ref, "original", meta
            ):
                raise HTTPException(409, "缺少原件，请补拍或重新上传")
            if data.sample_position == "quarter" and (
                meta["kind"] != "video" or data.kind != "detection"
            ):
                raise HTTPException(422, "取样策略只适用于视频检测")
            return db.execute(
                """INSERT INTO run(ref,kind,operation,sha256,state,created,position)
                                 VALUES(?,?,?,?,'pending',?,?)""",
                (
                    ref,
                    data.kind,
                    operation,
                    meta["source"]["sha256"],
                    time.time(),
                    data.sample_position,
                ),
            ).lastrowid

    def initial(self, ref):
        meta = self.media.metadata(ref)
        if not meta.get("original"):
            return None
        digest = meta["source"]["sha256"]
        source_id = self.enqueue(
            ref, "source", "initial", digest, meta.get("provenance")
        )
        self.enqueue(ref, "detection", "initial", digest)
        return source_id

    async def registered(self, ref):
        source_id = await asyncio.to_thread(self.initial, ref)
        self.wake.set()
        if source_id:
            try:
                await self.publish_if_ready(source_id)
            except (OSError, sqlite3.Error, ValueError, MarketError) as error:
                logging.getLogger(__name__).warning(
                    "Report registration deferred: %s", type(error).__name__
                )

    def row(self, number):
        with closing(self.connect()) as db:
            return db.execute("SELECT * FROM run WHERE id=?", (number,)).fetchone()

    def prune_retired(self):
        # C writes this tombstone only after checking orders, messages and cases.
        with closing(media_service.connection(self.database, "ro")) as campus:
            retired = campus.execute("SELECT ref FROM media_retired").fetchall()
        if retired:
            with closing(self.connect()) as db, db:
                db.executemany("DELETE FROM run WHERE ref=?", retired)

    def reconcile(self):
        self.prune_retired()
        with closing(media_service.connection(self.database, "ro")) as db:
            refs = db.execute("SELECT ref FROM media_asset").fetchall()
        for (ref,) in refs:
            try:
                self.initial(ref)
            except (FileNotFoundError, ValueError, KeyError):
                continue

    async def publish_if_ready(self, number):
        from .media_business import register_report

        row = await asyncio.to_thread(self.row, number)
        if row is None or row["registered"] or row["result"] is None:
            return
        try:
            meta = await asyncio.to_thread(self.media.metadata, row["ref"])
        except ValueError:
            meta = None
        await register_report(
            self.database,
            self.host,
            self.port,
            row["ref"],
            row["sha256"],
            row["kind"],
            number,
            media_meta=meta,
        )
        await asyncio.to_thread(self.published, number)

    def published(self, number):
        with closing(self.connect()) as db, db:
            db.execute("UPDATE run SET registered=1 WHERE id=?", (number,))

    def ready(self):
        with closing(self.connect()) as db, db:
            pending = db.execute(
                "SELECT * FROM run WHERE state='pending' ORDER BY id LIMIT 1"
            ).fetchone()
            if pending:
                db.execute(
                    "UPDATE run SET state='running' WHERE id=?", (pending["id"],)
                )
            done = db.execute(
                "SELECT id FROM run WHERE result IS NOT NULL AND registered=0 ORDER BY id LIMIT 40"
            ).fetchall()
            return pending, [r[0] for r in done]

    def finish(self, number, result):
        with closing(self.connect()) as db, db:
            db.execute(
                "UPDATE run SET state=?,result=? WHERE id=?",
                (
                    result["state"],
                    json.dumps(result, ensure_ascii=False, allow_nan=False),
                    number,
                ),
            )

    async def execute(self, row):
        from .provenance import verify_source

        ref = row["ref"]
        raw = await asyncio.to_thread(self.media.variant(ref, "original").read_bytes)
        if hashlib.sha256(raw).hexdigest() != row["sha256"]:
            return {"state": "failed", "reason": "原件摘要与上传登记不符"}
        if row["kind"] == "source":
            return await asyncio.to_thread(verify_source, raw)
        kind = self.media.metadata(ref)["kind"]
        timeout = float(os.getenv("MCM_DETECTION_TIMEOUT", "120"))
        default_python = (
            Path(__file__).resolve().parents[1] / ".tools/detector/bin/python"
        )
        python = os.getenv("MCM_DETECTION_PYTHON") or (
            default_python if default_python.is_file() else sys.executable
        )
        options = ["--sample-position", "0.25"] if row["position"] == "quarter" else []
        try:
            process = await asyncio.create_subprocess_exec(
                python,
                "-m",
                "gateway.media_detection",
                str(self.media.variant(ref, "original")),
                kind,
                *options,
                cwd=Path(__file__).resolve().parents[1],
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.DEVNULL,
                start_new_session=True,
            )
        except OSError:
            return {
                "state": "failed",
                "reason": "检测程序不可用，请检查本机模型运行环境",
            }
        try:
            stdout, _ = await asyncio.wait_for(process.communicate(), timeout)
        except (asyncio.TimeoutError, asyncio.CancelledError) as error:
            if process.returncode is None:
                try:
                    os.killpg(process.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
            await process.wait()
            if isinstance(error, asyncio.CancelledError):
                raise
            return {"state": "failed", "reason": "检测超时，请稍后重新核查"}
        if process.returncode:
            return {
                "state": "failed",
                "reason": "检测程序执行失败，请检查本机模型与权重",
            }
        result = json.loads(stdout)
        if not isinstance(result, dict) or result.get("state") not in (
            "positive",
            "negative",
            "unknown",
            "failed",
        ):
            raise ValueError("无效检测状态")
        # SQLite reports must be serializable as strict JSON before publication.
        json.dumps(result, allow_nan=False)
        if result["state"] in ("positive", "negative"):
            if kind == "image" and not isinstance(result.get("score"), (int, float)):
                raise ValueError("缺少图像分数")
            if kind == "video" and not isinstance(result.get("frames"), list):
                raise ValueError("缺少视频取样记录")
        return result

    async def run(self, stopping=None):
        if stopping is None:
            stopping = asyncio.Event()
        while not stopping.is_set():
            try:
                await asyncio.to_thread(self.reconcile)
                break
            except sqlite3.OperationalError:
                # Uvicorn and C are started separately. C owns schema creation.
                await asyncio.sleep(0.5)
        next_cleanup = time.monotonic() + 900
        while not stopping.is_set():
            if time.monotonic() >= next_cleanup:
                await asyncio.to_thread(self.prune_retired)
                next_cleanup = time.monotonic() + 900
            self.wake.clear()
            row, done = await asyncio.to_thread(self.ready)
            for number in done:
                if stopping.is_set():
                    return
                try:
                    await self.publish_if_ready(number)
                except (OSError, sqlite3.Error, MarketError, ValueError) as error:
                    if isinstance(error, MarketError) and error.code == 2003:
                        await asyncio.to_thread(self.prune_retired)
                    logging.getLogger(__name__).warning(
                        "Report registration deferred: %s", type(error).__name__
                    )
            if stopping.is_set():
                return
            if row:
                started = time.monotonic()
                try:
                    result = await self.execute(row)
                except FileNotFoundError:
                    result = {"state": "failed", "reason": "原件缺失"}
                except (OSError, ValueError, TypeError, KeyError):
                    result = {
                        "state": "failed",
                        "reason": "核查执行失败或程序输出无法读取",
                    }
                result.setdefault(
                    "elapsed_ms", round((time.monotonic() - started) * 1000)
                )
                await asyncio.to_thread(self.finish, row["id"], result)
                continue
            try:
                await asyncio.wait_for(self.wake.wait(), 5)
            except asyncio.TimeoutError:
                pass

    def generated(self, ref, meta):
        sha = meta.get("source", {}).get("sha256")
        if not sha:
            return False
        if trusted_generation(meta.get("provenance"), sha):
            return True
        # Keep a verified statement even if a later retry is unavailable.
        with closing(self.connect()) as db:
            return any(
                trusted_generation(json.loads(row["result"]), sha)
                for row in db.execute(
                    "SELECT result FROM run WHERE ref=? AND kind='source' "
                    "AND sha256=? AND state='trusted' AND result IS NOT NULL",
                    (ref, sha),
                )
            )

    async def require_actual(self, refs, declarations=None, *, proof=False):
        # Call only after ownership has been established. Scores never deny a write.
        for i, ref in enumerate(refs, 1):
            if not proof and (declarations or {}).get(ref) != "actual":
                continue
            meta = self.media.metadata(ref)
            if await asyncio.to_thread(self.generated, ref, meta):
                if proof:
                    raise SourceConflict("原件凭证标有 AI 生成内容，请换成本件物品的实拍。")
                label = "封面" if i == 1 else f"第 {i} 项"
                raise SourceConflict(
                    f"{label}的原件凭证标有 AI 生成内容。请改选「AI 生成或编辑」，或换成本件实拍。"
                )

    def history(self, ref, versions):
        out = {"source": [], "detection": []}
        with closing(self.connect()) as db:
            for r in db.execute("SELECT * FROM run WHERE ref=? ORDER BY id", (ref,)):
                result = json.loads(r["result"]) if r["result"] else {}
                limit = versions[r["kind"] + "_run"] or 0
                if r["id"] > limit and result:
                    result = {"state": "pending"}
                out[r["kind"]].append(
                    {
                        **result,
                        "id": r["id"],
                        "created": r["created"],
                        "sha256": r["sha256"],
                        "state": result.get("state", r["state"]),
                    }
                )
        return out


def install_check_routes(app, session, session_type, authorized, checks):
    from .media_business import report_versions

    S = Annotated[session_type, Depends(session)]

    @app.get("/api/media/{ref}/checks")
    async def history(ref: str, s: S, case_id: int = 0):
        info = await authorized(s, ref, "info", case_id)
        versions = await report_versions(s.peer, ref, case_id)
        try:
            meta = checks.media.metadata(ref)
        except ValueError:
            meta = {}
        return {
            **info,
            **versions,
            **({"classroom_photo": True} if meta.get("source", {}).get("sha256")
               in getattr(app.state, "sample_hashes", ()) else {}),
            "duration": meta.get("source", {}).get("duration"),
            "actual_conflict": await asyncio.to_thread(checks.generated, ref, meta),
            **await asyncio.to_thread(checks.history, ref, versions),
            "original_available": bool(
                meta.get("original")
                and checks.media.complete_file(ref, "original", meta)
            ),
        }

    @app.post("/api/media/{ref}/checks/retry")
    async def retry(ref: str, data: RetryCheck, request: Request, s: S):
        await authorized(s, ref, "info")
        if (
            await asyncio.to_thread(media_service.recorded_owner, checks.database, ref)
            != s.peer.user_id
        ):
            raise HTTPException(403, "请由上传者申请重新核查")
        operation = request.headers.get("x-operation-id", "")
        if not 0 < len(operation) <= 80:
            raise HTTPException(422, "需要有效操作编号")
        number = await asyncio.to_thread(
            checks.retry, ref, data, s.peer.user_id, operation
        )
        checks.wake.set()
        return {"id": number}
