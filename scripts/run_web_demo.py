#!/usr/bin/env python3
"""Start the isolated web demo. Ctrl-C stops only child processes started here."""

import argparse
import os
from pathlib import Path
import signal
import shutil
import socket
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--tcp-port", type=int, default=24030)
    parser.add_argument("--data-dir", type=Path, default=ROOT / "data/runtime/web")
    parser.add_argument("--no-ai", action="store_true")
    args = parser.parse_args()
    if not (ROOT / "web/dist/index.html").exists():
        raise SystemExit("请先运行 npm --prefix web run build")
    if not (ROOT / "bin/mcm-server").exists():
        raise SystemExit("请先运行 make all udp-listener")
    for port in (args.port, args.tcp_port):
        with socket.socket() as sock:
            # Match C/uvicorn behavior: TIME_WAIT is not a live listener.
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            try:
                sock.bind(("127.0.0.1", port))
            except OSError:
                raise SystemExit(f"端口 {port} 已占用；选择其他端口，不会停止已有服务")
    data = args.data_dir.resolve()
    data.mkdir(parents=True, exist_ok=True)
    logs = data / "logs"
    logs.mkdir(exist_ok=True)
    env = os.environ.copy()
    env.update(
        MCM_C_HOST="127.0.0.1",
        MCM_C_PORT=str(args.tcp_port),
        MCM_MEDIA_DIR=str(data / "media"),
        MCM_ALLOWED_ORIGINS=f"http://127.0.0.1:{args.port},http://localhost:{args.port},http://127.0.0.1:5173,http://localhost:5173",
    )
    # Child processes never inherit keys for paid model services.
    for name in (
        "OPENAI_API_KEY",
        "DASHSCOPE_API_KEY",
        "MCM_VISION_API_KEY",
        "OLLAMA_API_KEY",
    ):
        env.pop(name, None)
    env.update(
        OLLAMA_NO_CLOUD="1",
        OLLAMA_HOST="127.0.0.1:11435",
        OLLAMA_MODELS=str(ROOT / ".tools/models"),
        OLLAMA_NUM_PARALLEL="1",
        OLLAMA_CONTEXT_LENGTH="4096",
        MCM_OLLAMA_HOST="http://127.0.0.1:11435",
    )
    if args.no_ai:
        env["MCM_VISION_DISABLED"] = "1"
    processes = []
    handles = []

    def stop(*_):
        raise KeyboardInterrupt

    signal.signal(signal.SIGTERM, stop)
    try:
        commands = [
            (
                "c-server",
                [
                    str(ROOT / "bin/mcm-server"),
                    str(args.tcp_port),
                    "--bind-host",
                    "127.0.0.1",
                    "--snapshot",
                    str(data / "market.snapshot"),
                    "--no-udp",
                ],
            ),
            (
                "gateway",
                [
                    sys.executable,
                    "-m",
                    "uvicorn",
                    "gateway.app:app",
                    "--host",
                    "127.0.0.1",
                    "--port",
                    str(args.port),
                    "--workers",
                    "1",
                ],
            ),
        ]
        if not args.no_ai:
            with socket.socket() as probe:
                try:
                    probe.connect(("127.0.0.1", 11435))
                    ollama_running = True
                except OSError:
                    ollama_running = False
            if not ollama_running:
                binary = os.getenv("MCM_OLLAMA_BIN") or (
                    str(ROOT / ".tools/ollama/ollama")
                    if (ROOT / ".tools/ollama/ollama").exists()
                    else shutil.which("ollama")
                )
                if binary:
                    commands.insert(0, ("ollama", [binary, "serve"]))
                else:
                    print(
                        "本地模型未安装：可手填发布；运行 scripts/setup_local_vision.py 安装免费 Qwen。",
                        flush=True,
                    )
        for label, command in commands:
            log = (logs / f"{label}.log").open("a")
            handles.append(log)
            processes.append(
                subprocess.Popen(
                    command, cwd=ROOT, env=env, stdout=log, stderr=subprocess.STDOUT
                )
            )
        deadline = time.monotonic() + 15
        import urllib.request

        while time.monotonic() < deadline:
            if any(p.poll() is not None for p in processes):
                raise RuntimeError(f"启动失败，日志：{logs}")
            try:
                with urllib.request.urlopen(
                    f"http://127.0.0.1:{args.port}/api/health", timeout=1
                ) as response:
                    if response.status == 200:
                        break
            except OSError:
                time.sleep(0.1)
        else:
            raise RuntimeError("网页启动超时")
        print(f"MUST Campus Market: http://127.0.0.1:{args.port}", flush=True)
        print(f"Data: {data}\nCtrl-C stops this demo; data is retained.", flush=True)
        while all(p.poll() is None for p in processes):
            time.sleep(0.25)
        raise RuntimeError(f"服务意外退出，查看 {logs}")
    except KeyboardInterrupt:
        print("\nStopping demo.", flush=True)
    finally:
        for process in processes:
            if process.poll() is None:
                process.terminate()
        for process in processes:
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=3)
        for handle in handles:
            handle.close()


if __name__ == "__main__":
    main()
