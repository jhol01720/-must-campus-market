"""Keep WSL binaries, private settings and SQLite databases off Windows-mounted drives."""

from __future__ import annotations

import hashlib
import os
from pathlib import Path
import shutil
import tempfile


def prepare(source: Path, base: Path) -> Path:
    manifest = (source / "SHA256SUMS.txt").read_bytes()
    # Isolate releases. Reopening the same package reuses its own data, even if moved.
    dest = base / hashlib.sha256(manifest).hexdigest()[:20]
    base.mkdir(mode=0o700, parents=True, exist_ok=True)
    if dest.exists():
        if (dest / "SHA256SUMS.txt").read_bytes() != manifest:
            raise ValueError("安装目录不完整，请另选目录解压")
        return dest
    with tempfile.TemporaryDirectory(dir=base) as tmp:
        stage = Path(tmp) / "app"
        stage.mkdir(mode=0o700)
        for line in manifest.decode("utf-8").splitlines():
            expected, name = line.split("  ", 1)
            path = Path(name)
            if (
                not name
                or "\\" in name
                or path.is_absolute()
                or ".." in path.parts
                or any(
                    (s.startswith(".env") and name != "gateway/.env.example")
                    or s in {"runtime", ".tools", ".venv", ".git"}
                    for s in path.parts
                )
            ):
                raise ValueError(f"不安全的文件名 {name}")
            src = source / path
            if src.is_symlink() or not src.resolve().is_relative_to(source.resolve()):
                raise ValueError(f"文件位置不正确 {name}")
            target = stage / path
            target.parent.mkdir(exist_ok=True, parents=True)
            shutil.copyfile(src, target)
            with target.open("rb") as data:
                if hashlib.file_digest(data, "sha256").hexdigest() != expected:
                    raise ValueError(f"{name} 校验失败，请重新解压完整交付包")
            if target.suffix in (".sh", ".command", ".zsh"):
                target.chmod(0o700)
        for required in (
            "scripts/start_market.sh",
            "scripts/run_web_demo.py",
            "web/dist/index.html",
            "Makefile",
        ):
            if not (stage / required).is_file():
                raise ValueError(f"交付包缺少 {required}")
        (stage / "SHA256SUMS.txt").write_bytes(manifest)
        stage.rename(dest)
    return dest


if __name__ == "__main__":
    os.umask(0o077)
    try:
        print(
            prepare(
                Path(__file__).resolve().parents[1],
                Path.home() / ".local" / "share" / "must-campus-market",
            )
        )
    except (OSError, ValueError) as error:
        raise SystemExit(f"无法准备 Ubuntu 工作目录。{error}") from None
