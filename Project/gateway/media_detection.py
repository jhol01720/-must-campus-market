"""Offline UniversalFakeDetect inference. Run in the isolated detector interpreter."""

import argparse
import hashlib
import importlib.util
import json
import math
import os
import time
from fractions import Fraction
from pathlib import Path

from gateway.media_generation import MODEL as GENERATION_MODEL, load_generation

BASE = Path(__file__).resolve().parents[1]
REVISION = "030495aea3300a8b54c0ec37ec7fe1dd7e63c619"
FILES = {
    "ViT-L-14.pt": "b8cca3fd41ae0c99ba7e8951adf17d267cdb84cd88be6f7c2e0eca1737a03836",
    "fc_weights.pth": "477100745713bcc957beb2b40859536859b6483fd6301b3b9293151b194c7847",
    "model.py": "c071d011e92226f1ca0a6f7c5098d8d7d08eadc7d6db125a81b52fc234b1ec59",
}
BASELINE = {
    "name": "UniversalFakeDetect CLIP ViT-L/14",
    "revision": REVISION,
    "files_sha256": FILES,
    "threshold": 0.5,
    "preprocessing": "RGB, center crop 224 (zero pad if smaller), CLIP mean/std",
}
REVISED = {
    **BASELINE,
    "pipeline": "ufd-evidence-v2",
    "preprocessing": "RGB center crop and full image aspect-fit padded to 224, max view score",
    "local_rules": "ORB copy match (stills), stable-neighbor transient (video), v1",
    "opencv": "4.13.0.92",
}
MODELS = {
    "v1": BASELINE,
    "v2": REVISED,
    "v3": {
        **REVISED,
        "pipeline": "ufd-swin-evidence-v3",
        "generation": GENERATION_MODEL,
    },
}
SEGMENTS = 6


class DetectorError(Exception):
    """A deployment error suitable for the media report."""


def model_directory():
    return Path(os.environ.get("MCM_DETECTION_MODEL_DIR", BASE / ".tools/detector"))


def load_predictor():
    directory = model_directory()
    for name, expected in FILES.items():
        path = directory / name
        if not path.is_file():
            raise DetectorError("缺少检测权重或模型文件：" + name)
        with path.open("rb") as handle:
            if hashlib.file_digest(handle, "sha256").hexdigest() != expected:
                raise DetectorError("检测权重或模型文件校验失败：" + name)

    import torch
    from torchvision import transforms

    # Verify the exact upstream source before loading its visual tower.
    spec = importlib.util.spec_from_file_location(
        "ufd_clip_model", directory / "model.py"
    )
    architecture = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(architecture)
    torch.set_num_threads(2)
    checkpoint = torch.jit.load(str(directory / "ViT-L-14.pt"), map_location="cpu")
    with torch.device("meta"):
        visual = architecture.VisionTransformer(224, 14, 1024, 24, 16, 768)
    visual.load_state_dict(checkpoint.visual.state_dict(), assign=True)
    del checkpoint
    visual.float().eval()
    head = torch.nn.Linear(768, 1)
    head.load_state_dict(
        torch.load(directory / "fc_weights.pth", map_location="cpu", weights_only=True)
    )
    head.eval()
    transform = transforms.Compose(
        [
            transforms.CenterCrop(224),
            transforms.ToTensor(),
            transforms.Normalize(
                [0.48145466, 0.4578275, 0.40821073],
                [0.26862954, 0.26130258, 0.27577711],
            ),
        ]
    )

    @torch.inference_mode()
    def score(image):
        features = visual(transform(image.convert("RGB")).unsqueeze(0))
        result = head(features).sigmoid().item()
        if not math.isfinite(result):
            raise DetectorError("模型输出无有效分数")
        return result

    return score


