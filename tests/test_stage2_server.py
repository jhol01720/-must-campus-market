#!/usr/bin/env python3
"""Production C server tests with an independent Python struct wire oracle.

Usage: test_stage2_server.py SERVER C_API_PROBE
The probe checks B's C API; A's interactive CLI is intentionally not exercised.
"""
import contextlib
import pathlib
import socket
import struct
import subprocess
import sys
import time
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
PROBE = pathlib.Path(sys.argv.pop(2)).resolve()
sys.path.insert(0, str(ROOT / "src/server/tests"))
import test_network as tcp  # Reuse process/socket cleanup; consumes SERVER argument.


def receive(sock):
    head = tcp.exact(sock, 16)
    magic, version, kind, flags, rid, length = struct.unpack("!4sBBHII", head)
    assert magic == b"MCM1" and version == 1 and rid and length <= 4096
    assert (kind == 127 and flags == 3) or (kind != 127 and flags == 1)
    body = tcp.exact(sock, length)
    if kind == 127:
        assert len(body) >= 4 and len(body) == body[3] + 4
        assert all(32 <= b <= 126 for b in body[4:])
    return head + body


def post(title="中文教材", price=10000, description="九成新"):
    return struct.pack("!64s256sI", title.encode(), description.encode(), price)


def items(after=0, limit=10, state=0):
    return struct.pack("!IHBB", after, limit, state, 0)


def query(item=0, role=0, state=0, limit=10, after=0):
    return struct.pack("!IBBHI", item, role, state, limit, after)


def record(body, kind):
    if kind == "item":
        iid, seller, price, state, title, description = struct.unpack("!IIIB3x64s256s", body)
        assert body[13:16] == bytes(3)
        for field in (title, description):
            assert b"\0" in field and not any(field[field.index(0):])
            field.rstrip(b"\0").decode("utf-8", errors="strict")
        return (iid, seller, price, state, title.rstrip(b"\0"), description.rstrip(b"\0"))
    if kind == "offer":
        assert body[21:24] == bytes(3)
        return struct.unpack("!IIIIIB3x", body)
    assert body[27] == 0
    return struct.unpack("!IIIIIIBBBx", body)


def page(body, kind):
    next_id, count, reserved = struct.unpack("!IHH", body[:8])
    width = {"item": 336, "offer": 24, "trade": 28}[kind]
    assert reserved == 0 and count <= 10 and len(body) == 8 + count * width
    rows = [record(body[8 + i * width:8 + (i + 1) * width], kind) for i in range(count)]
    assert all(a[0] < b[0] for a, b in zip(rows, rows[1:]))
    assert not next_id or (rows and rows[-1][0] == next_id)
    return next_id, rows


class Peer:
    def __init__(self, server, name=None, receive_buffer=None):
        self.sock = server.connect(receive_buffer)
        self.rid = 0
        if name:
            self.call(1, struct.pack("!16s32s", name.encode(), b"demo123"))

    def call(self, kind, payload, status=0, rid=None, flags=0):
        if rid is None:
            self.rid += 1
            rid = self.rid
        raw = tcp.frame(rid, payload, kind=kind, flags=flags)
        self.sock.sendall(raw)
        reply = receive(self.sock)
        assert struct.unpack("!I", reply[8:12])[0] == rid
        actual = struct.unpack("!H", reply[16:18])[0] if reply[5] == 127 else 0
        assert actual == status, (kind, actual, status, reply)
        assert reply[18] == kind if status else reply[5] == kind
        self.last_request, self.last_response = raw, reply
        return reply[16:]


