"""Shared helpers for transaction tests. Imports use only the standard library.

One Peer belongs to one worker at a time. Money is integer cents. Test traffic
uses loopback; the existing server still binds 0.0.0.0. Cleanup is bounded.
"""
from concurrent.futures import ThreadPoolExecutor
from collections import namedtuple
from pathlib import Path
import socket
import struct
import subprocess
import tempfile
import threading
import time

API_VERSION = "transactions-v1"
SELLER = "user1"
BUYERS = tuple(f"user{i}" for i in range(2, 22))
PASSWORD = "test123"  # Public synthetic fixture, never real credentials.
AVAILABLE, RESERVED, COMPLETED = 1, 2, 3
PENDING, ACCEPTED, REJECTED, INVALIDATED = 1, 2, 3, 4
Item = namedtuple("Item", "item_id seller_id price_cents state title description")
Offer = namedtuple("Offer", "offer_id item_id buyer_id price_cents trade_id state")
Trade = namedtuple("Trade", "trade_id item_id offer_id seller_id buyer_id price_cents state seller_confirmed buyer_confirmed")


def check(condition, message):
    if not condition:
        raise AssertionError(message)


class StatusMismatch(AssertionError):
    def __init__(self, kind, expected, actual):
        self.kind, self.expected, self.actual = kind, expected, actual
        super().__init__(f"kind={kind:#x} expected={expected} actual={actual}")


def text_field(value, width):
    raw = value.encode("utf-8")
    if b"\0" in raw or len(raw) >= width:
        raise ValueError(f"text must fit {width - 1} bytes without NUL")
    return raw.ljust(width, b"\0")


def decode_record(kind, body):
    if kind == "items":
        fields = struct.unpack("!IIIB3x64s256s", body)
        check(body[13:16] == bytes(3), "item reserved bytes")
        texts = []
        for raw in fields[4:]:
            end = raw.index(0)
            check(not any(raw[end:]), "text padding")
            texts.append(raw[:end].decode("utf-8"))
        return Item(*fields[:4], *texts)
    if kind == "offers":
        check(body[21:24] == bytes(3), "offer reserved bytes")
        return Offer(*struct.unpack("!IIIIIB3x", body))
    if kind == "trades":
        check(body[27:] == bytes(1), "trade reserved byte")
        return Trade(*struct.unpack("!IIIIIIBBBx", body))
    raise ValueError(kind)


def exact(sock, count, deadline):
    result = bytearray()
    while len(result) < count:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError("response deadline")
        sock.settimeout(remaining)
        part = sock.recv(count - len(result))
        if not part:
            raise EOFError("server closed an incomplete response")
        result.extend(part)
    return bytes(result)


class Server:
    def __init__(self, binary, directory=None, udp_port=None, *, extra_args=()):
        self.binary = Path(binary).resolve()
        self.directory = Path(directory).resolve() if directory else None
        self.udp_port = udp_port
        self.extra_args = list(extra_args)
        self.process = None
        self.peers = []
        self.temp = None
        self.log = None
        self.output = ""

    def __enter__(self):
        if self.directory is None:
            self.temp = tempfile.TemporaryDirectory(prefix="mcm-session-")
            self.directory = Path(self.temp.name)
        self.directory.mkdir(parents=True, exist_ok=True)
        self.snapshot = self.directory / "market.snapshot"
        self.log = tempfile.NamedTemporaryFile(prefix="server-", suffix=".log",
                                               dir=self.directory, delete=False)
        self.log_path = Path(self.log.name)
        try:
            with socket.socket() as probe:
                probe.bind(("127.0.0.1", 0))
                self.port = probe.getsockname()[1]
            self.command = [str(self.binary), str(self.port), "--snapshot", str(self.snapshot)]
            self.command += (["--udp-host", "127.0.0.1", "--udp-port", str(self.udp_port)]
                             if self.udp_port else ["--no-udp"])
            self.command.extend(self.extra_args)
            self.process = subprocess.Popen(self.command, cwd=self.directory,
                                            stdout=self.log, stderr=self.log)
            deadline = time.monotonic() + 5
            while time.monotonic() < deadline:
                if self.process.poll() is not None:
                    raise AssertionError(f"server exited: {self.log_path.read_text()}")
                if "--database" in self.extra_args and "MCM server listening on" not in self.log_path.read_text():
                    # Campus binds its port before importing. The startup banner follows the commit.
                    time.sleep(.01)
                    continue
                try:
                    with socket.create_connection(("127.0.0.1", self.port), .1):
                        return self
                except OSError:
                    time.sleep(.01)  # Readiness only, never stagger transaction requests.
            raise TimeoutError("server readiness deadline")
        except BaseException:
            self.close()
            raise

    def peer(self, name=None):
        peer = Peer(self)
        self.peers.append(peer)
        if name:
            peer.login(name)
        return peer

    def relogin(self, name):
        """New connection; retry only DUPLICATE_LOGIN while the old EOF is reaped."""
        peer = self.peer()
        deadline = time.monotonic() + 1
        while True:
            try:
                peer.login(name)
                return peer
            except StatusMismatch as error:
                if error.actual != 1003 or time.monotonic() >= deadline:
                    raise
                time.sleep(.01)

    def close(self):
        timed_out = False
        try:
            for peer in self.peers:
                peer.close()
            if self.process and self.process.poll() is None:
                self.process.terminate()
                try:
                    self.process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    timed_out = True
                    self.process.kill()
                    self.process.wait(timeout=3)
            if self.log:
                self.log.close()
                self.output = self.log_path.read_text(errors="replace")
                self.log = None
        finally:
            if self.temp:
                self.temp.cleanup()
                self.temp = None
        check(not timed_out, "server ignored SIGTERM")

    def __exit__(self, *unused):
        self.close()
        check(self.process.returncode == 0, self.output)
        check("Sanitizer" not in self.output and "runtime error:" not in self.output, self.output)
        check(PASSWORD not in self.output, "server logged a password")


