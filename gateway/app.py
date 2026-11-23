"""Local classroom gateway; run one worker so each web session owns one C peer."""

import asyncio
import hashlib
import logging
import os
import secrets
import struct
import time
from collections import OrderedDict
from contextlib import asynccontextmanager
from dataclasses import dataclass, field as dcfield
from pathlib import Path
from typing import Annotated
from fastapi import (
    Depends,
    FastAPI,
    HTTPException,
    Request,
    Response,
    WebSocket,
    WebSocketDisconnect,
)
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field, field_validator
from starlette.middleware.trustedhost import TrustedHostMiddleware
from .protocol import Peer, MarketError, field, item, offer, trade, wish, notice, text
from .media import MediaStore, MAX_BYTES
from .vision import Vision

ROOT = Path(__file__).resolve().parents[1]
COOKIE = "mcm_session"


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class Login(Input):
    username: str = Field(pattern=r"^[A-Za-z0-9_-]{1,15}$")
    password: str = Field(pattern=r"^[!-~]{1,31}$")


class Registration(Login):
    password: str = Field(pattern=r"^[!-~]{8,31}$")


class Refs(Input):
    images: list[str] = Field(default_factory=list, max_length=3)


class Post(Refs):
    title: str
    description: str = ""
    price_cents: int = Field(ge=1, le=9999999)

    @field_validator("title")
    @classmethod
    def check_title(cls, v):
        field(v, 64, False)
        return v

    @field_validator("description")
    @classmethod
    def check_desc(cls, v):
        field(v, 256)
        return v


class MessageText(Input):
    text: str


class Price(Input):
    price_cents: int = Field(ge=1, le=9999999)


class TermsVersion(Input):
    version: int = Field(default=0, ge=0, le=0xFFFFFFFF)


class RevisedPrice(Price):
    version: int = Field(ge=0, le=0xFFFFFFFF)


class WishInput(Input):
    keywords: str
    max_price: int = Field(default=0, ge=0, le=9999999)

    @field_validator("keywords")
    @classmethod
    def check_words(cls, v):
        v = " ".join(v.split())
        field(v, 64, False)
        return v


class Enable(Input):
    enabled: bool


class Identify(Refs):
    draft_id: str = Field(min_length=1, max_length=64)
    version: int = Field(ge=0)


@dataclass
class Session:
    peer: Peer
    username: str
    last: float = dcfield(default_factory=time.monotonic)
    operations: OrderedDict = dcfield(default_factory=OrderedDict)
    jobs: dict = dcfield(default_factory=dict)

    async def mutate(self, key, payload, fn):
        if not key or len(key) > 80:
            raise HTTPException(400, "缺少操作编号")
        fingerprint = hashlib.sha256(payload).hexdigest()
        if key in self.operations:
            digest, task = self.operations[key]
            if digest != fingerprint:
                raise HTTPException(409, "操作编号已被其他请求使用")
        else:
            if sum(not t.done() for _, t in self.operations.values()) >= 16:
                raise HTTPException(429, "请等待当前操作完成")
            while len(self.operations) >= 128:
                old = next(
                    (k for k, (_, t) in self.operations.items() if t.done()), None
                )
                if old is None:
                    raise HTTPException(429, "操作队列已满")
                self.operations.pop(old)
            task = asyncio.create_task(fn())
            task.add_done_callback(
                lambda t: t.exception() if not t.cancelled() else None
            )
            self.operations[key] = (fingerprint, task)
        return await asyncio.shield(task)

    async def close(self):
        tasks = [t for _, t in self.operations.values()] + [
            j["task"] for j in self.jobs.values()
        ]
        for task in tasks:
            if not task.done():
                task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        await self.peer.close()


