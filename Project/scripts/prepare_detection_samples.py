"""Prepare and label evaluation files without accessing any model output."""

import argparse
import hashlib
import json
import shutil
import subprocess
from pathlib import Path

import av
from PIL import Image, ImageDraw, ImageOps

ROOT = Path(__file__).resolve().parents[1]
MODELS = ROOT / ".tools/detector"
SAMPLES = MODELS / "samples"
DEFAULT_PHOTOS = ROOT / "tests/enhanced/fixtures"
RESULTS = ROOT / "tests/results/media/detection"
INTERVAL = (4.8, 5.2)


def digest(path):
    with path.open("rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


def modify_switch(image):
    # Add an explicit green rectangular rocker beside the existing dark power button.
    w, h = image.size
    edited = image.copy()
    draw = ImageDraw.Draw(edited)
    draw.rounded_rectangle(
        (int(w * 0.61), int(h * 0.745), int(w * 0.70), int(h * 0.775)),
        radius=max(2, w // 120),
        fill=(9, 93, 52),
        outline=(35, 38, 37),
        width=3,
    )
    return edited


def write_video(path, images, rate):
    with av.open(str(path), "w") as out:
        stream = out.add_stream("libx264", rate=rate)
        stream.width, stream.height = 640, 480
        stream.pix_fmt = "yuv420p"
        stream.options = {"crf": "24", "threads": "1"}
        for image in images:
            for packet in stream.encode(av.VideoFrame.from_image(image.convert("RGB"))):
                out.mux(packet)
        for packet in stream.encode():
            out.mux(packet)


def transcode(source, dest):
    with av.open(str(source)) as src:
        stream = src.streams.video[0]
        images = (frame.to_image().resize((640, 480)) for frame in src.decode(stream))
        write_video(dest, images, stream.average_rate)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--photos", type=Path, default=DEFAULT_PHOTOS)
    parser.add_argument("--manifest-output", type=Path, default=RESULTS / "manifest.json")
    args = parser.parse_args()
    SAMPLES.mkdir(parents=True, exist_ok=True)
    RESULTS.mkdir(parents=True, exist_ok=True)

    lamp = SAMPLES / "lamp.jpg"
    book = SAMPLES / "book.jpg"
    for target, original in ((lamp, "desk-lamp.jpg"), (book, "tcp-ip-sockets-in-c-2e.jpg")):
        source = args.photos / target.name
        if args.photos != DEFAULT_PHOTOS and (args.photos / original).is_file():
            source = args.photos / original
        shutil.copyfile(source, target)
    for name in ("sdxl.png", "rocket.mp4", "flower.mp4", "phone-keyboard.jpg"):
        shutil.copyfile(MODELS / name, SAMPLES / name)
    with Image.open(lamp) as raw:
        normal = ImageOps.exif_transpose(raw).convert("RGB")
    edited = modify_switch(normal)
    normal.save(SAMPLES / "lamp-q35.jpg", quality=35)
    edited.save(SAMPLES / "lamp-edited.jpg", quality=90)
    screen = SAMPLES / "book-screenshot.png"
    subprocess.run(
        [
            "node",
            str(ROOT / "scripts/detection_screenshot.cjs"),
            str(book),
            str(screen),
        ],
        check=True,
    )

    # Pause on the lower part of the lamp so the switch is inside the actual footage.
    crop = (0, int(normal.height * 0.48), normal.width, int(normal.height * 0.94))
    plain_frame = normal.crop(crop).resize((640, 480))
    edit_frame = edited.crop(crop).resize((640, 480))
    write_video(
        SAMPLES / "lamp-switch.mp4",
        (edit_frame if 48 <= i < 52 else plain_frame for i in range(120)),
        10,
    )
    transcode(SAMPLES / "flower.mp4", SAMPLES / "flower-transcoded.mp4")
    with Image.open(screen) as image:
        write_video(SAMPLES / "book-screen.mp4", (image for _ in range(48)), 8)

    cases = [
        ("lamp.jpg", "lamp", False, "原课程资料的台灯实拍，逐字节复制"),
        ("book.jpg", "book", False, "原课程资料的教材实拍，逐字节复制"),
        (
            "phone-keyboard.jpg",
            "keyboard",
            False,
            "作者 Drahardja 拍摄键盘并发布原件，逐字节复制",
        ),
        ("lamp-q35.jpg", "lamp", False, "Pillow 重存 JPEG，质量 35"),
        ("book-screenshot.png", "book", False, "Edge 640×480 白底显示教材照片并截图"),
        ("lamp-edited.jpg", "lamp", True, "在原开关旁合成绿色拨键，重存 JPEG"),
        ("sdxl.png", "sdxl-astronaut", True, "Hugging Face SDXL 文档发布的文生图输出"),
        (
            "flower-transcoded.mp4",
            "mdn-flower",
            False,
            "对 MDN 花朵实景素材缩放并重新编码 H.264，保留全部视频帧",
        ),
        (
            "book-screen.mp4",
            "book-screen",
            False,
            "教材截图在 640×480 画布上显示 6 秒，8 fps",
        ),
        (
            "rocket.mp4",
            "svd-rocket",
            True,
            "Hugging Face Stable Video Diffusion 官方教程公开输出",
        ),
        (
            "lamp-switch.mp4",
            "lamp-switch",
            True,
            "12 秒台灯照片展示视频，10 fps，第 48–51 帧在开关旁添加拨键",
        ),
    ]
    records = [
        {
            "file": name,
            "parent": parent,
            "positive": pos,
            "kind": "video" if name.endswith(".mp4") else "image",
            "sha256": digest(SAMPLES / name),
            "process": process,
        }
        for name, parent, pos, process in cases
    ]
    records[-1]["edited_interval_seconds"] = list(INTERVAL)
    manifest = {
        "rules": {
            "positive": "已知生成或实质性局部编辑",
            "threshold": 0.5,
            "segments": 6,
            "position": 0.5,
            "paired_position": 0.25,
            "unit": "图片按文件，视频每独立母本取一个预先选定版本，配对只进明细",
        },
        "inputs": {
            n: digest(SAMPLES / n)
            for n in (
                "lamp.jpg",
                "book.jpg",
                "phone-keyboard.jpg",
                "sdxl.png",
                "flower.mp4",
                "rocket.mp4",
            )
        },
        "cases": records,
    }
    path = args.manifest_output
    path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n")
    print(path, digest(path))


if __name__ == "__main__":
    main()
