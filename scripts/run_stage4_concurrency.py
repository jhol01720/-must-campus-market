#!/usr/bin/env python3
"""Bound the complete A-owned test process, including accidental worker hangs."""
from pathlib import Path
import os
import signal
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
if len(sys.argv) != 2:
    sys.exit("Usage: run_stage4_concurrency.py TEST_SERVER")
process = subprocess.Popen([sys.executable, str(ROOT / "tests/test_stage4_concurrency.py"),
                            str(Path(sys.argv[1]).resolve())], cwd=ROOT, start_new_session=True)
try:
    result = process.wait(timeout=90)
except subprocess.TimeoutExpired:
    os.killpg(process.pid, signal.SIGKILL)
    process.wait(timeout=5)
    sys.exit("FAIL: concurrency suite exceeded 90 seconds; test process group terminated")
finally:
    # Also collect children accidentally left alive by a completed/failed test.
    try:
        os.killpg(process.pid, signal.SIGTERM)
    except ProcessLookupError:
        pass
sys.exit(result)
