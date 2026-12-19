#!/usr/bin/env python3
"""Start the isolated web demo. Ctrl-C stops only child processes started here."""

import argparse
from datetime import datetime
import fcntl
import os
from pathlib import Path
import signal
import shutil
import socket
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]


def classroom_directory(runtime, reset):
    data = runtime / "classroom"
    runtime.mkdir(parents=True, exist_ok=True)
    lock = (runtime / ".classroom.lock").open("a")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        raise SystemExit("请先停止运行中的测试环境") from None
    if data.is_symlink() or (data.exists() and not (data / ".classroom").is_file()):
        raise SystemExit("测试目录缺少标记或为符号链接，已停止以保护原数据")
    if data.exists() and (reset or not (data / ".seeded").exists()):
        backup = runtime / (
            "classroom-backup-" + datetime.now().strftime("%Y%m%d-%H%M%S-%f")
        )
        data.rename(backup)
        print(f"上次测试数据已保留在 {backup}", flush=True)
    data.mkdir(mode=0o700, exist_ok=True)
    (data / ".classroom").touch()
    if any(
        (data / f).is_symlink()
        for f in ("campus.sqlite3", "media", "market.snapshot", "logs")
    ):
        raise SystemExit("测试数据目录不允许使用符号链接")
    return data, lock


