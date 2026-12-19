"""Trace the original lamp edit's mask through footage and the v1 classifier."""

import json

import numpy as np
from PIL import Image, ImageChops, ImageOps
from gateway.media_detection import BASE, load_predictor, sample_video
from scripts.prepare_detection_samples import modify_switch


def center_box(image):
    w, h = image.size
    x, y = round((w - 224) / 2), round((h - 224) / 2)
    return (x, y, x + 224, y + 224)


def trace():
    src = BASE / ".tools/detector/samples"
    with Image.open(src / "lamp.jpg") as raw:
        lamp = ImageOps.exif_transpose(raw).convert("RGB")
    mask = (
        ImageChops.difference(lamp, modify_switch(lamp))
        .convert("L")
        .point(lambda p: 255 if p else 0)
    )
    samples = sample_video(src / "lamp-switch.mp4")
    edited = samples[2]["image"]
    before = samples[1]["image"]
    viewport = (0, int(lamp.height * 0.48), lamp.width, int(lamp.height * 0.94))
    mask_video = mask.crop(viewport).resize(edited.size, Image.Resampling.NEAREST)
    score = load_predictor()
    records = {}
    for name, image, m in (("still", lamp, mask), ("video", edited, mask_video)):
        box = center_box(image)
        records[name] = dict(
            size=image.size,
            model_box=box,
            edit_box=m.getbbox(),
            edit_pixels=int(np.count_nonzero(m)),
            visible_to_model=int(np.count_nonzero(m.crop(box))),
        )
    edit_box = mask_video.getbbox()
    x = (edit_box[0] + edit_box[2]) // 2
    y = (edit_box[1] + edit_box[3]) // 2
    roi = (x - 112, y - 112, x + 112, y + 112)
    return dict(
        geometry=records,
        target=samples[2]["target"],
        seconds=samples[2]["seconds"],
        pts=samples[2]["pts"],
        time_base=samples[2]["time_base"],
        comparison_seconds=samples[1]["seconds"],
        spatial_control_box=roi,
        before_center=score(before),
        edited_center=score(edited),
        before_edit_centered=score(before.crop(roi)),
        edited_edit_centered=score(edited.crop(roi)),
        before_whole=score(before.resize((224, 224))),
        edited_whole=score(edited.resize((224, 224))),
        mean_rgb_difference_in_edit_box=float(
            np.abs(
                np.array(before.crop(edit_box), dtype=float)
                - np.array(edited.crop(edit_box), dtype=float)
            ).mean()
        ),
    )


if __name__ == "__main__":
    print(json.dumps(trace(), indent=2))
