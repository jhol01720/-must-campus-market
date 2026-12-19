"""Check both login screens and real classroom transactions with a clean profile."""

from pathlib import Path
import os
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tests/enhanced"))
from test_classroom_launch import copy_demo, launch  # noqa: E402


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="mcm-accounts-") as folder:
        directory = Path(folder)
        copy_demo(directory)
        shutil.copytree(ROOT / "web/dist", directory / "web/dist", dirs_exist_ok=True)
        with launch(directory) as real, launch(directory, "--test-mode") as classroom:
            subprocess.run(
                ["node", str(Path(__file__).with_suffix(".browser.cjs"))],
                cwd=ROOT,
                env={
                    **os.environ,
                    "REAL_URL": str(real.base_url.copy_with(path="/")),
                    "TEST_URL": str(classroom.base_url.copy_with(path="/")),
                },
                check=True,
                timeout=110,
            )
