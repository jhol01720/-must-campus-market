"""Temporary paired home-LAN test. Never opens the ordinary gateway or any existing database."""

import argparse
import asyncio
import hashlib
import ipaddress
import json
import os
import secrets
import shutil
import socket
import subprocess
import sys
import time
from contextlib import asynccontextmanager
from datetime import datetime
from pathlib import Path

import httpx
import uvicorn
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from starlette.datastructures import Headers
from pydantic import BaseModel, Field

ROOT = Path(__file__).resolve().parents[1]
DURATION = 7200
FORM = Path(__file__).with_name("phone_study.html")
PAIR = """<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>校园集市 · 配对</title><p id="msg" style="font:18px system-ui;margin:14vh 9vw">正在连接家里的 Mac…</p>
<script>
const code=location.hash.slice(1);history.replaceState(null,'','/pair');
async function connect(){
 if(code&& (await fetch('/pair',{method:'POST',body:code})).ok){location.replace('/study');return}
 document.querySelector('p').textContent='请用相机重新扫 Mac 上的二维码。';
}
connect().catch(()=>document.querySelector('p').textContent='请确认手机与 Mac 在同一个 Wi-Fi，然后重新扫码。');
</script></html>"""


def now():
    return datetime.now().astimezone().isoformat(timespec="seconds")


def save(path, record):
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(record, ensure_ascii=False, indent=2))
    temp.replace(path)


class Review(BaseModel):
    title: str = Field(min_length=1, max_length=40)
    description: str = Field(max_length=150)
    changes: str = Field(max_length=150)
    device: str = Field(min_length=1, max_length=48)
    confirmed: bool


def study_api(market, folder):
    from gateway.media import photo, MAX_BYTES
    from gateway.vision import Vision

    model = Vision()
    queue = asyncio.Queue()
    records = {}
    used = set()
    folder.mkdir(mode=0o700)

    async def worker():
        while True:
            n = await queue.get()
            item = records[n]
            item["started"] = now()
            start = time.monotonic()
            try:
                result = await model.describe([folder / name for name in item["files"]])
                item["draft"] = result.model_dump()
            except Exception as err:
                item["error"] = type(err).__name__
            item["seconds"] = round(time.monotonic() - start, 3)
            item["ended"] = now()
            save(folder / f"{n}.json", item)
            queue.task_done()

    @asynccontextmanager
    async def lifespan(app):
        async with market.router.lifespan_context(market):
            await seed_rental(market)
            task = asyncio.create_task(worker())
            try:
                yield
            finally:
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)
                await model.close()

    app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)

    @app.get("/study")
    async def home():
        return FileResponse(FORM)

    @app.get("/study/items")
    async def items():
        return list(records.values())

    @app.get("/study/photo/{n}/{i}")
    async def image(n: int, i: int):
        if n not in records or not 0 <= i < len(records[n]["files"]):
            raise HTTPException(404)
        return FileResponse(folder / records[n]["files"][i], media_type="image/jpeg")

    @app.post("/study/items")
    async def add(request: Request):
        if request.headers.get("x-study") != "draft":
            raise HTTPException(400, "请主动选择生成草稿")
        async with request.form(max_files=4, max_fields=0) as form:
            files = form.getlist("photo")
            if not 1 <= len(files) <= 4:
                raise HTTPException(422, "每件请选 1 到 4 张照片")
            raw = [await f.read(MAX_BYTES + 1) for f in files]
        hashes = [hashlib.sha256(b).hexdigest() for b in raw]
        try:
            for data in raw:
                _, _, meta = await asyncio.to_thread(photo, data)
                if meta["format"] != "JPEG":
                    raise ValueError("请使用 JPG 照片")
        except ValueError as err:
            raise HTTPException(422, str(err)) from err
        if used.intersection(hashes) or len(set(hashes)) != len(hashes):
            raise HTTPException(409, "这张照片已加入，请换另一件物品")
        n = len(records) + 1
        if n > 20:
            raise HTTPException(409, "已收齐 20 组")
        names = [f"{n:02}-{i}.jpg" for i in range(len(raw))]
        for name, data in zip(names, raw):
            (folder / name).write_bytes(data)
        used.update(hashes)
        records[n] = dict(
            id=n,
            files=names,
            sha256=hashes,
            received=now(),
            model=model.model,
            input="browser JPEG, max 1600 px, original metadata omitted",
        )
        save(folder / f"{n}.json", records[n])
        queue.put_nowait(n)
        return {"id": n}

    @app.post("/study/items/{n}")
    async def review(n: int, review: Review):
        if n not in records or "ended" not in records[n]:
            raise HTTPException(409, "草稿还没准备好")
        item = records[n]
        if (
            not review.confirmed
            or not review.title.strip()
            or not review.device.strip()
        ):
            raise HTTPException(422, "请核对物品、名称与拍摄设备")
        draft = item.get("draft")
        if not draft and not review.changes.strip():
            raise HTTPException(422, "请注明生成失败后如何处理")
        if (
            draft
            and any(draft[k] != getattr(review, k) for k in draft)
            and not review.changes.strip()
        ):
            raise HTTPException(422, "请简短写下改了哪里")
        if item.get("review"):
            item.setdefault("history", []).append(item["review"])
        item["review"] = dict(
            **review.model_dump(),
            at=now(),
            accepted=bool(draft and not review.changes.strip()),
        )
        save(folder / f"{n}.json", item)
        return {"ok": True}

    app.mount("/", market)
    return app


