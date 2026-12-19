"""Run both ends on loopback, or match the host and client logs."""

import argparse
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]


def port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def check_pair(a, b):
    def rows(path):
        return [json.loads(line) for line in path.read_text().splitlines()]

    server = {row["trace"]: row for row in rows(a)}
    client = rows(b)
    correlated = [row for row in client if "trace" in row]
    for row in correlated:
        peer = server[row["trace"]]
        assert (peer["method"], peer["path"], peer["status"]) == (
            row["method"],
            "/api" + row["path"],
            row["status"],
        )
    assert {r["role"] for r in client if r.get("purpose") == "login"} == {
        "stuB",
        "stuA",
    }
    assert [r["phase"] for r in client if "phase" in r] == [
        "discard_before_dispatch",
        "replayed_first_hint",
    ]
    assert any(
        r["path"].endswith("/meeting") and r["status"] == 409 for r in correlated
    )
    outcome = client[-1]
    assert outcome["effective_orders"] == 1 and outcome["agreed_price_cents"] == 4000
    assert outcome["confirmed"]["version"] == outcome["refreshed"]["version"] == 2
    assert (
        outcome["confirmed"]["seller_confirmed"]
        and outcome["confirmed"]["buyer_confirmed"]
    )
    print(
        json.dumps(
            {"matched_http_traces": len(correlated), **outcome}, ensure_ascii=False
        )
    )


def rehearse(output):
    output.mkdir(parents=True, exist_ok=False)
    http = port()
    tcp = port()
    while tcp == http:
        tcp = port()
    env = {
        **os.environ,
        "MCM_MEETING_UDP_HOST": "127.0.0.1",
        "MCM_MEETING_UDP_PORT": "0",
    }
    console = output / "console.log"
    with console.open("x", buffering=1) as log:
        proc = subprocess.Popen(
            [
                sys.executable,
                "scripts/trade_host.py",
                "--port",
                str(http),
                "--tcp-port",
                str(tcp),
                "--output",
                str(output / "A"),
            ],
            cwd=ROOT,
            env=env,
            stdout=log,
            stderr=subprocess.STDOUT,
        )
        try:
            deadline = time.monotonic() + 60
            while "Uvicorn running on" not in console.read_text():
                if proc.poll() is not None or time.monotonic() > deadline:
                    raise RuntimeError(console.read_text() or "The trade host did not start. Check the local Python environment.")
                time.sleep(0.05)
            mailbox = next(
                line.removeprefix("收件箱目录 ")
                for line in console.read_text().splitlines()
                if line.startswith("收件箱目录 ")
            )
            subprocess.run(
                [
                    sys.executable,
                    "scripts/trade_client.py",
                    "--url",
                    f"http://127.0.0.1:{http}",
                    "--local-mailbox",
                    mailbox,
                    "--output",
                    str(output / "B.jsonl"),
                ],
                timeout=130,
                cwd=ROOT,
                check=True,
            )
            check_pair(output / "A/http.jsonl", output / "B.jsonl")
        finally:
            if proc.poll() is None:
                proc.terminate()
                proc.wait(timeout=15)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    target = parser.add_mutually_exclusive_group(required=True)
    target.add_argument("--output", type=Path)
    target.add_argument(
        "--check-pair", nargs=2, type=Path, metavar=("A_HTTP_JSONL", "B_JSONL")
    )
    args = parser.parse_args()
    if args.check_pair:
        check_pair(*args.check_pair)
    else:
        rehearse(args.output.resolve())


if __name__ == "__main__":
    main()
