#!/usr/bin/env python3
"""Three real C CLI processes against the production C server, plus UI faults.

Usage: test_stage2_integration.py SERVER CLIENT [unittest options]
The Python process drives stdin/stdout; business frames come from the C clients.
"""
import contextlib
import importlib.util
from pathlib import Path
import re
import socket
import struct
import sys
import threading
import time
import unittest

ROOT = Path(__file__).resolve().parents[1]
SERVER, CLIENT = (Path(sys.argv.pop(1)).resolve() for _ in range(2))
spec = importlib.util.spec_from_file_location("cli_harness", ROOT / "tests/test_client.py")
h = importlib.util.module_from_spec(spec)
saved_argv = sys.argv[:]
sys.argv = [sys.argv[0], str(SERVER), str(CLIENT)]
try:
    spec.loader.exec_module(h)
finally:
    sys.argv = saved_argv


def frame(sock):
    head = h.harness.exact(sock, 16)
    length = struct.unpack("!I", head[12:16])[0]
    assert length <= 4096
    return head + h.harness.exact(sock, length)


class IntegrationTests(unittest.TestCase):
    def setUp(self):
        self.stack = contextlib.ExitStack()
        self.addCleanup(self.stack.close)
        self.server = self.stack.enter_context(h.harness.Server())

    def command(self, client, text):
        start = len(client.history)
        client.send(text + "\n")
        client.expect(r"mcm> ")
        return client.history[start:].decode()

    def expect(self, text, *patterns):
        for pattern in patterns:
            self.assertRegex(text, pattern)

    def client(self, user=None, port=None, timeout=1500):
        c = h.Client(port if port is not None else self.server.port, timeout)
        self.stack.callback(c.close)
        c.expect(r"mcm> ")
        if user:
            for _ in range(50):
                out = self.command(c, "login\n" + user + "\ndemo123")
                if "LOGIN_OK" in out:
                    break
                self.assertIn("code=1003", out)
                time.sleep(.01)
            else:
                self.fail(out)
        return c

    def peers(self):
        return [self.client(n) for n in ("demo_seller", "demo_buyer1", "demo_buyer2")]

    def test_full_flow_three_simultaneous_cli_processes(self):
        s, b, c = self.peers()
        self.expect(self.command(s, "items"), "count=0 next_after_id=0")
        for i in range(11):
            self.expect(self.command(s, "post\n显示器\n\n200.50"), rf"POST_OK item_id={i+1}\b")
        self.expect(self.command(b, "items"), "count=10 next_after_id=10", r"price=200\.50")
        self.expect(self.command(b, "items 10 10 0"), "count=1 next_after_id=0")
        self.expect(self.command(b, "offer 1 180"), "OFFER_OK offer_id=1")
        self.expect(self.command(b, "offer 1 181"), "BUSINESS_ERROR code=2005")
        self.expect(self.command(c, "offer 1 190"), "OFFER_OK offer_id=2")
        self.expect(self.command(s, "offers received"), "count=2")
        self.expect(self.command(s, "reject 2"), "REJECT_OK offer_id=2")
        self.expect(self.command(c, "offer 1 195"), "OFFER_OK offer_id=3")
        self.expect(self.command(s, "accept 1"), "ACCEPT_OK trade_id=1", "state=RESERVED")
        self.expect(self.command(c, "offers sent"), "state=INVALIDATED", "state=REJECTED")
        self.expect(self.command(c, "confirm 1"), "BUSINESS_ERROR code=2004")
        self.expect(self.command(s, "accept 3"), "BUSINESS_ERROR code=2003")
        self.expect(self.command(s, "confirm 1"), "seller_confirmed=1 buyer_confirmed=0", "state=RESERVED")
        b.quit()
        b = self.client("demo_buyer1")
        self.expect(self.command(b, "trades"), "trade_id=1", "seller_confirmed=1 buyer_confirmed=0")
        self.expect(self.command(b, "confirm 1"), "state=COMPLETED", "seller_confirmed=1 buyer_confirmed=1")
        self.expect(self.command(b, "confirm 1"), "state=COMPLETED")
        self.expect(self.command(s, "accept 1"), "state=COMPLETED")
        self.expect(self.command(s, "items 0 10 3"), "count=1 next_after_id=0")
        self.expect(self.command(s, "trades"), "count=1 next_after_id=0")
        self.expect(self.command(c, "trades"), "count=0 next_after_id=0")
        for p in (s, b, c):
            p.quit()

    def walk(self, client, command, record_kind, expected_ids, fixed_args):
        seen = []
        for _ in range(10):
            out = self.command(client, command)
            seen += [int(v) for v in re.findall(r"(?m)^" + record_kind + r"_id=(\d+)", out)]
            next_match = re.search(r"next page: ([^\r\n]+)", out)
            if not next_match:
                self.assertIn("next_after_id=0", out)
                break
            command = next_match.group(1)
            tokens = command.split()
            for index, value in fixed_args.items():
                self.assertEqual(tokens[index], value, command)
        else:
            self.fail("pagination never ended")
        self.assertEqual(seen, expected_ids)

    def test_next_page_preserves_roles_scopes_limits_and_states(self):
        s, b, c = self.peers()
        # User 1 is seller on odd trade IDs and buyer on even IDs.
        for i in range(1, 7):
            seller, buyer = (s, b) if i % 2 else (c, s)
            self.expect(self.command(seller, "post\nbook\n\n100"), rf"POST_OK item_id={i}\b")
            self.expect(self.command(buyer, f"offer {i} 90"), rf"OFFER_OK offer_id={i}\b")
            self.expect(self.command(seller, f"accept {i}"), rf"ACCEPT_OK trade_id={i}\b")
            if i > 4:
                self.command(seller, f"confirm {i}")
                self.command(buyer, f"confirm {i}")
        for role, ids in (("seller", [1, 3]), ("buyer", [2, 4]), ("all", [1, 2, 3, 4])):
            self.walk(s, f"trades {role} 0 0 1 2", "trade", ids,
                      {0: "trades", 1: role, 2: "0", 4: "1", 5: "2"})
        for scope, ids in (("received", [1, 3, 5]), ("sent", [2, 4, 6])):
            self.walk(s, f"offers {scope} 0 0 1 2", "offer", ids,
                      {0: "offers", 1: scope, 2: "0", 4: "1", 5: "2"})
        self.walk(s, "items 0 1 2", "item", [1, 2, 3, 4], {0: "items", 2: "1", 3: "2"})
        explicit = self.command(s, "trades all 1 0 10 0")
        self.assertEqual(self.command(s, "trades 1 0 10 0"), explicit)
        for p in (s, b, c):
            p.quit()

    def test_inputs_prices_utf8_and_original_commands(self):
        c = self.client()
        invalid = ["offer 0 1", "offer 1 -1", "offer 1 1.001", "offer 1 1e2", "offer 1 +1",
                   "offer 1 99999.999", "offer 1 999999999999999999999999", "offer 4294967296 1",
                   "items 0 0", "items 0 11", "items 0 10 4", "offers", "offers bad", "trades all 0 0 10 1",
                   "confirm nope", "accept 0", "reject 1 extra", "status extra", "login extra",
                   "help extra", "quit extra", "x" * 600]
        for command in invalid:
            self.expect(self.command(c, command), "INPUT_ERROR")
        out = self.command(c, "login\ndemo_seller\ndemo123")
        self.expect(out, "LOGIN_OK", "request_id=1")
        self.expect(self.command(c, "status"), "authenticated=1")
        for title, desc, price in (("书"*22, "", "1"), ("book", "新"*86, "1"),
                                   ("", "", "1"), ("　 ", "", "1"), ("book", "", "0"),
                                   ("book", "", "100000"), ("book", "", "1.")):
            self.expect(self.command(c, f"post\n{title}\n{desc}\n{price}"), "INPUT_ERROR")
        self.expect(self.command(c, "post\n" + "书"*21 + "\n" + "新"*85 + "\n0.01"),
                    "POST_OK item_id=1", r"price=0\.01")
        self.expect(self.command(c, "post\nbook\n\n99999.99"), "POST_OK item_id=2", r"price=99999\.99")
        self.expect(self.command(c, "post\nbook\n\n000200.5"), "POST_OK item_id=3", r"price=200\.50")
        self.expect(self.command(c, "items"), "count=3 next_after_id=0")
        c.quit()

    def test_business_faults_exit_and_query_without_replaying(self):
        for mode in ("timeout", "eof", "truncated", "mismatch"):
            with self.subTest(mode=mode), contextlib.ExitStack() as stack:
                def handler(sock):
                    rid, _ = h.request(sock)
                    sock.sendall(h.success(rid))
                    raw = frame(sock)
                    self.assertEqual(raw[5], 0x10)
                    rid = struct.unpack("!I", raw[8:12])[0]
                    if mode == "eof":
                        return
                    if mode == "truncated":
                        sock.sendall(h.harness.frame(rid, kind=0x10, flags=1, length=336) + b"\0")
                        return
                    if mode == "mismatch":
                        body = struct.pack("!IIIB3x", 1, 1, 100, 1) + raw[16:80] + raw[80:336]
                        sock.sendall(h.harness.frame(rid + 1, body, kind=0x10, flags=1))
                    # A timeout/mismatched response must close without another write.
                    self.assertEqual(sock.recv(1), b"")
                peer = h.Peer(handler)
                stack.callback(peer.close)
                c = h.Client(peer.port, 150)
                stack.callback(c.close)
                c.expect(r"mcm> ")
                self.expect(self.command(c, "login\ndemo_seller\ndemo123"), "LOGIN_OK")
                c.send("post\nbook\n\n1\n")
                c.expect(r"ERROR [^\n]*query the result\n")
                self.assertEqual(c.process.wait(timeout=3), 1)
                self.assertNotIn(b"POST_OK", c.history)

    def test_large_item_page_fragmented_through_real_cli(self):
        seller = self.client("demo_seller")
        for _ in range(10):
            self.command(seller, "post\n中文教材\n\n10")
        partial, release = threading.Event(), threading.Event()
        sizes = []
        def proxy(sock):
            with socket.create_connection(("127.0.0.1", self.server.port), timeout=3) as upstream:
                upstream.sendall(frame(sock))  # login
                sock.sendall(frame(upstream))
                request = frame(sock)
                upstream.sendall(request[:3]); partial.set()
                self.assertTrue(release.wait(3))
                for byte in request[3:]:
                    upstream.sendall(bytes([byte]))
                response = frame(upstream); sizes.append(len(response))
                for i in range(0, len(response), 7):
                    sock.sendall(response[i:i+7])
                self.assertEqual(sock.recv(1), b"")
        peer = h.Peer(proxy)
        self.stack.callback(peer.close)
        self.stack.callback(release.set)
        buyer = self.client("demo_buyer1", peer.port)
        buyer.send("items\n")
        self.assertTrue(partial.wait(2))
        other = self.client("demo_buyer2")
        self.expect(self.command(other, "items"), "count=10 next_after_id=0")
        release.set()
        buyer.expect("ITEMS_OK count=10 next_after_id=0")
        buyer.expect(r"mcm> ")
        self.assertEqual(sizes, [3384])
        for p in (seller, buyer, other):
            p.quit()


if __name__ == "__main__":
    unittest.main(verbosity=2)
