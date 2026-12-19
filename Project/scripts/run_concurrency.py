#!/usr/bin/env python3
"""Limit the duration of the concurrent transaction tests and all worker processes."""
from pathlib import Path
import os
import signal
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
if len(sys.argv) != 2:
    sys.exit("Usage: run_concurrency.py TEST_SERVER")
process = subprocess.Popen([sys.executable, str(ROOT / "tests/test_concurrent_orders.py"),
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
