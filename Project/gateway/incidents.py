"""Authenticated incident commands and scoped, consistent desk projections."""

import asyncio
import hashlib
import json
import sqlite3
import struct
from contextlib import contextmanager
from typing import Annotated, Literal

from fastapi import Depends, HTTPException, Path, Request
from fastapi.responses import JSONResponse
from pydantic import Field

from .models import Input, ITEM_CITIES
from .protocol import field, item, MarketError, text

STATES = (
    "queued",
    "claimed",
    "awaiting_evidence",
    "decided",
    "appealed",
    "reviewed",
    "negotiating",
    "archived",
    "resolved",
)
ACTIONS = (
    "",
    "file",
    "claim",
    "request_evidence",
    "reply",
    "evidence",
    "decide",
    "appeal",
    "review",
    "notify",
)
OUTCOMES = (
    "",
    "none",
    "correct",
    "unlist",
    "ban_publish",
    "uphold",
    "revoke",
    "change",
)
ID = Annotated[int, Field(ge=1, le=0xFFFFFFFF)]
Ref = Annotated[str, Field(pattern="^[0-9a-f]{32}$")]
Outcome = Literal[
    "none", "correct", "unlist", "ban_publish", "uphold", "revoke", "change"
]


class Filing(Input):
    trade_id: ID | None = None
    item_id: ID | None = None
    conversation_id: ID | None = None
    fact_key: str
    note: str
    message_ids: list[ID] = Field(default_factory=list, max_length=8)
    media: list[Ref] = Field(default_factory=list, max_length=3)
    block: bool = False


class Action(Input):
    action: Literal[
        "claim",
        "request_evidence",
        "reply",
        "evidence",
        "decide",
        "appeal",
        "review",
        "notify",
    ]
    version: int = Field(ge=0, le=0xFFFFFFFF)
    note: str = ""
    message_ids: list[ID] = Field(default_factory=list, max_length=8)
    media: list[Ref] = Field(default_factory=list, max_length=3)
    target_id: ID | None = None
    until: ID | None = None
    duration_seconds: ID | None = None
    outcome: Outcome | None = None
    replacement: Literal["none", "correct", "unlist", "ban_publish"] | None = None
    evidence_ids: list[ID] = Field(default_factory=list, max_length=8)
    basis: str = ""


def encode(nonce, data, cid):
    a = data.model_dump(exclude_none=True)
    action = a.get("action", "file")
    media = a["media"]
    cited = a.get("evidence_ids", [])
    messages = a["message_ids"]
    duration = a.get("duration_seconds")
    if duration is not None:
        effect = a.get("outcome") if action == "decide" else None
        if action == "review" and a.get("outcome") == "change":
            effect = a.get("replacement")
        if effect not in ("correct", "unlist", "ban_publish") or "until" in a or messages:
            raise HTTPException(422, "限期决定或复查变更只能选择一种期限")
    if (
        len(set(messages)) != len(messages)
        or len(set(media)) != len(media)
        or len(set(cited)) != len(cited)
    ):
        raise HTTPException(422, "重复的证据引用")
    return b"".join(
        (
            nonce,
            struct.pack(
                "!BBBB7I",
                ACTIONS.index(action),
                OUTCOMES.index(a.get("outcome", "")),
                OUTCOMES.index(a.get("replacement", "")),
                a.get("block", False),
                cid,
                a.get("trade_id", 0),
                a.get("item_id", 0),
                a.get("conversation_id", 0),
                a.get("version", 0),
                a.get("target_id", 0),
                a.get("until", 0),
            ),
            field(" ".join(a.get("fact_key", "").split()), 97),
            field(a["note"].strip(), 513),
            field(a.get("basis", "").strip(), 513),
            b"".join(field(ref, 33) for ref in media).ljust(99, b"\0"),
            b"".join(struct.pack("!I", eid) for eid in cited).ljust(32, b"\0"),
            (
                bytes([len(messages)])
                + b"".join(struct.pack("!I", mid) for mid in messages)
            )
            if messages
            else b"",
            struct.pack("!I", duration) if duration is not None else b"",
        )
    )


SUMMARY = """SELECT i.id AS case_id,i.trade AS trade_id,i.thread AS conversation_id,i.item AS item_id,
    i.buyer AS buyer_id,i.seller AS seller_id,coalesce((SELECT fact FROM incident_scope WHERE case_id=i.id),i.fact) AS fact_key,i.version,i.staff AS assigned_to,
    i.state,i.waiting AS waiting_for,i.effect,i.target AS target_id,i.until_at AS until,
    (SELECT count(*) FROM incident_source u WHERE u.case_id=i.id) AS source_count FROM incident i"""


