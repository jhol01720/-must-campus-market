"""Exercise the same classroom session from independent student and reviewer profiles."""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

from accounts import ROOT, copy_demo, launch


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="mcm-experience-") as folder:
        directory = Path(folder)
        copy_demo(directory)
        shutil.copytree(ROOT / "web/dist", directory / "web/dist", dirs_exist_ok=True)
        with launch(directory, "--test-mode") as classroom:
            subprocess.run(
                ["node", str(Path(__file__).with_suffix(".browser.cjs"))],
                cwd=ROOT,
                env={**os.environ, "TEST_URL": str(classroom.base_url.copy_with(path="/"))},
                check=True,
                timeout=120,
            )
