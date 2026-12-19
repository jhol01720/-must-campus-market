"""Optional, private llama.cpp path for the project's installed Qwen3-VL model."""

import asyncio
import base64
import os
import sys
from pathlib import Path
import tempfile

import httpx

# File identities from the official 2b-instruct manifest installed by setup_local_vision.py.
MODEL = "bd2179e37645d5435e0214e5399e5997408a7e9685ba527cbb60726e6a32fd99"
PROJECTOR = "4dc7bc5863d7fc3ad784acf677f72f009ab5fd3758855f1996b678b621817190"


class LocalPreview:
    """One serialized caller per Vision instance. Start only on explicit opt-in."""

    def __init__(self, binary, model, projector):
        self.binary, self.model, self.projector = binary, model, projector
        self.process = None
        self.client = None
        self.directory = None
        self.timer = None

    @classmethod
    def installed(cls, model, host):
        if (
            model != "qwen3-vl:2b-instruct"
            or (
                host != "http://127.0.0.1:11435"
                and (
                    not host.startswith("http://127.0.0.1:")
                    or host != "http://" + os.getenv("OLLAMA_HOST", "")
                )
            )
            or os.getenv("MCM_OLLAMA_BIN")
            or os.getenv("MCM_FAST_VISION", "1") != "1"
            or os.name != "posix"
        ):
            return None
        tools = Path(__file__).resolve().parents[1] / ".tools"
        runner = tools / "ollama/llama-server"
        if sys.platform.startswith("linux"):
            runner = tools / "ollama/lib/ollama/llama-server"
        files = [
            tools / "models/blobs" / ("sha256-" + digest)
            for digest in (MODEL, PROJECTOR)
        ]
        if (
            runner.is_file()
            and os.access(runner, os.X_OK)
            and all(p.is_file() for p in files)
        ):
            return cls(runner, *files)
        return None

    async def start(self):
        # A short private path avoids macOS's Unix socket path length limit.
        self.directory = tempfile.TemporaryDirectory(prefix="mcm-vl-", dir="/tmp")
        sock = str(Path(self.directory.name) / "preview.sock")
        env = {
            k: os.environ[k]
            for k in ("HOME", "PATH", "TMPDIR", "LANG")
            if k in os.environ
        }
        if sys.platform.startswith("linux"):
            # The Linux release keeps its private shared objects beside llama-server.
            env["LD_LIBRARY_PATH"] = str(self.binary.parent)
        self.process = await asyncio.create_subprocess_exec(
            str(self.binary),
            "--model",
            str(self.model),
            "--mmproj",
            str(self.projector),
            "--host",
            sock,
            "--no-webui",
            "--offline",
            "--no-slots",
            "--no-warmup",
            "--image-min-tokens",
            "128",
            "--image-max-tokens",
            "224",
            "-np",
            "1",
            "-c",
            "4096",
            "--flash-attn",
            "auto",
            "--no-jinja",
            "--chat-template",
            "chatml",
            env=env,
            stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.DEVNULL,
        )
        self.client = httpx.AsyncClient(
            base_url="http://localhost",
            transport=httpx.AsyncHTTPTransport(uds=sock),
            trust_env=False,
            timeout=185 if sys.platform.startswith("linux") else 75,
        )
        async with asyncio.timeout(30 if sys.platform.startswith("linux") else 12):
            while self.process.returncode is None:
                try:
                    if (await self.client.get("/health")).is_success:
                        return
                except httpx.TransportError:
                    pass
                await asyncio.sleep(0.1)
        raise RuntimeError("local preview unavailable")

    async def close(self):
        if self.timer:
            self.timer.cancel()
            self.timer = None
        process, client, directory = self.process, self.client, self.directory
        self.process = self.client = self.directory = None
        if client:
            await client.aclose()
        if process and process.returncode is None:
            try:
                process.terminate()
                await asyncio.wait_for(process.wait(), 4)
            except ProcessLookupError:
                pass
            except TimeoutError:
                process.kill()
                await process.wait()
        if directory:
            directory.cleanup()

    async def draft(self, photos, prompt, schema):
        if self.timer:
            self.timer.cancel()
            self.timer = None
        if self.process is None or self.process.returncode is not None:
            await self.close()
            try:
                await self.start()
            except asyncio.CancelledError:
                await self.close()
                raise
        parts = [
            {
                "type": "image_url",
                "image_url": {
                    "url": "data:image/jpeg;base64,"
                    + base64.b64encode(photo).decode("ascii")
                },
            }
            for photo in photos
        ]
        parts.append({"type": "text", "text": "请为这些商品照片生成发布草稿。"})
        try:
            reply = await self.client.post(
                "/v1/chat/completions",
                json={
                    "model": "qwen3-vl:2b-instruct",
                    "messages": [
                        {"role": "system", "content": prompt},
                        {"role": "user", "content": parts},
                    ],
                    "temperature": 0,
                    "max_tokens": 160,
                    "response_format": {
                        "type": "json_schema",
                        "json_schema": {"name": "draft", "schema": schema},
                    },
                },
            )
            reply.raise_for_status()
            return reply.json()["choices"][0]["message"]["content"]
        finally:
            self.timer = asyncio.get_running_loop().call_later(
                300, lambda: asyncio.create_task(self.close())
            )
