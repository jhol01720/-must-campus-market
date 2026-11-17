#!/usr/bin/env python3
"""B export after tests and Word page QA. No generated/secret/history bundles."""
import hashlib
import json
import posixpath
import re
from pathlib import Path
import subprocess
import sys
import zipfile
ROOT = Path(__file__).resolve().parents[1]
VERSION = 'S3-B1-20261118'
WORDS = ['docs/handoffs/第三阶段分工表_一次交付版.docx', 'docs/handoffs/A同学第三阶段执行指南.docx']
if len(sys.argv) != 2: sys.exit('Usage: python3 scripts/package_stage3_starter.py OUTPUT.zip')
out = Path(sys.argv[1]).resolve()
files = {}
for folder in ['src','include','tests','scripts','docs']:
    for p in sorted((ROOT/folder).rglob('*')):
        rel=p.relative_to(ROOT).as_posix()
        if not p.is_file() or p.is_symlink(): continue
        if any(x.startswith('.') or x=='__pycache__' for x in p.relative_to(ROOT).parts): continue
        if '/results/local/' in rel or rel.startswith('docs/plans/'): continue
        if p.suffix not in {'.c','.h','.py','.sh','.json','.md','.log','.txt'}: continue
        # Keep source, test vectors and evidence; omit old starter export utilities.
        if p.name in {'package_stage2_starter.py','verify_starter.py'}: continue
        files[rel]=p.read_bytes()
for rel in ['Makefile','README.md','CONTRIBUTING.md','.gitignore']+WORDS:
    files[rel]=(ROOT/rel).read_bytes()
# References to historical Word plans are kept as clearly marked text;
# only the two stage-3 Word handoffs belong in this starter package.
for name, content in list(files.items()):
    if not name.endswith('.md'): continue
    def link(match):
        label, target = match.group(1), match.group(2)
        if '://' in target or target.startswith('#'): return match.group(0)
        resolved = posixpath.normpath(posixpath.join(posixpath.dirname(name), target.split('#')[0]))
        if resolved.endswith('.docx') and resolved not in files:
            return label + '（历史资料，开工包不附）'
        return match.group(0)
    files[name] = re.sub(r'\[([^\]]+)\]\(([^)]+)\)', link, content.decode('utf-8')).encode('utf-8')
files['START_HERE.txt']=(ROOT/'docs/stage3-starter.md').read_bytes()
base=subprocess.check_output(['git','rev-parse','HEAD'],cwd=ROOT,text=True).strip()
files['PACKAGE_VERSION.txt']=(f'{VERSION}\nBaseline commit: {base}\n'
    'Working-tree snapshot includes uncommitted changes. Exact files: PACKAGE_MANIFEST.json\n').encode()
manifest={'version':VERSION,'baseline_commit':base,'snapshot':'working-tree',
          'files':{k:hashlib.sha256(v).hexdigest() for k,v in sorted(files.items())}}
files['PACKAGE_MANIFEST.json']=(json.dumps(manifest,ensure_ascii=False,indent=2)+'\n').encode()
out.parent.mkdir(parents=True,exist_ok=True)
with zipfile.ZipFile(out,'w',zipfile.ZIP_DEFLATED,compresslevel=9) as z:
    for name,content in sorted(files.items()):
        info=zipfile.ZipInfo(f'mcm-stage3-A-{VERSION}/{name}',date_time=(2026,11,18,0,0,0))
        info.compress_type=zipfile.ZIP_DEFLATED; info.external_attr=0o100644<<16
        z.writestr(info,content)
digest=hashlib.sha256(out.read_bytes()).hexdigest()
out.with_suffix('.zip.sha256').write_text(f'{digest}  {out.name}\n')
print(f'{out}\n{len(files)} files; {out.stat().st_size} bytes; SHA-256 {digest}')
