"""Translate Macau local rental times to the authenticated rental commands."""
from datetime import datetime, timezone, timedelta
import hashlib
import json
from typing import Literal

from fastapi import HTTPException, Request
from pydantic import Field

from .models import Input
from .protocol import MarketError

MACAU = timezone(timedelta(hours=8))
AREA = Literal["macau_campus", "macau_offcampus", "zhuhai"]


class RentalAction(Input):
    action: Literal["publish", "request", "revise", "confirm", "pickup", "return", "cancel", "note"]
    id: int | None = Field(None, ge=1, le=0xffffffff)
    item: int | None = Field(None, ge=1, le=0xffffffff)
    version: int | None = Field(None, ge=1, le=0xffffffff)
    title: str | None = Field(None, max_length=100)
    description: str | None = Field(None, max_length=240)
    area: AREA | None = None
    photo: str | None = Field(None, pattern=r"^[0-9a-f]{32}$")
    start: str | None = None
    end: str | None = None
    rate_kind: Literal["free", "session", "day", "week", "month", "negotiable"] | None = None
    deposit_kind: Literal["none", "fixed", "negotiable"] | None = None
    rate: int | None = Field(None, gt=0, le=9999999)
    deposit: int | None = Field(None, ge=0, le=9999999)
    rent: int | None = Field(None, ge=0, le=9999999)
    conditions: str | None = Field(None, max_length=240)
    body: str | None = Field(None, max_length=350)


def window(data):
    values = data.get("start"), data.get("end")
    if not any(values):
        return {k: v for k, v in data.items() if k not in ("start", "end")}
    try:
        start, end = (
            int(datetime.strptime(value, "%Y-%m-%dT%H:%M").replace(tzinfo=MACAU).timestamp())
            for value in values
        )
        if not 0 < start < end:
            raise ValueError
    except (TypeError, ValueError, OverflowError) as error:
        raise HTTPException(422, "请填写澳门当地取还时间，归还须晚于取件") from error
    return dict(data, start=start, end=end)


async def call(peer, command, data):
    wire = json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
    if len(wire) > 2048:
        raise HTTPException(422, "租借资料过长")
    try:
        result = json.loads(await peer.call(command, wire))
    except MarketError as error:
        if error.code == 1001:
            raise HTTPException(422, "请核对物品资料、实拍、租借时段和金额") from error
        if error.code == 2005:
            raise MarketError(2005, "操作与当前约定或可用时段冲突，请刷新确认后再操作") from error
        raise
    except (ValueError, UnicodeError) as error:
        raise MarketError(503, "租借资料读取失败") from error
    return result


def install_rental_routes(app, session, checks):
    @app.get("/api/rentals/items")
    async def items(request: Request, after: int = 0, start: str | None = None,
                    end: str | None = None, area: AREA | None = None, search: str | None = None):
        s = await session(request)
        return {"items": await call(s.peer, 0xB0, window(dict(
            action="items", after=after, start=start, end=end, area=area, search=search)))}

    @app.get("/api/rentals/orders")
    async def orders(request: Request, after: int = 0):
        s = await session(request)
        return {"orders": await call(s.peer, 0xB0, dict(action="orders", after=after))}

    @app.get("/api/rentals/orders/{order}/notes")
    async def notes(order: int, request: Request, after: int = 0):
        s = await session(request)
        return {"notes": await call(s.peer, 0xB0, dict(action="notes", id=order, after=after))}

    @app.post("/api/rentals/actions")
    async def action(data: RentalAction, request: Request):
        s = await session(request)
        operation = request.headers.get("x-operation-id", "")
        if not 1 <= len(operation) <= 128:
            raise HTTPException(422, "请提供有效操作编号")
        if data.action == "publish" and data.photo:
            checks.media.owned([data.photo], s.peer.user_id)
            await checks.require_actual([data.photo], proof=True)
        nonce = hashlib.sha256(operation.encode()).hexdigest()[:32]
        return await call(s.peer, 0xB1, window(dict(data.model_dump(exclude_none=True), nonce=nonce)))