class Peer:
    def __init__(self, server):
        self.sock = socket.create_connection(("127.0.0.1", server.port), 3)
        self.rid = 0
        self.user_id = None
        self.session_id = None

    def close(self):
        self.sock.close()

    def call(self, kind, payload, status=0, request_id=None):
        if request_id is None:
            self.rid += 1
            request_id = self.rid
        deadline = time.monotonic() + 3
        self.sock.settimeout(3)
        self.sock.sendall(struct.pack("!4sBBHII", b"MCM1", 1, kind, 0,
                                      request_id, len(payload)) + payload)
        head = exact(self.sock, 16, deadline)
        magic, version, response, flags, rid, length = struct.unpack("!4sBBHII", head)
        check((magic, version, rid) == (b"MCM1", 1, request_id) and length <= 4096,
              "invalid response header")
        body = exact(self.sock, length, deadline)
        if response == 127:
            check(flags == 3 and len(body) >= 4, "invalid error response")
            actual, original, count = struct.unpack("!HBB", body[:4])
            check(original == kind and count == len(body) - 4, "invalid error layout")
            check(all(32 <= n <= 126 for n in body[4:]), "invalid error text")
        else:
            check(flags == 1 and response == kind, "invalid success response")
            actual = 0
        if actual != status:
            raise StatusMismatch(kind, status, actual)
        return body

    def login(self, name, status=0):
        body = self.call(1, text_field(name, 16) + text_field(PASSWORD, 32), status)
        if not status:
            self.session_id, self.user_id = struct.unpack("!II", body)
        return body

    def post(self, title="并发测试商品", price=8800, description="九成新"):
        body = self.call(0x10, text_field(title, 64) + text_field(description, 256)
                         + struct.pack("!I", price))
        return decode_record("items", body)

    def offer(self, item_id, price=8000, status=0):
        body = self.call(0x20, struct.pack("!II", item_id, price), status)
        return None if status else decode_record("offers", body)

    def accept(self, offer_id, status=0):
        body = self.call(0x21, struct.pack("!I", offer_id), status)
        return None if status else decode_record("trades", body)

    def reject(self, offer_id, status=0):
        body = self.call(0x22, struct.pack("!I", offer_id), status)
        return None if status else decode_record("offers", body)

    def confirm(self, trade_id, status=0):
        body = self.call(0x23, struct.pack("!I", trade_id), status)
        return None if status else decode_record("trades", body)

    def records(self, kind, item=0, role=0, state=0, limit=10):
        """Fetch ALL pages. offers role: 0 received, 1 sent; trades: 0 all/1 seller/2 buyer."""
        operation, width = {"items": (0x11, 336), "offers": (0x24, 24), "trades": (0x25, 28)}[kind]
        after, result = 0, []
        for _ in range(8193):
            payload = (struct.pack("!IHBB", after, limit, state, 0) if kind == "items"
                       else struct.pack("!IBBHI", item, role, state, limit, after))
            body = self.call(operation, payload)
            cursor, count, reserved = struct.unpack("!IHH", body[:8])
            check(reserved == 0 and count <= limit and len(body) == 8 + width * count,
                  "invalid page")
            rows = [decode_record(kind, body[8+i*width:8+(i+1)*width]) for i in range(count)]
            ids = [r[0] for r in rows]
            check(ids == sorted(set(ids)) and all(n > after for n in ids), "invalid page order")
            result.extend(rows)
            if not cursor:
                return result
            check(rows and cursor == rows[-1][0] and cursor > after, "invalid next cursor")
            after = cursor
        raise AssertionError("pagination did not terminate")


def run_together(jobs):
    """Release one worker per callable using a barrier; return results in input order.

    All Peers must already be logged in; never share a Peer across workers.
    Exceptions propagate to the caller. Jobs must finish within the test deadline.
    """
    if not jobs:
        return []
    barrier = threading.Barrier(len(jobs))

    def worker(job):
        barrier.wait(timeout=5)
        return job()

    with ThreadPoolExecutor(max_workers=len(jobs)) as pool:
        futures = [pool.submit(worker, job) for job in jobs]
        return [future.result(timeout=10) for future in futures]