def summary(row, viewer=None):
    result = dict(row)
    result["fact_key"] = result["fact_key"].removeprefix("\x1e")
    result["kind"] = "incident"
    result["state"] = STATES[result["state"]]
    result["effect"] = OUTCOMES[result["effect"]] or None
    result["assigned_to"] = result["assigned_to"] or None
    if viewer is not None and not result["buyer_id"]:
        permitted = {0, viewer, result["seller_id"], result["assigned_to"]}
        for key in ("waiting_for", "target_id"):
            if result[key] not in permitted:
                result[key] = None
    return result


def incident_queue(db, actor):
    sql = (
        SUMMARY
        + """ WHERE i.state IN(0,1,2,4) AND i.staff IN (0,?) AND ? NOT IN (i.buyer,i.seller)
        AND NOT EXISTS(SELECT 1 FROM incident_source s WHERE s.case_id=i.id AND s.actor=?)
        AND NOT EXISTS(SELECT 1 FROM safety_link WHERE case_id=i.id)
        AND NOT (i.state=4 AND i.staff=0 AND i.decision_staff=?) ORDER BY i.id"""
    )
    cur = db.execute(sql, (actor, actor, actor, actor))
    fields = (
        "case_id",
        "trade_id",
        "state",
        "version",
        "assigned_to",
        "source_count",
        "kind",
    )
    return [
        {field: data[field] for field in fields}
        for data in (
            summary(dict(zip((c[0] for c in cur.description), row))) for row in cur
        )
    ]


@contextmanager
def snapshot(desk, audit=False):
    db = sqlite3.connect(
        desk.database.as_uri() + ("?mode=rw" if audit else "?mode=ro"),
        uri=True,
        timeout=3,
    )
    db.row_factory = sqlite3.Row
    try:
        db.execute("BEGIN IMMEDIATE" if audit else "BEGIN")
        yield db
        db.commit()
    finally:
        db.close()


# The old handoff protocol guarantees a private filing even against the other party.
# A later staff request or an explicit two-party order filing can open the shared case.
HANDOFF_VISIBLE = """(NOT EXISTS(SELECT 1 FROM safety_link l WHERE l.case_id=i.id) OR
    EXISTS(SELECT 1 FROM incident_source s WHERE s.case_id=i.id AND s.actor=?) OR
    EXISTS(SELECT 1 FROM incident_event e WHERE e.case_id=i.id AND e.kind='file') OR
    EXISTS(SELECT 1 FROM incident_notice n JOIN incident_event e ON e.id=n.event_id WHERE e.case_id=i.id AND n.recipient=?))"""


def listing(desk, uid, trade, iid, thread):
    with snapshot(desk) as db:
        if (
            trade
            and not db.execute(
                "SELECT 1 FROM order_terms t JOIN conversation c ON c.id=t.thread WHERE t.id=? AND ? IN (c.buyer,c.seller)",
                (trade, uid),
            ).fetchone()
        ):
            raise HTTPException(404, "订单不存在")
        rows = db.execute(
            SUMMARY
            + """ WHERE (?=0 OR i.trade=?) AND (?=0 OR i.item=?) AND (?=0 OR i.thread=?)
            AND (? IN (i.buyer,i.seller) OR EXISTS(SELECT 1 FROM incident_source s WHERE s.case_id=i.id AND s.actor=?))
            AND """
            + HANDOFF_VISIBLE
            + " ORDER BY i.id DESC",
            (trade, trade, iid, iid, thread, thread, uid, uid, uid, uid),
        )
        cases = []
        for row in rows:
            brief = summary(row, uid)
            if db.execute(
                "SELECT EXISTS(SELECT 1 FROM safety_link WHERE case_id=?) AND "
                "NOT EXISTS(SELECT 1 FROM incident_source WHERE case_id=? AND actor=?)",
                (row["case_id"], row["case_id"], uid),
            ).fetchone()[0]:
                brief["fact_key"] = "交接安全事项"
            cases.append(brief)
        return {"cases": cases}


def terms(db, trade):
    t = db.execute("SELECT * FROM order_terms WHERE id=?", (trade,)).fetchone()
    result = {
        "conversation_id": t["thread"],
        "price_cents": t["price"],
        "item": {**item(t["body"]), "city": ITEM_CITIES[t["city"]]},
    }
    row = db.execute("SELECT * FROM order_promise WHERE trade=?", (trade,)).fetchone()
    if row:
        result["agreement"] = dict(
            version=row["version"],
            promised_specs=text(row["spec"]),
            defects=text(row["defects"]),
            return_24h=bool(row["returns"]),
            completed_at=row["completed_at"],
        )
    windows = db.execute(
        "SELECT start,end FROM move_order_window WHERE trade_id=? ORDER BY start",
        (trade,),
    )
    result["pickup_windows"] = [dict(w) for w in windows]
    return result


