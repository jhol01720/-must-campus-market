"""C-owned media declarations, frozen report pointers and conversation evidence."""

import asyncio
import hashlib
import json
import secrets
import struct
from contextlib import closing
from typing import Annotated, Literal

from fastapi import Request
from pydantic import Field

from .media_service import connection
from .models import Input
from .protocol import MarketError, Peer, field

ID = Annotated[int, Field(gt=0, le=0xFFFFFFFF)]
Ref = Annotated[str, Field(pattern=r"^[a-f0-9]{32}$")]
KINDS = ("request", "response", "explain", "dispute")


class EvidenceMessage(Input):
    kind: Literal["request", "response", "explain", "dispute"]
    ref: Ref
    request_id: ID | None = None
    seconds: float | None = Field(default=None, ge=0, le=30)
    attachment_ref: Ref | None = None
    note: str = ""

    def wire(self, thread, nonce):
        ms = 0xFFFFFFFF if self.seconds is None else round(self.seconds * 1000)
        return (
            struct.pack(
                "!I16sBII",
                thread,
                nonce,
                KINDS.index(self.kind) + 1,
                self.request_id or 0,
                ms,
            )
            + field(self.ref, 33)
            + field(self.attachment_ref or "", 33)
            + field(self.note.strip(), 256)
        )


def _report_ticket(database, ref, sha, kind, run_id, media_meta):
    if kind not in ("source", "detection") or run_id <= 0:
        raise ValueError("无效核查运行")
    token = secrets.token_bytes(16)
    with closing(connection(database, "rw")) as db, db:
        db.execute("DELETE FROM media_report_ticket WHERE expires<=unixepoch()")
        db.execute(
            "INSERT INTO media_report_ticket VALUES(?,?,?,?,?,unixepoch()+60)",
            (token, ref, sha, kind, run_id),
        )
        if (
            media_meta
            and media_meta.get("original")
            and media_meta.get("source", {}).get("sha256") == sha
        ):
            duration = (
                int(media_meta["source"]["duration"] * 1000)
                if media_meta["kind"] == "video"
                else 0
            )
            db.execute(
                "INSERT INTO media_report_duration_ticket VALUES(?,?)",
                (token, duration),
            )
    return token


async def register_report(
    database, host, port, ref, sha256, kind, run_id, media_meta=None
):
    token = await asyncio.to_thread(
        _report_ticket, database, ref, sha256, kind, run_id, media_meta
    )
    reader, writer = await asyncio.wait_for(asyncio.open_connection(host, port), 5)
    peer = Peer(reader, writer)
    try:
        await peer.call(0x87, token)
    finally:
        await peer.close()


async def report_versions(peer, ref, case_id=0):
    raw = await peer.call(0x88, field(ref, 33) + struct.pack("!I", case_id))
    return json.loads(raw)


def install_business_routes(app, S, mutate, media, checks):
    @app.get("/api/offers/{oid}/media-events")
    async def history(oid: ID, s: S):
        rows = []
        cursor = 0
        while True:
            page = json.loads(await s.peer.call(0x8B, struct.pack("!II", oid, cursor)))
            rows.extend(page["events"])
            if len(page["events"]) < 2:
                return {**page, "events": rows}
            cursor = rows[-1]["id"]

    @app.post("/api/offers/{oid}/media-events")
    async def send(oid: ID, data: EvidenceMessage, request: Request, s: S):
        async def run():
            key = hashlib.sha256(request.headers["x-operation-id"].encode()).digest()[
                :16
            ]
            wire = data.wire(oid, key)
            if data.attachment_ref:
                try:
                    media.owned([data.attachment_ref], s.peer.user_id)
                    if data.kind == "response":
                        await checks.require_actual([data.attachment_ref], proof=True)
                except (ValueError, PermissionError) as missing:
                    try:
                        return json.loads(await s.peer.call(0x8C, wire))
                    except MarketError as lookup:
                        if lookup.code == 2001:
                            raise missing
                        raise
            return json.loads(await s.peer.call(0x8A, wire))

        return await mutate(request, s, run)
