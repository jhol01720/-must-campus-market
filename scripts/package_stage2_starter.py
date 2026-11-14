#!/usr/bin/env python3
"""Export the two Word handoffs and source snapshot; no Git metadata/binaries.

Run only after testing the source and visually checking both Word documents.
Then test again in a freshly extracted ZIP to catch missing dependencies.
"""
import argparse
import hashlib
import json
import posixpath
import re
from pathlib import Path
import subprocess
import zipfile

ROOT = Path(__file__).resolve().parents[1]
VERSION = 'S2-B1-20261115'
WORDS = ['docs/handoffs/第二阶段分工表_一次交付版.docx',
         'docs/handoffs/A同学第二阶段执行指南.docx']


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('output', type=Path)
    args = parser.parse_args()
    files = {}
    suffixes = {'.c', '.h', '.py', '.sh', '.json', '.md', '.txt'}
    for folder in ['include', 'src', 'scripts', 'tests', 'docs', 'data/seed']:
        for path in sorted((ROOT / folder).rglob('*')):
            if not path.is_file() or path.is_symlink() or path.suffix not in suffixes:
                continue
            relative = path.relative_to(ROOT).as_posix()
            if any(part.startswith('.') or part == '__pycache__' for part in path.relative_to(ROOT).parts):
                continue
            if relative.startswith('tests/results/local/') or relative.startswith('docs/plans/'):
                continue
            files[relative] = path.read_bytes()
    for relative in ['Makefile', 'README.md', 'CONTRIBUTING.md', '.gitignore'] + WORDS:
        files[relative] = (ROOT / relative).read_bytes()
    # The full repository retains the historical plans. The handoff contains
    # exactly the two current Word documents; omit those three historical links.
    readme = files['README.md'].decode('utf-8')
    files['README.md'] = '\n'.join(line for line in readme.split('\n')
                                  if '](docs/plans/' not in line).encode('utf-8')
    files['START_HERE.txt'] = (ROOT / 'docs/stage2-starter.md').read_bytes()
    base = subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=ROOT, text=True).strip()
    # Historical Word references point to their verified Git version, while
    # the ZIP includes exactly the two current handoff documents.
    for name, content in list(files.items()):
        if not name.endswith('.md'):
            continue
        def historic_link(match):
            label, target = match.group(1), match.group(2)
            if '://' in target or target.startswith('#'):
                return match.group(0)
            normalized = posixpath.normpath(posixpath.join(posixpath.dirname(name), target.split('#')[0]))
            if normalized.startswith('tests/results/local/'):
                return label + '（原开发目录日志，未附）'
            if not normalized.startswith('docs/plans/'):
                return match.group(0)
            subprocess.run(['git', 'cat-file', '-e', base + ':' + normalized], cwd=ROOT, check=True)
            return '[' + label + '](https://github.com/jhol01720/-must-campus-market/blob/' + base + '/' + normalized + ')'
        files[name] = re.sub(r'\[([^\]]+)\]\(([^)]+)\)', historic_link, content.decode('utf-8')).encode('utf-8')
    files['PACKAGE_VERSION.txt'] = (
        f'{VERSION}\nHistorical Git base: {base}\n'
        'This exported working-tree snapshot includes changes beyond that commit.\n'
        'PACKAGE_MANIFEST.json identifies the exact supplied files. No .git included.\n'
    ).encode('utf-8')
    manifest = {'version': VERSION, 'historical_git_base': base,
                'files': {name: hashlib.sha256(content).hexdigest() for name, content in sorted(files.items())}}
    files['PACKAGE_MANIFEST.json'] = (json.dumps(manifest, ensure_ascii=False, indent=2) + '\n').encode('utf-8')
    assert sorted(name for name in files if name.endswith('.docx')) == sorted(WORDS)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(args.output, 'w', compression=zipfile.ZIP_DEFLATED, compresslevel=9) as archive:
        for name, content in sorted(files.items()):
            entry = zipfile.ZipInfo(f'mcm-stage2-A-{VERSION}/{name}', date_time=(2026, 11, 15, 0, 0, 0))
            entry.compress_type = zipfile.ZIP_DEFLATED
            entry.external_attr = 0o100644 << 16
            archive.writestr(entry, content)
    digest = hashlib.sha256(args.output.read_bytes()).hexdigest()
    args.output.with_suffix('.zip.sha256').write_text(f'{digest}  {args.output.name}\n', encoding='utf-8')
    print(json.dumps({'output': str(args.output.resolve()), 'files': len(files),
                      'bytes': args.output.stat().st_size, 'sha256': digest}, ensure_ascii=False))


if __name__ == '__main__':
    main()