def detail(desk, uid, cid, export=False):
    with snapshot(desk, audit=True) as db:
        row = db.execute(SUMMARY + " WHERE i.id=?", (cid,)).fetchone()
        if not row:
            raise HTTPException(404, "案件不存在")
        is_party = uid in (row["buyer_id"], row["seller_id"])
        is_source = bool(
            db.execute(
                "SELECT 1 FROM incident_source WHERE case_id=? AND actor=?", (cid, uid)
            ).fetchone()
        )
        assigned = (
            uid in desk.staff
            and row["assigned_to"] == uid
            and not is_party
            and not is_source
        )
        if not (is_party or is_source or assigned):
            raise HTTPException(
                403 if uid in desk.staff else 404, "没有该案材料的访问权限"
            )
        if (
            not assigned
            and not db.execute(
                "SELECT 1 FROM incident i WHERE i.id=? AND " + HANDOFF_VISIBLE,
                (cid, uid, uid),
            ).fetchone()
        ):
            raise HTTPException(404, "案件不存在")
        if export and not (row["trade_id"] and is_party):
            raise HTTPException(403, "仅订单双方可导出")
        case = summary(row, None if assigned else uid)
        if assigned and not row["buyer_id"]:
            case["contact_source_ids"] = [
                source[0] for source in db.execute(
                    "SELECT actor FROM incident_source WHERE case_id=? AND actor<>? ORDER BY actor",
                    (cid, row["seller_id"]),
                )
            ]
        public_source = is_source and not is_party and not assigned
        public_seller = not row["buyer_id"] and is_party
        handoff = db.execute(
            "SELECT r.version,r.area,r.place,r.time,r.buyer_confirmed,r.seller_confirmed FROM safety_link l "
            "JOIN safety_report r ON r.id=l.report_id WHERE l.case_id=? AND (? OR r.actor=?) ORDER BY r.id LIMIT 1",
            (cid, assigned, uid),
        ).fetchone()
        if handoff:
            case["handoff"] = dict(handoff)
        elif (
            db.execute("SELECT 1 FROM safety_link WHERE case_id=?", (cid,)).fetchone()
            and not is_source
        ):
            case["fact_key"] = "交接安全事项"
        case["events"] = []
        for entry in db.execute(
            "SELECT * FROM incident_event e WHERE e.case_id=? AND "
            "(?=0 OR NOT EXISTS(SELECT 1 FROM incident_replayed_event r WHERE r.event_id=e.id)) ORDER BY e.version",
            (cid, assigned),
        ):
            own = uid == entry["actor"]
            if entry["kind"] == "handoff" and not (own or assigned):
                continue
            seller_notice = (
                public_source
                and entry["actor"] == row["seller_id"]
                and entry["kind"] in ("reply", "evidence", "appeal")
            )
            if (
                public_source
                and not own
                and not seller_notice
                and entry["kind"] not in ("decide", "review", "release")
                and entry["target"] != uid
            ):
                continue
            eid = entry["id"]
            event = dict(
                event_id=eid,
                kind=entry["kind"],
                actor_id=entry["actor"],
                version=entry["version"],
                note=entry["note"],
                basis=entry["basis"],
                action=entry["outcome"],
                outcome=entry["outcome"],
                replacement=entry["replacement"],
                target_id=entry["target"],
                until=entry["until_at"],
                created=entry["created"],
                single_review=bool(entry["single_review"]),
            )
            event["media"] = [
                r[0]
                for r in db.execute(
                    "SELECT ref FROM incident_media WHERE event_id=? ORDER BY rowid",
                    (eid,),
                )
            ]
            if row["conversation_id"] and (is_party or assigned):
                event["messages"] = [
                    dict(
                        message_id=mid,
                        sender_id=sender,
                        text=text(body),
                        created=created,
                    )
                    for mid, sender, body, created in db.execute(
                        "SELECT message,sender,body,created FROM incident_message WHERE event_id=? ORDER BY rowid",
                        (eid,),
                    )
                ]
                if assigned:
                    db.executemany(
                        "INSERT INTO incident_access VALUES(?,?,'view_message',?,unixepoch())",
                        [
                            (cid, uid, str(msg["message_id"]))
                            for msg in event["messages"]
                        ],
                    )
            event["evidence_ids"] = [
                r[0]
                for r in db.execute(
                    "SELECT cited FROM incident_citation WHERE event_id=?", (eid,)
                )
            ]
            if seller_notice:
                event["note"] = {
                    "reply": "卖家已回应",
                    "evidence": "卖家已补证",
                    "appeal": "卖家已申诉",
                }[entry["kind"]]
                event["basis"] = ""
            if public_source and not own:
                event.update(actor_id=None, media=[], evidence_ids=[])
            if public_seller or public_source:
                if event["actor_id"] not in (
                    None,
                    0,
                    uid,
                    row["seller_id"],
                    row["assigned_to"],
                ):
                    event["actor_id"] = None
                if event["target_id"] not in (
                    0,
                    uid,
                    row["seller_id"],
                    row["assigned_to"],
                ):
                    event["target_id"] = None
            event["media_urls"] = [
                f"/api/media/{ref}/original?case_id={cid}" for ref in event["media"]
            ]
            if assigned:
                event["delivery"] = [
                    dict(r)
                    for r in db.execute(
                        "SELECT n.recipient,n.read_at,m.state AS email_state FROM incident_notice n LEFT JOIN case_mail m "
                        "ON m.event_id=CAST(n.event_id AS TEXT) AND m.recipient=n.recipient WHERE n.event_id=?",
                        (eid,),
                    )
                ]
            case["events"].append(event)
        if row["trade_id"]:
            case["terms"] = terms(db, row["trade_id"])
            if is_party or assigned:
                frozen = db.execute(
                    "SELECT ref,declaration,sha AS sha256,source_run,detection_run FROM frozen_media_check WHERE trade=?",
                    (row["trade_id"],),
                )
                cited = {ref for event in case["events"] for ref in event["media"]}
                checks = {r["ref"]: dict(r) for r in frozen if is_party or r["ref"] in cited}
                case["terms"]["media_checks"] = [checks[ref] for ref in case["terms"]["item"]["images"] if ref in checks]
            archived_round = db.execute(
                "SELECT last_version FROM incident_past_negotiation WHERE case_id=? AND trade=?",
                (cid, row["trade_id"]),
            ).fetchone()
            if is_party or archived_round or db.execute(
                "SELECT 1 FROM incident_negotiation WHERE case_id=? AND trade=?",
                (cid, row["trade_id"]),
            ).fetchone():
                last_version = archived_round[0] if archived_round else None
                case["after_sale"] = [
                    {
                        "version": v,
                        "actor_id": a,
                        "state": raw[0],
                        "confirmations": raw[1],
                        "note": text(raw[16:]),
                        "created": at,
                    }
                    for v, a, raw, at in db.execute(
                        "SELECT version,actor,result,created FROM case_event WHERE trade=? AND (? IS NULL OR version<=?) ORDER BY version",
                        (row["trade_id"], last_version, last_version),
                    )
                ]
            if export:
                case["media_events"] = [
                    json.loads(r[0]) for r in db.execute(
                        "SELECT event FROM media_event_public_v2 WHERE thread=? ORDER BY id",
                        (row["conversation_id"],),
                    )
                ]
                case["conversation"] = [
                    dict(
                        message_id=m[0],
                        sender_id=m[1],
                        text="" if m[3] else text(m[2]),
                        media=m[3],
                        original_url=f"/api/media/{m[3]}/original" if m[3] else None,
                    )
                    for m in db.execute(
                        "SELECT m.id,m.sender,m.body,mm.ref FROM message m LEFT JOIN message_media mm ON mm.message=m.id WHERE m.thread=? ORDER BY m.id",
                        (row["conversation_id"],),
                    )
                ]
        db.execute(
            "INSERT INTO incident_access VALUES(?,?,?,NULL,unixepoch())",
            (cid, uid, "export" if export else "view"),
        )
        return case


