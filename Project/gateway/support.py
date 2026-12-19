"""Assigned maintainers review escalated orders. All access is scoped to one case."""

import sqlite3
import struct
from contextlib import contextmanager
from typing import Annotated
import asyncio
from fastapi import Depends, HTTPException
from .models import ITEM_CITIES, CaseDecision
from .protocol import item, text
from .safety import safety_queue
from .incidents import incident_queue

STATES = ("none", "open", "proposed", "agreed", "resolved", "review")
# Return registration may echo REVIEW without opening a new intervention.
ACTIVE = """
    SELECT e.trade,e.version,CASE WHEN i.id IS NULL THEN a.staff ELSE nullif(i.staff,0) END,a.decision FROM case_event e
    JOIN order_terms t ON t.id=e.trade JOIN conversation c ON c.id=t.thread
    LEFT JOIN case_assignment a ON a.trade=e.trade AND a.version=e.version
    LEFT JOIN incident_negotiation n ON n.trade=e.trade AND n.escalation_version=e.version
    LEFT JOIN incident i ON i.id=n.case_id
    WHERE substr(e.input,9,1)=x'05' AND ? NOT IN (c.buyer,c.seller)
    AND (i.id IS NOT NULL OR NOT EXISTS(SELECT 1 FROM case_event newer WHERE newer.trade=e.trade
        AND newer.version>e.version AND substr(newer.input,9,1)<>x'06'))
"""


class CaseDesk:
    def __init__(self, database, staff_ids):
        self.database = database
        self.staff = staff_ids

    @contextmanager
    def transaction(self, actor):
        if actor not in self.staff:
            raise HTTPException(403, "需要案件处理权限")
        db = sqlite3.connect(self.database.as_uri() + "?mode=rw", uri=True, timeout=3)
        try:
            db.execute("BEGIN IMMEDIATE")
            yield db
            db.commit()
        finally:
            db.close()

    def linked(self, actor, tid):
        with self.transaction(actor) as db:
            row = db.execute(
                "SELECT escalation_version FROM incident_negotiation WHERE trade=? AND escalation_version>0",
                (tid,),
            ).fetchone()
            return row[0] if row else None

    @staticmethod
    def current(db, actor, tid):
        row = db.execute(ACTIVE + " AND e.trade=?", (actor, tid)).fetchone()
        if not row:
            raise HTTPException(404, "没有可处理的升级案件")
        return row

    def list_cases(self, actor):
        with self.transaction(actor) as db:
            rows = db.execute(
                ACTIVE
                + " AND NOT EXISTS(SELECT 1 FROM incident_negotiation n WHERE n.trade=e.trade AND n.escalation_version=e.version)"
                + " AND (a.staff IS NULL OR a.staff=?) AND a.decision IS NULL ORDER BY e.created,e.trade",
                (actor, actor),
            )
            return {
                "cases": [
                    {"trade_id": tid, "version": v, "assigned_to": staff}
                    for tid, v, staff, _ in rows
                ]
                + safety_queue(db, actor)
                + incident_queue(db, actor)
            }

    def handled(self, actor):
        with self.transaction(actor) as db:
            rows = db.execute(
                "SELECT i.id,i.trade,i.fact FROM incident i WHERE i.staff=? AND i.state IN(3,5,7,8) "
                "AND ? NOT IN(i.buyer,i.seller) AND NOT EXISTS(SELECT 1 FROM incident_source s WHERE s.case_id=i.id AND s.actor=?) "
                "ORDER BY i.id DESC", (actor,actor,actor))
            result=[dict(id=f"i-{cid}",label=f"案件 #{cid}",note=fact.lstrip("\x1e")) for cid,tid,fact in rows]
            for tid,version,decision in db.execute(
                "SELECT trade,version,decision FROM case_assignment WHERE staff=? AND decision IS NOT NULL ORDER BY trade DESC",(actor,)):
                result.append(dict(id=f"a-{tid}-{version}", label=f"订单 #{tid}",note=decision))
            return result

    def claim(self, actor, tid):
        with self.transaction(actor) as db:
            _, v, staff, _ = self.current(db, actor, tid)
            if staff is not None and staff != actor:
                raise HTTPException(409, "已有其他维护者认领")
            if staff is None:
                db.execute(
                    "INSERT INTO case_assignment(trade,version,staff) VALUES(?,?,?)",
                    (tid, v, actor),
                )
                db.execute(
                    "INSERT INTO case_access(trade,version,staff,action) VALUES(?,?,?,'claim')",
                    (tid, v, actor),
                )
            return {"version": v, "assigned_to": actor}

    def detail(self, actor, tid):
        with self.transaction(actor) as db:
            _, v, staff, decision = self.current(db, actor, tid)
            if staff != actor:
                raise HTTPException(403, "请先认领该案件")
            rows = db.execute(
                "SELECT version,result FROM case_event WHERE trade=? AND version<=? ORDER BY version",
                (tid, v),
            )
            events = [
                {"version": version, "state": STATES[raw[0]], "note": text(raw[16:])}
                for version, raw in rows
            ]
            price, city, wire = db.execute(
                "SELECT price,city,body FROM order_terms WHERE id=?", (tid,)
            ).fetchone()
            db.execute(
                "INSERT INTO case_access(trade,version,staff,action) VALUES(?,?,?,'view')",
                (tid, v, actor),
            )
            return {
                "trade_id": tid,
                "version": v,
                "events": events,
                "item": {
                    **item(wire),
                    "city": ITEM_CITIES[city],
                },
                "price_cents": price,
                "decision": decision,
            }

    def decide(self, actor, tid, version, note):
        note = note.strip()
        if not note or len(note) > 1000:
            raise HTTPException(422, "请填写处理理由（最多 1000 字）")
        with self.transaction(actor) as db:
            _, v, staff, previous = self.current(db, actor, tid)
            if staff != actor:
                raise HTTPException(403, "仅受理人可处理此单")
            if version != v or (previous is not None and previous != note):
                raise HTTPException(409, "案件或意见已更新，请重新查看")
            if previous is None:
                db.execute(
                    "UPDATE case_assignment SET decision=? WHERE trade=? AND version=?",
                    (note, tid, v),
                )
                db.execute(
                    "INSERT INTO case_access(trade,version,staff,action) VALUES(?,?,?,'decide')",
                    (tid, v, actor),
                )
            return {"decision": note, "version": v}

    def decision(self, tid, version):
        db = sqlite3.connect(self.database.as_uri() + "?mode=ro", uri=True, timeout=3)
        try:
            row = db.execute(
                "SELECT a.decision FROM case_event e LEFT JOIN case_assignment a ON a.trade=e.trade AND a.version=e.version "
                "WHERE e.trade=? AND e.version<=? AND substr(e.input,9,1)=x'05' ORDER BY e.version DESC LIMIT 1",
                (tid, version),
            ).fetchone()
            return row[0] if row else None
        finally:
            db.close()


