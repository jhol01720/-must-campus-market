"""Rerun the six role-based acceptance scenarios against disposable stores."""
import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import shlex
import subprocess
import sys
import tempfile
import time
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--group", choices=["all", "browser", "regression", "detection"], default="all")
    args = parser.parse_args()
    output = (args.output or ROOT / "tests/results/acceptance/business" /
              datetime.now().strftime("%Y%m%d-%H%M%S-%f")).resolve()
    output.mkdir(parents=True, exist_ok=True)
    py = sys.executable
    browser = [py, "web/tests/live_browser.py"]
    commands = [
        ("server", "regression", ["make", "bin/mcm-server", "bin/mcm-client"], {}),
        ("enhanced", "regression", [py, "-m", "pytest", "-v", "-ra", "tests/enhanced",
                                    "--ignore=tests/enhanced/test_transaction_recovery.py",
                                    "--junitxml", str(output / "enhanced.xml")], {}),
        ("vitest", "regression", ["npm", "--prefix", "web", "test"], {}),
        ("build", "browser", ["npm", "--prefix", "web", "run", "build"], {}),
        ("rental", "browser", browser + ["--evidence-dir", str(output / "rental")],
         {"MCM_BROWSER_SCENARIO": "rental"}),
        ("resale", "browser", browser, {"MCM_BROWSER_SCENARIO": "resale",
                                        "MCM_RESALE_EVIDENCE": str(output / "resale")}),
        ("category", "browser", browser, {"MCM_BROWSER_SCENARIO": "category",
                                          "MCM_CATEGORY_EVIDENCE": str(output / "category")}),
        ("photo-timeout", "browser", [py, "web/tests/photo_timeout.py"], {}),
        ("students", "browser", browser, {"MCM_BROWSER_SCENARIO": "student-trades",
                                           "MCM_ACCEPTANCE_OUTPUT": str(output)}),
        ("case-move", "browser", browser, {"MCM_BROWSER_SCENARIO": "dispute-and-pickup",
                                           "MCM_ACCEPTANCE_OUTPUT": str(output)}),
        ("media", "browser", browser + ["--media-checks", "--evidence-dir", str(output / "media")], {}),
        ("pricing-handoff", "browser", browser,
         {"MCM_BROWSER_SCENARIO": "", "MCM_LEGACY_FAILURE_DIR": str(output / "pricing-handoff")}),
        ("wanted-preview", "browser", browser,
         {"MCM_BROWSER_SCENARIO": "wanted", "MCM_LEGACY_FAILURE_DIR": str(output / "wanted-preview")}),
        ("renew-leftovers", "browser",
         browser + ["--move-out", "--evidence-dir", str(output / "renew-leftovers")],
         {"MCM_LEGACY_FAILURE_DIR": str(output / "renew-leftovers")}),
        ("case-appeal", "browser",
         browser + ["--evidence", "--evidence-dir", str(output / "case-appeal")],
         {"MCM_LEGACY_FAILURE_DIR": str(output / "case-appeal")}),
        ("detection", "detection", [str(ROOT / ".tools/detector/bin/python"), "-m",
                                    "scripts.evaluate_media_detection", "--version", "v2",
                                    "--samples", ".tools/detector/holdout",
                                    "--manifest", "tests/results/media/detection/revision/holdout.json",
                                    "--output", str(output / "detection-v2.json")], {}),
    ]
    entries = []
    for name, group, cmd, env in commands:
        entry = {"name": name, "command": shlex.join(cmd), "overrides": env}
        entries.append(entry)
        if args.group not in ("all", group):
            entry.update(status="skipped", reason="--group " + args.group)
            continue
        log = output / (name + ".log")
        print(name, "→", log, flush=True)
        start = time.monotonic()
        if name in ("pricing-handoff", "wanted-preview", "resale", "category"):
            (output / name).mkdir()
        with log.open("x") as f, tempfile.TemporaryDirectory(prefix="mcm-accept-business-") as tmp:
            isolated = {"MCM_CAMPUS_DB": str(Path(tmp) / "campus.sqlite3"),
                        "MCM_MEDIA_DIR": str(Path(tmp) / "media")}
            try:
                proc = subprocess.run(cmd, cwd=ROOT, env={**os.environ, **isolated, **env},
                                      stdout=f, stderr=subprocess.STDOUT)
                code = proc.returncode
                if name == "detection" and code == 0:
                    report = json.loads((output / "detection-v2.json").read_text())
                    if any(table["n"] == table["unknown"] for table in report["tables"].values()):
                        print("FAIL: detector produced no decisions in a media class", file=f)
                        code = 1
            except OSError as error:
                print(error, file=f)
                code = 1
        if name == "enhanced" and (output / "enhanced.xml").exists():
            cases = ET.parse(output / "enhanced.xml").findall(".//testcase")
            entry["tests"] = len(cases)
            entry["skipped_cases"] = [
                {"name": case.get("classname") + "." + case.get("name"),
                 "reason": case.find("skipped").get("message")}
                for case in cases if case.find("skipped") is not None
            ]
            for skip in entry["skipped_cases"]:
                print("SKIP", skip["name"], skip["reason"], flush=True)
        entry.update(exit_code=code, elapsed_s=round(time.monotonic() - start, 2),
                     status="failed" if code else "passed")
        print(name, entry["status"], flush=True)
    manifest = output / (args.group + "-results.json")
    manifest.write_text(json.dumps({"finished_utc": datetime.now(timezone.utc).isoformat(),
                                     "steps": entries}, ensure_ascii=False, indent=2) + "\n")
    return int(any(row["status"] == "failed" for row in entries))


if __name__ == "__main__":
    sys.exit(main())
