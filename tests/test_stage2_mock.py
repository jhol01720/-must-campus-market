#!/usr/bin/env python3
"""Simulator checks only; does not certify the production C business server."""
from pathlib import Path
import socket
import struct
import sys
import threading
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
from stage2_mock_server import MockServer, packet, recv_exact, text_wire


class MockChecks(unittest.TestCase):
    def setUp(self):
        self.server = MockServer()
        self.thread = threading.Thread(target=self.server.serve_forever, kwargs={'poll_interval': 0.01}, daemon=True)
        self.thread.start()
        self.sock = socket.create_connection(self.server.server_address, timeout=2)
        self.sock.settimeout(2)

    def tearDown(self):
        self.sock.close()
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=2)

    def send(self, kind, rid, payload, flags=0):
        self.sock.sendall(packet(kind, flags, rid, payload))
        header = recv_exact(self.sock, 16)
        self.assertIsNotNone(header)
        size = struct.unpack('!I', header[12:])[0]
        body = recv_exact(self.sock, size)
        self.assertIsNotNone(body)
        return header + body

    def login(self):
        response = self.send(1, 1, text_wire('demo_seller', 16) + text_wire('demo123', 32))
        self.assertEqual(response[5:8], b'\1\0\1')

    def code(self, response):
        self.assertEqual(response[5:8], b'\x7f\0\3')
        return struct.unpack('!H', response[16:18])[0]

    def post(self, rid):
        return self.send(16, rid, text_wire('显示器', 64) + bytes(256) + struct.pack('!I', 20000))

    def test_format_before_login_and_error_replay(self):
        self.assertEqual(self.code(self.send(17, 1, bytes(8))), 1001)
        response = self.send(17, 2, struct.pack('!IHBB', 0, 10, 0, 0))
        self.assertEqual(self.code(response), 1002)
        self.assertEqual(self.send(17, 2, struct.pack('!IHBB', 0, 10, 0, 0)), response)

    def test_post_replay_does_not_create_twice(self):
        self.login()
        response = self.post(2)
        self.assertEqual(self.post(2), response)
        self.assertEqual(len(self.server.market.items), 1)
        self.post(3)
        self.assertEqual(len(self.server.market.items), 2)

    def test_conflicting_id_closes(self):
        self.login()
        self.post(2)
        self.assertEqual(self.code(self.send(17, 2, struct.pack('!IHBB', 0, 10, 0, 0))), 1006)
        self.assertEqual(self.sock.recv(1), b'')

    def test_expired_id_is_not_executed(self):
        self.login()
        request = struct.pack('!IHBB', 0, 10, 0, 0)
        for rid in range(2, 35):
            self.send(17, rid, request)
        self.assertEqual(self.code(self.post(2)), 1007)
        self.assertFalse(self.server.market.items)

    def test_full_page_cache_keeps_old_snapshot(self):
        self.login()
        for rid in range(2, 13):
            self.post(rid)
        request = struct.pack('!IHBB', 0, 10, 0, 0)
        response = self.send(17, 13, request)
        self.assertEqual(len(response), 3384)
        self.assertEqual(struct.unpack('!IH', response[16:22]), (10, 10))
        self.server.market.items[1]['title'] = 'changed'
        self.assertEqual(self.send(17, 13, request), response)
        self.assertNotEqual(self.send(17, 14, request), response)
        last = self.send(17, 15, struct.pack('!IHBB', 10, 10, 0, 0))
        self.assertEqual(struct.unpack('!IH', last[16:22]), (0, 1))

    def test_exact_full_final_page_has_zero_cursor(self):
        self.login()
        for rid in range(2, 12):
            self.post(rid)
        response = self.send(17, 12, struct.pack('!IHBB', 0, 10, 0, 0))
        self.assertEqual(struct.unpack('!IH', response[16:22]), (0, 10))


if __name__ == '__main__':
    unittest.main(verbosity=2)
