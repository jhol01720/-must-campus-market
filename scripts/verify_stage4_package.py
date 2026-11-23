#!/usr/bin/env python3
"""Verify a freshly unpacked S4-B1 archive before editing/building."""
import hashlib
import json
from pathlib import Path, PurePosixPath
import sys

root = Path(__file__).resolve().parents[1]
try:
    data = json.loads((root / "PACKAGE_MANIFEST.json").read_text())
    if data["version"] != "S4-B1-20261120":
        sys.exit("FAIL unexpected package version")
    errors = []
    for name, expected in data["files"].items():
        part = PurePosixPath(name)
        if part.is_absolute() or ".." in part.parts or str(part) != name:
            errors.append(f"unsafe path: {name}")
            continue
        path = root / name
        if path.is_symlink() or not path.is_file():
            errors.append(f"missing/symlink: {name}")
        elif hashlib.sha256(path.read_bytes()).hexdigest() != expected:
            errors.append(f"changed: {name}")
    actual = {p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file()}
    for name in sorted(actual - set(data["files"]) - {"PACKAGE_MANIFEST.json"}):
        errors.append(f"unexpected file (verify before build): {name}")
    if errors:
        sys.exit("\n".join(errors))
except (OSError, ValueError, KeyError) as error:
    sys.exit(f"FAIL manifest: {error}")
print(f"PASS {data['version']}: {len(data['files'])} files match SHA-256 manifest")
