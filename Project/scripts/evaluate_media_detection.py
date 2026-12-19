"""Evaluate the frozen manifest. Never adjust labels or thresholds from predictions."""

import argparse
import collections
import hashlib
import json
import platform
import statistics
import time
from pathlib import Path

from gateway.media_detection import (
    BASE,
    MODELS,
    model_directory,
    DetectorError,
    analyze,
    load_predictor,
)
from gateway.media_generation import load_generation
from gateway.provenance import verify_source

DEFAULT = BASE / "tests/results/media/detection"


def ratio(numerator, denominator):
    return numerator / denominator if denominator else None


def summarize(records):
    counts = collections.Counter()
    reasons = collections.Counter()
    timings = []
    for record in records:
        actual, result = record["positive"], record["result"]
        predicted = result["state"]
        counts["actual_positive" if actual else "actual_negative"] += 1
        timings.append(result["elapsed_ms"])
        if predicted in ("unknown", "failed"):
            counts["unknown_positive" if actual else "unknown_negative"] += 1
            reasons[result["reason"]] += 1
        elif predicted in ("positive", "negative"):
            counts[
                {
                    (True, "positive"): "tp",
                    (True, "negative"): "fn",
                    (False, "positive"): "fp",
                    (False, "negative"): "tn",
                }[actual, predicted]
            ] += 1
        else:
            raise ValueError("未识别的运行状态")
    row = {
        k: counts[k]
        for k in (
            "actual_positive",
            "actual_negative",
            "tp",
            "fp",
            "tn",
            "fn",
            "unknown_positive",
            "unknown_negative",
        )
    }
    unknown = row["unknown_positive"] + row["unknown_negative"]
    row.update(
        n=len(records),
        unknown=unknown,
        reasons=dict(reasons),
        fpr=ratio(row["fp"], row["fp"] + row["tn"]),
        fnr=ratio(row["fn"], row["tp"] + row["fn"]),
        unknown_rate=ratio(unknown, len(records)),
        total_ms=round(sum(timings), 2),
        median_ms=statistics.median(timings) if timings else None,
    )
    return row


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--version", choices=MODELS, default="v1")
    parser.add_argument("--manifest", type=Path, default=DEFAULT / "manifest.json")
    parser.add_argument(
        "--samples", type=Path, default=BASE / ".tools/detector/samples"
    )
    parser.add_argument("--output", type=Path, default=DEFAULT / "evaluation.json")
    args = parser.parse_args()
    if (
        args.version != "v1"
        and args.output.resolve() == (DEFAULT / "evaluation.json").resolve()
    ):
        parser.error("请用 --output 指定新版本结果文件，保留首轮基线")
    raw = args.manifest.read_bytes()
    manifest = json.loads(raw)
    if "protocol_sha256" in manifest:
        protocol = args.manifest.with_name(
            manifest.get("protocol_file", "protocol.md")
        ).read_bytes()
        if hashlib.sha256(protocol).hexdigest() != manifest["protocol_sha256"]:
            raise ValueError("复测协议已变化")
    rules = manifest.get("rules", {"position": 0.5, "paired_position": 0.25})
    by_kind = {"image": [], "video": []}
    paired = []
    load_start = time.perf_counter()
    try:
        predictor = load_predictor()
        diffusion = load_generation(model_directory()) if args.version == "v3" else None
        error = None
    except (ImportError, DetectorError, OSError, RuntimeError, ValueError) as e:
        predictor = None
        error = str(e)
    load_ms = round(1000 * (time.perf_counter() - load_start), 2)

    for case in manifest["cases"]:
        kind = case["kind"]
        source = args.samples / case["file"]
        with source.open("rb") as f:
            if hashlib.file_digest(f, "sha256").hexdigest() != case["sha256"]:
                raise ValueError("样本与已冻结清单不符：" + case["file"])
        provenance = verify_source(source.read_bytes())
        runs = [rules["position"]]
        if "edited_interval_seconds" in case:
            runs.append(rules["paired_position"])
        for i, position in enumerate(runs):
            start = time.perf_counter()
            if predictor is None:
                result = {"state": "failed", "reason": error, "elapsed_ms": 0.0}
            else:
                try:
                    result = analyze(
                        source, kind, predictor, position, args.version, diffusion
                    )
                except (OSError, ValueError, DetectorError, RuntimeError) as e:
                    result = {
                        "state": "failed",
                        "reason": type(e).__name__,
                        "elapsed_ms": round(1000 * (time.perf_counter() - start), 2),
                    }
            result.pop("model", None)
            record = {**case, "provenance": provenance, "result": result}
            if "edited_interval_seconds" in case:
                lo, hi = case["edited_interval_seconds"]
                for frame in result.get("frames", []):
                    frame["within_known_edit"] = lo <= frame.get("seconds", -1) < hi
            (paired if i else by_kind[kind]).append(record)
            print(
                case["file"], position, result["state"], result.get("score"), flush=True
            )

    from importlib.metadata import version

    report = {
        "manifest_sha256": hashlib.sha256(raw).hexdigest(),
        "model": MODELS[args.version],
        "environment": {
            "python": platform.python_version(),
            "platform": platform.platform(),
            "packages": (
                {
                    p: version(p)
                    for p in ("torch", "torchvision", "Pillow", "av", "numpy")
                }
                if predictor is not None
                else {}
            ),
        },
        "device": "CPU",
        "load_ms": load_ms,
        "runs": by_kind,
        "paired": paired,
        "tables": {kind: summarize(group) for kind, group in by_kind.items()},
    }
    args.output.write_text(
        json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
    )
    print(json.dumps(report["tables"], ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
