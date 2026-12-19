"""Private receipts for pending handoffs, with staff access scoped to the cited meeting."""

import asyncio
import hashlib
import struct
from typing import Annotated

from fastapi import Depends, HTTPException, Path, Query, Request
from fastapi.responses import JSONResponse
from pydantic import Field

from .meetings import AREAS
from .models import CaseDecision, Input
from .protocol import MarketError, handoff_text, text


class SafetyFiling(Input):
    version: int = Field(ge=0, le=0xFFFFFFFF)
    reason: str = Field(min_length=1, max_length=255)


class SafetyDecision(CaseDecision):
    version: int = Field(ge=0, le=0xFFFFFFFF)


# A staff member with an interest in the transaction cannot claim, open or decide the case.
UNINVOLVED = """
    FROM safety_report r JOIN order_terms t ON t.id=r.trade
    JOIN conversation c ON c.id=t.thread JOIN safety_link l ON l.report_id=r.id JOIN incident i ON i.id=l.case_id WHERE ? NOT IN (c.buyer,c.seller)
"""


def safety_queue(db, actor):
    rows = db.execute(
        "SELECT r.id,r.trade,r.version,nullif(i.staff,0),i.id,i.version,"
        "(SELECT count(*) FROM incident_source WHERE case_id=i.id) "
        + UNINVOLVED
        + " AND r.id=(SELECT min(report_id) FROM safety_link WHERE case_id=i.id) AND i.staff IN(0,?) AND i.state IN(0,1,2,4)"
        " AND NOT(i.state=4 AND i.staff=0 AND i.decision_staff=?) ORDER BY r.id",
        (actor, actor, actor),
    )
    return [
        dict(
            kind="safety",
            report_id=rid,
            trade_id=tid,
            version=v,
            assigned_to=staff,
            case_id=cid,
            case_version=cv,
            source_count=count,
        )
        for rid, tid, v, staff, cid, cv, count in rows
    ]


def audit(db, rid, actor, action):
    db.execute(
        "INSERT INTO safety_access(report,staff,action) VALUES(?,?,?)",
        (rid, actor, action),
    )


def assigned_report(db, actor, rid):
    row = db.execute(
        "SELECT r.trade,r.version,nullif(i.staff,0),r.decision "
        + UNINVOLVED
        + " AND r.id=?",
        (actor, rid),
    ).fetchone()
    if not row:
        raise HTTPException(404, "没有可处理的交接举报")
    return row


def handoff_version(desk, actor, rid):
    with desk.transaction(actor) as db:
        return assigned_report(db, actor, rid)[1]


def safety_detail(desk, actor, rid):
    with desk.transaction(actor) as db:
        tid, version, staff, decision = assigned_report(db, actor, rid)
        if staff != actor:
            raise HTTPException(403, "请先认领该举报")
        reason, area, place, time, buyer, seller, changed_place, changed_time = (
            db.execute(
                "SELECT reason,area,place,time,buyer_confirmed,seller_confirmed,changed_place,changed_time FROM safety_report WHERE id=?",
                (rid,),
            ).fetchone()
        )
        meeting = {
            "version": version,
            "area": AREAS[area] if area else None,
            "place": place or "",
            "time": time or "",
            "buyer_confirmed": bool(buyer),
            "seller_confirmed": bool(seller),
            "changed_place": bool(changed_place),
            "changed_time": bool(changed_time),
        }
        audit(db, rid, actor, "view")
        return {
            "kind": "safety",
            "report_id": rid,
            "trade_id": tid,
            "version": version,
            "reason": reason,
            "meeting": meeting,
            "decision": decision,
        }


def install_safety_routes(app, session_dependency, session_type, mutate, desk):
    S = Annotated[session_type, Depends(session_dependency)]
    Ident = Annotated[int, Path(ge=1, le=0xFFFFFFFF)]
    statuses = ("queued", "assigned", "answered")
    receipt_size = 265

    async def receipt(peer, tid, raw):
        if len(raw) != receipt_size or raw[8] >= len(statuses):
            raise MarketError(503, "举报回执格式错误")
        rid, version = struct.unpack_from("!II", raw)
        status = statuses[raw[8]]
        decision = None
        if status == "answered":
            answer = await peer.call(0x6D, struct.pack("!IIB", tid, rid, 1))
            decision = answer.decode("utf-8")
        return {
            "report_id": rid,
            "trade_id": tid,
            "version": version,
            "reason": text(raw[9:]),
            "status": status,
            "decision": decision,
        }

    @app.get("/api/trades/{tid}/safety-reports")
    async def reports(tid: Ident, s: S, before: int = Query(0, ge=0, le=0xFFFFFFFF)):
        raw = await s.peer.call(0x6D, struct.pack("!II", tid, before))
        if len(raw) < 4 or (len(raw) - 4) % receipt_size:
            raise MarketError(503, "举报回执列表格式错误")
        rows = [
            await receipt(s.peer, tid, raw[i : i + receipt_size])
            for i in range(4, len(raw), receipt_size)
        ]
        return {"reports": rows, "next_before": struct.unpack_from("!I", raw)[0]}

    @app.post("/api/trades/{tid}/safety-reports")
    async def file_report(tid: Ident, data: SafetyFiling, request: Request, s: S):
        async def run():
            nonce = hashlib.sha256(request.headers["x-operation-id"].encode()).digest()[
                :16
            ]
            payload = (
                struct.pack("!II", tid, data.version)
                + nonce
                + handoff_text(data.reason)
            )
            try:
                raw = await s.peer.call(0x6E, payload)
            except MarketError as exc:
                if exc.code == 2010:
                    retry_at = struct.unpack("!I", await s.peer.call(0x91))[0]
                    return JSONResponse(
                        {
                            "detail": "这段时间提交的举报较多，请稍后再试。已有举报仍可补充材料。",
                            "retry_at": retry_at,
                        },
                        429,
                    )
                if exc.code == 2005:
                    raise MarketError(
                        2005, "约定或同一操作的内容已更新，请核对后再提交"
                    ) from exc
                raise
            return await receipt(s.peer, tid, raw)

        # C resolves the original operation to its report even after the trade closes.
        return await mutate(request, s, run, replay_success=True)

    @app.post("/api/support/safety-reports/{rid}/claim")
    async def claim(rid: Ident, s: S):
        version = await asyncio.to_thread(handoff_version, desk, s.peer.user_id, rid)
        await s.peer.call(0x93, struct.pack("!IIB", rid, version, 0x80 | 2) + bytes(1))
        return {"version": version, "assigned_to": s.peer.user_id}

    @app.get("/api/support/safety-reports/{rid}")
    async def detail(rid: Ident, s: S):
        return await asyncio.to_thread(safety_detail, desk, s.peer.user_id, rid)

    @app.post("/api/support/safety-reports/{rid}/decision")
    async def decide(rid: Ident, data: SafetyDecision, s: S):
        await asyncio.to_thread(handoff_version, desk, s.peer.user_id, rid)
        note = data.note.strip()
        if not note or "\x00" in note:
            raise HTTPException(422, "请填写处理意见")
        await s.peer.call(
            0x93,
            struct.pack("!IIB", rid, data.version, 0x80 | 6) + note.encode() + bytes(1),
        )
        return {"version": data.version, "decision": note}