async def seed_rental(market):
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=market),
        base_url="http://127.0.0.1/api/",
        headers={"X-MCM-Client": "web"},
    ) as api:
        (
            await api.post(
                "auth/password",
                json={
                    "email": "test.stuB@student.must.edu.mo",
                    "password": "Campus2026!",
                },
            )
        ).raise_for_status()
        raw = (ROOT / "tests/enhanced/fixtures/lamp.jpg").read_bytes()
        photo = (
            (await api.post("media", files={"file": ("lamp.jpg", raw, "image/jpeg")}))
            .raise_for_status()
            .json()
        )
        (
            await api.post(
                "rentals/actions",
                headers={"x-operation-id": "study-rental"},
                json=dict(
                    action="publish",
                    title="阅读灯（借用测试）",
                    description="手机测试用，免租免押。",
                    area="macau_campus",
                    photo=photo["ref"],
                    rate_kind="free",
                    deposit_kind="none",
                ),
            )
        ).raise_for_status()
        await api.post("logout")


class Paired:
    def __init__(self, app, host, code, deadline, trace):
        self.app, self.host, self.code, self.deadline, self.trace = (
            app,
            host,
            code,
            deadline,
            trace,
        )
        self.token = secrets.token_urlsafe(32)

    async def __call__(self, scope, receive, send):
        if scope["type"] == "lifespan":
            return await self.app(scope, receive, send)
        headers = Headers(scope=scope)
        path = scope["path"]

        async def reject(status=403):
            if scope["type"] == "websocket":
                return await send({"type": "websocket.close", "code": 1008})
            return await HTMLResponse(
                "请在家中 Wi-Fi 下重新扫描 Mac 上的二维码。",
                status,
                headers={"Cache-Control": "no-store"},
            )(scope, receive, send)

        if time.time() >= self.deadline or headers.get("host") != self.host:
            return await reject()
        origin = "http://" + self.host
        if (
            headers.get("origin", origin) != origin
            or headers.get("sec-fetch-site") == "cross-site"
        ):
            return await reject()
        if scope["type"] == "http":
            req = Request(scope, receive)
            if req.method not in ("HEAD", "GET"):
                if headers.get("origin") != origin:
                    return await reject()
                limit = (
                    512
                    if path == "/pair"
                    else (22 * 1024**2 if path.startswith("/study/") else 31 * 1024**2)
                )
                if (
                    not headers.get("content-length", "").isdigit()
                    or int(headers["content-length"]) > limit
                    or "transfer-encoding" in headers
                ):
                    return await reject(413)
            if path == "/pair":
                if req.method == "GET":
                    return await HTMLResponse(
                        PAIR,
                        headers={
                            "Cache-Control": "no-store",
                            "Referrer-Policy": "no-referrer",
                        },
                    )(scope, receive, send)
                if req.method != "POST" or not secrets.compare_digest(
                    await req.body(), self.code.encode()
                ):
                    return await reject()
                resp = JSONResponse({"ok": True}, headers={"Cache-Control": "no-store"})
                resp.set_cookie(
                    "study_pair",
                    self.token,
                    httponly=True,
                    samesite="strict",
                    max_age=max(1, int(self.deadline - time.time())),
                )
                return await resp(scope, receive, send)
        else:
            from starlette.websockets import WebSocket

            req = WebSocket(scope)
            if headers.get("origin") != origin:
                return await reject()
        if not secrets.compare_digest(
            req.cookies.get("study_pair", "").encode(), self.token.encode()
        ):
            return await reject()
        # TrustedHost is still enforced by the original, isolated classroom application.
        local = [(k, b"127.0.0.1" if k == b"host" else v) for k, v in scope["headers"]]

        async def guarded_send(message):
            if message["type"] == "http.response.start":
                if (
                    path.startswith("/api/")
                    or path == "/study"
                    or scope["method"] == "POST"
                ):
                    with self.trace.open("a") as f:
                        f.write(
                            json.dumps(
                                [
                                    now(),
                                    scope["method"],
                                    path[:85]
                                    if not path.startswith("/api/media/")
                                    else "/api/media/…",
                                    message["status"],
                                    "iPhone" in headers.get("user-agent", ""),
                                ]
                            )
                            + "\n"
                        )
                message["headers"] = [
                    (k, v)
                    for k, v in message.get("headers", [])
                    if k != b"cache-control"
                ] + [
                    (b"cache-control", b"no-store"),
                    (b"referrer-policy", b"no-referrer"),
                    (b"x-frame-options", b"DENY"),
                ]
            await send(message)

        await self.app(dict(scope, headers=local), receive, guarded_send)


