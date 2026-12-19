"""Translate local Macau pickup times and the campus batch protocol."""

import asyncio
from contextlib import closing
import sqlite3
import re
import struct
from datetime import date, datetime, timedelta, timezone
from typing import Annotated, Literal

from fastapi import HTTPException, Path, Query, Request
from pydantic import Field, ValidationError

from .models import ITEM_CITIES, Input, Post, TermsVersion
from .protocol import MarketError
from .provenance import SourceConflict
from .wanted import ID, nonce

MACAU = timezone(timedelta(hours=8))
UINT32_MAX = 0xFFFFFFFF
Number = Annotated[int, Field(gt=0, le=UINT32_MAX)]
Scene = Literal["zhuhai", "macau_offcampus", "macau_campus"]
HEADER = struct.Struct("!BIIIB")
PAIR = struct.Struct("!II")


def local_minute(epoch):
    value = datetime.fromtimestamp(epoch, MACAU)
    return value.replace(tzinfo=None).isoformat(
        timespec="seconds" if value.second else "minutes"
    )


def timestamp(value):
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}", value):
        raise ValueError("请填写澳门当地日期和时间")
    seconds = int(datetime.fromisoformat(value).replace(tzinfo=MACAU).timestamp())
    if not 0 < seconds <= UINT32_MAX:
        raise ValueError("取件日期超出范围")
    return seconds


def day_filter(value):
    if value is None:
        return PAIR.pack(0, 0)
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
        raise ValueError("请选择有效的可取日期")
    start = timestamp(date.fromisoformat(value).isoformat() + "T00:00")
    if start + 86400 > UINT32_MAX:
        raise ValueError("可取日期超出范围")
    return PAIR.pack(start, start + 86400)


class Window(Input):
    start: str
    end: str

    def bounds(self):
        start, end = timestamp(self.start), timestamp(self.end)
        if end <= start:
            raise ValueError("时段结束时间须晚于开始时间")
        return start, end


class Schedule(Input):
    deadline: str
    windows: list[Window] = Field(min_length=1, max_length=8)

    def wire_schedule(self):
        deadline = timestamp(self.deadline)
        windows = [w.bounds() for w in self.windows]
        if any(end > deadline for _, end in windows):
            raise ValueError("开放时段须在最晚取件时间内")
        return struct.pack("!IB", deadline, len(windows)) + b"".join(
            PAIR.pack(*w) for w in windows
        )


class Batch(Schedule):
    scene: Scene
    items: list[dict] = Field(min_length=1, max_length=8)


class Renewal(Schedule):
    item_ids: list[Number] = Field(min_length=1, max_length=8)


class Consent(TermsVersion):
    batch_id: Number
    listed: bool = False


class Pickup(Window):
    batch_id: Number
    version: int = Field(ge=0, le=UINT32_MAX)


def windows_from_wire(raw, count):
    if count > 8 or len(raw) != count * PAIR.size:
        raise MarketError(503, "服务返回了无效的取件时段")
    return [
        dict(start=local_minute(a), end=local_minute(b))
        for a, b in PAIR.iter_unpack(raw)
    ]


async def item_schedule(peer, iid):
    raw = await peer.call(0x7A, struct.pack("!I", iid))
    if raw == bytes(4):
        return None
    if len(raw) < 14:
        raise MarketError(503, "商品的取件信息不完整")
    batch, scene, deadline, now, count = struct.unpack_from("!IBIIB", raw)
    if scene not in (2, 3, 4):
        raise MarketError(503, "出清区域无效")
    return dict(
        batch_id=batch,
        scene=ITEM_CITIES[scene],
        as_of=local_minute(now),
        deadline=local_minute(deadline),
        expired=now >= deadline,
        windows=windows_from_wire(raw[14:], count),
    )


async def frozen_pickup(peer, tid):
    raw = await peer.call(0x81, struct.pack("!I", tid))
    if raw == bytes(5):
        return None
    if len(raw) < 5:
        raise MarketError(503, "订单的取件信息不完整")
    batch, count = struct.unpack_from("!IB", raw)
    windows = windows_from_wire(raw[5:], count)
    if not batch or not windows:
        raise MarketError(503, "订单缺少可取时段")
    return dict(batch_id=batch, **windows[0], windows=windows)


def receipt(raw):
    if len(raw) < HEADER.size:
        raise MarketError(503, "出清操作回执不完整")
    kind, batch, offer, trade, count = HEADER.unpack_from(raw)
    if (
        kind not in (0x78, 0x79, 0x7C, 0x7D)
        or count > 8
        or len(raw) != HEADER.size + count * 4
    ):
        raise MarketError(503, "出清操作回执格式错误")
    return dict(
        batch_id=batch,
        offer_id=offer,
        trade_id=trade,
        item_ids=[i for (i,) in struct.iter_unpack("!I", raw[HEADER.size :])],
    )


async def write(peer, kind, payload, items=()):
    try:
        return receipt(await peer.call(kind, payload))
    except MarketError as error:
        row = re.fullmatch(r"item ([1-8]): (\w+)", error.message)
        if row and int(row[1]) <= len(items):
            i = int(row[1])
            names = {
                "title": "名称",
                "description": "描述",
                "pricing": "价格",
                "images": "图片",
                "city": "所在地",
                "body": "商品内容",
                "capacity": "发布数量",
            }
            raise HTTPException(
                422,
                f"第 {i} 件「{items[i - 1].title}」请核对{names.get(row[2], '商品内容')}",
            ) from error
        details = {
            1001: "请核对出清内容、时段和截止时间",
            2002: "当前状态或取件时段不允许此操作，请刷新",
            2003: "该件已被预留、售出或下架",
            2005: "报价、批次或操作内容已更新，请核对后重试",
        }
        if error.code in details:
            raise MarketError(
                error.code, details[error.code], error.uncertain
            ) from error
        raise


