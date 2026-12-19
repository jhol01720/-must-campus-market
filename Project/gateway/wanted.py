"""Public wanted posts, seller responses and owner-scoped operation receipts."""

import hashlib
import struct
from datetime import date
from typing import Annotated, Literal

from fastapi import HTTPException, Path, Query, Request
from pydantic import Field, field_validator

from .models import ITEM_CITIES, Input, Post
from .protocol import MarketError, field, text

AREAS = (None, "macau", "zhuhai", "both", "macau_campus", "macau_offcampus")
STATUSES = ("open", "found", "withdrawn", "expired")
POST_RECORD = struct.Struct("!IBB64s64sB10sI")
RESPONSE_RECORD = struct.Struct("!IIII64s")
RECEIPT = struct.Struct("!IIII")
ID = Annotated[int, Path(ge=1, le=0xFFFFFFFF)]
Cursor = Annotated[int, Query(ge=0, le=0xFFFFFFFF)]


class WantedInput(Input):
    rule_id: int = Field(ge=1, le=0xFFFFFFFF)
    title: str
    condition: str | None = None
    area: Literal["macau", "zhuhai", "both"] | None = None
    deadline: str | None = Field(default=None, pattern=r"^[0-9]{4}-[0-9]{2}-[0-9]{2}$")
    budget_cents: int | None = Field(default=None, ge=1, le=9999999)

    @field_validator("deadline")
    @classmethod
    def calendar_day(cls, value):
        if value is not None:
            date.fromisoformat(value)
        return value


class ExistingItem(Input):
    item_id: int = Field(ge=1, le=0xFFFFFFFF)


class NewItem(Input):
    item: Post


class Note(Input):
    message: str
    item_id: int = Field(default=0, ge=0, le=0xffffffff)


class Empty(Input):
    pass


class Close(Input):
    status: Literal["found", "withdrawn"]


def nonce(key):
    return hashlib.sha256(key.encode()).digest()[:16]


def receipt(raw):
    if len(raw) != RECEIPT.size:
        raise MarketError(503, "求购操作回执格式错误")
    return dict(
        zip(("post_id", "response_id", "item_id", "offer_id"), RECEIPT.unpack(raw))
    )


async def write_receipt(peer, command, wire):
    try:
        return receipt(await peer.call(command, wire))
    except MarketError as error:
        if error.code == 1001:
            message = (
                "请核对公开内容和截止日期" if command == 0x70 else "请核对求购操作内容"
            )
            raise HTTPException(422, message) from error
        if error.code == 2005:
            raise MarketError(2005, "操作编号已使用或该商品已回应过此求购") from error
        raise


def wanted_record(ident, status, own, title, condition, area, deadline, budget):
    if status >= len(STATUSES) or area >= len(AREAS) or own > 1:
        raise MarketError(503, "求购帖子格式错误")
    try:
        row = {
            "id": ident,
            "status": STATUSES[status],
            "own": bool(own),
            "title": text(title),
        }
        condition = text(condition)
        if condition:
            row["condition"] = condition
        if deadline != bytes(10):
            row["deadline"] = date.fromisoformat(deadline.decode("ascii")).isoformat()
    except ValueError as e:
        raise MarketError(503, "求购帖子格式错误") from e
    if area:
        row["area"] = "macau" if area in (4, 5) else AREAS[area]
        if area in (4, 5):
            row["city"] = AREAS[area]
    if budget:
        row["budget_cents"] = budget
    return row


def response_record(ident, seller, item_id, offer, title):
    try:
        return {
            "id": ident,
            "seller_id": seller,
            "item_id": item_id,
            "offer_id": offer,
            "title": text(title),
        }
    except ValueError as e:
        raise MarketError(503, "求购回应格式错误") from e


def page(raw, layout, decode, name):
    if len(raw) < 4 or (len(raw) - 4) % layout.size:
        raise MarketError(503, "求购列表格式错误")
    return {
        name: [decode(*values) for values in layout.iter_unpack(raw[4:])],
        "next_before": struct.unpack_from("!I", raw)[0],
    }


async def expanded_description(s, ident, preview, *, public):
    if preview.endswith("…"):
        raw = await s.peer.call(0x49, struct.pack("!BI", public, ident))
        if raw:
            return raw.decode("utf-8")
    return preview


async def read_wanted_page(s, area="all", mine=False, before=0):
    wire = struct.pack("!IBB", before, 0 if area == "all" else AREAS.index(area), mine)
    result = page(await s.peer.call(0x71, wire), POST_RECORD, wanted_record, "posts")
    for row in result["posts"]:
        if row.get("condition"):
            row["condition"] = await expanded_description(s, row["id"], row["condition"], public=True)
    return result