def qr_page(url, deadline):
    # Use npm's bundled QR encoder locally. No pairing material appears in arguments.
    module = (
        Path(subprocess.check_output(["npm", "root", "-g"], text=True).strip())
        / "npm/node_modules/qrcode-terminal/vendor/QRCode"
    )
    js = """const QR=require(process.argv[1]), qr=new QR(-1,1);
    qr.addData(require('fs').readFileSync(0,'utf8'));qr.make();console.log(JSON.stringify(qr.modules));"""
    matrix = json.loads(
        subprocess.check_output(["node", "-e", js, str(module)], input=url, text=True)
    )
    size = len(matrix) + 8
    pixels = "".join(
        f"M{x + 4} {y + 4}h1v1h-1z"
        for y, row in enumerate(matrix)
        for x, v in enumerate(row)
        if v
    )
    return f"""<!doctype html><meta charset="utf-8"><title>校园集市 · iPhone 试用</title>
<style>body{{font:18px system-ui;text-align:center;background:#f6f6ef;color:#173e39}}main{{max-width:480px;margin:6vh auto;background:white;border-radius:26px;padding:32px}}h1{{font-size:30px}}svg{{width:min(90%,330px)}}small{{color:#526661}}a{{color:#176450}}</style>
<main><small>校园集市　/　家庭 Wi-Fi</small><h1>用 iPhone 相机扫一扫</h1>
<svg viewBox="0 0 {size} {size}" shape-rendering="crispEdges"><path d="{pixels}"/></svg>
<p>连同一个 Wi-Fi，先传一件物品就好。</p>
<small>配对有效至 {datetime.fromtimestamp(deadline):%m 月 %d 日 %H:%M}。请勿转发二维码。<br>测试期间请让 Mac 保持唤醒。</small>
<p><a href="{url}" rel="noreferrer">在这台 Mac 上继续核对</a></p></main>"""


