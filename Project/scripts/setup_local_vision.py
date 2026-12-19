#!/usr/bin/env python3
"""Set up a private, local Qwen3-VL runner on macOS or Linux including WSL."""

import json
import os
from pathlib import Path
import platform
import socket
import subprocess
import tarfile
import tempfile
import time
import urllib.request

if __package__:
    from .market_download import download
else:
    from market_download import download

ROOT = Path(__file__).resolve().parents[1]
VERSION = "0.40.17"
MODEL = "qwen3-vl:2b-instruct"
ASSETS = {
    "darwin.tgz": "4b9db20d077c5a1e52fb4a6f2e6791f76ae945fd07c9b1a5647c82e927826653",
    "linux-amd64.tar.zst": "1df9d6228bac5a22e420b242708c0d10e5b886db97bab99d446a41760f4e79af",
    "linux-arm64.tar.zst": "0ec632480057cef6300459d1fa7dbbb3fc188b9a7d56cd0b0a72d05927d90ecc",
}


def asset(system, machine):
    if system == "Darwin":
        return "darwin.tgz"
    if system == "Linux":
        if machine.lower() in ("x86_64", "amd64"):
            return "linux-amd64.tar.zst"
        if machine.lower() in ("aarch64", "arm64"):
            return "linux-arm64.tar.zst"
    raise SystemExit("请安装对应架构的 Ollama 并设置 MCM_OLLAMA_BIN。")


def install(tools):
    override = os.getenv("MCM_OLLAMA_BIN")
    if override:
        if not os.access(override, os.X_OK) or not Path(override).is_file():
            raise SystemExit("MCM_OLLAMA_BIN 指向的程序不可用")
        return Path(override).resolve()
    target = tools / "ollama"
    if os.access(target / "ollama", os.X_OK):
        return target / "ollama"
    suffix = asset(platform.system(), platform.machine())
    archive = tools / f"ollama-v{VERSION}-{suffix}"
    download(
        archive,
        ASSETS[suffix],
        f"https://github.com/ollama/ollama/releases/download/v{VERSION}/ollama-{suffix}",
    )
    with tempfile.TemporaryDirectory(dir=tools) as tmp:
        stage = Path(tmp) / "runner"
        stage.mkdir()
        if suffix.endswith(".tgz"):
            with tarfile.open(archive) as handle:
                handle.extractall(stage, filter="data")
        else:
            subprocess.run(
                [
                    "tar",
                    "--zstd",
                    "--no-same-owner",
                    "--no-same-permissions",
                    "-xf",
                    archive,
                    "-C",
                    stage,
                ],
                check=True,
            )
            (stage / "ollama").symlink_to("bin/ollama")
        if not os.access(stage / "ollama", os.X_OK):
            raise SystemExit("安装包中缺少可执行的 Ollama。请检查解压工具和磁盘空间。")
        if target.exists() and any(target.iterdir()):
            raise SystemExit("原有 .tools/ollama 目录不完整。请先移走该目录后再试。")
        stage.replace(target)
    return target / "ollama"


def main():
    tools = ROOT / ".tools"
    tools.mkdir(exist_ok=True)
    binary = install(tools)
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        host = f"127.0.0.1:{probe.getsockname()[1]}"
    env = os.environ.copy()
    env.update(
        OLLAMA_HOST=host,
        OLLAMA_NO_CLOUD="1",
        OLLAMA_MODELS=str(tools / "models"),
        OLLAMA_NUM_PARALLEL="1",
        OLLAMA_CONTEXT_LENGTH="4096",
    )
    env.pop("OLLAMA_API_KEY", None)
    local = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with (tools / "ollama-setup.log").open("a") as log:
        process = subprocess.Popen(
            [str(binary), "serve"], env=env, stdout=log, stderr=subprocess.STDOUT
        )
        try:
            for _ in range(300):
                if process.poll() is not None:
                    raise SystemExit("Ollama 启动失败，查看 .tools/ollama-setup.log")
                try:
                    with local.open(f"http://{host}/api/tags", timeout=2) as response:
                        models = json.load(response)["models"]
                    break
                except OSError:
                    time.sleep(0.1)
            else:
                raise SystemExit("Ollama 启动超时")
            if not any(m.get("name") == MODEL for m in models):
                subprocess.run([str(binary), "pull", MODEL], env=env, check=True)
            subprocess.run(
                [str(binary), "show", MODEL],
                env=env,
                stdout=subprocess.DEVNULL,
                check=True,
            )
            print("本地看图生成已就绪，使用 Qwen3-VL 2B Instruct。", flush=True)
        finally:
            process.terminate()
            try:
                process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()


if __name__ == "__main__":
    main()
