#!/usr/bin/env python3
"""Export the frozen S4-B1 working-tree snapshot; exclude builds/runtime/secrets."""
import hashlib
import json
from pathlib import Path
import posixpath
import re
import subprocess
import sys
import zipfile

ROOT = Path(__file__).resolve().parents[1]
VERSION = "S4-B1-20261120"
if len(sys.argv) != 2:
    sys.exit("Usage: package_stage4_starter.py OUTPUT.zip")
out = Path(sys.argv[1]).resolve()
files = {}
for directory in ("include", "src", "tests", "scripts", "docs"):
    for path in sorted((ROOT / directory).rglob("*")):
        name = path.relative_to(ROOT).as_posix()
        if not path.is_file() or path.is_symlink():
            continue
        if any(p.startswith(".") or p == "__pycache__" for p in path.relative_to(ROOT).parts):
            continue
        if name.startswith(("tests/results/local/", "tests/results/stage4-a/", "docs/plans/")):
            continue
        if path.suffix not in {".c", ".h", ".py", ".sh", ".md", ".json", ".log", ".txt", ".diff"}:
            continue
        files[name] = path.read_bytes()
for name in ("Makefile", "README.md", "CONTRIBUTING.md", ".gitignore"):
    files[name] = (ROOT / name).read_bytes()
for name, content in list(files.items()):
    if not name.endswith(".md"):
        continue

    def historical_link(match):
        label, target = match.groups()
        if "://" in target or target.startswith("#"):
            return match.group(0)
        resolved = posixpath.normpath(posixpath.join(posixpath.dirname(name), target.split("#")[0]))
        if resolved.endswith(".docx") and resolved not in files:
            return label + "（历史文档，开工包不附）"
        return match.group(0)

    files[name] = re.sub(r"\[([^\]]+)\]\(([^)]+)\)", historical_link,
                         content.decode("utf-8")).encode("utf-8")
base = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()
files["START_HERE.txt"] = files["docs/stage4-starter.md"]
files["PACKAGE_VERSION.txt"] = (f"{VERSION}\nBaseline commit: {base}\n"
    "Working-tree snapshot includes B's uncommitted stage-4 changes.\n"
    "A concurrency suite is NOT IMPLEMENTED; B fixture tests are not final acceptance.\n"
    "Exact content: PACKAGE_MANIFEST.json\n").encode()
manifest = {"version": VERSION, "baseline_commit": base, "snapshot": "working-tree",
            "files": {name: hashlib.sha256(content).hexdigest() for name, content in sorted(files.items())}}
files["PACKAGE_MANIFEST.json"] = (json.dumps(manifest, ensure_ascii=False, indent=2)+"\n").encode()
out.parent.mkdir(parents=True, exist_ok=True)
with zipfile.ZipFile(out, "x", zipfile.ZIP_DEFLATED, compresslevel=9) as archive:
    for name, content in sorted(files.items()):
        info = zipfile.ZipInfo(f"mcm-stage4-A-{VERSION}/{name}", date_time=(2026, 11, 20, 0, 0, 0))
        info.compress_type = zipfile.ZIP_DEFLATED
        info.external_attr = 0o100644 << 16
        archive.writestr(info, content)
digest = hashlib.sha256(out.read_bytes()).hexdigest()
out.with_suffix(".zip.sha256").write_text(f"{digest}  {out.name}\n")
print(f"{out}\n{len(files)} files; SHA-256 {digest}")
