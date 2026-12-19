"""Encode private handoff commands for the authenticated C service."""

import struct
from datetime import datetime
from typing import Annotated, Literal

from fastapi import HTTPException, Path, Request
from pydantic import Field

from .models import Input
from .protocol import MarketError, handoff_text, text

AREAS = (None, "macau_campus", "macau_offcampus", "zhuhai")
TradeID = Annotated[int, Path(ge=1, le=0xFFFFFFFF)]


class SetMeeting(Input):
    action: Literal["set"]
    version: int = Field(ge=0, le=0xFFFFFFFF)
    area: Literal["macau_campus", "macau_offcampus", "zhuhai"]
    place: str
    time: str = Field(pattern=r"^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}$")


class ConfirmMeeting(Input):
    action: Literal["confirm"]
    version: int = Field(ge=0, le=0xFFFFFFFF)


def meeting_result(raw):
    if len(raw) != 281:
        raise MarketError(503, "见面约定格式错误")
    version, area, buyer, seller, place_changed, time_changed = struct.unpack_from("!IBBBBB", raw)
    if area >= len(AREAS) or bool(version) != bool(area) or max(buyer, seller, place_changed, time_changed) > 1:
        raise MarketError(503, "见面约定格式错误")
    return {
        "version": version,
        "area": AREAS[area],
        "place": text(raw[9:265]),
        "time": raw[265:].rstrip(b"\0").decode("ascii"),
        "buyer_confirmed": bool(buyer),
        "seller_confirmed": bool(seller),
        "changed_place": bool(place_changed),
        "changed_time": bool(time_changed),
    }


def install_meeting_routes(app, S, mutate):
    @app.get("/api/trades/{tid}/meeting")
    async def get_meeting(tid: TradeID, s: S):
        return meeting_result(await s.peer.call(0x6A, struct.pack("!I", tid)))

    @app.post("/api/trades/{tid}/meeting/udp")
    async def subscribe(tid: TradeID, s: S):
        current = await get_meeting(tid, s)
        return await app.state.meeting_hints.subscribe(s, tid, current["version"])

    @app.post("/api/trades/{tid}/meeting")
    async def update_meeting(tid: TradeID, data: SetMeeting | ConfirmMeeting, request: Request, s: S):
        async def run():
            if isinstance(data, SetMeeting):
                try:
                    datetime.fromisoformat(data.time)
                except ValueError as error:
                    raise HTTPException(422, "请填写有效的见面日期和时间") from error
                payload = struct.pack("!IIBB", tid, data.version, 1, AREAS.index(data.area))
                payload += handoff_text(data.place) + data.time.encode("ascii")
            else:
                payload = struct.pack("!IIB", tid, data.version, 2)
            try:
                return meeting_result(await s.peer.call(0x6B, payload))
            except MarketError as error:
                if error.code == 2005:
                    raise MarketError(2005, "见面约定已更新，请重新核对时间和地点") from error
                raise

        return await mutate(request, s, run)
