#!/usr/bin/env python3
"""Package exactly A's two deliverable files, retaining project-relative paths."""
from pathlib import Path
import sys
import zipfile
root = Path(__file__).resolve().parents[1]
if len(sys.argv) != 2:
    sys.exit('Usage: python3 scripts/package_stage3_a.py OUTPUT.zip')
out = Path(sys.argv[1])
with zipfile.ZipFile(out, 'x', zipfile.ZIP_DEFLATED) as z:
    for name in ['src/client/udp_listener.c', 'docs/handoffs/stage3-a-delivery.md']:
        z.write(root / name, name)
print(f'Created {out}: exactly two files; only send after recording actual tests.')