def install_support_routes(app, session_dependency, session_type, desk):
    S = Annotated[session_type, Depends(session_dependency)]

    @app.get("/api/support/cases")
    async def support_queue(s: S):
        return await asyncio.to_thread(desk.list_cases, s.peer.user_id)

    @app.get("/api/support/history")
    async def handled_cases(s: S):
        return {"cases": await asyncio.to_thread(desk.handled, s.peer.user_id)}

    @app.post("/api/support/cases/{tid}/claim")
    async def support_claim(tid: int, s: S):
        version = await asyncio.to_thread(desk.linked, s.peer.user_id, tid)
        if version:
            await s.peer.call(0x93, struct.pack("!IIB", tid, version, 2) + b"\x00")
            return {"version": version, "assigned_to": s.peer.user_id}
        return await asyncio.to_thread(desk.claim, s.peer.user_id, tid)

    @app.get("/api/support/cases/{tid}")
    async def support_detail(tid: int, s: S):
        return await asyncio.to_thread(desk.detail, s.peer.user_id, tid)

    @app.post("/api/support/cases/{tid}/decision")
    async def support_decision(tid: int, data: CaseDecision, s: S):
        if await asyncio.to_thread(desk.linked, s.peer.user_id, tid):
            note = data.note.strip()
            if not note or len(note) > 1000 or "\x00" in note:
                raise HTTPException(422, "请填写有效处理意见（最多 1000 字）")
            await s.peer.call(
                0x93,
                struct.pack("!IIB", tid, data.version, 6) + note.encode() + b"\x00",
            )
            return {"decision": note, "version": data.version}
        return await asyncio.to_thread(
            desk.decide, s.peer.user_id, tid, data.version, data.note
        )