def sample_video(path, fraction=0.5):
    import av

    if not 0 <= fraction < 1:
        raise ValueError("取样位置须在分段内")
    with av.open(str(path)) as container:
        video = container.streams.video[0]
        if not container.duration or container.duration <= 0:
            raise DetectorError("视频缺少有效时长")
        duration = Fraction(container.duration, av.time_base)
        origin = Fraction(container.start_time or 0, av.time_base)
        width = duration / SEGMENTS
        targets = [(i + Fraction(fraction)) * width for i in range(SEGMENTS)]
        samples = [
            {
                "segment": i + 1,
                "start": float(i * width),
                "end": float((i + 1) * width),
                "target": float(targets[i]),
            }
            for i in range(SEGMENTS)
        ]
        for frame in container.decode(video):
            if frame.pts is None or frame.is_corrupt:
                continue
            seconds = frame.pts * frame.time_base - origin
            if not 0 <= seconds < duration:
                continue
            index = int(seconds // width)
            segment = samples[index]
            distance = abs(seconds - targets[index])
            if distance < segment.get("distance", math.inf):
                segment.update(
                    distance=distance,
                    pts=frame.pts,
                    seconds=float(seconds),
                    time_base=str(frame.time_base),
                    frame=frame,
                )
        for segment in samples:
            frame = segment.pop("frame", None)
            segment.pop("distance", None)
            if frame is None:
                segment["reason"] = "该时间段未取得可解码帧"
            else:
                segment["image"] = frame.to_image()
        return samples


def generation_votes(frames):
    return len(
        {
            f["seconds"]
            for f in frames
            if f.get("seconds") is not None
            and f.get("diffusion_score", 0) >= GENERATION_MODEL["threshold"]
        }
    )


def video_state(frames):
    scores = [frame.get("score") for frame in frames]
    if generation_votes(frames) >= GENERATION_MODEL["minimum_video_votes"]:
        return "positive"
    if any(f.get("signals") for f in frames) or any(
        s is not None and s >= BASELINE["threshold"] for s in scores
    ):
        return "positive"
    if len(scores) != SEGMENTS or None in scores:
        return "unknown"
    return "negative"


def score_views(image, predictor, version, diffusion):
    from PIL import Image, ImageOps

    center = predictor(image)
    if version == "v1":
        return {"score": center}
    whole = ImageOps.pad(
        image.convert("RGB"),
        (224, 224),
        Image.Resampling.BICUBIC,
        color=(123, 117, 104),
    )
    full = predictor(whole)
    scores = {"score": max(center, full), "views": {"center": center, "whole": full}}
    if diffusion is not None:
        scores["diffusion_score"] = diffusion(image)
    return scores


def analyze(path, kind, predictor, fraction=0.5, version="v2", diffusion=None):
    from PIL import Image, ImageOps

    if version not in MODELS:
        raise ValueError("未知检测版本")
    if (version == "v3") != (diffusion is not None):
        raise DetectorError("生成模型与检测版本不符")
    revised = version != "v1"
    if revised:
        from gateway.media_forensics import copy_signal, thumbnail, transient_signal
    start = time.perf_counter()
    result = {"model": MODELS[version], "kind": kind}
    if kind == "image":
        with Image.open(path) as img:
            oriented = ImageOps.exif_transpose(img) if revised else img
            result.update(score_views(oriented, predictor, version, diffusion))
            if revised:
                result["signals"] = copy_signal(oriented)
        hit = (
            result["score"] >= BASELINE["threshold"]
            or result.get("signals")
            or result.get("diffusion_score", 0) >= GENERATION_MODEL["threshold"]
        )
        result["state"] = "positive" if hit else "negative"
    else:
        frames = sample_video(path, fraction)
        previews = {}
        for index, sample in enumerate(frames):
            image = sample.pop("image", None)
            if image is not None:
                try:
                    sample.update(score_views(image, predictor, version, diffusion))
                    if revised:
                        previews[index] = thumbnail(image, 320)
                except (DetectorError, RuntimeError):
                    sample["reason"] = "本帧推理失败"
        for index in range(1, len(frames) - 1):
            if all(i in previews for i in (index - 1, index, index + 1)):
                cues = transient_signal(
                    previews[index - 1], previews[index], previews[index + 1]
                )
                for cue in cues:
                    cue["reference_seconds"] = [
                        frames[index - 1]["seconds"],
                        frames[index + 1]["seconds"],
                    ]
                frames[index]["signals"] = cues
        result.update(
            state=video_state(frames),
            frames=frames,
            analyzed_frames=sum("score" in s for s in frames),
            sampling={
                "segments": SEGMENTS,
                "position": fraction,
                "rule": "each segment nearest presentation instant, tie earlier",
            },
        )
        if diffusion is not None:
            result["diffusion_votes"] = generation_votes(frames)
        if result["state"] == "unknown":
            result["reason"] = "取样或推理未能覆盖全部计划时间段"
    result["elapsed_ms"] = round(1000 * (time.perf_counter() - start), 2)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path", type=Path)
    parser.add_argument("--version", choices=MODELS, default="v2")
    parser.add_argument("kind", choices=("image", "video"))
    parser.add_argument(
        "--sample-position", type=float, choices=(0.25, 0.5), default=0.5
    )
    args = parser.parse_args()
    start = time.perf_counter()
    try:
        predictor = load_predictor()
        diffusion = load_generation(model_directory()) if args.version == "v3" else None
        ready = time.perf_counter()
        result = analyze(
            args.path,
            args.kind,
            predictor,
            args.sample_position,
            args.version,
            diffusion,
        )
        result["load_ms"] = round(1000 * (ready - start), 2)
    except Exception as exc:
        if isinstance(exc, DetectorError):
            reason = str(exc)
        elif isinstance(exc, (FileNotFoundError, ValueError)) and str(exc).startswith(
            ("缺少生成检测权重", "生成检测权重的")
        ):
            reason = str(exc)
        elif isinstance(exc, ImportError):
            reason = "检测运行环境缺少依赖：" + str(exc.name or "Python 模块")
        else:
            reason = "检测执行失败（" + type(exc).__name__ + "）"
        result = {
            "state": "failed",
            "kind": args.kind,
            "model": MODELS[args.version],
            "reason": reason,
            "elapsed_ms": round(1000 * (time.perf_counter() - start), 2),
        }
    print(json.dumps(result, ensure_ascii=False, allow_nan=False))


if __name__ == "__main__":
    main()
