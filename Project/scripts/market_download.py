"""Resume a verified release file without running network-supplied installers."""

import hashlib
import os
from pathlib import Path
import subprocess


def correct(path, expected):
    if not path.is_file():
        return False
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest() == expected


def download(path: Path, expected: str, url: str):
    if correct(path, expected):
        return
    if path.exists():
        raise SystemExit(f"安装文件校验失败，请移走后重试。{path}")
    part = path.with_name(path.name + ".part")
    if not correct(part, expected):
        command = [
            "curl",
            "--proto",
            "=https",
            "--proto-redir",
            "=https",
            "--fail",
            "--location",
            "--retry",
            "3",
            "--connect-timeout",
            "30",
            "--speed-time",
            "90",
            "--speed-limit",
            "256",
            "--progress-bar",
        ]
        if url.startswith("https://api.github.com/repos/"):
            command.extend(["--header", "Accept: application/vnd.github.raw+json"])
        # curl 33/416 means the server cannot resume at the local offset.
        result = subprocess.run([*command, "-C", "-", "-o", part, url])
        if result.returncode in (33, 36) or (
            result.returncode == 22 and part.is_file() and part.stat().st_size
        ):
            subprocess.run([*command, "-o", part, url], check=True)
        elif result.returncode:
            raise SystemExit(f"下载未完成。网络恢复后重新选择安装即可续传。{path.name}")
    if not correct(part, expected):
        part.rename(part.with_suffix(".unverified"))
        raise SystemExit(f"{path.name} 文件校验失败，未执行。请检查网络后重试。")
    os.replace(part, path)
