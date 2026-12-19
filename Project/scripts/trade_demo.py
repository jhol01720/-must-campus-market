#!/usr/bin/env python3
"""Two clean-data demos using the real C server, three C CLIs and C listener.

Python only orchestrates processes/stdin and verifies saved evidence. Every
business request is encoded and sent by mcm-client. No shell or external hosts.
"""
import argparse
from contextlib import ExitStack
import hashlib
import json
import os
from pathlib import Path
import platform
import select
import socket
import struct
import subprocess
import sys
import tempfile
import time
import zlib

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests"))
from transaction_support import Server, check, decode_record


class Child:
    def __init__(self, command, log_path):
        self.command = list(map(str, command))
        self.path = log_path
        self.buffer = b""
        self.output = bytearray()
        self.log = self.path.open("wb")
        self.log.write(("COMMAND " + json.dumps(self.command, ensure_ascii=False) + "\n").encode())
        self.process = None
        try:
            self.process = subprocess.Popen(self.command, stdin=subprocess.PIPE,
                                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        except BaseException:
            self.log.close()
            raise

    def until(self, token, timeout=5):
        token = token.encode()
        deadline = time.monotonic() + timeout
        while token not in self.buffer:
            remaining = deadline - time.monotonic()
            check(remaining > 0, f"timeout {token!r}: {self.path}")
            ready, _, _ = select.select([self.process.stdout], [], [], remaining)
            check(ready, f"timeout {token!r}: {self.path}")
            part = os.read(self.process.stdout.fileno(), 4096)
            check(part, f"EOF before {token!r}: {self.path}")
            self.output.extend(part)
            self.log.write(part)
            self.log.flush()
            self.buffer += part
        end = self.buffer.index(token) + len(token)
        result, self.buffer = self.buffer[:end], self.buffer[end:]
        return result.decode("utf-8")

    def command_text(self, text, *expected):
        # Synthetic passwords are still excluded from evidence logs.
        display = "login " + text.splitlines()[1] if text.startswith("login\n") else text
        self.log.write(("\nINPUT " + display + "\n").encode())
        self.process.stdin.write((text + "\n").encode())
        self.process.stdin.flush()
        output = self.until("mcm> ")
        for part in expected:
            check(part in output, f"{display}: expected {part!r}, got {output!r}")
        if not any("ERROR" in part for part in expected):
            check("ERROR" not in output, f"unexpected CLI error: {output}")
        return output

    def quit(self):
        self.process.stdin.write(b"quit\n")
        self.process.stdin.flush()
        self.until("BYE")
        check(self.process.wait(timeout=5) == 0, "CLI quit failed")

    def close(self):
        try:
            if self.process.poll() is None:
                self.process.terminate()
            try:
                self.process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self.process.kill()
                self.process.wait(timeout=3)
                raise AssertionError(f"child did not stop: {self.command}")
            tail = self.process.stdout.read()
            self.output.extend(tail)
            self.log.write(tail)
            check(self.process.returncode == 0, f"child exit={self.process.returncode}: {self.path}")
            check(b"Sanitizer" not in self.output and b"runtime error:" not in self.output,
                  f"sanitizer: {self.path}")
            check(b"test123" not in self.output, f"password echoed: {self.path}")
        finally:
            self.process.stdin.close()
            self.process.stdout.close()
            self.log.close()


def snapshot_state(path):
    wire = path.read_bytes()
    check(wire[:8] == b"MCMS\0\1\0\x30", "snapshot version")
    length, ic, oc, tc, li, lo, lt, event, reserved, crc = struct.unpack("!10I", wire[8:48])
    check(reserved == 0 and length == len(wire) == 48+336*ic+24*oc+28*tc, "snapshot size")
    check(zlib.crc32(wire[:44]+bytes(4)+wire[48:]) == crc, "snapshot CRC")
    result = {"last_ids": [li, lo, lt], "last_event_id": event}
    offset = 48
    for kind, count, width in (("items", ic, 336), ("offers", oc, 24), ("trades", tc, 28)):
        result[kind] = [decode_record(kind, wire[offset+i*width:offset+(i+1)*width])._asdict()
                        for i in range(count)]
        offset += count*width
    return result


def demo_run(args, directory):
    directory.mkdir()
    commands = []
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
        probe.bind(("127.0.0.1", 0))
        udp_port = probe.getsockname()[1]
    with ExitStack() as stack:
        listener = Child([args.listener, "--bind", "127.0.0.1", "--port", udp_port],
                         directory / "listener.log")
        stack.callback(listener.close)
        commands.append(listener.command)
        listener.until(f"READY bind=127.0.0.1 port={udp_port}\n")

        def cli(server, name, label, clients):
            child = Child([args.client, "127.0.0.1", server.port, 3000],
                          directory / f"client-{label}.log")
            clients.callback(child.close)
            commands.append(child.command)
            child.until("mcm> ")
            child.command_text("login\n" + name + "\ntest123", "LOGIN_OK")
            return child

        with Server(args.server, directory / "data", udp_port) as server, ExitStack() as clients:
            commands.append(server.command)
            seller = cli(server, "user1", "seller", clients)
            buyer = cli(server, "user2", "buyer1", clients)
            other = cli(server, "user3", "buyer2", clients)
            seller.command_text("items", "count=0")
            seller.command_text("post\n二手显示器\n九成新\n88", "POST_OK item_id=1")
            listener.until("EVENT NEW_ITEM event=1 item=1 trade=0 seller=1 buyer=0 price=88.00 title=二手显示器\n")
            for child in (seller, buyer, other):
                child.command_text("items", "count=1", "state=AVAILABLE", "price=88.00")
            buyer.command_text("offer 1 80", "OFFER_OK offer_id=1")
            other.command_text("offer 1 82", "OFFER_OK offer_id=2")
            seller.command_text("offers received", "count=2", "offer_id=1", "offer_id=2")
            seller.command_text("reject 2", "REJECT_OK", "state=REJECTED")
            seller.command_text("accept 1", "ACCEPT_OK trade_id=1", "state=RESERVED")
            listener.until("EVENT RESERVED event=2 item=1 trade=1 seller=1 buyer=2 price=80.00 title=二手显示器\n")
            other.command_text("offer 1 83", "BUSINESS_ERROR code=2003")
            buyer.quit()
            buyer = cli(server, "user2", "buyer1-relogin", clients)
            buyer.command_text("trades", "count=1", "trade_id=1", "state=RESERVED")
            seller.command_text("confirm 1", "state=RESERVED", "seller_confirmed=1 buyer_confirmed=0")
            buyer.command_text("confirm 1", "state=COMPLETED", "seller_confirmed=1 buyer_confirmed=1")
            listener.until("EVENT COMPLETED event=3 item=1 trade=1 seller=1 buyer=2 price=80.00 title=二手显示器\n")
            for child in (seller, buyer, other):
                child.quit()
        before = (directory / "data/market.snapshot").read_bytes()
        with Server(args.server, directory / "data", udp_port) as server, ExitStack() as clients:
            commands.append(server.command)
            seller = cli(server, "user1", "seller-restored", clients)
            buyer = cli(server, "user2", "buyer1-restored", clients)
            other = cli(server, "user3", "buyer2-restored", clients)
            for child in (seller, buyer, other):
                child.command_text("items", "count=1", "state=COMPLETED")
            seller.command_text("offers received", "count=2", "state=ACCEPTED", "state=REJECTED")
            buyer.command_text("offers sent", "count=1", "state=ACCEPTED")
            other.command_text("offers sent", "count=1", "state=REJECTED")
            for child in (seller, buyer):
                child.command_text("trades", "count=1", "trade_id=1", "price=80.00",
                                   "state=COMPLETED", "seller_confirmed=1 buyer_confirmed=1")
            other.command_text("trades", "count=0")
            for child in (seller, buyer, other):
                child.quit()
        check(before == (directory / "data/market.snapshot").read_bytes(), "restart changed snapshot")
    lines = listener.output.decode().splitlines()
    events = [line for line in lines if line.startswith("EVENT ")]
    check(len(events) == 3 and lines[-1] == "STOP", "unexpected extra/missing UDP events")
    check(not any(line.startswith(("DROP", "ERROR")) for line in lines), "listener error")
    state = snapshot_state(directory / "data/market.snapshot")
    check(state["last_ids"] == [1, 2, 1] and state["last_event_id"] == 3, "final IDs")
    check(state["items"] == [{"item_id": 1, "seller_id": 1, "price_cents": 8800, "state": 3,
                               "title": "二手显示器", "description": "九成新"}], "final item")
    check(state["offers"] == [
        {"offer_id": 1, "item_id": 1, "buyer_id": 2, "price_cents": 8000, "trade_id": 1, "state": 2},
        {"offer_id": 2, "item_id": 1, "buyer_id": 3, "price_cents": 8200, "trade_id": 0, "state": 3}],
        "final offers")
    check(state["trades"] == [{"trade_id": 1, "item_id": 1, "offer_id": 1, "seller_id": 1,
                                "buyer_id": 2, "price_cents": 8000, "state": 3,
                                "seller_confirmed": 1, "buyer_confirmed": 1}], "final trade")
    (directory / "final-state.json").write_text(json.dumps(state, ensure_ascii=False, indent=2)+"\n")
    (directory / "commands.json").write_text(json.dumps(commands, ensure_ascii=False, indent=2)+"\n")
    print(f"PASS {directory.name}: 3 real C clients, 3 UDP events, relogin, both confirms, restart", flush=True)
    return state, hashlib.sha256(before).hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--server", type=Path, default=ROOT / "bin/mcm-server")
    parser.add_argument("--client", type=Path, default=ROOT / "bin/mcm-client")
    parser.add_argument("--listener", type=Path, default=ROOT / "bin/mcm-udp-listener")
    parser.add_argument("--output", type=Path, help="New evidence directory; existing paths are refused")
    args = parser.parse_args()
    for field in ("server", "client", "listener"):
        value = getattr(args, field).resolve()
        check(value.is_file(), f"missing executable: {value}; build it first")
        setattr(args, field, value)
    if args.output:
        output = args.output.resolve()
        output.mkdir(parents=True, exist_ok=False)
    else:
        parent = ROOT / "tests/results/local"
        parent.mkdir(parents=True, exist_ok=True)
        output = Path(tempfile.mkdtemp(prefix="trade-demo-", dir=parent))
    print(f"EVIDENCE {output}", flush=True)
    runs = [demo_run(args, output / f"run-{i}") for i in (1, 2)]
    check(runs[0] == runs[1], "clean runs produced different final states")
    summary = {"status": "PASS", "runs": 2, "platform": platform.platform(),
               "python": platform.python_version(), "scope": "IPv4 loopback; three production C clients",
               "snapshot_sha256": runs[0][1], "same_final_state": True,
               "binaries": {key: hashlib.sha256(getattr(args, key).read_bytes()).hexdigest()
                            for key in ("server", "client", "listener")}}
    (output / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2)+"\n")
    print("PASS two consecutive clean-data demos; final states and snapshots identical", flush=True)


if __name__ == "__main__":
    main()
