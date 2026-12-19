"""Run the acceptance suites in order, retain raw output, and return a nonzero exit for any failure."""

import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
SECTIONS = ("core", "recovery", "business", "rehearsal", "load")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--only", choices=SECTIONS)
    parser.add_argument("--output", type=Path)
    parser.add_argument(
        "--full-load",
        action="store_true",
        help="每档预热 60 秒、测量 300 秒、独立重复三次",
    )
    parser.add_argument("--skip-load", action="store_true", help="仅执行功能验收，记录容量延后原因")
    args = parser.parse_args()
    if args.skip_load and (args.full_load or args.only == "load"):
        parser.error("--skip-load 与完整压测或单独的负载测试不能同时使用")
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S-%f")
    out = (args.output or ROOT / "tests/results/local/acceptance" / stamp).resolve()
    out.mkdir(parents=True, exist_ok=False)
    commands = {
        "build": ["make", "all", "udp-listener"],
        "core": ["make", "test-core", "test-core-sanitize"],
        "web-build": ["npm", "--prefix", "web", "run", "build"],
        "recovery": [
            sys.executable,
            "-m",
            "pytest",
            "-v",
            "-s",
            "-ra",
            "tests/enhanced/test_transaction_recovery.py",
            "tests/enhanced/test_meetings.py::test_native_validation_and_udp_privacy",
            "tests/enhanced/test_move_deals.py::test_m02_competing_reservations_and_stock",
        ],
        "receipt-browser": [sys.executable, "web/tests/live_browser.py"],
        "business": [
            sys.executable,
            "scripts/verify_workflows.py",
            "--output",
            str(out / "business"),
        ],
        "rehearsal": [
            sys.executable,
            "scripts/rehearse_trade.py",
            "--output",
            str(out / "rehearsal"),
        ],
        "load": [
            sys.executable,
            "scripts/capacity_test.py",
            "--output",
            str(out / "load"),
            *(["--full"] if args.full_load else []),
        ],
    }
    report = {
        "start_utc": datetime.now(timezone.utc).isoformat(),
        "stages": {},
        "skipped": {
            "physical_A_B": "本机命令仅排练。两台物理机另按双机手册运行，再核对双端日志。",
            "phone_browser": "需要手机实机、浏览器版本和现场网络记录。",
            "campus_mail_delivery": "隔离收件箱仅供回归；实际收码需要授权收件人。",
            "photo_seller_review": "正式 20 组评测需原物、设备与逐组卖家核改；另见现场采集说明。",
        },
    }
    # Fingerprint the actual source files, including when running from a ZIP.
    inputs = (
        "Makefile", "gateway", "include", "src", "scripts", "web",
        "tests/enhanced", "tests/transaction_support.py",
    )
    manifest = ROOT / "SHA256SUMS.txt"
    if manifest.is_file() and not (ROOT / ".git").exists():
        names = []
        for entry in manifest.read_text(encoding="utf-8").splitlines():
            name = entry.split("  ", 1)[1]
            if not any(name == sub or name.startswith(sub + "/") for sub in inputs):
                continue
            if not (ROOT / name).resolve().is_relative_to(ROOT):
                raise ValueError(f"Invalid source path: {name}")
            names.append(name)
    else:
        listing = subprocess.check_output(
            ["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard", "--", *inputs],
            cwd=ROOT,
        )
        names = [os.fsdecode(p) for p in listing.split(b"\0") if p]
    hashes = {
        name: hashlib.sha256((ROOT / name).read_bytes()).hexdigest()
        for name in names if (ROOT / name).is_file()
    }
    (out / "source-sha256.json").write_text(
        json.dumps(hashes, ensure_ascii=False, indent=2) + "\n"
    )
    print(f"验收记录 {out}", flush=True)
    failed = False
    with tempfile.TemporaryDirectory(prefix="acceptance-run-") as tmp:
        env = {
            **os.environ,
            "MCM_CAMPUS_DB": str(Path(tmp) / "unused.db"),
            "MCM_MEDIA_DIR": str(Path(tmp) / "media"),
            "MCM_CASE_STAFF_IDS": "",
            "MCM_CASE_STAFF_EMAILS": "",
            "MCM_MEETING_UDP_HOST": "127.0.0.1",
            "MCM_MEETING_UDP_PORT": "0",
        }
        sections = set(SECTIONS) if args.only is None else {args.only}
        if args.skip_load:
            sections.discard("load")
        selected = sections | {"build"}
        if sections & {"recovery", "rehearsal"}:
            selected.add("web-build")
        if "recovery" in sections:
            selected.add("receipt-browser")
        for name, command in commands.items():
            if name not in selected:
                report["skipped"][name] = ("已指定 --skip-load，未运行容量测试"
                                           if name == "load" and args.skip_load else "此次仅选择 " + str(args.only))
                continue
            dependencies = ["build"] if name != "build" else []
            if name in {"receipt-browser", "rehearsal"}:
                dependencies.append("web-build")
            missing = [
                d
                for d in dependencies
                if report["stages"].get(d, {}).get("exit_code") != 0
            ]
            if missing:
                report["skipped"][name] = "前置步骤失败：" + ", ".join(missing)
                continue
            overrides = (
                {
                    "MCM_BROWSER_SCENARIO": "submission-receipts",
                    "MCM_ACCEPTANCE_OUTPUT": str(out / "receipts"),
                }
                if name == "receipt-browser"
                else {}
            )
            log = out / (name + ".log")
            print(f"运行 {name} → {log}", flush=True)
            with log.open("x") as f:
                try:
                    rc = subprocess.run(
                        command,
                        cwd=ROOT,
                        env={**env, **overrides},
                        stdout=f,
                        stderr=subprocess.STDOUT,
                    ).returncode
                except OSError as exc:
                    print(exc, file=f)
                    rc = 1
            report["stages"][name] = {
                "command": command,
                "exit_code": rc,
                "log": log.name,
            }
            if name == "business" and (out / "business/all-results.json").is_file():
                for step in json.loads((out / "business/all-results.json").read_text())[
                    "steps"
                ]:
                    if step["status"] == "skipped":
                        report["skipped"]["business/" + step["name"]] = step["reason"]
                    for case in step.get("skipped_cases", []):
                        report["skipped"][case["name"]] = case["reason"]
            capacity = out / "load/capacity.json"
            if name == "load" and capacity.is_file():
                for index, reason in enumerate(
                    json.loads(capacity.read_text())["skipped"], 1
                ):
                    report["skipped"][f"load/{index}"] = reason
            failed |= rc != 0
            (out / "result.json").write_text(
                json.dumps(report, ensure_ascii=False, indent=2) + "\n"
            )
            print(f"{name} 退出码 {rc}", flush=True)
    report["end_utc"] = datetime.now(timezone.utc).isoformat()
    report["passed_local"] = not failed
    (out / "result.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n"
    )
    for name, reason in report["skipped"].items():
        print(f"SKIP {name} — {reason}")
    return int(failed)


if __name__ == "__main__":
    sys.exit(main())
