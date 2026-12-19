"""Optional offline replay using the labelled SDXL sample and installed media verification tools."""
import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

from accounts import ROOT, copy_demo, launch


if __name__ == "__main__":
    models = ROOT / ".tools/detector"
    sample = models / "sdxl.png"
    if not sample.is_file() or hashlib.sha256(sample.read_bytes()).hexdigest() != (
        "e073c8191b03635372961f219ef5ca3ad7d60b65eb2a71a7dbd1a3a28f86b4fe"
    ):
        raise SystemExit("请先准备用于核查的 SDXL 原样本。")
    os.environ.update(
        MCM_DETECTION_MODEL_DIR=str(models),
        MCM_DETECTION_PYTHON=str(models / "bin/python"),
        MCM_C2PATOOL=str(ROOT / ".tools/c2patool/c2patool"),
    )
    with tempfile.TemporaryDirectory(prefix="mcm-origin-") as tmp:
        root = Path(tmp)
        copy_demo(root)
        shutil.copytree(ROOT / "web/dist", root / "web/dist", dirs_exist_ok=True)
        with launch(root, "--test-mode") as classroom:
            subprocess.run(
                ["node", str(Path(__file__).with_suffix(".browser.cjs"))],
                cwd=ROOT,
                env={**os.environ, "DEMO": str(classroom.base_url.copy_with(path="/"))},
                check=True,
                timeout=240,
            )