def unread_count(desk, uid):
    with snapshot(desk) as db:
        count = db.execute(
            "SELECT count(*) FROM incident_notice WHERE recipient=? AND read_at IS NULL",
            (uid,),
        ).fetchone()[0]
        return {"count": count}


def current_publish_limit(desk, uid):
    """Explain a C-denied publication with the target's currently recorded decision."""
    with snapshot(desk) as db:
        row = db.execute(
            "SELECT id AS case_id, until_at AS until FROM incident "
            "WHERE target=? AND effect=4 ORDER BY until_at DESC,id LIMIT 1",
            (uid,),
        ).fetchone()
        return dict(row) if row else None


def notifications(desk, uid):
    with snapshot(desk) as db:
        return {
            "notices": [
                dict(r)
                for r in db.execute(
                    """SELECT e.id AS event_id,e.case_id,e.kind,e.created,n.read_at
            FROM incident_notice n JOIN incident_event e ON e.id=n.event_id WHERE n.recipient=? ORDER BY e.id DESC""",
                    (uid,),
                )
            ]
        }


def install_incident_routes(app, session_dependency, session_type, mutate, desk):
    S = Annotated[session_type, Depends(session_dependency)]
    Ident = Annotated[int, Path(ge=1, le=0xFFFFFFFF)]

    async def write(s, request, data, cid):
        async def run():
            nonce = hashlib.sha256(request.headers["x-operation-id"].encode()).digest()[
                :16
            ]
            try:
                raw = await s.peer.call(0x90, encode(nonce, data, cid))
            except MarketError as exc:
                if exc.code == 2010:
                    sync = await s.peer.call(0x91)
                    return JSONResponse(
                        {
                            "detail": "这段时间提交的举报较多，请稍后再试。已有举报仍可补充材料。",
                            "retry_at": struct.unpack("!I", sync)[0],
                        },
                        429,
                    )
                if exc.code == 2005:
                    raise MarketError(
                        2005, "案件版本或操作编号发生冲突，请刷新后核对"
                    ) from exc
                raise
            case_id, version, eid, state = struct.unpack("!IIIB", raw)
            return {
                "case_id": case_id,
                "version": version,
                "event_id": eid,
                "state": STATES[state],
            }

        return await mutate(request, s, run, replay_success=True)

    @app.post("/api/incidents")
    async def file_incident(data: Filing, request: Request, s: S):
        return await write(s, request, data, 0)

    @app.post("/api/incidents/{cid}/actions")
    async def action(cid: Ident, data: Action, request: Request, s: S):
        return await write(s, request, data, cid)

    @app.get("/api/incidents")
    async def cases(
        s: S, trade_id: int = 0, item_id: int = 0, conversation_id: int = 0
    ):
        await s.peer.call(0x91)
        return await asyncio.to_thread(
            listing, desk, s.peer.user_id, trade_id, item_id, conversation_id
        )

    @app.get("/api/incidents/{cid}")
    async def read(cid: Ident, s: S):
        await s.peer.call(0x91)
        return await asyncio.to_thread(detail, desk, s.peer.user_id, cid)

    @app.get("/api/incidents/{cid}/export")
    async def export(cid: Ident, s: S):
        await s.peer.call(0x91)
        result = await asyncio.to_thread(detail, desk, s.peer.user_id, cid, True)
        return JSONResponse(
            result,
            headers={
                "Content-Disposition": f'attachment; filename="incident-{cid}.json"'
            },
        )

    @app.get("/api/exchange-notices")
    def exchange_notices(s: S):
        with snapshot(desk) as db:
            return {"notices":[dict(r) for r in db.execute(
                "SELECT n.id,n.kind,n.price,n.closed,c.id AS thread,c.item,x.title FROM exchange_notice n "
                "JOIN conversation c ON c.id=n.thread JOIN catalog x ON x.id=c.item WHERE n.recipient=? ORDER BY n.id DESC",(s.peer.user_id,))]}

    @app.get("/api/exchange-notices/unread")
    def exchange_unread(s: S):
        with snapshot(desk) as db:
            return {"count":db.execute("SELECT count(*) FROM exchange_notice WHERE recipient=? AND closed=0",(s.peer.user_id,)).fetchone()[0]}

    @app.post("/api/exchange-notices/{eid}/close")
    def close_exchange_notice(eid: Ident, s: S):
        with snapshot(desk,audit=True) as db:
            if not db.execute("UPDATE exchange_notice SET closed=1 WHERE id=? AND recipient=?",(eid,s.peer.user_id)).rowcount:
                raise HTTPException(404, "通知不存在")
        return {"id":eid,"closed":True}

    @app.get("/api/case-notices/unread")
    async def unread(s: S):
        return await asyncio.to_thread(unread_count, desk, s.peer.user_id)

    @app.get("/api/case-notices")
    async def inbox(s: S):
        await s.peer.call(0x91)
        return await asyncio.to_thread(notifications, desk, s.peer.user_id)

    @app.post("/api/case-notices/{eid}/read")
    async def mark_read(eid: Ident, s: S):
        await s.peer.call(0x92, struct.pack("!I", eid))
        return {"event_id": eid, "read": True}
