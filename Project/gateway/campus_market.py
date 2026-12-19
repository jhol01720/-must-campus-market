"""City catalog, publication receipts, frozen order terms and after-sale operations."""

import asyncio
import hashlib
import json
import struct
from typing import Annotated, Literal
from fastapi import Depends, HTTPException, Query, Request

from .contacts import install_contact_routes, decode_promise
from .wanted import Empty, ID, install_wanted_routes, read_wanted_page
from .wishes import install_wish_routes, read_wish_book
from .meetings import install_meeting_routes
from .move_out import day_filter, frozen_pickup, install_move_routes, item_schedule
from .media_business import install_business_routes, report_versions
from .models import EditItem, ITEM_CATEGORIES, ITEM_CITIES, CaseAction, ItemCategory, ItemCity, Post
from .protocol import MarketError, field, item, text



class ResalePost(Post):
    in_possession: Literal[True]

def install_market_routes(
    app, session_dependency, session_type, mutate, media, campus, desk, checks
):
    S = Annotated[session_type, Depends(session_dependency)]

    async def check_uploads(s, data, receipt_command, key):
        images = data.images
        try:
            if campus and not images:
                raise ValueError("每件商品至少添加一份图片或视频")
            media.owned(images, s.peer.user_id)
            if campus:
                await checks.require_actual(images, data.declarations)
        except (ValueError, PermissionError) as media_error:
            if not campus:
                raise
            # Committed requests remain replayable if their display files disappear.
            # The write command verifies the original payload against the receipt.
            try:
                await s.peer.call(receipt_command, key)
            except MarketError as lookup:
                if lookup.code == 2001:
                    raise media_error
                raise

    if campus:
        install_contact_routes(app, S, mutate)
        install_business_routes(app, S, mutate, media, checks)
        install_move_routes(app, S, mutate, check_uploads, desk.database)
        install_wish_routes(app, S, mutate)
        install_wanted_routes(app, S, mutate, check_uploads)
        install_meeting_routes(app, S, mutate)

        @app.post("/api/items/{iid}/unlist")
        async def unlist(iid: ID, data: Empty, request: Request, s: S):
            async def run():
                wire = struct.pack("!I", iid)
                raw = await s.peer.call(0x48, wire)
                if raw != wire + bytes([4]):
                    raise MarketError(503, "商品下架回执格式错误")
                return {"item_id": iid, "state": 4}

            return await mutate(request, s, run)

    def category_fields(code):
        if code >= len(ITEM_CATEGORIES):
            raise MarketError(503, "服务返回了无效的商品品类")
        return {"category": ITEM_CATEGORIES[code]} if code else {}

    def location_item(raw):
        if len(raw) != 437 or raw[0] >= len(ITEM_CITIES):
            raise MarketError(503, "服务返回了无效的商品地点")
        return {**item(raw[1:]), "city": ITEM_CITIES[raw[0]]}

    async def current_item(s, iid, *, editing=False):
        raw = await s.peer.call(0x65, struct.pack("!IB", iid, 1) + (b"\x01" if campus else b"") + (b"\x01" if editing else b""))
        if len(raw) != (448 if editing else 443 if campus else 442) or raw[441] > 1:
            raise MarketError(503, "商品详情格式错误")
        detail = location_item(raw[:437])
        if editing:
            if detail["seller_id"] != s.peer.user_id:
                raise HTTPException(403, "只能编辑自己发布的商品")
            if detail["state"] != 1:
                raise HTTPException(409, "商品已预留、下架或售出，无法编辑")
            detail["version"] = struct.unpack_from("!I", raw, 443)[0]
            detail["is_resale"] = bool(raw[447])
        if campus:
            detail.update(category_fields(raw[442]))
            schedule = await item_schedule(s.peer, iid)
            if schedule:
                detail["move_out"] = schedule
        detail["active_offer_id"] = struct.unpack_from("!I", raw, 437)[0] or None
        if detail["seller_id"] == s.peer.user_id:
            detail["manually_unlisted"] = bool(raw[441])
        return detail

    if campus:
        async def resale_receipt(s, command, wire):
            raw = await s.peer.call(command, wire)
            if len(raw) != 4:
                raise MarketError(503, "转卖回执格式错误")
            iid = struct.unpack("!I", raw)[0]
            return {"item_id": iid, "item": await current_item(s, iid) if iid else None}

        @app.get("/api/trades/{tid}/resale")
        async def resale_status(tid: ID, s: S):
            try:
                return await resale_receipt(s, 0xB4, struct.pack("!I", tid))
            except MarketError as error:
                if error.code == 2002:
                    return {"eligible": False, "item_id": 0, "item": None}
                raise

        @app.post("/api/trades/{tid}/resale")
        async def resale_post(tid: ID, data: ResalePost, request: Request, s: S):
            async def run():
                source = struct.pack("!I", tid)
                status = await resale_receipt(s, 0xB4, source)
                if status["item_id"]:
                    return status
                declaration, end, condition = data.description.partition("】")
                if not data.city or not condition.strip():
                    raise HTTPException(422, "请填写当前使用情况与所在地")
                if not end or declaration not in (
                    "【瑕疵声明：有已知瑕疵", "【瑕疵声明：卖家确认无已知瑕疵",
                ):
                    raise HTTPException(422, "请确认当前瑕疵并填写具体情况")
                if not data.images or "actual" not in (data.declarations or {}).values():
                    raise HTTPException(422, "请添加本次实拍照片或视频")
                try:
                    media.owned(data.images, s.peer.user_id)
                    await checks.require_actual(data.images, data.declarations)
                except (ValueError, PermissionError):
                    # A concurrent request may already have attached this exact upload.
                    status = await resale_receipt(s, 0xB4, source)
                    if status["item_id"]:
                        return status
                    raise
                body = data.campus_body()
                return await resale_receipt(s, 0xB5, source + bytes([1, ITEM_CITIES.index(data.city), ITEM_CATEGORIES.index(data.category)]) + body)

            return await mutate(request, s, run)

        @app.post("/api/trades/{tid}/resale/return")
        async def resale_return(tid: ID, data: Empty, request: Request, s: S):
            async def run():
                await s.peer.call(0xB6, struct.pack("!I", tid))
                return {"eligible": False, "item_id": 0, "item": None}

            return await mutate(request, s, run)

        @app.post("/api/trades/{tid}/resale/restore")
        async def resale_restore(tid: ID, data: Empty, request: Request, s: S):
            async def run():
                return await resale_receipt(s, 0xB7, struct.pack("!I", tid))

            return await mutate(request, s, run)

    async def linked_items(s, records):
        ids = dict.fromkeys(record["item_id"] for record in records)
        return [await current_item(s, iid) for iid in ids]

    if campus:
        @app.get("/api/home-summary")
        async def home_summary(s: S):
            incoming = await s.peer.records("offers", 0)
            outgoing = await s.peer.records("offers", 1)
            active = [o for o in incoming + outgoing if o["state"] in (1, 5)]
            handover = None
            if active:
                offer = max(active, key=lambda o: o["offer_id"])
                handover = {"id": offer["offer_id"], "item": await current_item(s, offer["item_id"]),
                            "price_cents": offer["price_cents"]}
            seeking = sum(not card["done"] for card in await read_wish_book(s))
            public = await read_wanted_page(s)
            return {"handover": handover, "seeking": seeking,
                    "posts": [p for p in public["posts"] if p["status"] == "open"]}

    @app.get("/api/catalog")
    async def catalog(
        s: S,
        city: Literal["all"] | ItemCity = "all",
        scope: Literal["available", "mine", "public"] = "public",
        before: int = Query(0, ge=0, le=0xFFFFFFFF),
        limit: int = Query(8, ge=1, le=8),
        q: str = "",
        include_unpriced: bool = False,
        max_price: int = Query(0, ge=0, le=9999999),
        pickup_date: str | None = None,
        category: ItemCategory | None = None,
    ):
        code = 0 if city == "all" else ITEM_CITIES.index(city)
        scope_code = {"available": 0, "mine": 1, "public": 2}[scope]
        payload = struct.pack(
            "!IBBBBI", before, code, scope_code, limit, include_unpriced, max_price
        )
        payload += field(" ".join(q.split()), 256)
        if campus:
            payload += day_filter(pickup_date) + bytes([ITEM_CATEGORIES.index(category)])
        elif category:
            raise HTTPException(422, "校园模式才支持品类筛选")
        raw = await s.peer.call(0x62, payload)
        if len(raw) < 8:
            raise MarketError(503, "商品列表不完整")
        cursor, count, batch_mask = struct.unpack("!IHH", raw[:8])
        row_size = 438 if campus else 437
        if count > limit or batch_mask >> count or len(raw) != 12 + count * row_size:
            raise MarketError(503, "商品列表格式错误")
        items = []
        for i in range(8, len(raw)-4, row_size):
            row = location_item(raw[i:i+437])
            if campus:
                row.update(category_fields(raw[i+437]))
            items.append(row)
        for i, row in enumerate(items):
            if batch_mask & (1 << i):
                row["move_out"] = await item_schedule(s.peer, row["item_id"])
        # Keep the native cursor, which is ordered by ID, even after ranking this page.
        if q.strip():
            terms = q.lower().split()
            items.sort(key=lambda row: not all(word in (row["title"]+" "+row["description"]).lower() for word in terms))
        return {
            "items": items,
            "next_before": cursor,
            "notice_count": struct.unpack("!I", raw[-4:])[0],
        }

    if campus:
        @app.post("/api/items/{iid}/edit")
        async def edit_item(iid: ID, data: EditItem, request: Request, s: S):
            async def run():
                if not data.city or not data.declarations:
                    raise HTTPException(422, "请选择所在地，并为每张照片或视频选择来源")
                media.owned(data.images, s.peer.user_id)
                await checks.require_actual(data.images, data.declarations)
                wire = struct.pack("!IIBB", iid, data.version, ITEM_CITIES.index(data.city),
                                   ITEM_CATEGORIES.index(data.category)) + data.campus_body()
                try:
                    result = await s.peer.call(0xB8, wire)
                except MarketError as error:
                    message = {2005:"商品刚被修改，请返回后重新打开",
                               2002:"商品状态已改变或取件地区由出清批次决定，请重新核对",
                               1001:"请核对照片来源，转卖商品须保留当前实拍"}.get(error.code)
                    if message:
                        raise HTTPException(409, message) from error
                    raise
                return {**item(result), "city":data.city, "images":data.images, "category":data.category}
            return await mutate(request, s, run)

    @app.get("/api/items/{iid}")
    async def item_detail(iid: int, s: S, editing: bool = False):
        if not 0 < iid <= 0xFFFFFFFF:
            raise HTTPException(422, "无效商品编号")
        detail = await current_item(s, iid, editing=editing and campus)
        if campus:
            refs = detail.get("images", [])
            declarations = {}
            for ref in refs:
                try:
                    current = await report_versions(s.peer, ref)
                except MarketError as error:
                    if error.code in (2001, 2004):
                        continue
                    raise
                if current["declaration"]:
                    declarations[ref] = current["declaration"]
            if declarations:
                detail["declarations"] = declarations
        return detail

    @app.get("/api/exchanges")
    async def exchanges(s: S):
        incoming = await s.peer.records("offers", 0)
        outgoing = await s.peer.records("offers", 1)
        trades = await s.peer.records("trades")
        return {
            "incoming": incoming,
            "outgoing": outgoing,
            "trades": trades,
            "items": await linked_items(s, incoming + outgoing + trades),
            "notice_count": struct.unpack("!I", await s.peer.call(0x68))[0],
        }

    @app.get("/api/inbox")
    async def inbox(s: S):
        wishes = await s.peer.records("wishes")
        notices = await s.peer.records("notices", include_closed=True)
        return {
            "wishes": wishes,
            "notices": notices,
            "items": await linked_items(s, notices),
        }

    @app.get("/api/trades/{tid}/terms")
    async def order_terms(tid: int, s: S):
        if not 0 < tid <= 0xFFFFFFFF:
            raise HTTPException(422, "无效订单编号")
        raw = await s.peer.call(0x64, struct.pack("!I", tid))
        if len(raw) != 445:
            raise MarketError(503, "成交记录格式错误")
        thread, price = struct.unpack("!II", raw[437:])
        result = {
            "item": location_item(raw[:437]),
            "conversation_id": thread,
            "price_cents": price,
        }
        if campus:
            frozen = json.loads(await s.peer.call(0x89,struct.pack("!I",tid)))
            checks = {row["ref"]: row for row in frozen}
            result["media_checks"] = [checks[ref] for ref in result["item"]["images"] if ref in checks]
            agreement = decode_promise(await s.peer.call(0xA4, struct.pack("!I",tid)))
            if agreement is not None:
                # Completion belongs to the handoff timeline; this comparison stays immutable.
                agreement.pop("completed_at")
                result["agreement"] = agreement
            pickup = await frozen_pickup(s.peer, tid)
            if pickup:
                result["pickup"] = pickup
        return result

    def case_result(raw, tid):
        if len(raw) != 272 or raw[0] > 5:
            raise MarketError(503, "售后记录格式错误")
        version, requester, actor = struct.unpack_from("!III", raw, 4)
        return {
            "state": ("none", "open", "proposed", "agreed", "resolved", "review")[
                raw[0]
            ],
            "confirmations": raw[1],
            "version": version,
            "requester_id": requester,
            "actor_id": actor,
            "note": text(raw[16:]),
            **({"return_route": "arrange_return" if raw[2]==1 else "negotiate",
                "return_request_id": tid} if raw[2] in (1,2) else {}),
        }

    @app.get("/api/trades/{tid}/after-sale")
    async def after_sale(tid: int, s: S):
        if not 0 < tid <= 0xFFFFFFFF:
            raise HTTPException(422, "无效订单编号")
        case = case_result(await s.peer.call(0x66, struct.pack("!I", tid)), tid)
        if campus:
            agreement = decode_promise(await s.peer.call(0xA4, struct.pack("!I", tid)))
            if agreement and agreement["return_24h"] and agreement["completed_at"] is not None:
                case["return_deadline"] = agreement["completed_at"] + 86400
        if case["state"] == "review":
            case["decision"] = await asyncio.to_thread(
                desk.decision, tid, case["version"]
            )
        return case

    @app.post("/api/trades/{tid}/after-sale")
    async def case_action(tid: int, data: CaseAction, request: Request, s: S):
        if not 0 < tid <= 0xFFFFFFFF:
            raise HTTPException(422, "无效订单编号")

        async def run():
            action = ("open", "propose", "agree", "resolve", "escalate", "return").index(
                data.action
            ) + 1
            nonce = hashlib.sha256(request.headers["x-operation-id"].encode()).digest()[
                :16
            ]
            wire = (
                struct.pack("!IIB", tid, data.version, action)
                + nonce
                + field(data.note.strip(), 256)
            )
            return case_result(await s.peer.call(0x67, wire), tid)

        return await mutate(request, s, run)

    @app.get("/api/publications/{key}")
    async def publication(key: str, s: S):
        if not 0 < len(key) <= 80:
            raise HTTPException(422, "无效操作编号")
        nonce = hashlib.sha256(key.encode()).digest()[:16]
        raw = await s.peer.call(0x63, nonce + (b"\x01" if campus else b""))
        if len(raw) != (438 if campus else 437):
            raise MarketError(503, "发布回执格式错误")
        result = location_item(raw[:437])
        if campus:
            result.update(category_fields(raw[437]))
        return result

    @app.post("/api/items")
    async def post(data: Post, request: Request, s: S):
        async def run():
            key = hashlib.sha256(request.headers["x-operation-id"].encode()).digest()[:16]
            await check_uploads(s, data, 0x63, key)
            body = data.campus_body() if campus else data.wire_body()
            if campus:
                if not data.city:
                    raise HTTPException(422, "请选择物品所在地")
                code = ITEM_CATEGORIES.index(data.category)
                if code:
                    body += bytes([code]) + bytes(7)
                published = item(
                    await s.peer.call(
                        0x61, key + bytes([ITEM_CITIES.index(data.city)]) + body
                    )
                )
                return {**published, "city": data.city, "images": data.images, **category_fields(code)}
            if data.category:
                raise HTTPException(422, "校园模式才支持发布品类")
            return item(await s.peer.call(0x31, body))

        return await mutate(request, s, run)