class BusinessTests(unittest.TestCase):
    def setUp(self):
        self.stack = contextlib.ExitStack()
        self.addCleanup(self.stack.close)
        self.server = self.stack.enter_context(tcp.Server())

    def peers(self):
        return (Peer(self.server, "demo_seller"), Peer(self.server, "demo_buyer1"),
                Peer(self.server, "demo_buyer2"))

    def accept(self, seller, buyer, item_id):
        offer = record(buyer.call(0x20, struct.pack("!II", item_id, 8000)), "offer")
        return record(seller.call(0x21, struct.pack("!I", offer[0])), "trade")

    def test_format_before_auth_all_eight_operations(self):
        peer = Peer(self.server)
        payloads = {0x10: post(), 0x11: items(), 0x20: struct.pack("!II", 1, 99),
                    0x21: struct.pack("!I", 1), 0x22: struct.pack("!I", 1),
                    0x23: struct.pack("!I", 1), 0x24: query(), 0x25: query()}
        for kind, payload in payloads.items():
            with self.subTest(kind=kind):
                peer.call(kind, payload[:-1], 1001)
                peer.call(kind, payload + b"\0", 1001)
                peer.call(kind, payload, 1002)
                peer.call(kind, payload, 1001, flags=1)
        for kind in (2, 3, 4, 0x12, 0x30, 0x7f, 255):
            peer.call(kind, b"", 1001)

    def test_authenticated_invalid_fields_are_recoverable(self):
        seller = Peer(self.server, "demo_seller")
        for title, price in (("", 1), (" \u3000", 1), ("书", 0), ("书", 10000000),
                             ("a" * 64, 1), ("书\n", 1)):
            seller.call(0x10, post(title, price), 1001)
        for payload in (b"\xff" + post()[1:], post()[:4] + b"\0X" + post()[6:],
                        post(description="a" * 256)):
            seller.call(0x10, payload, 1001)
        for payload in (items(limit=0), items(limit=11), items(state=4), items()[:-1] + b"\1"):
            seller.call(0x11, payload, 1001)
        for payload in (struct.pack("!II", 0, 1), struct.pack("!II", 1, 0)):
            seller.call(0x20, payload, 1001)
        for kind in (0x21, 0x22, 0x23):
            seller.call(kind, bytes(4), 1001)
        for kind, bad in ((0x24, query(role=2)), (0x24, query(state=5)),
                          (0x25, query(role=3)), (0x25, query(state=1)),
                          (0x24, query(limit=0)), (0x25, query(limit=11))):
            seller.call(kind, bad, 1001)
        item = record(seller.call(0x10, post("书" * 21, 9999999, "新" * 85)), "item")
        self.assertEqual(item, (1, 1, 9999999, 1, ("书" * 21).encode(), ("新" * 85).encode()))
        self.assertEqual(len(page(seller.call(0x11, items()), "item")[1]), 1)

    def test_full_state_machine_permissions_and_retries(self):
        s, b, c = self.peers()
        s.call(0x10, post())
        s.call(0x20, struct.pack("!II", 999, 1), 2001)
        s.call(0x20, struct.pack("!II", 1, 1), 2004)
        for kind in (0x21, 0x22, 0x23):
            s.call(kind, struct.pack("!I", 999), 2001)
        b.call(0x20, struct.pack("!II", 1, 1))
        b.call(0x20, struct.pack("!II", 1, 9999999), 2005)
        b.call(0x21, struct.pack("!I", 1), 2004)
        b.call(0x22, struct.pack("!I", 1), 2004)
        rejected = s.call(0x22, struct.pack("!I", 1))
        self.assertEqual(record(rejected, "offer")[4:], (0, 3))
        self.assertEqual(s.call(0x22, struct.pack("!I", 1)), rejected)
        s.call(0x21, struct.pack("!I", 1), 2002)
        b.call(0x20, struct.pack("!II", 1, 8000))
        c.call(0x20, struct.pack("!II", 1, 12000))
        t = record(s.call(0x21, struct.pack("!I", 2)), "trade")
        self.assertEqual(t, (1, 1, 2, 1, 2, 8000, 2, 0, 0))
        self.assertEqual(page(s.call(0x24, query()), "offer")[1],
                         [(1, 1, 2, 1, 0, 3), (2, 1, 2, 8000, 1, 2), (3, 1, 3, 12000, 0, 4)])
        s.call(0x21, struct.pack("!I", 3), 2003)
        s.call(0x21, struct.pack("!I", 1), 2003)
        s.call(0x22, struct.pack("!I", 2), 2002)
        s.call(0x22, struct.pack("!I", 3), 2002)
        self.assertEqual(s.call(0x22, struct.pack("!I", 1)), rejected)
        s.call(0x20, struct.pack("!II", 1, 1), 2004)
        c.call(0x20, struct.pack("!II", 1, 1), 2003)
        c.call(0x23, struct.pack("!I", 1), 2004)
        one = b.call(0x23, struct.pack("!I", 1))
        self.assertEqual(record(one, "trade")[6:], (2, 0, 1))
        self.assertEqual(b.call(0x23, struct.pack("!I", 1)), one)
        self.assertEqual(page(s.call(0x11, items()), "item")[1][0][3], 2)
        done = s.call(0x23, struct.pack("!I", 1))
        self.assertEqual(record(done, "trade")[6:], (3, 1, 1))
        self.assertEqual(s.call(0x21, struct.pack("!I", 2)), done)
        self.assertEqual(b.call(0x23, struct.pack("!I", 1)), done)
        self.assertEqual(page(s.call(0x11, items()), "item")[1][0][3], 3)
        self.assertEqual(len(page(s.call(0x25, query()), "trade")[1]), 1)

    def test_items_pagination_and_live_filtering(self):
        s, b, c = self.peers()
        for i in range(12):
            s.call(0x10, post(str(i)))
        first = page(c.call(0x11, items()), "item")
        self.assertEqual((first[0], [r[0] for r in first[1]]), (10, list(range(1, 11))))
        self.assertEqual(len(c.last_response), 3384)
        self.assertEqual(page(c.call(0x11, items(10)), "item")[0], 0)
        self.assertEqual(page(c.call(0x11, items(2)), "item")[0], 0)  # Exactly 10 remaining.
        self.assertEqual(page(c.call(0x11, items(0xffffffff)), "item"), (0, []))
        t = self.accept(s, b, 1)
        self.assertEqual([r[0] for r in page(c.call(0x11, items(state=2)), "item")[1]], [1])
        self.assertEqual(page(c.call(0x11, items(state=3)), "item"), (0, []))
        s.call(0x23, struct.pack("!I", t[0])); b.call(0x23, struct.pack("!I", t[0]))
        self.assertEqual([r[0] for r in page(c.call(0x11, items(state=3)), "item")[1]], [1])
        self.assertEqual([r[0] for r in page(c.call(0x11, items(0, 1, 1)), "item")[1]], [2])

    def test_offers_pagination_scopes_and_state_filters(self):
        s, b, c = self.peers()
        for i in range(12):
            s.call(0x10, post(str(i)))
            b.call(0x20, struct.pack("!II", i + 1, 99))
        c.call(0x20, struct.pack("!II", 1, 100))
        self.assertEqual(page(s.call(0x24, query()), "offer")[0], 10)
        self.assertEqual([r[0] for r in page(s.call(0x24, query(after=10)), "offer")[1]], [11, 12, 13])
        self.assertEqual(page(b.call(0x24, query(role=1, after=2)), "offer")[0], 0)
        self.assertEqual(len(page(b.call(0x24, query(role=1, after=2)), "offer")[1]), 10)
        self.assertEqual(page(b.call(0x24, query()), "offer"), (0, []))
        b.call(0x24, query(item=1), 2004)
        s.call(0x24, query(item=999), 2001)
        self.assertEqual(page(c.call(0x24, query(item=2, role=1)), "offer"), (0, []))
        s.call(0x22, struct.pack("!I", 2)); s.call(0x21, struct.pack("!I", 1))
        for state, expected in ((1, list(range(3, 13))), (2, [1]), (3, [2]), (4, [13])):
            rows = page(s.call(0x24, query(state=state)), "offer")
            self.assertEqual((rows[0], [r[0] for r in rows[1]]), (0, expected))
        self.assertEqual(page(s.call(0x24, query(after=0xffffffff)), "offer"), (0, []))

    def test_trades_pagination_roles_privacy_and_filters(self):
        s, b, c = self.peers()
        for i in range(12):
            s.call(0x10, post(str(i)))
            self.accept(s, b, i + 1)
        c.call(0x10, post("other")); self.accept(c, s, 13)
        self.assertEqual(page(s.call(0x25, query()), "trade")[0], 10)
        self.assertEqual([r[0] for r in page(s.call(0x25, query(role=2)), "trade")[1]], [13])
        self.assertEqual(page(b.call(0x25, query(role=2, after=2)), "trade")[0], 0)
        self.assertEqual(len(page(b.call(0x25, query(role=2, after=2)), "trade")[1]), 10)
        self.assertEqual(page(c.call(0x25, query(item=1)), "trade"), (0, []))
        self.assertEqual(page(b.call(0x25, query(role=1)), "trade"), (0, []))
        c.call(0x25, query(item=999), 2001)
        s.call(0x23, struct.pack("!I", 1)); b.call(0x23, struct.pack("!I", 1))
        self.assertEqual([r[0] for r in page(s.call(0x25, query(state=3)), "trade")[1]], [1])
        self.assertEqual([r[0] for r in page(s.call(0x25, query(state=2, after=10)), "trade")[1]], [11, 12, 13])
        self.assertEqual(page(s.call(0x25, query(after=0xffffffff)), "trade"), (0, []))

    def test_cached_writes_pages_errors_and_current_state(self):
        s, b, c = self.peers()
        s.call(0x10, post())
        original = (s.last_request, s.last_response)
        s.sock.sendall(original[0]); self.assertEqual(receive(s.sock), original[1])
        for _ in range(10): s.call(0x10, post())
        s.call(0x11, items())
        old_page = (s.last_request, s.last_response)
        b.call(0x20, struct.pack("!II", 1, 70))
        offer = (b.last_request, b.last_response)
        b.sock.sendall(offer[0]); self.assertEqual(receive(b.sock), offer[1])
        s.call(0x21, struct.pack("!I", 1))
        accept = (s.last_request, s.last_response)
        s.call(0x23, struct.pack("!I", 1)); b.call(0x23, struct.pack("!I", 1))
        for request, response in (old_page, accept):
            s.sock.sendall(request); self.assertEqual(receive(s.sock), response)
        self.assertEqual(record(s.call(0x21, struct.pack("!I", 1)), "trade")[6:], (3, 1, 1))
        self.assertEqual(page(s.call(0x11, items()), "item")[1][0][3], 3)
        c.call(0x20, struct.pack("!II", 999, 1), 2001)
        error = (c.last_request, c.last_response)
        c.sock.sendall(error[0]); self.assertEqual(receive(c.sock), error[1])
        self.assertEqual(len(page(s.call(0x24, query()), "offer")[1]), 1)

    def test_cached_unauthorized_then_login_fifo_and_conflict(self):
        p = Peer(self.server)
        p.call(0x11, items(), 1002)
        old = (p.last_request, p.last_response)
        p.call(1, struct.pack("!16s32s", b"demo_seller", b"demo123"))
        p.sock.sendall(old[0]); self.assertEqual(receive(p.sock), old[1])
        for _ in range(31): p.call(0x11, items())
        p.call(0x11, items(), 1007, rid=1)
        p.call(0x10, post())
        p.call(0x10, post("changed"), 1006, rid=p.rid)
        self.assertEqual(p.sock.recv(1), b"")
        b = Peer(self.server, "demo_buyer1")
        self.assertEqual(len(page(b.call(0x11, items()), "item")[1]), 1)

    def test_disconnect_relogin_preserves_business_and_resets_cache(self):
        s, b, c = self.peers()
        s.call(0x10, post()); self.accept(s, b, 1)
        b.call(0x23, struct.pack("!I", 1))
        b.sock.shutdown(socket.SHUT_WR)
        self.assertEqual(b.sock.recv(1), b"")
        again = Peer(self.server, "demo_buyer1")
        rows = page(again.call(0x25, query()), "trade")[1]
        self.assertEqual(rows[0][6:], (2, 0, 1))
        s.call(0x23, struct.pack("!I", 1))
        self.assertEqual(record(again.call(0x23, struct.pack("!I", 1)), "trade")[6:], (3, 1, 1))

    def test_fragmented_chinese_frames_and_half_close_draining(self):
        p = Peer(self.server, "demo_seller")
        wire = tcp.frame(2, post(), kind=0x10)
        for byte in wire: p.sock.sendall(bytes([byte]))
        self.assertEqual(record(receive(p.sock)[16:], "item")[4], "中文教材".encode())
        p.sock.sendall(b"".join(tcp.frame(r, items(), kind=0x11) for r in range(3, 43)))
        p.sock.shutdown(socket.SHUT_WR)
        for rid in range(3, 43):
            response = receive(p.sock)
            self.assertEqual(struct.unpack("!I", response[8:12])[0], rid)
            self.assertEqual(len(page(response[16:], "item")[1]), 1)
        self.assertEqual(p.sock.recv(1), b"")
        again = Peer(self.server, "demo_seller")
        again.sock.sendall(tcp.frame(2, post(), kind=0x10)[:-1])
        again.sock.shutdown(socket.SHUT_WR)
        self.assertEqual(again.sock.recv(1), b"")
        b = Peer(self.server, "demo_buyer1")
        self.assertEqual(len(page(b.call(0x11, items()), "item")[1]), 1)

    def test_slow_reader_large_pages_queue_wrap_and_fairness(self):
        s = Peer(self.server, "demo_seller")
        for _ in range(10): s.call(0x10, post())
        slow = Peer(self.server, "demo_buyer1", receive_buffer=4096)
        # About 5 MiB of responses exceeds both the application queue and a
        # normal socket send buffer. Keep reading disabled while another peer acts.
        total = 1500
        slow.sock.sendall(b"".join(tcp.frame(r, items(), kind=0x11) for r in range(2, total + 2)))
        s.call(0x10, post("still responsive"))
        deadline = time.monotonic() + 15
        last = None
        for rid in range(2, total + 2):
            self.assertLess(time.monotonic(), deadline)
            last = receive(slow.sock)
            self.assertEqual(struct.unpack("!I", last[8:12])[0], rid)
            self.assertEqual(len(last), 3384)
            self.assertEqual([r[0] for r in page(last[16:], "item")[1]], list(range(1, 11)))
        slow.sock.sendall(tcp.frame(total + 1, items(), kind=0x11))
        self.assertEqual(receive(slow.sock), last)
        slow.sock.sendall(tcp.frame(2, items(), kind=0x11))
        self.assertEqual(struct.unpack("!H", receive(slow.sock)[16:18])[0], 1007)

    def test_pipeline_two_accepts_creates_exactly_one_trade(self):
        s, b, c = self.peers()
        s.call(0x10, post()); b.call(0x20, struct.pack("!II", 1, 80)); c.call(0x20, struct.pack("!II", 1, 90))
        s.sock.sendall(tcp.frame(3, struct.pack("!I", 1), kind=0x21) +
                       tcp.frame(4, struct.pack("!I", 2), kind=0x21))
        self.assertEqual(record(receive(s.sock)[16:], "trade")[2], 1)
        self.assertEqual(struct.unpack("!H", receive(s.sock)[16:18])[0], 2003)
        s.rid = 4
        self.assertEqual(len(page(s.call(0x25, query()), "trade")[1]), 1)

    def test_item_capacity_returns_wire_2006_without_overwrite(self):
        s = Peer(self.server, "demo_seller")
        for i in range(1024):
            self.assertEqual(record(s.call(0x10, post(str(i))), "item")[0], i + 1)
        s.call(0x10, post("overflow"), 2006)
        last = page(s.call(0x11, items(1023)), "item")
        self.assertEqual((last[0], last[1][0][0], last[1][0][4]), (0, 1024, b"1023"))

    def test_real_c_api_flow_against_production_server(self):
        result = subprocess.run([str(PROBE), "flow", str(self.server.port)],
                                capture_output=True, text=True, timeout=20)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("API flow passed: 8 operations", result.stdout)


if __name__ == "__main__":
    unittest.main(verbosity=2)