def wait_for_market(process, log_path, offset, port, timeout=15):
    # The native service binds its socket before creating the tables. Its flushed
    # readiness line comes after campus_open. Ignore lines from previous runs.
    deadline = time.monotonic() + timeout
    ready = f"MCM server listening on 127.0.0.1:{port}".encode()
    with log_path.open("rb") as reader:
        reader.seek(offset)
        while time.monotonic() < deadline:
            if process.poll() is not None:
                raise RuntimeError(f"交易服务启动失败，查看 {log_path}")
            if ready in reader.read().splitlines():
                return
            time.sleep(0.05)
            reader.seek(offset)
    raise RuntimeError(f"交易数据未能及时就绪，查看 {log_path}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int)
    parser.add_argument("--open-browser", action="store_true", help="服务就绪后打开本机浏览器")
    parser.add_argument("--tcp-port", type=int)
    parser.add_argument("--data-dir", type=Path)
    parser.add_argument("--no-ai", action="store_true")
    parser.add_argument(
        "--test-mode", action="store_true", help="仅在本机独立目录使用模拟邮箱"
    )
    parser.add_argument(
        "--reset-test", action="store_true", help="备份测试目录并恢复预置样例"
    )
    args = parser.parse_args()
    if args.reset_test and not args.test_mode:
        parser.error("--reset-test 仅限 --test-mode")
    if args.test_mode and args.data_dir:
        parser.error("测试环境使用固定的独立目录，不能指定 --data-dir")
    args.port = args.port or (8001 if args.test_mode else 8000)
    args.tcp_port = args.tcp_port or (24031 if args.test_mode else 24030)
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
    runtime = ROOT / "data/runtime"
    if args.test_mode:
        data, classroom_lock = classroom_directory(runtime, args.reset_test)
    else:
        classroom_lock = None
        data = (args.data_dir or runtime / "web").resolve()
        if (data / ".classroom").exists() or data == (runtime / "classroom").resolve():
            raise SystemExit("正式服务不能使用测试数据目录")
        data.mkdir(parents=True, exist_ok=True)
    logs = data / "logs"
    logs.mkdir(exist_ok=True)
    env = os.environ.copy()
    env.update(
        MCM_CAMPUS_DB=str(data / "campus.sqlite3"),
        MCM_C_HOST="127.0.0.1",
        MCM_C_PORT=str(args.tcp_port),
        MCM_MEDIA_DIR=str(data / "media"),
        MCM_ALLOWED_ORIGINS=f"http://127.0.0.1:{args.port},http://localhost:{args.port},http://127.0.0.1:5173,http://localhost:5173",
    )
    # Do not inherit classroom privileges when starting the real service.
    env.pop("MCM_CLASSROOM_REVIEWER", None)
    if args.test_mode:
        env.update(
            MCM_CLASSROOM_REVIEWER="1",
            MCM_CASE_STAFF_IDS="",
            MCM_CASE_STAFF_EMAILS="",
            MCM_ALLOWED_ORIGINS=f"http://127.0.0.1:{args.port},http://localhost:{args.port}",
        )
        for key in list(env):
            if key.startswith("MCM_SMTP_"):
                env.pop(key)
    # Child processes never inherit keys for paid model services.
    for name in (
        "OPENAI_API_KEY",
        "DASHSCOPE_API_KEY",
        "MCM_VISION_API_KEY",
        "OLLAMA_API_KEY",
    ):
        env.pop(name, None)
    # Keep separate runs independent. Closing a demo must not stop the real
    # site's local vision backend or attach it to an unrelated local listener.
    with socket.socket() as probe:
        try:
            probe.bind(("127.0.0.1", 11435 if 11435 not in (args.port, args.tcp_port) else 0))
        except OSError:
            probe.bind(("127.0.0.1", 0))
        vision_address = f"127.0.0.1:{probe.getsockname()[1]}"
    env.update(
        OLLAMA_NO_CLOUD="1",
        OLLAMA_HOST=vision_address,
        OLLAMA_MODELS=str(ROOT / ".tools/models"),
        OLLAMA_NUM_PARALLEL="1",
        OLLAMA_CONTEXT_LENGTH="4096",
        MCM_OLLAMA_HOST="http://" + vision_address,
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
                    "--database",
                    str(data / "campus.sqlite3"),
                    "--no-udp",
                ],
            ),
            (
                "gateway",
                [
                    sys.executable,
                    "-m",
                    "uvicorn",
                    *(
                        ["gateway.classroom:create_classroom", "--factory"]
                        if args.test_mode
                        else ["gateway.app:app"]
                    ),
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
            binary = os.getenv("MCM_OLLAMA_BIN") or (
                str(ROOT / ".tools/ollama/ollama")
                if (ROOT / ".tools/ollama/ollama").exists()
                else shutil.which("ollama")
            )
            if binary:
                commands.insert(0, ("ollama", [binary, "serve"]))
            else:
                env["MCM_VISION_DISABLED"] = "1"
                print("本机尚未安装看图生成工具。请从启动菜单选择 3 安装。", flush=True)
        for label, command in commands:
            log_path = logs / f"{label}.log"
            log = log_path.open("ab")
            offset = log.tell()
            handles.append(log)
            processes.append(
                subprocess.Popen(
                    command, cwd=ROOT, env=env, stdout=log, stderr=subprocess.STDOUT
                )
            )
            if label == "c-server":
                wait_for_market(processes[-1], log_path, offset, args.tcp_port)
        # A fresh classroom also provisions six accounts and checks three photos.
        first_start = args.test_mode and not (data / '.seeded').exists()
        deadline = time.monotonic() + (120 if first_start else 45)
        import urllib.request

        local = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        while time.monotonic() < deadline:
            if any(p.poll() is not None for p in processes):
                raise RuntimeError(f"启动失败，日志：{logs}")
            try:
                with local.open(
                    f"http://127.0.0.1:{args.port}/api/health", timeout=1
                ) as response:
                    if response.status == 200:
                        break
            except OSError:
                time.sleep(0.1)
        else:
            raise RuntimeError("网页启动超时")
        if args.test_mode:
            print(
                "测试环境 · stuA 至 stuE · 模拟验证码见页面收件箱 · 不发送真实邮件",
                flush=True,
            )
        print(f"MUST Campus Market: http://127.0.0.1:{args.port}", flush=True)
        print(f"Data: {data}\nCtrl-C stops this demo; data is retained.", flush=True)
        if args.open_browser:
            from market_tools import open_browser
            open_browser(args.port)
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
        if classroom_lock:
            classroom_lock.close()
        for handle in handles:
            handle.close()


if __name__ == "__main__":
    main()