def create_app(*, host=None, port=None, media_root=None, vision=None):
    sessions = {}
    media = MediaStore(
        media_root or os.getenv("MCM_MEDIA_DIR", str(ROOT / "data/runtime/web/media"))
    )
    model = vision or Vision()
    c_host = host or os.getenv("MCM_C_HOST", "127.0.0.1")
    c_port = port or int(os.getenv("MCM_C_PORT", "24030"))
    origins = set(
        os.getenv(
            "MCM_ALLOWED_ORIGINS",
            "http://127.0.0.1:8000,http://localhost:8000,http://127.0.0.1:5173,http://localhost:5173",
        ).split(",")
    )

    async def reap():
        while True:
            await asyncio.sleep(30)
            expired = [
                token
                for token, s in sessions.items()
                if time.monotonic() - s.last > 1800 or s.peer.closed
            ]
            for token in expired:
                s = sessions.pop(token, None)
                if s:
                    await s.close()

    @asynccontextmanager
    async def lifespan(app):
        cleaner = asyncio.create_task(reap())
        yield
        cleaner.cancel()
        await asyncio.gather(cleaner, return_exceptions=True)
        await asyncio.gather(
            *(s.close() for s in sessions.values()), return_exceptions=True
        )
        if hasattr(model, "close"):
            await model.close()

    app = FastAPI(title="MUST Campus Market Gateway", lifespan=lifespan)
    app.state.sessions = sessions
    app.state.media = media
    app.state.vision = model
    app.add_middleware(
        TrustedHostMiddleware, allowed_hosts=["localhost", "127.0.0.1", "testserver"]
    )

    @app.middleware("http")
    async def boundaries(request, call_next):
        if request.url.path.startswith("/api/"):
            origin = request.headers.get("origin")
            if origin and origin not in origins:
                return JSONResponse({"detail": "来源未授权"}, 403)
            if request.method not in ("GET", "HEAD", "OPTIONS"):
                if request.headers.get("x-mcm-client") != "web":
                    return JSONResponse({"detail": "请求缺少客户端标识"}, 403)
                limit = (
                    MAX_BYTES + 100_000 if request.url.path == "/api/images" else 16_384
                )
                body = bytearray()
                async for chunk in request.stream():
                    body.extend(chunk)
                    if len(body) > limit:
                        return JSONResponse({"detail": "请求体超过大小限制"}, 413)
                request._body = bytes(body)
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        if request.url.path.startswith("/api/"):
            response.headers["Cache-Control"] = "no-store"
        return response

    @app.exception_handler(MarketError)
    async def market_error(request, error):
        status = (
            401
            if error.code == 1002
            else 403
            if error.code == 2004
            else 404
            if error.code == 2001
            else 503
            if error.code == 503
            else 429
            if error.code == 429
            else 409
        )
        return JSONResponse(
            {"detail": error.message, "code": error.code, "uncertain": error.uncertain},
            status,
        )

    @app.exception_handler(ValueError)
    async def value_error(request, error):
        return JSONResponse({"detail": str(error)}, 422)

    @app.exception_handler(PermissionError)
    async def permission_error(request, error):
        return JSONResponse({"detail": str(error)}, 403)

    async def session(request: Request):
        s = sessions.get(request.cookies.get(COOKIE))
        if not s or s.peer.closed:
            raise HTTPException(401, "请登录后继续")
        s.last = time.monotonic()
        return s

    S = Annotated[Session, Depends(session)]

    async def mutate(request, s, fn):
        payload = (
            request.method.encode() + request.url.path.encode() + await request.body()
        )
        return await s.mutate(request.headers.get("x-operation-id"), payload, fn)

    @app.get("/api/health")
    async def health():
        return {"ok": True, "vision_configured": model.enabled}

    async def authenticate(data, request, response, *, register=False):
        if request.cookies.get(COOKIE) in sessions:
            raise HTTPException(409, "请先退出当前账号")
        if len(sessions) >= 24:
            raise HTTPException(429, "在线会话已满")
        try:
            peer = await Peer.connect(c_host, c_port, data.username, data.password, register=register)
        except (OSError, TimeoutError):
            raise HTTPException(503, "暂时连接不到交易服务") from None
        token = secrets.token_urlsafe(32)
        sessions[token] = Session(peer, data.username)
        response.set_cookie(
            COOKIE,
            token,
            httponly=True,
            samesite="strict",
            secure=os.getenv("MCM_COOKIE_SECURE") == "1",
            max_age=1800,
            path="/",
        )
        return {"user_id": peer.user_id, "username": data.username}

    @app.post("/api/login")
    async def login(data: Login, request: Request, response: Response):
        return await authenticate(data, request, response)

    @app.post("/api/register", status_code=201)
    async def register(data: Registration, request: Request, response: Response):
        return await authenticate(data, request, response, register=True)

    @app.get("/api/me")
    async def me(s: S):
        return {"user_id": s.peer.user_id, "username": s.username}

    @app.post("/api/logout")
    async def logout(request: Request, response: Response):
        s = sessions.pop(request.cookies.get(COOKIE), None)
        if s:
            await s.close()
        response.delete_cookie(COOKIE, path="/")
        return {"ok": True}

    @app.get("/api/market")
    async def market(s: S):
        return {
            "items": await s.peer.records("items"),
            "incoming": await s.peer.records("offers", 0),
            "outgoing": await s.peer.records("offers", 1),
            "trades": await s.peer.records("trades"),
            "wishes": await s.peer.records("wishes"),
            "notices": await s.peer.records("notices"),
        }

    @app.post("/api/items")
    async def post(data: Post, request: Request, s: S):
        async def run():
            media.owned(data.images, s.peer.user_id)
            # Registered by authenticated upload; C verifies ownership and single association.
            body = (
                field(data.title, 64, False)
                + field(data.description, 256)
                + struct.pack("!I", data.price_cents)
            )
            body += (
                bytes([len(data.images)])
                + b"".join(field(r, 33) for r in data.images)
                + bytes(33 * (3 - len(data.images)))
            )
            return item(await s.peer.call(0x31, body))

        return await mutate(request, s, run)

    @app.post("/api/items/{iid}/offers")
    async def make_offer(iid: int, data: Price, request: Request, s: S):
        if not 0 < iid <= 0xFFFFFFFF:
            raise HTTPException(422, "无效商品编号")

        async def run():
            return offer(
                await s.peer.call(0x50, struct.pack("!II", iid, data.price_cents))
            )

        return await mutate(request, s, run)

    @app.post("/api/items/{iid}/inquiry")
    async def inquire(iid: int, request: Request, s: S):
        if not 0 < iid <= 0xFFFFFFFF:
            raise HTTPException(422, "无效商品编号")

        async def run():
            return offer(await s.peer.call(0x55, struct.pack("!I", iid)))

        return await mutate(request, s, run)

    @app.get("/api/offers/{oid}/conversation")
    async def conversation(oid: int, s: S, after: int = 0):
        if not 0 < oid <= 0xFFFFFFFF or not 0 <= after <= 0xFFFFFFFF:
            raise HTTPException(422, "无效的对话编号")
        raw = await s.peer.call(0x5A, struct.pack("!II", oid, after))
        if len(raw) < 32 or (len(raw) - 32) % 264:
            raise MarketError(503, "服务返回了无效对话")
        oid, seller, buyer, tid, price, flags, state, item_state, more, version, trade_state = struct.unpack("!5I4B2I", raw[:32])
        messages = [
            {"id": mid, "sender_id": sender, "text": text(content)}
            for mid, sender, content in struct.iter_unpack("!II256s", raw[32:])
        ]
        return dict(offer_id=oid, seller_id=seller, buyer_id=buyer, trade_id=tid,
                    version=version, trade_state=trade_state, price_cents=price, seller_agreed=bool(flags & 1), buyer_agreed=bool(flags & 2),
                    offer_state=state, item_state=item_state, more=bool(more), messages=messages)

    @app.post("/api/offers/{oid}/messages")
    async def send_message(oid: int, data: MessageText, request: Request, s: S):
        if not 0 < oid <= 0xFFFFFFFF:
            raise HTTPException(422, "无效报价编号")

        async def run():
            nonce = hashlib.sha256(request.headers["x-operation-id"].encode()).digest()[:16]
            payload = struct.pack("!I", oid) + nonce + field(data.text.strip(), 256, False)
            raw = await s.peer.call(0x53, payload)
            return {"id": struct.unpack("!I", raw)[0]}

        return await mutate(request, s, run)

    async def update_terms(oid, request, session, kind, *values):
        if not 0 < oid <= 0xFFFFFFFF:
            raise HTTPException(422, "无效对话编号")

        async def run():
            try:
                payload = struct.pack("!" + "I" * (len(values) + 1), oid, *values)
                return offer(await session.peer.call(kind, payload))
            except MarketError as error:
                if error.code == 2005:
                    raise HTTPException(409, "报价已更新，请核对新价格后再操作") from error
                raise

        return await mutate(request, session, run)

    @app.post("/api/offers/{oid}/price")
    async def revise_price(oid: int, data: RevisedPrice, request: Request, s: S):
        return await update_terms(oid, request, s, 0x56, data.version, data.price_cents)

    @app.post("/api/offers/{oid}/agree")
    async def agree_price(oid: int, request: Request, s: S, data: TermsVersion = TermsVersion()):
        return await update_terms(oid, request, s, 0x57, data.version)

    @app.post("/api/offers/{oid}/{action}")
    async def decide(oid: int, action: str, request: Request, s: S):
        if action not in ("accept", "reject") or not 0 < oid <= 0xFFFFFFFF:
            raise HTTPException(404, "操作不存在")

        async def run():
            raw = await s.peer.call(
                {"accept": 0x21, "reject": 0x22}[action], struct.pack("!I", oid)
            )
            return (trade if action == "accept" else offer)(raw)

        return await mutate(request, s, run)

    @app.post("/api/trades/{tid}/cancel")
    async def cancel_handoff(tid: int, request: Request, s: S):
        if not 0 < tid <= 0xFFFFFFFF:
            raise HTTPException(422, "无效交易编号")

        async def run():
            return trade(await s.peer.call(0x58, struct.pack("!I", tid)))

        return await mutate(request, s, run)

    @app.post("/api/trades/{tid}/relist")
    async def relist(tid: int, request: Request, s: S):
        if not 0 < tid <= 0xFFFFFFFF:
            raise HTTPException(422, "无效交易编号")

        async def run():
            result = item(await s.peer.call(0x59, struct.pack("!I", tid)))
            return {"item_id": result["item_id"], "state": result["state"]}

        return await mutate(request, s, run)

    @app.post("/api/trades/{tid}/complete")
    @app.post("/api/trades/{tid}/confirm")
    async def confirm(tid: int, request: Request, s: S):
        if not 0 < tid <= 0xFFFFFFFF:
            raise HTTPException(422, "无效交易编号")

        async def run():
            return trade(await s.peer.call(0x54, struct.pack("!I", tid)))

        return await mutate(request, s, run)

    @app.post("/api/wishes")
    async def create_wish(data: WishInput, request: Request, s: S):
        async def run():
            return wish(
                await s.peer.call(
                    0x40,
                    field(data.keywords, 64, False) + struct.pack("!I", data.max_price),
                )
            )

        return await mutate(request, s, run)

    @app.post("/api/wishes/{rid}")
    async def enable_wish(rid: int, data: Enable, request: Request, s: S):
        if not 0 < rid <= 0xFFFFFFFF:
            raise HTTPException(422, "无效心愿编号")

        async def run():
            return wish(
                await s.peer.call(0x42, struct.pack("!IB3x", rid, int(data.enabled)))
            )

        return await mutate(request, s, run)

    @app.post("/api/notices/{nid}/close")
    async def close_notice(nid: int, request: Request, s: S):
        if not 0 < nid <= 0xFFFFFFFF:
            raise HTTPException(422, "无效通知编号")

        async def run():
            return notice(await s.peer.call(0x44, struct.pack("!I", nid)))

        return await mutate(request, s, run)

    async def cleanup_media(s):
        removed = 0
        # Only this authenticated user's expired, unassociated uploads are reclaimable.
        for meta_file in media.root.glob("*.json"):
            try:
                meta = media.metadata(meta_file.stem)
                if (
                    meta["user_id"] != s.peer.user_id
                    or time.time() - meta["created"] < 86400
                ):
                    continue
                raw = await s.peer.call(0x32, field(meta_file.stem, 33))
                if struct.unpack("!II", raw)[1]:
                    continue
                await s.peer.call(0x34, field(meta_file.stem, 33))
            except MarketError as error:
                if error.code == 2002:
                    continue  # Became associated while cleanup was queued.
                if error.code != 2001:
                    raise
            except (ValueError, KeyError):
                continue
            media.remove(meta_file.stem)
            removed += 1
        return removed

    @app.post("/api/images/cleanup")
    async def cleanup_images(s: S):
        return {"removed": await cleanup_media(s)}

    @app.post("/api/images")
    async def upload(request: Request, s: S):
        await cleanup_media(s)
        async with request.form(
            max_files=1, max_fields=0, max_part_size=MAX_BYTES
        ) as form:
            photo = form.get("file")
            if not hasattr(photo, "read"):
                raise HTTPException(422, "请选择一张图片")
            raw = await photo.read(MAX_BYTES + 1)
        # One upload at a time per request; CPU decode runs away from the event loop.
        ref = await asyncio.to_thread(media.save, raw, s.peer.user_id)
        try:
            await s.peer.call(0x30, field(ref, 33))
        except BaseException:
            # Keep on ambiguous failure: registration may already have committed.
            raise
        return {"ref": ref, "url": f"/api/images/{ref}"}

    @app.get("/api/images/{ref}")
    async def get_image(ref: str, s: S):
        path = media.path(ref)
        await s.peer.call(0x32, field(ref, 33))
        if not path.is_file():
            raise HTTPException(404, "图片文件暂时缺失")
        return FileResponse(path, media_type="image/jpeg")

    @app.delete("/api/images/{ref}")
    async def remove_image(ref: str, request: Request, s: S):
        media.owned([ref], s.peer.user_id)

        async def run():
            await s.peer.call(0x34, field(ref, 33))
            media.remove(ref)
            return {"ok": True}

        return await mutate(request, s, run)

    @app.post("/api/vision")
    async def identify(data: Identify, s: S):
        if not data.images:
            raise HTTPException(422, "请先选择照片")
        media.owned(data.images, s.peer.user_id)
        for job in s.jobs.values():
            if job["draft_id"] == data.draft_id and not job["task"].done():
                job["task"].cancel()
        if sum(not j["task"].done() for j in s.jobs.values()) >= 2:
            raise HTTPException(429, "图片识别繁忙，可继续手填")
        while len(s.jobs) >= 16:
            old = next((k for k, j in s.jobs.items() if j["task"].done()), None)
            if old is None:
                raise HTTPException(429, "图片任务已满")
            s.jobs.pop(old)
        jid = secrets.token_urlsafe(16)
        job = {
            "status": "pending",
            "draft_id": data.draft_id,
            "version": data.version,
            "result": None,
            "error": None,
        }

        async def run():
            try:
                result = await model.describe([media.path(r) for r in data.images])
                job.update(status="done", result=result.model_dump())
            except asyncio.CancelledError:
                job.update(status="cancelled")
            except Exception as error:
                # API errors may include credentials/request data: never expose str(error).
                logging.getLogger(__name__).warning(
                    "Local vision failed: %s status=%s",
                    type(error).__name__,
                    getattr(error, "status_code", None),
                )
                job.update(
                    status="failed",
                    error=str(error)
                    if type(error) is ValueError and not model.enabled
                    else "本地 Qwen 暂未生成合适的草稿，可以直接手填或重试",
                )

        job["task"] = asyncio.create_task(run())
        s.jobs[jid] = job
        return {"job_id": jid, "version": data.version}

    @app.get("/api/vision/{jid}")
    async def job_status(jid: str, s: S):
        job = s.jobs.get(jid)
        if not job:
            raise HTTPException(404, "识别任务不存在")
        return {k: v for k, v in job.items() if k != "task"}

    @app.delete("/api/vision/{jid}")
    async def cancel_job(jid: str, s: S):
        job = s.jobs.get(jid)
        if job:
            job["task"].cancel()
        return {"ok": True}

    @app.websocket("/api/events")
    async def events(ws: WebSocket):
        s = sessions.get(ws.cookies.get(COOKIE))
        if not s or s.peer.closed or ws.headers.get("origin") not in origins:
            await ws.close(code=1008)
            return
        await ws.accept()
        try:
            # Hints only: browser fetches C truth. No second TCP connection or private broadcast.
            while True:
                if s.peer.closed or time.monotonic() - s.last > 1800:
                    break
                await ws.send_json({"type": "refresh"})
                await asyncio.sleep(12)
        except (WebSocketDisconnect, RuntimeError):
            pass
        finally:
            await ws.close()

    dist = ROOT / "web/dist"
    if dist.exists():
        app.mount("/", StaticFiles(directory=dist, html=True), name="web")
    return app


app = create_app()
