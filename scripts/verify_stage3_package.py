#!/usr/bin/env python3
"""Verify SHA-256 inventory before editing/building; standard library only."""
import hashlib
import json
from pathlib import Path, PurePosixPath
import sys
root = Path(__file__).resolve().parents[1]
try:
    data = json.loads((root/'PACKAGE_MANIFEST.json').read_text(encoding='utf-8'))
    files = data['files']
    errors = []
    for relative, expected in files.items():
        p = PurePosixPath(relative)
        if p.is_absolute() or '..' in p.parts or str(p) != relative:
            errors.append(f'{relative}: unsafe path'); continue
        path = root / relative
        if path.is_symlink() or not path.is_file(): errors.append(f'{relative}: missing or symlink')
        elif hashlib.sha256(path.read_bytes()).hexdigest() != expected: errors.append(f'{relative}: changed')
    # Strict for a freshly extracted package, before builds create extra files.
    actual = {p.relative_to(root).as_posix() for p in root.rglob('*') if p.is_file()}
    extras = actual - set(files) - {'PACKAGE_MANIFEST.json'}
    errors.extend(f'{p}: unexpected file (verify before building)' for p in sorted(extras))
    if errors: sys.exit('\n'.join(errors))
except (OSError, ValueError, KeyError) as exc:
    sys.exit(f'FAIL package manifest: {exc}')
print(f"PASS {data['version']}: {len(files)} files match SHA-256 manifest")
