"""Local classroom gateway; run one worker so each web session owns one C peer."""

import asyncio
import hashlib
import logging
import os
import secrets
import sqlite3
import struct
import time
from collections import OrderedDict
from contextlib import asynccontextmanager, closing
from dataclasses import dataclass, field as dcfield
from datetime import datetime
from pathlib import Path
from typing import Annotated, Literal
from zoneinfo import ZoneInfo
from fastapi import (
    Depends,
    FastAPI,
    HTTPException,
    Request,
    Response,
    WebSocket,
    WebSocketDisconnect,
)
from fastapi.exceptions import RequestValidationError
from fastapi.exception_handlers import request_validation_exception_handler
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from .models import Nickname, PasswordLogin, ChangePassword, ResetPassword
from .models import Attachment, Challenge, Verify, Login, Registration, MessageText, Price, TermsVersion, RevisedPrice, WishInput, Enable, Identify
from .contacts import decode_contact, decode_promise
from .campus_market import install_market_routes
from .rentals import install_rental_routes
from starlette.middleware.trustedhost import TrustedHostMiddleware
from .protocol import Peer, MarketError, field, item, offer, trade, wish, notice, text
from .case_mail import CaseMailer
from .media_checks import MediaChecks, install_check_routes
from .meeting_hints import MeetingHints
from . import media_service
from .media import MediaStore, MAX_BYTES, MAX_VIDEO, REF
from .case_export import install_export_route
from .incidents import current_publish_limit, install_incident_routes
from .support import CaseDesk, install_support_routes
from .safety import install_safety_routes
from .identity import StudentIdentity
from .vision import Vision

ROOT = Path(__file__).resolve().parents[1]
COOKIE = "mcm_session"


@dataclass
class Session:
    peer: Peer
    username: str
    last: float = dcfield(default_factory=time.monotonic)
    operations: OrderedDict = dcfield(default_factory=OrderedDict)
    jobs: dict = dcfield(default_factory=dict)
    draft_cache: OrderedDict = dcfield(default_factory=OrderedDict)
    message_times: bool = True
    staff_mode: bool = False

    async def mutate(self, key, payload, fn, *, replay_success=False):
        if not key or len(key) > 80:
            raise HTTPException(400, "缺少操作编号")
        fingerprint = hashlib.sha256(payload).hexdigest()
        task = None
        if key in self.operations:
            digest, task = self.operations[key]
            if digest != fingerprint:
                raise HTTPException(409, "操作编号已被其他请求使用")
            # A durable idempotent command can return a receipt that changes after filing.
            if replay_success and task.done() and not task.cancelled() and task.exception() is None:
                task = None
        if task is None:
            if sum(not t.done() for _, t in self.operations.values()) >= 16:
                raise HTTPException(429, "请等待当前操作完成")
            while key not in self.operations and len(self.operations) >= 128:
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
        try:
            return await asyncio.shield(task)
        except MarketError as error:
            # A confirmed rollback or pre-send failure permits retrying the same intent.
            if not error.uncertain and error.code in (429, 503, 2007, 2008, 2009, 9999) and self.operations.get(key) == (fingerprint, task):
                self.operations.pop(key)
            raise

    async def close(self):
        tasks = [t for _, t in self.operations.values()] + [
            j["task"] for j in self.jobs.values()
        ]
        for task in tasks:
            if not task.done():
                task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        await self.peer.close()


