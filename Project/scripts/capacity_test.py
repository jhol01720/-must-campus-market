"""Run load screening, bracket the first change, then confirm the highest passing tier."""

import argparse
import csv
import json
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
SCREEN_LEVELS = (4, 12, 24, 32, 48, 64, 8)
GROUP_SIZE = 4


def read(path):
    return json.loads(path.read_text())


def load_run(folder, levels, warmup, duration, repeats, *, mixed_only):
    command = [
        sys.executable,
        "scripts/load_test.py",
        "--output",
        str(folder),
        "--warmup",
        str(warmup),
        "--duration",
        str(duration),
        "--period",
        "8",
        "--repeats",
        str(repeats),
        "--levels",
        *map(str, levels),
    ]
    if mixed_only:
        command.append("--mixed-only")
    return subprocess.run(command, cwd=ROOT).returncode == 0


def rounds(folder, n, repeats):
    result = []
    for index in range(1, repeats + 1):
        path = folder / f"n{n:02d}-r{index}" / "summary.json"
        result.append(read(path) if path.exists() else None)
    return result


def scan(tiers):
    """Compare paired repeat indices. Each sample starts with a fresh C process."""
    first_rise, first_miss, previous = None, None, None
    for count in sorted(tiers):
        results = tiers[count]
        if not first_miss and not all(row and row["passed"] for row in results):
            first_miss = (previous, count)
        if previous and not first_rise:
            votes = 0
            for left, right in zip(tiers[previous], results, strict=True):
                if left and right:
                    before, after = (
                        left["measure"]["p95_ms"],
                        right["measure"]["p95_ms"],
                    )
                    votes += after >= before * 1.25 and after - before >= 2
            if votes >= 2:
                first_rise = (previous, count)
        previous = count
    return first_rise, first_miss


def export_table(folder, locations):
    with (folder / "rounds.tsv").open("w") as output:
        writer = csv.writer(output, delimiter="\t", lineterminator="\n")
        writer.writerow(
            (
                "source",
                "users",
                "admitted",
                "working",
                "requests",
                "success",
                "success_rps",
                "p50_ms",
                "p95_ms",
                "p99_ms",
                "timeouts",
                "rejections",
                "C_cpu_pct",
                "C_peak_RSS_KiB",
                "ASGI_load_cpu_pct",
                "ASGI_load_peak_RSS_KiB",
                "orders_including_warmup",
                "completed_including_warmup",
                "duplicates",
                "pass",
            )
        )
        for path in locations:
            for source in sorted(path.glob("n*-r*")):
                file = source / "summary.json"
                if not file.exists():
                    writer.writerow([source.relative_to(folder), *([""] * 18), False])
                    continue
                row = read(file)
                stat = row["measure"]
                writer.writerow(
                    (
                        source.relative_to(folder),
                        row["clients"],
                        row["admitted"],
                        stat["sustained_users"],
                        stat["requests"],
                        stat["success"],
                        stat["rps"],
                        stat["p50_ms"],
                        stat["p95_ms"],
                        stat["p99_ms"],
                        stat["timeout"],
                        stat["rejected"],
                        stat["C"]["cpu_mean_pct"],
                        stat["C"]["rss_peak_kib"],
                        stat["ASGI+load"]["cpu_mean_pct"],
                        stat["ASGI+load"]["rss_peak_kib"],
                        row["committed"],
                        row["completed"],
                        row["duplicate_orders"],
                        row["passed"],
                    )
                )


def main(args):
    out = args.output.resolve()
    screen = out / "screen"
    warm, duration = (60, 300) if args.full else (8, 40)
    if args.continue_screen:
        info = read(screen / "protocol.json")
        if (info["warmup_s"], info["measure_s"], info["period_s"], info["repeat"]) != (
            warm,
            duration,
            8,
            3,
        ):
            raise ValueError("saved screening protocol does not match")
        passed = True
    else:
        out.mkdir(parents=True, exist_ok=True)
        if any(out.iterdir()):
            raise ValueError(f"choose a fresh output directory: {out}")
        passed = load_run(screen, SCREEN_LEVELS, warm, duration, 3, mixed_only=False)
    if not (screen / "result.json").is_file():
        incomplete = {
            "passed": False,
            "evidence": ["screen"],
            "skipped": ["refinement and long confirmation: screening was interrupted"],
        }
        (out / "capacity.json").write_text(json.dumps(incomplete, indent=2) + "\n")
        print(incomplete["skipped"][0], flush=True)
        return False
    passed = passed and read(screen / "result.json")["passed"]
    paths = [screen]
    tiers = {n: rounds(screen, n, 3) for n in SCREEN_LEVELS}
    skipped = []
    while True:
        rise, miss = scan(tiers)
        extra = []
        for edge in (rise, miss):
            if edge and edge[0] and edge[1] - edge[0] > GROUP_SIZE:
                candidate = (sum(edge) // 2 // GROUP_SIZE) * GROUP_SIZE
                if candidate not in extra:
                    extra.append(candidate)
        if not extra:
            break
        refinement = out / ("refine-" + "-".join(map(str, extra)))
        passed &= load_run(refinement, extra, warm, duration, 3, mixed_only=True)
        paths.append(refinement)
        tiers.update({n: rounds(refinement, n, 3) for n in extra})
    successful = [
        n for n, reports in tiers.items() if all(r and r["passed"] for r in reports)
    ]
    highest = max(successful, default=None)
    if highest is None:
        skipped.append("long confirmation: no tier passed all screening repeats")
    elif args.full:
        skipped.append(
            "extra long confirmation: every screening repeat already used a 300 s window"
        )
    else:
        passed &= load_run(out / "long", [highest], 60, 300, 1, mixed_only=True)
        paths.append(out / "long")
    export_table(out, paths)
    binary_sha256 = {}
    for path in paths:
        protocol = read(path / "protocol.json")
        binary_sha256[path.name] = protocol.get("sha256", {}).get(
            protocol.get("c_binary")
        )
    known_digests = {v for v in binary_sha256.values() if v}
    if len(known_digests) > 1:
        passed = False
        print("C binary differs between screening and confirmation runs", flush=True)
    result = dict(
        c_sha256_at_start=binary_sha256,
        passed=bool(passed),
        skipped=skipped,
        first_repeatable_p95_rise=rise,
        first_failed_screen_pair=miss,
        highest_screen_pass=highest,
        evidence=[str(p.relative_to(out)) for p in paths],
    )
    (out / "capacity.json").write_text(
        json.dumps(result, ensure_ascii=False, indent=2) + "\n"
    )
    print(json.dumps(result, ensure_ascii=False), flush=True)
    return passed


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument(
        "--full",
        action="store_true",
        help="use 60+300 seconds in all three repeats at every tier",
    )
    parser.add_argument(
        "--continue-screen",
        action="store_true",
        help="continue after a completed three-repeat screen subdirectory",
    )
    sys.exit(0 if main(parser.parse_args()) else 1)
