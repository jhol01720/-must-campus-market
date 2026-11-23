#!/usr/bin/env python3
"""Install pinned official Ollama on macOS and pull the free local Qwen model.
Downloads ~179 MB runner + ~1.9 GB weights once. No accounts, keys, or cloud API.
"""

import hashlib
import os
from pathlib import Path
import platform
import subprocess
import tarfile
import time
import urllib.request

ROOT = Path(__file__).resolve().parents[1]
VERSION = "0.40.17"
URL = f"https://github.com/ollama/ollama/releases/download/v{VERSION}/ollama-darwin.tgz"
SHA = "4b9db20d077c5a1e52fb4a6f2e6791f76ae945fd07c9b1a5647c82e927826653"


def main():
    tools = ROOT / ".tools"
    tools.mkdir(exist_ok=True)
    override = os.getenv("MCM_OLLAMA_BIN")
    binary = Path(override) if override else tools / "ollama/ollama"
    if not binary.exists():
        if override:
            raise SystemExit("MCM_OLLAMA_BIN 指向的文件不存在")
        if platform.system() != "Darwin":
            raise SystemExit(
                "请从 https://ollama.com/download 安装本机 Ollama，设置 MCM_OLLAMA_BIN 后启动本项目。"
            )
        archive = tools / f"ollama-v{VERSION}.tgz"
        if not archive.exists():
            print("Downloading official Ollama runner (~179 MB)...", flush=True)
            subprocess.run(
                ["curl", "-fL", "--retry", "2", URL, "-o", str(archive)], check=True
            )
        if hashlib.sha256(archive.read_bytes()).hexdigest() != SHA:
            raise SystemExit(
                "运行包校验失败，请删除该下载包后重新执行；未执行解压内容。"
            )
        binary.parent.mkdir(exist_ok=True)
        with tarfile.open(archive) as handle:
            handle.extractall(binary.parent, filter="data")
    env = os.environ.copy()
    env.update(
        OLLAMA_HOST="127.0.0.1:11435",
        OLLAMA_NO_CLOUD="1",
        OLLAMA_MODELS=str(tools / "models"),
        OLLAMA_NUM_PARALLEL="1",
        OLLAMA_CONTEXT_LENGTH="4096",
    )
    env.pop("OLLAMA_API_KEY", None)
    process = None
    import socket

    with socket.socket() as probe:
        try:
            probe.connect(("127.0.0.1", 11435))
            already = True
        except OSError:
            already = False
    log = (tools / "ollama-setup.log").open("a")
    try:
        if not already:
            process = subprocess.Popen(
                [str(binary), "serve"], env=env, stdout=log, stderr=subprocess.STDOUT
            )
            for _ in range(100):
                if process.poll() is not None:
                    raise SystemExit("Ollama 启动失败，查看 .tools/ollama-setup.log")
                try:
                    urllib.request.urlopen(
                        "http://127.0.0.1:11435/api/version", timeout=1
                    ).close()
                    break
                except OSError:
                    time.sleep(0.1)
            else:
                raise SystemExit("Ollama 启动超时")
        subprocess.run(
            [str(binary), "pull", "qwen3-vl:2b-instruct"], env=env, check=True
        )
        print(
            "Ready: local Qwen3-VL 2B Instruct. Run .venv/bin/python scripts/run_web_demo.py",
            flush=True,
        )
    finally:
        if process:
            process.terminate()
            try:
                process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()
        log.close()


if __name__ == "__main__":
    main()
