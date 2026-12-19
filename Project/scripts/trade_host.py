"""Serve an isolated two-computer trade. Run from the repository root."""

import argparse
import ipaddress
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
import time
import uuid
from datetime import datetime, timezone

import uvicorn

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
TEST_NAMES = ("stuA", "stuB", "stuC")


def deliver_classroom_code(runtime, address, code):
    for name in TEST_NAMES:
        if address.lower() == f"test.{name.lower()}@student.must.edu.mo":
            (runtime / (name + ".code")).write_text(code)
            return
    raise ValueError("请使用双机说明中的课堂测试邮箱")


def serve(args, runtime):
    db = runtime / "campus.sqlite3"
    media = runtime / "media"
    os.environ.update(
        MCM_CAMPUS_DB=str(db),
        MCM_C_PORT=str(args.tcp_port),
        MCM_C_HOST="127.0.0.1",
        MCM_MEDIA_DIR=str(media),
        MCM_CASE_STAFF_IDS="",
        MCM_CASE_STAFF_EMAILS="",
        MCM_ALLOWED_ORIGINS=f"http://127.0.0.1:{args.port},http://localhost:{args.port}",
        MCM_VISION_DISABLED="1",
    )
    from gateway.app import create_app
    from gateway.identity import StudentIdentity

    class RehearsalIdentity(StudentIdentity):
        """Use classroom addresses and deliver codes only to the host's private inbox."""
        test_mode = True

        def issue(self, *args, **kwargs):
            result = super().issue(*args, **kwargs)
            result.pop("test_code", None)
            return result

    def deliver(address, code, purpose):
        deliver_classroom_code(runtime, address, code)

    command = [
        str(ROOT / "bin/mcm-server"),
        str(args.tcp_port),
        "--bind-host",
        "127.0.0.1",
        "--database",
        str(db),
        "--snapshot",
        str(runtime / "market.snapshot"),
        "--udp-host",
        str(args.public_udp_host),
        "--udp-port",
        str(args.public_udp_port),
    ]
    with (args.output / "c-server.log").open("x") as log:
        proc = subprocess.Popen(
            command, cwd=runtime, stdout=log, stderr=subprocess.STDOUT
        )
        try:
            deadline = time.monotonic() + 8
            while (
                "MCM server listening on"
                not in (args.output / "c-server.log").read_text()
            ):
                if proc.poll() is not None or time.monotonic() > deadline:
                    raise RuntimeError("C 服务启动失败，见 c-server.log")
                time.sleep(0.05)
            app = create_app(
                identity=RehearsalIdentity(db, deliver),
                case_mail_delivery=lambda _msg: None,
            )
            with (args.output / "http.jsonl").open("x", buffering=1) as events:

                @app.middleware("http")
                async def audit(request, call_next):
                    trace = str(uuid.uuid4())
                    response = await call_next(request)
                    response.headers["X-Market-Trace"] = trace
                    events.write(
                        json.dumps(
                            {
                                "utc": datetime.now(timezone.utc).isoformat(),
                                "trace": trace,
                                "method": request.method,
                                "path": request.url.path,
                                "status": response.status_code,
                            }
                        )
                        + "\n"
                    )
                    return response

                print(
                    f"收件箱目录 {runtime}\n网页 http://127.0.0.1:{args.port}",
                    flush=True,
                )
                uvicorn.run(app, host="127.0.0.1", port=args.port, access_log=False)
        finally:
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True, help="新的 A 端证据目录")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--tcp-port", type=int, default=24030)
    parser.add_argument(
        "--public-udp-host", type=ipaddress.IPv4Address, default="127.0.0.1"
    )
    parser.add_argument("--public-udp-port", type=int, default=24021)
    args = parser.parse_args()
    args.output = args.output.resolve()
    args.output.mkdir(parents=True, exist_ok=False)
    if not (ROOT / "web/dist/index.html").is_file():
        parser.error("请运行 npm --prefix web run build")

    # uvicorn restores and re-raises SIGTERM at shutdown. Unwind both context managers.
    def terminated(*_):
        raise KeyboardInterrupt

    signal.signal(signal.SIGTERM, terminated)
    with tempfile.TemporaryDirectory(prefix="mcm-trade-host-") as directory:
        serve(args, Path(directory))


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        pass