def install_wanted_routes(app, S, mutate, check_uploads):
    @app.get("/api/wanted")
    async def list_wanted(
        s: S,
        area: Literal["all", "macau", "zhuhai", "macau_campus", "macau_offcampus"] = "all",
        mine: bool = False,
        before: Cursor = 0,
    ):
        return await read_wanted_page(s, area, mine, before)

    @app.get("/api/wanted/{wid}")
    async def wanted_detail(wid: ID, s: S):
        raw = await s.peer.call(0x72, struct.pack("!I", wid))
        if len(raw) != POST_RECORD.size:
            raise MarketError(503, "求购帖子格式错误")
        row = wanted_record(*POST_RECORD.unpack(raw))
        if row.get("condition"):
            row["condition"] = await expanded_description(s, wid, row["condition"], public=True)
        return row

    @app.get("/api/wanted/{wid}/responses")
    async def list_responses(wid: ID, s: S, before: Cursor = 0):
        raw = await s.peer.call(0x74, struct.pack("!II", wid, before))
        return page(raw, RESPONSE_RECORD, response_record, "responses")

    @app.get("/api/wanted-operations")
    async def wanted_operation_by_key(
        key: Annotated[str, Query(min_length=1, max_length=80)], s: S
    ):
        return receipt(await s.peer.call(0x77, nonce(key)))

    @app.get("/api/wanted-operations/{key:path}")
    async def wanted_operation(
        key: Annotated[str, Path(min_length=1, max_length=80)], s: S
    ):
        return receipt(await s.peer.call(0x77, nonce(key)))

    @app.post("/api/wanted")
    async def publish(data: WantedInput, request: Request, s: S):
        async def run():
            wire = (
                nonce(request.headers["x-operation-id"])
                + struct.pack("!I", data.rule_id)
                + field(data.title, 64, False)
                + field(data.condition or "", 64)
                + bytes([AREAS.index(data.area)])
                + (data.deadline.encode("ascii") if data.deadline else bytes(10))
                + struct.pack("!I", data.budget_cents or 0)
            )
            return await write_receipt(s.peer, 0x70, wire)

        return await mutate(request, s, run)

    @app.get("/api/wanted/{wid}/notes")
    async def notes(wid: ID, s: S, after: Cursor = 0):
        raw = await s.peer.call(0x4c, struct.pack("!II", wid, after))
        result = page(raw, struct.Struct("!III256s"), lambda rid, sender, item, msg: {
            "id": rid, "mine": sender == s.peer.user_id, "item_id": item, "message": text(msg)
        }, "notes")
        return {"notes": result["notes"], "next_after": result["next_before"]}

    @app.post("/api/wanted/{wid}/notes")
    async def add_note(wid: ID, data: Note, request: Request, s: S):
        async def run():
            key = nonce(request.headers["x-operation-id"])
            body = struct.pack("!II", wid, data.item_id) + field(data.message.strip(), 256, False)
            return await write_receipt(s.peer, 0x4b, key + body)
        return await mutate(request, s, run)

    @app.post("/api/wanted/{wid}/responses")
    async def respond(wid: ID, data: ExistingItem | NewItem, request: Request, s: S):
        async def run():
            key = nonce(request.headers["x-operation-id"])
            if isinstance(data, ExistingItem):
                body = struct.pack("!II", wid, data.item_id)
            else:
                item = data.item
                if not item.city or not item.images:
                    raise HTTPException(422, "补拍商品需要所在地和至少一张照片")
                await check_uploads(s, item, 0x77, key)
                body = (
                    struct.pack("!IIB", wid, 0, ITEM_CITIES.index(item.city))
                    + item.campus_body()
                )
            return await write_receipt(s.peer, 0x73, key + body)

        return await mutate(request, s, run)

    @app.post("/api/wanted/{wid}/responses/{rid}/chat")
    async def choose_chat(wid: ID, rid: ID, data: Empty, request: Request, s: S):
        async def run():
            wire = nonce(request.headers["x-operation-id"]) + struct.pack(
                "!II", wid, rid
            )
            return await write_receipt(s.peer, 0x75, wire)

        return await mutate(request, s, run)

    @app.post("/api/wanted/{wid}/close")
    async def close(wid: ID, data: Close, request: Request, s: S):
        async def run():
            wire = nonce(request.headers["x-operation-id"]) + struct.pack(
                "!IB", wid, STATUSES.index(data.status)
            )
            return await write_receipt(s.peer, 0x76, wire)

        return await mutate(request, s, run)