def owner_batches(database, owner):
    with closing(sqlite3.connect(database.as_uri()+"?mode=ro", uri=True)) as db:
        db.execute("BEGIN")
        batches = {bid: dict(id=bid, scene=ITEM_CITIES[scene], deadline=local_minute(deadline), windows=[], items=[])
                   for bid, scene, deadline in db.execute("SELECT id,scene,deadline FROM move_batch WHERE owner=? ORDER BY id DESC", (owner,))}
        for bid,start,end in db.execute("SELECT w.batch,w.start,w.end FROM move_window w JOIN move_batch b ON b.id=w.batch WHERE b.owner=? ORDER BY w.start", (owner,)):
            batches[bid]["windows"].append(dict(start=local_minute(start),end=local_minute(end)))
        for bid,iid,title,state,current in db.execute(
            "SELECT m.batch,c.id,c.title,c.state,mc.batch=m.batch FROM move_member m JOIN move_batch b ON b.id=m.batch "
            "JOIN catalog c ON c.id=m.item LEFT JOIN move_current mc ON mc.item=m.item WHERE b.owner=? ORDER BY c.id", (owner,)):
            batches[bid]["items"].append(dict(id=iid,title=title,state=state,current=bool(current)))
        return list(batches.values())


def install_move_routes(app, S, mutate, check_uploads, database):
    @app.get("/api/move-batches")
    async def batches(s: S):
        return {"batches": await asyncio.to_thread(owner_batches, database, s.peer.user_id)}

    @app.post("/api/move-batches")
    async def publish(data: Batch, request: Request, s: S):
        body = (
            bytes([ITEM_CITIES.index(data.scene)])
            + data.wire_schedule()
            + bytes([len(data.items)])
        )
        items = []
        for i, entry in enumerate(data.items, 1):
            try:
                item = Post.model_validate(entry)
                raw = item.campus_body()
            except (ValidationError, ValueError) as error:
                raise HTTPException(
                    422, f"第 {i} 件「{entry.get('title', '')}」：{error}"
                ) from error
            items.append(item)
            body += (
                struct.pack("!BH", ITEM_CITIES.index(item.city or data.scene), len(raw))
                + raw
            )

        async def run():
            key = nonce(request.headers["x-operation-id"])
            for i, item in enumerate(items, 1):
                try:
                    await check_uploads(s, item, 0x7B, key)
                except SourceConflict as error:
                    raise HTTPException(422, f"第 {i} 件「{item.title}」{error}") from error
                except (ValueError, PermissionError) as error:
                    raise HTTPException(
                        422, f"第 {i} 件「{item.title}」的图片不可用"
                    ) from error
            return await write(s.peer, 0x78, key + body, items)

        return await mutate(request, s, run)

    @app.post("/api/move-batches/{bid}/renew")
    async def renew(bid: ID, data: Renewal, request: Request, s: S):
        if len(set(data.item_ids)) != len(data.item_ids):
            raise ValueError("请去除重复选择的物品")
        wire = (
            struct.pack("!I", bid) + data.wire_schedule() + bytes([len(data.item_ids)])
        )
        wire += b"".join(struct.pack("!I", i) for i in data.item_ids)

        async def run():
            return await write(
                s.peer, 0x79, nonce(request.headers["x-operation-id"]) + wire
            )

        return await mutate(request, s, run)

    @app.get("/api/move-operations/{key:path}")
    async def operation(key: Annotated[str, Path(min_length=1, max_length=80)], s: S):
        return receipt(await s.peer.call(0x7B, nonce(key)))

    @app.get("/api/move-operations")
    async def operation_query(
        key: Annotated[str, Query(min_length=1, max_length=80)], s: S
    ):
        return receipt(await s.peer.call(0x7B, nonce(key)))

    @app.get("/api/move-reminders")
    async def reminders(s: S):
        raw = await s.peer.call(0x7E)
        if len(raw) % 4:
            raise MarketError(503, "到期提醒格式错误")
        return {"batch_ids": [i for (i,) in struct.iter_unpack("!I", raw)]}

    @app.get("/api/offers/{oid}/pickup")
    async def get_pickup(oid: ID, s: S):
        raw = await s.peer.call(0x80, struct.pack("!I", oid))
        if len(raw) != 16:
            raise MarketError(503, "私有取件时段格式错误")
        batch, start, end, version = struct.unpack("!IIII", raw)
        return dict(
            batch_id=batch,
            start=local_minute(start) if start else None,
            end=local_minute(end) if end else None,
            version=version,
        )

    @app.post("/api/offers/{oid}/pickup")
    async def save_pickup(oid: ID, data: Pickup, request: Request, s: S):
        start, end = data.bounds()

        async def run():
            return await write(
                s.peer,
                0x7D,
                nonce(request.headers["x-operation-id"])
                + struct.pack("!5I", oid, data.batch_id, data.version, start, end),
            )

        return await mutate(request, s, run)

    @app.post("/api/offers/{oid}/move-agree")
    async def agree(oid: ID, data: Consent, request: Request, s: S):
        async def run():
            return await write(
                s.peer,
                0x7C,
                nonce(request.headers["x-operation-id"])
                + struct.pack("!3IB", oid, data.batch_id, data.version, data.listed),
            )

        return await mutate(request, s, run)
