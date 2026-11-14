#!/usr/bin/env python3
"""Verify the received starter snapshot before editing. Standard library only."""
import hashlib
import json
from pathlib import Path
import sys

root = Path(__file__).resolve().parents[1]
manifest = root / 'PACKAGE_MANIFEST.json'
if not manifest.is_file():
    sys.exit('No PACKAGE_MANIFEST.json: verification applies to the exported starter ZIP.')
data = json.loads(manifest.read_text(encoding='utf-8'))
failures = []
for relative, expected in data['files'].items():
    path = (root / relative).resolve()
    if root not in path.parents or not path.is_file():
        failures.append(relative + ': missing or invalid path')
    elif hashlib.sha256(path.read_bytes()).hexdigest() != expected:
        failures.append(relative + ': changed')
if failures:
    print('\n'.join(failures), file=sys.stderr)
    sys.exit(1)
print(f"PASS {data['version']}: {len(data['files'])} files match SHA-256 manifest")
