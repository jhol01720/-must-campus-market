"""Prepare the fixed second evaluation set without importing a detector."""

import argparse
import json
import subprocess
from pathlib import Path

import av
from PIL import Image, ImageDraw

from scripts.prepare_detection_samples import digest, write_video

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / ".tools/detector/holdout"
EVIDENCE = ROOT / "tests/results/media/detection/revision"
SK = "https://raw.githubusercontent.com/scikit-image/scikit-image/v0.25.2/skimage/data/"
HF = "https://huggingface.co/datasets/huggingface/documentation-images/resolve/8550d93c7a5542f1bfd8a50982d96c1e515148f0/diffusers/"
SOURCES = {
    x: SK + x
    for x in (
        "chelsea.png",
        "brick.png",
        "coffee.png",
        "camera.png",
        "astronaut.png",
        "rocket.jpg",
        "coins.png",
        "motorcycle_left.png",
    )
}
SOURCES.update(
    {
        x: HF + x
        for x in (
            "sd3_one_prompt.png",
            "text2img-vader.png",
            "mochi-video-output.gif",
            "t2v-zero.mp4",
        )
    }
)
SOURCES.update(
    {
        "cockatoo.mp4": "https://raw.githubusercontent.com/imageio/imageio-binaries/master/images/cockatoo.mp4",
        "vtest.avi": "https://raw.githubusercontent.com/opencv/opencv/4.10.0/samples/data/vtest.avi",
    }
)


