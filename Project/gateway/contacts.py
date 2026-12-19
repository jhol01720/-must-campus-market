"""Participant-scoped chat protection and versioned promises on the C connection."""

import hashlib
import struct

from fastapi import Request
from pydantic import Field

from .models import Input
from .protocol import MarketError, field, text
from .wanted import ID


class ContactBlock(Input):
    blocked: bool


class Promise(Input):
    version: int = Field(ge=0, le=0xFFFFFFFF)
    promised_specs: str = ""
    defects: str = ""
    return_24h: bool = False


def decode_promise(raw):
    if len(raw) != 526:
        raise MarketError(503, "成交约定格式错误")
    present, version, returns, completed, specs, defects = struct.unpack(
        "!BIBQ256s256s", raw
    )
    if present > 1 or returns > 1:
        raise MarketError(503, "成交约定字段无效")
    return (
        dict(
            version=version,
            return_24h=bool(returns),
            completed_at=completed or None,
            promised_specs=text(specs),
            defects=text(defects),
        )
        if present
        else None
    )


def decode_contact(raw):
    if len(raw) != 6:
        raise MarketError(503, "联系状态格式错误")
    mine, theirs, seconds = struct.unpack("!BBI", raw)
    return dict(
        blocked_by_me=bool(mine), blocked_by_other=bool(theirs), retry_after=seconds
    )


def op_key(request):
    return hashlib.sha256(request.headers["x-operation-id"].encode()).digest()[:16]


def install_contact_routes(app, S, mutate):
    @app.get("/api/offers/{oid}/contact")
    async def contact(oid: ID, s: S):
        return decode_contact(await s.peer.call(0xA0, struct.pack("!I", oid)))

    @app.post("/api/offers/{oid}/contact")
    async def block(oid: ID, data: ContactBlock, request: Request, s: S):
        async def run():
            wire = struct.pack("!I16sB", oid, op_key(request), data.blocked)
            return decode_contact(await s.peer.call(0xA1, wire))

        return await mutate(request, s, run)

    @app.get("/api/offers/{oid}/promise")
    async def promise(oid: ID, s: S):
        return decode_promise(await s.peer.call(0xA2, struct.pack("!I", oid)))

    @app.post("/api/offers/{oid}/promise")
    async def update(oid: ID, data: Promise, request: Request, s: S):
        async def run():
            wire = struct.pack(
                "!16sIIB", op_key(request), oid, data.version, data.return_24h
            )
            wire += field(data.promised_specs.strip(), 256) + field(
                data.defects.strip(), 256
            )
            try:
                return decode_promise(await s.peer.call(0xA3, wire))
            except MarketError as error:
                if error.code == 2005:
                    raise MarketError(2005, "约定已更新，请核对新版后再操作") from error
                raise

        return await mutate(request, s, run)

    @app.get("/api/offers/{oid}/stock-check")
    async def recompute(oid: ID, s: S):
        raw = await s.peer.call(0xA5, struct.pack("!I", oid))
        if len(raw) != 13:
            raise MarketError(503, "库存核对结果格式错误")
        state, version, trade, rule = struct.unpack("!BIII", raw)
        return dict(
            item_state=state,
            agreement_version=version,
            trade_id=trade or None,
            rule_version=rule,
        )
