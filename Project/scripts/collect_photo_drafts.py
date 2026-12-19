"""Record one local draft per physical item, from one or more photographs."""
import argparse
import asyncio
import hashlib
import json
import platform
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from gateway.vision import Vision


async def collect(groups, output):
    vision = Vision()
    failed = False
    try:
        with output.open("x", encoding="utf-8") as log:
            for group in groups:
                files = [Path(p) for p in group]
                row = {"time_utc": datetime.now(timezone.utc).isoformat(),
                       "inference_device": platform.platform(), "model": vision.model,
                       "photos": [], "seller_review": None}
                for path in files:
                    with Image.open(path) as image:
                        exif = image.getexif()
                        row["photos"].append({"file": path.name, "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
                                              "camera": str(exif.get(272, "")).strip() or None})
                start = time.monotonic()
                try:
                    row["draft"] = (await vision.describe(files)).model_dump()
                except Exception as exc:
                    failed = True
                    row["error_type"] = type(exc).__name__
                row["seconds"] = round(time.monotonic() - start, 3)
                print(json.dumps(row, ensure_ascii=False), file=log, flush=True)
                print(files[0].name, row["seconds"], row.get("error_type", "draft"), flush=True)
    finally:
        await vision.close()
    return int(failed)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--item", action="append", nargs="+", required=True, help="同一件物品的一张或多张原图")
    parser.add_argument("--output", type=Path, required=True, help="全新 JSONL 输出路径")
    args = parser.parse_args()
    sys.exit(asyncio.run(collect(args.item, args.output)))