def prepare(ip, port):
    run = ROOT / "data/runtime" / datetime.now().strftime("phone-%Y%m%d-%H%M%S")
    run.mkdir(mode=0o700, parents=True)
    for folder in ("gateway", "include", "web/dist"):
        shutil.copytree(
            ROOT / folder,
            run / folder,
            ignore=shutil.ignore_patterns(".env*", "__pycache__"),
        )
    for path in [
        "bin/mcm-server",
        "scripts/run_web_demo.py",
        "scripts/phone_study.py",
        "scripts/phone_study.html",
        *("tests/enhanced/fixtures/" + f + ".jpg" for f in ("book", "lamp", "mug")),
    ]:
        (run / path).parent.mkdir(exist_ok=True, parents=True)
        shutil.copy2(ROOT / path, run / path)
    # Reuse installed offline inference resources only. No .env files or real databases.
    for name in ("ollama", "models"):
        tools = ROOT / ".tools" / name
        if tools.is_dir():
            (run / ".tools").mkdir(exist_ok=True)
            (run / ".tools" / name).symlink_to(tools, target_is_directory=True)
    # HTTP on a home LAN isn't a secure browser context. Use Web Crypto's CSPRNG.
    page = run / "web/dist/index.html"
    page.write_text(
        page.read_text().replace(
            "<head>",
            """<head><script>
    if(!crypto.randomUUID)crypto.randomUUID=()=>{const b=crypto.getRandomValues(new Uint8Array(16));b[6]=b[6]&15|64;b[8]=b[8]&63|128;return Array.from(b,(x,i)=>([4,6,8,10].includes(i)?'-':'')+x.toString(16).padStart(2,'0')).join('')};
    </script>""",
        )
    )
    print(run, flush=True)
    env = {
        k: v
        for k, v in os.environ.items()
        if k in {"PATH", "HOME", "TMPDIR", "LANG", "LC_ALL", "VIRTUAL_ENV"}
    }
    os.execve(
        sys.executable,
        [
            sys.executable,
            str(run / "scripts/phone_study.py"),
            ip,
            "--port",
            str(port),
            "--worker",
        ],
        env,
    )


def serve(ip, port):
    from run_web_demo import classroom_directory, wait_for_market

    sys.path.insert(0, str(ROOT))
    host = f"{ip}:{port}"
    data, lock = classroom_directory(ROOT / "data/runtime", False)
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        tcp = str(sock.getsockname()[1])
    db = str(data / "campus.sqlite3")
    os.environ.update(
        MCM_CAMPUS_DB=db,
        MCM_C_PORT=tcp,
        MCM_C_HOST="127.0.0.1",
        MCM_MEDIA_DIR=str(data / "media"),
        MCM_ALLOWED_ORIGINS="http://" + host,
        OLLAMA_NO_CLOUD="1",
        MCM_OLLAMA_HOST="http://127.0.0.1:11435",
    )
    log = data / "native.log"
    with (
        log.open("ab") as stream,
        subprocess.Popen(
            [
                str(ROOT / "bin/mcm-server"),
                tcp,
                "--bind-host",
                "127.0.0.1",
                "--snapshot",
                str(data / "market.snapshot"),
                "--database",
                db,
                "--no-udp",
            ],
            stdout=stream,
            stderr=stream,
        ) as proc,
    ):
        try:
            wait_for_market(proc, log, 0, tcp)
            from gateway.classroom import create_classroom

            app = study_api(create_classroom(), ROOT / "study")
            code = secrets.token_urlsafe(24)
            deadline = time.time() + DURATION
            page = qr_page(f"http://{host}/pair#{code}", deadline)
            paired = Paired(app, host, code, deadline, ROOT / "requests.jsonl")
            server = uvicorn.Server(
                uvicorn.Config(
                    paired,
                    host=ip,
                    port=port,
                    access_log=False,
                    proxy_headers=False,
                    timeout_graceful_shutdown=5,
                )
            )

            async def guard():
                while not server.started and not server.should_exit:
                    await asyncio.sleep(0.1)
                if server.started:
                    (ROOT / "Phone-Pairing.html").write_text(page)
                    while (
                        time.time() < deadline
                        and proc.poll() is None
                        and not server.should_exit
                    ):
                        await asyncio.sleep(1)
                    server.should_exit = True

            async def main():
                task = asyncio.create_task(guard())
                try:
                    await server.serve()
                finally:
                    task.cancel()

            asyncio.run(main())
        finally:
            proc.terminate()
            try:
                proc.wait(5)
            except subprocess.TimeoutExpired:
                proc.kill()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("ip")
    parser.add_argument("--port", type=int, default=8036)
    parser.add_argument("--worker", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()
    ip = ipaddress.IPv4Address(args.ip)
    if not any(
        ip in ipaddress.ip_network(net)
        for net in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "127.0.0.1/32")
    ):
        parser.error("只允许指定家庭局域网地址")
    os.umask(0o077)
    if args.worker:
        if not ROOT.name.startswith("phone-") or (ROOT / "data").exists():
            parser.error("必须新建独立副本")
        serve(str(ip), args.port)
    else:
        prepare(str(ip), args.port)
