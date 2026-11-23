#!/usr/bin/env python3
"""Package A's script, completed handoff and real logs; never infer test success."""
from pathlib import Path
import sys
import zipfile

root = Path(__file__).resolve().parents[1]
if len(sys.argv) != 2:
    sys.exit("Usage: package_stage4_a.py OUTPUT.zip")
script = root / "tests/test_stage4_concurrency.py"
handoff = root / "docs/handoffs/stage4-a-delivery.md"
if "NOT IMPLEMENTED" in script.read_text():
    sys.exit("REFUSED: concurrency script is still the starter skeleton")
if any(word in handoff.read_text() for word in ("待填写", "待 A 实现及实测")):
    sys.exit("REFUSED: fill the handoff with actual results, including failures/not run")
logs = sorted((root / "tests/results/stage4-a").glob("*.log"))
if not logs or any(p.is_symlink() or not p.stat().st_size for p in logs):
    sys.exit("REFUSED: attach nonempty original test logs")
if any(password in p.read_text(errors="replace") for p in logs for password in ("test123", "demo123")):
    sys.exit("REFUSED: logs contain the test password; remove credential output and rerun")
out = Path(sys.argv[1]).resolve()
with zipfile.ZipFile(out, "x", zipfile.ZIP_DEFLATED) as archive:
    for path in [script, handoff, *logs]:
        archive.write(path, path.relative_to(root).as_posix())
print(f"Created {out}; results remain exactly as A recorded, not certified by packaging")