def convert_gif(source, output):
    with Image.open(source) as gif:
        delays = []
        for index in range(gif.n_frames):
            gif.seek(index)
            delays.append(gif.info.get("duration", 100))
        import math
        from fractions import Fraction
        from functools import reduce

        tick = reduce(math.gcd, delays)

        def gif_frames():
            for i, delay in enumerate(delays):
                gif.seek(i)
                frame = gif.convert("RGB").resize((640, 480))
                for _ in range(delay // tick):
                    yield frame

        write_video(output, gif_frames(), Fraction(1000, tick))


def prepare():
    records = []

    def add(name, parent, kind, label, recipe, interval=None):
        record = dict(
            file=name,
            parent=parent,
            kind=kind,
            category=label,
            positive=label != "camera",
            process=recipe,
            sha256=digest(DATA / name),
        )
        if interval:
            record["edited_interval_seconds"] = list(interval)
        records.append(record)

    for name in ("chelsea.png", "brick.png", "coffee.png"):
        add(name, name, "image", "camera", "published photograph, unchanged")
    for name, source_box, destination in (
        ("camera.png", (175, 105, 303, 233), (319, 263)),
        ("astronaut.png", (77, 226, 205, 354), (241, 300)),
    ):
        with Image.open(DATA / name) as raw:
            image = raw.convert("RGB")
        image.paste(image.crop(source_box), destination)
        dest = name[:-4] + "-copy.jpg"
        image.save(DATA / dest, quality=91)
        add(
            dest, name, "image", "copy", f"copy {source_box} to {destination}, JPEG Q91"
        )
    with Image.open(DATA / "rocket.jpg") as raw:
        image = raw.convert("RGB")
    ImageDraw.Draw(image).rectangle((325, 170, 345, 183), fill=(208, 92, 50))
    image.save(DATA / "rocket-mark.jpg", quality=90)
    add(
        "rocket-mark.jpg",
        "rocket.jpg",
        "image",
        "draw",
        "paint a panel at (325,170)-(345,183), JPEG Q90",
    )
    for name in ("sd3_one_prompt.png", "text2img-vader.png"):
        add(name, name, "image", "generated", "published Diffusers generated output")
    for name in ("cockatoo.mp4", "vtest.avi"):
        dest = "trim-" + name.split(".")[0] + ".mp4"
        with av.open(str(DATA / name)) as video:
            stream = video.streams.video[0]
            rate = stream.average_rate
            start = None

            def frames():
                nonlocal start
                for frame in video.decode(stream):
                    if start is None:
                        start = frame.time
                    if frame.time - start >= 6:
                        break
                    yield frame.to_image().resize((640, 480))

            write_video(DATA / dest, frames(), rate)
        add(
            dest,
            name,
            "video",
            "camera",
            "first up to six seconds of footage scaled to 640x480, H.264",
        )
    for name, interval in (
        ("coins.png", (2.3, 2.7)),
        ("motorcycle_left.png", (3.0, 3.3)),
    ):
        with Image.open(DATA / name) as raw:
            still = raw.convert("RGB").resize((640, 480))
        edit = still.copy()
        edit.paste(still.crop((90, 92, 178, 153)), (402, 249))
        out = name[:-4] + "-change.mp4"
        write_video(
            DATA / out,
            (edit if interval[0] <= i / 10 < interval[1] else still for i in range(60)),
            10,
        )
        add(
            out,
            name,
            "video",
            "transient",
            "6-second still-derived clip; copy (90,92,178,153) to (402,249) for given interval",
            interval,
        )
    convert_gif(DATA / "mochi-video-output.gif", DATA / "mochi.mp4")
    add(
        "mochi.mp4",
        "mochi-video-output.gif",
        "video",
        "generated",
        "Mochi documented output; GIF per-frame delays preserved, H.264 640x480",
    )
    add(
        "t2v-zero.mp4",
        "t2v-zero.mp4",
        "video",
        "generated",
        "Text2Video-Zero published output, unchanged",
    )
    return {
        "protocol_sha256": digest(EVIDENCE / "protocol.md"),
        "inputs": {
            n: {"url": u, "sha256": digest(DATA / n)} for n, u in SOURCES.items()
        },
        "cases": records,
    }


OCV = "https://raw.githubusercontent.com/opencv/opencv/4.10.0/samples/data/"
EXTRA = "https://raw.githubusercontent.com/opencv/opencv_extra/4.10.0/testdata/"
SECOND = {
    n: OCV + n for n in ("fruits.jpg", "smarties.png", "sudoku.png", "left01.jpg")
}
SECOND.update({n: SK + n for n in ("page.png", "moon.png")})
SECOND.update(
    {
        n: HF + n
        for n in (
            "kandinsky-text-to-image.png",
            "sdxl-double-prompt.png",
            "text2img-3.png",
            "animatediff.gif",
            "modelscopet2v.gif",
            "i2vgen-xl-example.gif",
        )
    }
)
for n in ("david", "dudek", "faceocc2"):
    SECOND[n + ".webm"] = EXTRA + f"cv/tracking/{n}/data/{n}.webm"
SECOND["car.avi"] = EXTRA + "superres/car.avi"


def generation_cases(data):
    cases = []

    def add(name, parent, kind, category, recipe, interval=None):
        row = dict(
            file=name,
            parent=parent,
            kind=kind,
            category=category,
            positive=category != "camera",
            process=recipe,
            sha256=digest(data / name),
        )
        if interval:
            row["edited_interval_seconds"] = interval
        cases.append(row)

    for name in ("fruits.jpg", "smarties.png", "sudoku.png", "left01.jpg"):
        add(
            name,
            name,
            "image",
            "camera",
            "OpenCV published photographic example, unchanged",
        )
    with Image.open(data / "page.png") as raw:
        document = raw.convert("RGB")
    document.paste(document.crop((60, 50, 150, 85)), (230, 112))
    document.save(data / "page-copy.jpg", quality=91)
    add(
        "page-copy.jpg",
        "page.png",
        "image",
        "copy",
        "duplicate text from (60,50,150,85) to (230,112); JPEG Q91",
    )
    with Image.open(data / "moon.png") as raw:
        moon = raw.convert("RGB")
    ImageDraw.Draw(moon).ellipse((207, 185, 225, 204), fill=(95, 96, 95))
    moon.save(data / "moon-mark.jpg", quality=91)
    add(
        "moon-mark.jpg",
        "moon.png",
        "image",
        "draw",
        "draw ellipse (207,185,225,204); JPEG Q91",
    )
    for name in (
        "kandinsky-text-to-image.png",
        "sdxl-double-prompt.png",
        "text2img-3.png",
    ):
        add(
            name,
            name,
            "image",
            "generated",
            "Diffusers documented generated output, unchanged",
        )
    for name in ("david.webm", "dudek.webm", "car.avi", "faceocc2.webm"):
        out = name.split(".")[0] + ".mp4"
        edit = name == "faceocc2.webm"
        with av.open(str(data / name)) as src:
            stream = src.streams.video[0]
            rate = stream.average_rate

            def frames():
                for i, frame in enumerate(src.decode(stream)):
                    seconds = i / rate
                    if seconds >= 6:
                        break
                    image = frame.to_image().convert("RGB").resize((640, 480))
                    if edit and 2.3 <= seconds < 2.7:
                        image.paste(image.crop((80, 120, 152, 188)), (408, 177))
                    yield image

            write_video(data / out, frames(), rate)
        add(
            out,
            name,
            "video",
            "transient" if edit else "camera",
            "up to first 6 s at source average rate, H.264, 640x480"
            + (
                "; copy (80,120,152,188) to (408,177) during output interval"
                if edit
                else ""
            ),
            [2.3, 2.7] if edit else None,
        )
    for name in ("animatediff.gif", "modelscopet2v.gif", "i2vgen-xl-example.gif"):
        out = name[:-4] + ".mp4"
        convert_gif(data / name, data / out)
        add(
            out,
            name,
            "video",
            "generated",
            "Diffusers published generated clip, GIF presentation durations preserved, H.264 640x480",
        )
    return {
        "protocol_file": "generation-protocol.md",
        "protocol_sha256": digest(EVIDENCE / "generation-protocol.md"),
        "inputs": {
            n: {"url": u, "sha256": digest(data / n)} for n, u in SECOND.items()
        },
        "cases": cases,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--freeze",
        action="store_true",
        help="create an initial manifest at a previously unused path",
    )
    parser.add_argument(
        "--generation",
        action="store_true",
        help="second holdout for the dedicated generation model",
    )
    args = parser.parse_args()
    data = DATA.parent / "generation-holdout" if args.generation else DATA
    sources = SECOND if args.generation else SOURCES
    data.mkdir(parents=True, exist_ok=True)
    manifest_path = EVIDENCE / (
        "generation.json" if args.generation else "holdout.json"
    )
    existing = json.loads(manifest_path.read_text()) if manifest_path.exists() else None
    for name, url in sources.items():
        p = data / name
        if not p.exists():
            tmp = p.with_suffix(p.suffix + ".part")
            subprocess.run(
                [
                    "curl",
                    "-fL",
                    "--retry",
                    "2",
                    "--max-time",
                    "120",
                    url,
                    "-o",
                    str(tmp),
                ],
                check=True,
            )
            tmp.replace(p)
        if existing and digest(p) != existing["inputs"][name]["sha256"]:
            raise ValueError("source digest mismatch: " + name)
    current = generation_cases(data) if args.generation else prepare()
    old = json.loads((EVIDENCE.parent / "manifest.json").read_text())
    old_digests = set(old["inputs"].values()) | {row["sha256"] for row in old["cases"]}
    if args.generation:
        first = json.loads((EVIDENCE / "holdout.json").read_text())
        old_digests.update(i["sha256"] for i in first["inputs"].values())
        old_digests.update(i["sha256"] for i in first["cases"])
    if any(
        row["sha256"] in old_digests
        for row in [*current["inputs"].values(), *current["cases"]]
    ):
        raise ValueError("a holdout file duplicates an earlier source or derivative")
    parents = [row["parent"] for row in current["cases"]]
    if len(set(parents)) != len(parents):
        raise ValueError("duplicate parent in main tables")
    if args.freeze:
        with manifest_path.open("x") as f:
            json.dump(current, f, ensure_ascii=False, indent=2)
            f.write("\n")
    elif current != existing:
        raise ValueError("generated inputs or protocol differ from the frozen manifest")
    print(len(current["cases"]), "frozen cases", digest(manifest_path))


if __name__ == "__main__":
    main()
