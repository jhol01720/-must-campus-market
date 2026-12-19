"""Build a clean, cloneable snapshot of the code under acceptance, including uncommitted inputs."""

import argparse
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]


def git(directory, *args):
    return subprocess.check_output(["git", "-C", directory, *args])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument(
        "--tested-bundle",
        type=Path,
        help="用已验收的源码作为快照的父提交",
    )
    args = parser.parse_args()
    out = args.output.resolve()
    if out.exists():
        parser.error("请指定新的 bundle 文件名")
    out.parent.mkdir(parents=True, exist_ok=True)
    names = git(ROOT, "ls-files", "-z", "--cached", "--others", "--exclude-standard")
    with tempfile.TemporaryDirectory(prefix="mcm-acceptance-source-") as tmp:
        checkout = Path(tmp) / "source"
        checkout.mkdir()
        git(checkout, "init", "-q", "-b", "acceptance")
        if args.tested_bundle:
            git(
                checkout,
                "fetch",
                "-q",
                str(args.tested_bundle.resolve()),
                "refs/heads/acceptance",
            )
            git(checkout, "update-ref", "refs/heads/acceptance", "FETCH_HEAD")
        for name in names.split(b"\0"):
            if not name:
                continue
            path = Path(os.fsdecode(name))
            src = ROOT / path
            if path.suffix == ".bundle" or not src.is_file():
                continue
            if src.is_symlink():
                raise ValueError(f"验收快照中意外的符号链接 {path}")
            dest = checkout / path
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dest)
        git(checkout, "add", "-f", ".")
        parent = git(ROOT, "rev-parse", "HEAD").decode().strip()
        git(
            checkout,
            "-c",
            "user.name=MCM acceptance",
            "-c",
            "user.email=acceptance@localhost",
            "-c",
            "commit.gpgsign=false",
            "commit",
            "-qm",
            f"Source snapshot (base {parent})",
        )
        git(checkout, "bundle", "create", str(out), "--all")
        git(checkout, "bundle", "verify", str(out))
        print(git(checkout, "rev-parse", "HEAD").decode().strip(), out)


if __name__ == "__main__":
    main()
