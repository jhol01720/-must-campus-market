"""Install the pinned c2patool binary locally, without admin privileges."""

import argparse
import os
from pathlib import Path
import platform
import shutil
import subprocess
import tarfile
import tempfile
from zipfile import ZipFile

if __package__:
    from .market_download import correct, download
else:
    from market_download import correct, download

ROOT = Path(__file__).resolve().parents[1]
TAG = "c2patool-v0.27.23"
ASSETS = {
    "Darwin": (
        "universal-apple-darwin.zip",
        "380647e657ed16bb7e61982bd52f6c0b49a1cd92f09dbef49febd0f4c439a673",
    ),
    "Linux": (
        "x86_64-unknown-linux-gnu.tar.gz",
        "7b8a09f85eeb4c8fe96ce00ffb6985209ebbb05fc39d6c13224a8b33547ba2a4",
    ),
}


def matches(binary):
    try:
        result = subprocess.run(
            [binary, "--version"], capture_output=True, timeout=15, text=True
        )
        return result.returncode == 0 and result.stdout.strip() == "c2patool 0.27.23"
    except (OSError, subprocess.TimeoutExpired):
        return False


def install(local):
    dest = ROOT / ".tools/c2patool/c2patool"
    dest.parent.mkdir(parents=True, exist_ok=True)
    configured = os.environ.get("MCM_C2PATOOL")
    if configured:
        if not matches(configured):
            raise SystemExit("MCM_C2PATOOL 需要指向 c2patool 0.27.23")
        return
    if local is None and matches(dest):
        return
    system = platform.system()
    if system not in ASSETS or (
        system == "Linux" and platform.machine().lower() not in {"x86_64", "amd64"}
    ):
        external = shutil.which("c2patool")
        if external and matches(external):
            return
        raise SystemExit(
            "当前架构没有预编译验签工具。请将匹配本机的 c2patool 0.27.23 路径设置为 MCM_C2PATOOL。"
        )
    suffix, expected = ASSETS[system]
    name = f"{TAG}-{suffix}"
    archive = local or dest.parent / name
    if local is None:
        download(
            archive,
            expected,
            f"https://github.com/contentauth/c2pa-rs/releases/download/{TAG}/{name}",
        )
    elif not correct(archive, expected):
        raise SystemExit("验签工具校验失败，未执行解压内容。")
    with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
        stage = Path(tmp) / "binary"
        member = "c2patool/c2patool"
        with stage.open("wb") as out:
            if system == "Darwin":
                with ZipFile(archive) as files, files.open(member) as f:
                    shutil.copyfileobj(f, out)
            else:
                with tarfile.open(archive) as files, files.extractfile(member) as f:
                    shutil.copyfileobj(f, out)
        stage.chmod(0o755)
        if not matches(stage):
            raise SystemExit("验签工具不能在此系统运行，原有安装未改动。")
        stage.replace(dest)
    print("c2patool 0.27.23")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path)
    install(parser.parse_args().archive)
