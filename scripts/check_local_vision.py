#!/usr/bin/env python3
"""Real local inference smoke test on explicitly synthetic fixtures, not an accuracy benchmark."""

import asyncio
import json
from pathlib import Path
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from gateway.vision import Vision


async def main():
    vision = Vision()
    results = []
    try:
        for name in ("book", "lamp", "mug"):
            begin = time.monotonic()
            try:
                draft = await vision.describe(
                    [ROOT / f"tests/enhanced/fixtures/{name}.jpg"]
                )
                result = {
                    "sample": name,
                    "status": "passed",
                    "draft": draft.model_dump(),
                    "seconds": round(time.monotonic() - begin, 2),
                }
            except Exception as error:
                result = {
                    "sample": name,
                    "status": "failed",
                    "error": type(error).__name__,
                    "seconds": round(time.monotonic() - begin, 2),
                }
            results.append(result)
            print(json.dumps(result, ensure_ascii=False), flush=True)
    finally:
        await vision.close()
    report = {
        "model": vision.model,
        "host": vision.host,
        "local_only": True,
        "sample_type": "synthetic illustrations; not real-photo accuracy evidence",
        "results": results,
    }
    (ROOT / "tests/results/enhanced-local-vision.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2)
    )
    if any(r["status"] != "passed" for r in results):
        raise SystemExit(1)


if __name__ == "__main__":
    asyncio.run(main())
