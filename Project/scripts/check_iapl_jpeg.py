"""Check how the candidate classifier behaves on the existing sample set after JPEG encoding.
Only measurements are emitted. The application does not import or load this model.
"""
from io import BytesIO
import hashlib
import json

import torch
from PIL import Image, ImageOps

from compare_photo_models import ROOT, iapl, model_directory


@torch.inference_mode()
def measure():
    torch.set_num_threads(2)
    predict = iapl(ROOT / ".tools/eval-20261218")
    sample = json.loads((ROOT / "tests/fixtures/media/model-comparison.json").read_text())
    rows = []
    for item in sample["images"]:
        src = model_directory() / item["group"] / item["file"]
        if hashlib.sha256(src.read_bytes()).hexdigest() != item["sha256"]:
            raise ValueError(src)
        group = item["category"]
        if group in ("control", "camera"):
            group = "control"
        elif group in ("edit", "copy", "draw"):
            group = "edit"
        with Image.open(src) as photo:
            pic = ImageOps.exif_transpose(photo).convert("RGB")
            original = predict(pic)
            if abs(original - item["iapl"]) > 0.001:
                raise ValueError(f"Baseline changed for {src.name}")
            encoded = BytesIO()
            pic.save(encoded, format="JPEG", quality=85, subsampling=2)
            encoded.seek(0)
            with Image.open(encoded) as decoded:
                compressed = predict(decoded.convert("RGB"))
        rows.append(dict(file=src.name, group=group, original=original, jpeg85=compressed))
    totals = {}
    for name in ("generated", "edit", "control"):
        group = [row for row in rows if row["group"] == name]
        totals[name] = {
            "n": len(group),
            "original": sum(row["original"] >= 0.5 for row in group),
            "jpeg85": sum(row["jpeg85"] >= 0.5 for row in group),
            "changed": sum((row["original"] >= 0.5) != (row["jpeg85"] >= 0.5) for row in group),
        }
    return {"threshold": 0.5, "counts": totals, "images": rows}


if __name__ == "__main__":
    print(json.dumps(measure(), indent=2, allow_nan=False))