def create_app(*, host=None, port=None, media_root=None, inspect_source=None, vision=None, identity=None, case_mail_delivery=None, course_mode=False, session_limit=24):
    sessions = {}
    connecting = 0
    invalidated_at = {}
    campus = not course_mode
    identity = identity or StudentIdentity(os.getenv("MCM_CAMPUS_DB", ROOT / "data/runtime/web/campus.sqlite3"))
    cookie_name = "mcm_test_session" if identity.test_mode else COOKIE
    staff_ids = {int(v.strip()) for v in os.getenv("MCM_CASE_STAFF_IDS","").split(",") if v.strip()}
    identity.staff_ids = staff_ids
    identity.staff_emails = {
        address.strip().lower(): int(uid.strip()) for entry in os.getenv("MCM_CASE_STAFF_EMAILS","").split(",") if entry.strip()
        for address, uid in [entry.rsplit("=",1)]
    }
    desk = CaseDesk(identity.database, staff_ids if campus else set())
    media = MediaStore(
        media_root or os.getenv("MCM_MEDIA_DIR", str(ROOT / ("data/runtime/web/media" if campus else "data/runtime/course/media"))),
        inspect_source=inspect_source,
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

    checks = MediaChecks(media,identity.database,c_host,c_port) if campus else None
    uploads_in_progress = set()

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
        mailer = CaseMailer(identity.database, case_mail_delivery) if case_mail_delivery else CaseMailer(identity.database)
        delivery = asyncio.create_task(mailer.run()) if campus else None
        media_gc = asyncio.create_task(media_service.maintenance(media,identity.database,c_host,c_port,media_write_lock)) if campus else None
        if checks:
            await asyncio.to_thread(checks.initialize)
            stopping_checks = asyncio.Event()
            checker = asyncio.create_task(checks.run(stopping_checks))
        yield
        if campus:
            await app.state.meeting_hints.close()
        if checks:
            stopping_checks.set()
            checks.wake.set()
            checker.cancel()
            await asyncio.gather(checker,return_exceptions=True)
        if media_gc:
            media_gc.cancel()
            await asyncio.gather(media_gc,return_exceptions=True)
        if delivery:
            delivery.cancel()
            await asyncio.gather(delivery, return_exceptions=True)
        cleaner.cancel()
        await asyncio.gather(cleaner, return_exceptions=True)
        await asyncio.gather(*uploads_in_progress,return_exceptions=True)
        await asyncio.gather(
            *(s.close() for s in sessions.values()), return_exceptions=True
        )
        if hasattr(model, "close"):
            await model.close()

    app = FastAPI(title="MUST Campus Market Gateway", lifespan=lifespan)
    if campus:
        app.state.meeting_hints = MeetingHints(identity.database)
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
                client = request.headers.get("x-mcm-client")
                cli_auth = client == "cli" and request.url.path in {"/api/auth/challenges", "/api/auth/cli-ticket"}
                if client != "web" and not cli_auth:
                    return JSONResponse({"detail": "请求缺少客户端标识"}, 403)
                limit = (
                    (MAX_VIDEO if campus else MAX_BYTES) + 100_000 if request.url.path in ("/api/media","/api/images") else 16_384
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
            if error.code in (2004, 2007)
            else 404
            if error.code == 2001
            else 503
            if error.code == 503
            else 429
            if error.code in (429, 2008)
            else 409
        )
        result = {"detail": error.message, "code": error.code, "uncertain": error.uncertain}
        headers = {}
        if campus and error.code == 2004 and request.method == "POST" and request.url.path in ("/api/items", "/api/move-batches"):
            owner = sessions.get(request.cookies.get(cookie_name))
            if owner:
                try:
                    limit = await asyncio.to_thread(current_publish_limit, desk, owner.peer.user_id)
                except sqlite3.Error:
                    limit = None
                if limit:
                    deadline = datetime.fromtimestamp(limit["until"], ZoneInfo("Asia/Macau"))
                    result.update(publication_limit=limit, detail=(
                        f"暂时不能新发布，截至 {deadline:%Y-%m-%d %H:%M}（澳门时间）。"
                        f"请在案件通知中打开案件 #{limit['case_id']} 查看决定或申诉。"
                    ))
        if error.code == 2008:
            # Both attachment and text delivery use this actor's recipient-specific timer.
            oid = request.path_params.get("oid")
            owner = sessions.get(request.cookies.get(cookie_name))
            if oid and owner:
                try:
                    current = decode_contact(await owner.peer.call(0xA0, struct.pack("!I", int(oid))))
                    seconds = current["retry_after"]
                    result.update(retry_after=seconds, detail=f"请在 {seconds} 秒后再向该同学发送消息")
                    headers["Retry-After"] = str(seconds)
                except MarketError:
                    pass
        return JSONResponse(result, status, headers=headers)

    @app.exception_handler(RequestValidationError)
    async def validation_error(request, error):
        # Never echo a password or code in a validation response.
        if request.url.path.startswith("/api/auth/") or request.url.path in ("/api/login", "/api/register"):
            return JSONResponse({"detail":"请检查账号资料、6 位验证码或密码长度"}, 422)
        return await request_validation_exception_handler(request, error)

    @app.exception_handler(ValueError)
    async def value_error(request, error):
        return JSONResponse({"detail": str(error)}, 422)

    @app.exception_handler(PermissionError)
    async def permission_error(request, error):
        return JSONResponse({"detail": str(error)}, 403)

    async def session(request: Request):
        s = sessions.get(request.cookies.get(cookie_name))
        if not s or s.peer.closed:
            raise HTTPException(401, "请登录后继续")
        s.last = time.monotonic()
        return s

    S = Annotated[Session, Depends(session)]

    async def mutate(request, s, fn, *, replay_success=False):
        payload = (
            request.method.encode() + request.url.path.encode() + await request.body()
        )
        return await s.mutate(request.headers.get("x-operation-id"), payload, fn, replay_success=replay_success)

    def local_database_id():
        with closing(sqlite3.connect(identity.database.as_uri()+"?mode=ro", uri=True, timeout=2)) as db:
            row = db.execute("SELECT instance FROM campus_meta WHERE id=1").fetchone()
            return row[0] if row else None

    async def check_campus_service():
        try:
            reader, writer = await asyncio.wait_for(asyncio.open_connection(c_host, c_port), 2)
            peer = Peer(reader, writer, timeout=2)
            try:
                remote = await peer.call(0x69)
            finally:
                await peer.close()
            local = await asyncio.to_thread(local_database_id)
            if len(remote) != 16 or local != remote:
                raise ValueError("database mismatch")
        except (OSError, TimeoutError, sqlite3.Error, MarketError, ValueError):
            raise HTTPException(503,"校园交易服务与认证数据库尚未就绪") from None

    if identity.test_mode:
        # Only the three packaged sample files are available in the classroom picker.
        examples = {key: ROOT / "tests/enhanced/fixtures" / f"{key}.jpg"
                    for key in ("lamp", "book", "mug")}
        app.state.sample_hashes = frozenset(
            hashlib.sha256(path.read_bytes()).hexdigest() for path in examples.values()
        )

        @app.get("/api/classroom/photos/{key}")
        async def sample_photo(key: str, s: S):
            if key not in examples:
                raise HTTPException(404, "没有这张样品照片")
            return FileResponse(examples[key], media_type="image/jpeg")

    @app.get("/api/health")
    async def health():
        if campus:
            await check_campus_service()
        result = {"ok": True, "vision_configured": model.enabled, "student_login": campus, "test_mode": identity.test_mode}
        if os.getenv("MCM_INSTALLATION_ID"):
            result["installation"] = os.environ["MCM_INSTALLATION_ID"]
        return result

    async def verified_ticket(data):
        await check_campus_service()
        return await asyncio.to_thread(identity.verify, data.challenge_id, data.code, data.purpose, password=data.password)

    def source(request):
        return request.client.host if request.client else "local"

    async def authenticate(data, request, response, *, register=False):
        nonlocal connecting
        old_token = request.cookies.get(cookie_name)
        if old_token in sessions and sessions[old_token].peer.closed:
            await sessions.pop(old_token).close()
        if old_token in sessions:
            raise HTTPException(409, "请先退出当前账号")
        if len(sessions) + connecting >= session_limit:
            raise HTTPException(429, "在线会话已满")
        started = time.monotonic_ns()
        connecting += 1
        try:
            if isinstance(data, Verify):
                name, credential = await verified_ticket(data)
            elif isinstance(data, PasswordLogin):
                await check_campus_service()
                name, credential = await asyncio.to_thread(identity.password_ticket, data.email, data.password, source(request))
            else:
                name, credential = data.username, data.password
            peer = await Peer.connect(c_host, c_port, name, credential, register=register)
        except (OSError, TimeoutError):
            raise HTTPException(503, "暂时连接不到交易服务") from None
        finally:
            connecting -= 1
        # A reset can finish between C claiming a ticket and the web cookie being issued.
        if started <= invalidated_at.get(peer.user_id, -1):
            await peer.close()
            raise HTTPException(401, "密码已更新，请重新登录")
        staff_mode = isinstance(data, Verify) and data.purpose == "staff"
        if staff_mode != (peer.user_id in desk.staff):
            await peer.close()
            raise HTTPException(403, "请通过管理员入口登录" if not staff_mode else "该账号未获管理员授权")
        token = secrets.token_urlsafe(32)
        sessions[token] = Session(peer, name, staff_mode=staff_mode)
        response.set_cookie(
            cookie_name,
            token,
            httponly=True,
            samesite="strict",
            secure=os.getenv("MCM_COOKIE_SECURE") == "1",
            max_age=1800,
            path="/",
        )
        return {"user_id": peer.user_id, "username": name, **({"can_review": True} if staff_mode else {})}

    @app.post("/api/auth/password")
    async def password_login(data: PasswordLogin, request: Request, response: Response):
        if not campus:
            raise HTTPException(404)
        return await authenticate(data, request, response)

    async def revoke_sessions(uid, keep=None):
        invalidated_at[uid] = time.monotonic_ns()
        revoked = [sessions.pop(token) for token, item in list(sessions.items())
                   if item.peer.user_id == uid and item is not keep]
        await asyncio.gather(*(item.close() for item in revoked))

    @app.post("/api/auth/reset")
    async def reset_password(data: ResetPassword):
        if not campus:
            raise HTTPException(404)
        await check_campus_service()
        uid = await asyncio.to_thread(identity.verify, data.challenge_id, data.code, "reset", password=data.password)
        await revoke_sessions(uid)
        return {"ok": True}

    @app.get("/api/auth/password")
    async def password_status(s: S):
        if not campus:
            raise HTTPException(404)
        return {"has_password": await asyncio.to_thread(identity.has_password, s.peer.user_id)}

    @app.post("/api/auth/change-password")
    async def change_password(data: ChangePassword, request: Request, s: S):
        if not campus:
            raise HTTPException(404)
        await check_campus_service()
        await asyncio.to_thread(identity.change_password, s.peer.user_id, data.current_password, data.password, source(request))
        await revoke_sessions(s.peer.user_id, keep=s)
        return {"ok": True}

    @app.post("/api/auth/challenges")
    async def request_code(data: Challenge, request: Request):
        if not campus:
            raise HTTPException(404)
        await check_campus_service()
        return await asyncio.to_thread(identity.issue, data.email, data.username, data.purpose, source(request))

    @app.post("/api/auth/verify")
    async def verify(data: Verify, request: Request, response: Response):
        if not campus:
            raise HTTPException(404)
        return await authenticate(data, request, response)

    @app.post("/api/auth/cli-ticket")
    async def cli_ticket(data: Verify):
        if not campus:
            raise HTTPException(404)
        if data.purpose=="staff":
            raise HTTPException(403, "请通过管理员入口登录")
        name, token = await verified_ticket(data)
        with closing(identity.connect()) as db:
            row=db.execute("SELECT uid FROM identity WHERE name=?",(name,)).fetchone()
            if row and row[0] in desk.staff:
                db.execute("DELETE FROM ticket WHERE digest=?",(hashlib.sha256(token.encode()).digest(),))
                db.commit()
                raise HTTPException(403, "请通过管理员入口登录")
        return {"username": name, "ticket": token}

    @app.post("/api/login")
    async def login(data: Login, request: Request, response: Response):
        if campus:
            raise HTTPException(403, "请使用学生邮箱登录")
        return await authenticate(data, request, response)

    @app.post("/api/register", status_code=201)
    async def register(data: Registration, request: Request, response: Response):
        if campus:
            raise HTTPException(403, "请先验证学生邮箱")
        return await authenticate(data, request, response, register=True)

    async def nickname(s, payload=b""):
        if not campus or s.staff_mode:
            raise HTTPException(403, "仅限学生账号")
        try:
            raw = await s.peer.call(0xB9, payload)
        except MarketError as err:
            message = {2005:"这个昵称已被使用，请换一个", 2006:"本月已修改 3 次，下月可以再改",
                       1001:"请换一个昵称，避免使用邮箱前缀或保留名称"}.get(err.code)
            if message:
                raise HTTPException(409, message) from err
            raise
        if len(raw) != 17 or raw[16] > 3:
            raise MarketError(503, "暂时无法读取昵称")
        s.username = text(raw[:16])
        return {"username":s.username, "remaining":raw[16]}

    @app.get("/api/profile")
    async def read_profile(s: S):
        return await nickname(s)

    @app.post("/api/profile")
    async def update_profile(data: Nickname, request: Request, s: S):
        return await mutate(request, s, lambda: nickname(s, field(data.username, 16, False)))

    @app.get("/api/me")
    async def me(s: S):
        return {"user_id": s.peer.user_id, "username": s.username, **({"can_review": True} if s.staff_mode and s.peer.user_id in desk.staff else {})}

    @app.post("/api/logout")
    async def logout(request: Request, response: Response):
        s = sessions.pop(request.cookies.get(cookie_name), None)
        if s:
            await s.close()
        response.delete_cookie(cookie_name, path="/")
        return {"ok": True}

    @app.get("/api/market")
    async def market(s: S, pricing: Literal["fixed", "all"] = "fixed"):
        try:
            items = await s.peer.records("items", all_prices=pricing == "all")
        except MarketError as error:
            if pricing != "all" or error.code != 1001:
                raise
            # Older services reject the capability byte; restart the read from page one.
            items = await s.peer.records("items")
        # A previous C service may still include extended prices in its legacy page.
        if pricing == "fixed":
            items = [row for row in items if row["pricing_mode"] == "fixed"]
        return {
            "items": items,
            "incoming": await s.peer.records("offers", 0),
            "outgoing": await s.peer.records("offers", 1),
            "trades": await s.peer.records("trades"),
            "wishes": await s.peer.records("wishes"),
            "notices": await s.peer.records("notices"),
        }

    install_market_routes(app, session, Session, mutate, media, campus, desk, checks)
    install_support_routes(app, session, Session, desk)
    if campus:
        install_rental_routes(app, session, checks)
        install_incident_routes(app, session, Session, mutate, desk)
        install_export_route(app, session, Session, desk)
        install_safety_routes(app, session, Session, mutate, desk)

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
        payload = struct.pack("!II", oid, after)
        with_time = campus and s.message_times
        try:
            raw = await s.peer.call(0x5A, payload + (b"\x01" if with_time else b""))
        except MarketError as exc:
            if not with_time or exc.code != 1001:
                raise
            # Older campus servers accept the original eight-byte request.
            s.message_times = with_time = False
            raw = await s.peer.call(0x5A, payload)
        row = struct.Struct("!II256sI" if with_time else "!II256s")
        if len(raw) < 32 or (len(raw) - 32) % row.size:
            raise MarketError(503, "服务返回了无效对话")
        oid, seller, buyer, tid, price, flags, state, item_state, more, version, trade_state = struct.unpack("!5I4B2I", raw[:32])
        messages = []
        for mid, sender, content, *clock in row.iter_unpack(raw[32:]):
            message = {"id": mid, "sender_id": sender, "text": ""}
            if clock and clock[0]:
                message["sent_at"] = clock[0]
            if campus and content[0] == 1:
                ref = text(content[1:])
                message["attachment"] = media_info(ref)
            else:
                message["text"] = text(content)
            messages.append(message)
        protection = {}
        if campus:
            key = struct.pack("!I", oid)
            protection["contact"] = decode_contact(await s.peer.call(0xA0, key))
            protection["agreement"] = decode_promise(await s.peer.call(0xA2, key))
        return dict(**protection, offer_id=oid, seller_id=seller, buyer_id=buyer, trade_id=tid,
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

    if campus:
        @app.post("/api/offers/{oid}/attachments")
        async def attach(oid: int, data: Attachment, request: Request, s: S):
            if not 0 < oid <= 0xFFFFFFFF:
                raise HTTPException(422, "无效对话编号")
            async def run():
                nonce = hashlib.sha256(request.headers["x-operation-id"].encode()).digest()[:16]
                wire = struct.pack("!I",oid) + nonce + field(data.ref,33)
                try:
                    media.owned([data.ref],s.peer.user_id)
                except (ValueError,PermissionError) as original:
                    try:
                        raw = await s.peer.call(0x83,wire)
                    except MarketError as lookup:
                        if lookup.code==2001:
                            raise original
                        raise
                else:
                    raw = await s.peer.call(0x84,wire)
                return {"id": struct.unpack("!I",raw)[0]}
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

    @app.post("/api/offers/{oid}/agree-listed")
    async def agree_listed(oid: int, request: Request, s: S, data: TermsVersion):
        return await update_terms(oid, request, s, 0x5D, data.version)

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

    media_write_lock = asyncio.Lock()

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
        async with media_write_lock:
            return {"removed": await cleanup_media(s)}

    def media_info(ref):
        result = {"ref": ref, "url": f"/api/images/{ref}"}
        result["kind"] = media.display_kind(ref)
        return result

    @app.post("/api/media")
    @app.post("/api/images")
    async def upload(request: Request, s: S):
        limit = MAX_VIDEO if campus else MAX_BYTES
        async with request.form(max_files=1, max_fields=0, max_part_size=limit) as form:
            file = form.get("file")
            if not hasattr(file, "read"):
                raise HTTPException(422, "请选择一份媒体")
            raw = await file.read(limit + 1)
        if len(raw) > limit:
            raise HTTPException(413 if campus else 422, "媒体超过大小限制")
        if not campus and raw[4:8] == b"ftyp":
            raise HTTPException(422, "课程模式支持静态照片")
        operation = request.headers.get("x-operation-id")
        if operation and len(operation) > 80:
            raise HTTPException(422,"操作编号过长")
        # Keep decoding and C registration together if the HTTP client disconnects.
        task = asyncio.create_task(register_upload(s,raw,operation))
        uploads_in_progress.add(task)
        def completed(result):
            uploads_in_progress.discard(result)
            if not result.cancelled():
                result.exception()
        task.add_done_callback(completed)
        return await asyncio.shield(task)

    async def register_upload(s,raw,operation):
        digest = hashlib.sha256(operation.encode()).hexdigest() if operation else None
        prepared = await asyncio.to_thread(media.prepare, raw)
        async with media_write_lock:
            await cleanup_media(s)
            ref = media.operation(s.peer.user_id, digest) if digest else None
            if ref:
                if media.metadata(ref)["source"]["sha256"] != prepared.source["sha256"]:
                    raise HTTPException(409, "同一上传编号已用于不同文件")
                try:
                    media.owned([ref],s.peer.user_id)
                except ValueError:
                    # Only an uncommitted, interrupted write may be replaced.
                    try:
                        await s.peer.call(0x32,field(ref,33))
                    except MarketError as lookup:
                        if lookup.code != 2001:
                            raise
                        media.remove(ref)
                        ref = None
                    else:
                        raise HTTPException(409,"已登记媒体的文件暂时缺失")
            new_file = not ref
            if new_file:
                ref = await asyncio.to_thread(media.save, prepared, s.peer.user_id, digest)
            try:
                if campus:
                    proof = await asyncio.to_thread(media_service.issue_ticket,identity.database,media_service.REGISTER,ref,s.peer.user_id,media.metadata(ref))
                    await s.peer.call(media_service.REGISTER,proof)
                else:
                    await s.peer.call(0x30,field(ref,33))
            except MarketError as error:
                if new_file and not error.uncertain:
                    media.remove(ref)
                raise
            if campus:
                await checks.registered(ref)
            return media_info(ref)

    @app.get("/api/media-operations/{key}")
    async def uploaded(key: str, s:S):
        if not 0 < len(key) <= 80:
            raise HTTPException(422,"无效操作编号")
        ref = media.operation(s.peer.user_id,hashlib.sha256(key.encode()).hexdigest())
        if not ref:
            raise HTTPException(404,"未找到上传回执")
        await s.peer.call(0x32,field(ref,33))
        return media_info(ref)

    async def authorized_media(s,ref,variant,case_id=0):
        if not REF.fullmatch(ref) or not 0 <= case_id <= 0xFFFFFFFF:
            raise HTTPException(422, "无效媒体引用或案件编号")
        if campus:
            grant = await s.peer.call(0x82, field(ref,33)+struct.pack("!I",case_id))
            if grant:
                raise MarketError(503,"媒体授权回执无效")
            owner = await asyncio.to_thread(media_service.recorded_owner,identity.database,ref)
        else:
            record = await s.peer.call(0x32,field(ref,33))
            owner = struct.unpack("!II",record)[0]
        try:
            meta = media.metadata(ref)
            if meta.get("user_id") != owner:
                media.record_missing(ref,"owner")
                raise FileNotFoundError
            if variant=="info":
                return media_info(ref)
            path = media.variant(ref,variant)
            if not media.complete_file(ref,variant,meta):
                raise FileNotFoundError
        except (ValueError,FileNotFoundError):
            media.record_missing(ref,"metadata" if variant=="info" else variant)
            if variant=="info":
                return {"ref":ref,"url":f"/api/images/{ref}","kind":"missing"}
            raise HTTPException(404,"媒体文件暂时缺失") from None
        if variant=="original":
            mime={"MP4":"video/mp4","JPEG":"image/jpeg","PNG":"image/png","WEBP":"image/webp"}[meta["source"]["format"]]
        else:
            mime="video/mp4" if path.suffix==".mp4" else "image/jpeg"
        return path,mime

    if checks:
        install_check_routes(app, session, Session, authorized_media, checks)
    app.state.authorized_media=authorized_media

    async def serve(ref,variant,case_id,s):
        resource=await authorized_media(s,ref,variant,case_id)
        if variant=="info":
            return resource
        path,mime=resource
        filename="original."+mime.split("/")[-1] if variant=="original" else None
        return FileResponse(path,media_type=mime,filename=filename)

    @app.get("/api/images/{ref}")
    async def get_image(ref: str, s: S, case_id: int = 0):
        return await serve(ref, "poster", case_id, s)

    @app.get("/api/media/{ref}/{variant}")
    async def media_variant(ref: str, variant: Literal["original","poster","play","info"], s: S, case_id: int = 0):
        return await serve(ref, variant, case_id, s)

    @app.delete("/api/images/{ref}")
    async def remove_image(ref: str, request: Request, s: S):
        async def run():
            async with media_write_lock:
                if not REF.fullmatch(ref):
                    raise HTTPException(422, "无效媒体引用")
                try:
                    await s.peer.call(0x34, field(ref, 33))
                except MarketError as error:
                    if error.code != 2001:
                        raise
                    try:
                        meta = media.metadata(ref)
                    except ValueError:
                        return {"ok": True}
                    if meta["user_id"] != s.peer.user_id:
                        raise PermissionError("不是本人的草稿") from None
                media.remove(ref)
                return {"ok": True}

        return await mutate(request, s, run)

    @app.post("/api/vision")
    async def identify(data: Identify, s: S):
        if not data.images:
            raise HTTPException(422, "请先选择照片")
        media.owned(data.images, s.peer.user_id)
        image_refs = [r for r in data.images if media.metadata(r)["kind"]=="image"]
        if not image_refs:
            raise HTTPException(422,"纯视频商品请手填物品信息")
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
                # Reuse completed results only inside this login and only after
                # checking ownership. The ordered references are immutable.
                key = tuple(image_refs)
                if key not in s.draft_cache or not model.enabled:
                    result = await model.describe([media.path(r) for r in image_refs])
                    s.draft_cache[key] = result.model_dump()
                    if len(s.draft_cache) > 8:
                        s.draft_cache.popitem(last=False)
                job.update(status="done", result=s.draft_cache[key])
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
                    else "这次没能生成简介，可以重试或自己填。",
                )

        job["task"] = asyncio.create_task(run())
        s.jobs[jid] = job
        return {"job_id": jid, "version": data.version}

    @app.get("/api/vision/{jid}")
    async def job_status(jid: str, s: S, wait: bool = False):
        job = s.jobs.get(jid)
        if not job:
            raise HTTPException(404, "识别任务不存在")
        if wait and not job["task"].done():
            # End the wait as soon as the draft is ready. A disconnected poll
            # must not cancel the generation task itself.
            await asyncio.wait([job["task"]], timeout=1.5)
        return {k: v for k, v in job.items() if k != "task"}

    @app.delete("/api/vision/{jid}")
    async def cancel_job(jid: str, s: S):
        job = s.jobs.get(jid)
        if job:
            job["task"].cancel()
        return {"ok": True}

    @app.websocket("/api/events")
    async def events(ws: WebSocket):
        s = sessions.get(ws.cookies.get(cookie_name))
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
