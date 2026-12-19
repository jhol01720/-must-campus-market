"""Verify per-item consent. MCM_REAL_VISION=1 also checks an already installed local model."""

import os
from pathlib import Path
import shutil
import subprocess
import tempfile

from accounts import ROOT, copy_demo, launch


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="mcm-photo-assist-") as folder:
        directory = Path(folder)
        copy_demo(directory)
        shutil.copytree(ROOT / "web/dist", directory / "web/dist", dirs_exist_ok=True)
        if os.getenv("MCM_REAL_VISION") == "1":
            for name in ("ollama", "models"):
                tools = ROOT / ".tools" / name
                if tools.is_dir():
                    (directory / ".tools").mkdir(exist_ok=True)
                    (directory / ".tools" / name).symlink_to(
                        tools, target_is_directory=True
                    )
        with launch(
            directory, "--test-mode", vision=os.getenv("MCM_REAL_VISION") == "1"
        ) as classroom:
            subprocess.run(
                ["node", str(Path(__file__).with_suffix(".browser.cjs"))],
                cwd=ROOT,
                env={
                    **os.environ,
                    "TEST_URL": str(classroom.base_url.copy_with(path="/")),
                },
                check=True,
                timeout=160,
            )
