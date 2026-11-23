#!/usr/bin/env python3
"""B's black-box TCP tests; works with the test substitute or A-linked server.

Python struct is an independent wire oracle, not the project's C client.
Each case launches and terminates only its own child process.
"""
import contextlib
import json
import pathlib
import select
import socket
import struct
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parents[3]
BINARY = pathlib.Path(sys.argv.pop(1)).resolve()
VECTORS = {v["id"]: bytes.fromhex(v["hex"]) for v in json.loads(
    (ROOT / "tests/fixtures/login/vectors.json").read_text())["vectors"]}


def frame(rid=1, payload=b"", kind=1, flags=0, version=1, magic=b"MCM1", length=None):
    return struct.pack("!4sBBHII", magic, version, kind, flags, rid,
                       len(payload) if length is None else length) + payload


def login(rid=1, name="user1", password="test123"):
    return frame(rid, struct.pack("!16s32s", name.encode(), password.encode()))


def exact(sock, size):
    data = bytearray()
    while len(data) < size:
        part = sock.recv(size - len(data))
        if not part:
            raise AssertionError(f"EOF: wanted {size}, received {len(data)}")
        data.extend(part)
    return bytes(data)


def receive(sock):
    head = exact(sock, 16)
    magic, version, kind, flags, rid, length = struct.unpack("!4sBBHII", head)
    assert magic == b"MCM1" and version == 1 and rid != 0 and length <= 4096
    body = exact(sock, length)
    if kind == 1:
        assert flags == 1 and length == 8
        sid, uid = struct.unpack("!II", body)
        assert sid and uid
    else:
        assert kind == 127 and flags == 3 and length >= 4
        assert length == 4 + body[3] and all(32 <= c <= 126 for c in body[4:])
    return head + body


def status(raw):
    return 0 if raw[5] == 1 else struct.unpack("!H", raw[16:18])[0]


class Server:
    def __enter__(self):
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 0))
            self.port = probe.getsockname()[1]
        self.directory = tempfile.TemporaryDirectory(prefix="mcm-server-test-")
        self.log = tempfile.TemporaryFile()
        self.process = None
        self.sockets = []
        try:
            self.process = subprocess.Popen([str(BINARY), str(self.port)],
                                            stdout=self.log, stderr=self.log, cwd=self.directory.name)
            deadline = time.monotonic() + 4
            while time.monotonic() < deadline:
                if self.process.poll() is not None:
                    self.log.seek(0)
                    raise AssertionError(self.log.read().decode())
                try:
                    probe = socket.create_connection(("127.0.0.1", self.port), timeout=.1)
                    probe.close()
                    return self
                except OSError:
                    time.sleep(.01)
            raise AssertionError("Server startup timed out")
        except BaseException:
            # __exit__ is not called when __enter__ raises.
            try:
                self.stop_child()
            finally:
                self.log.close()
                self.directory.cleanup()
            raise

    def stop_child(self):
        if self.process is None:
            return True
        if self.process.poll() is None:
            self.process.terminate()
        try:
            self.process.wait(timeout=3)
        except subprocess.TimeoutExpired:
            self.process.kill()
            self.process.wait(timeout=3)
            return False
        return True

    def connect(self, receive_buffer=None):
        sock = socket.socket()
        self.sockets.append(sock)
        sock.settimeout(3)
        if receive_buffer:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, receive_buffer)
        sock.connect(("127.0.0.1", self.port))
        return sock

    def __exit__(self, *args):
        for sock in self.sockets:
            sock.close()
        try:
            graceful = self.stop_child()
        finally:
            self.log.seek(0)
            output = self.log.read().decode(errors="replace")
            self.log.close()
            self.directory.cleanup()
        assert graceful, "Server ignored SIGTERM"
        assert self.process.returncode == 0, output
        assert "test123" not in output and "wrongpw" not in output


class HarnessTests(unittest.TestCase):
    def test_startup_timeout_reaps_unresponsive_child(self):
        server = Server()
        process = mock.Mock()
        process.poll.return_value = None
        process.wait.side_effect = [subprocess.TimeoutExpired("server", 3), 0]
        with mock.patch.object(socket, "socket"), \
                mock.patch.object(subprocess, "Popen", return_value=process), \
                mock.patch.object(time, "monotonic", side_effect=[0, 5]):
            with self.assertRaisesRegex(AssertionError, "startup timed out"):
                server.__enter__()
        process.terminate.assert_called_once()
        process.kill.assert_called_once()
        self.assertEqual(process.wait.call_count, 2)
        self.assertTrue(server.log.closed)

    def test_startup_exit_closes_log(self):
        server = Server()
        process = mock.Mock()
        process.poll.return_value = 1
        with mock.patch.object(socket, "socket"), \
                mock.patch.object(subprocess, "Popen", return_value=process):
            with self.assertRaises(AssertionError):
                server.__enter__()
        process.wait.assert_called_once()
        self.assertTrue(server.log.closed)

    def test_missing_executable_closes_log(self):
        server = Server()
        with mock.patch.object(socket, "socket"), \
                mock.patch.object(subprocess, "Popen", side_effect=FileNotFoundError):
            with self.assertRaises(FileNotFoundError):
                server.__enter__()
        self.assertTrue(server.log.closed)


class NetworkTests(unittest.TestCase):
    def setUp(self):
        self.stack = contextlib.ExitStack()
        self.addCleanup(self.stack.close)
        self.server = self.stack.enter_context(Server())

    def exchange(self, sock, request, expected):
        sock.sendall(request)
        raw = receive(sock)
        self.assertEqual(status(raw), expected)
        self.assertEqual(raw[8:12], request[8:12])
        if expected:
            self.assertEqual(raw[18], request[5])
        return raw

    def test_golden_success_replay_and_already_authenticated(self):
        sock = self.server.connect()
        # Keep the original response vector: only the demo credentials changed.
        raw = self.exchange(sock, login(42), 0)
        self.assertEqual(raw, VECTORS["login_success"])
        self.assertEqual(self.exchange(sock, login(42), 0), raw)
        self.exchange(sock, login(43, name="user2"), 1005)
        # Format checks precede existing authentication.
        self.exchange(sock, frame(44, b"bad"), 1001)

    def test_wrong_password_unknown_user_and_retry(self):
        sock = self.server.connect()
        self.assertEqual(self.exchange(sock, login(42, password="wrongpw"), 1004),
                         VECTORS["login_invalid_credentials"])
        self.exchange(sock, login(43, name="unknown"), 1004)
        self.exchange(sock, login(44, password="demo123"), 1004)
        self.exchange(sock, login(45, name="demo_seller", password="demo123"), 1004)
        self.exchange(sock, login(46), 0)

    def test_duplicate_checks_credentials_and_caches_failure(self):
        a, b = self.server.connect(), self.server.connect()
        self.exchange(a, login(), 0)
        self.exchange(b, login(password="wrongpw"), 1004)
        raw = self.exchange(b, login(42), 1003)
        self.assertEqual(raw, VECTORS["login_duplicate"])
        a.close()
        self.assertEqual(self.exchange(b, login(42), 1003), raw)
        self.relogin(b, 43)

    def relogin(self, sock, first=1):
        for rid in range(first, first + 100):
            sock.sendall(login(rid))
            raw = receive(sock)
            self.assertEqual(struct.unpack("!I", raw[8:12])[0], rid)
            if status(raw) == 0:
                return raw
            self.assertEqual(status(raw), 1003)
            time.sleep(.01)
        self.fail("Old connection was not cleaned up")

    def test_three_accounts(self):
        for uid, name in enumerate(("user1", "user2", "user3"), 1):
            raw = self.exchange(self.server.connect(), login(name=name), 0)
            self.assertEqual(struct.unpack("!II", raw[16:]), (1000 + uid, uid))

    def test_disconnect_and_reset_relogin(self):
        for reset in (False, True):
            a = self.server.connect()
            raw = self.relogin(a)
            sid = struct.unpack("!I", raw[16:20])[0]
            if reset:
                a.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("ii", 1, 0))
            a.close()
            b = self.server.connect()
            raw = self.relogin(b)
            self.assertGreater(struct.unpack("!I", raw[16:20])[0], sid)
            b.close()

    def test_conflict_closes_and_releases(self):
        a = self.server.connect()
        self.exchange(a, login(), 0)
        self.exchange(a, login(password="wrongpw"), 1006)
        self.assertEqual(a.recv(1), b"")
        self.relogin(self.server.connect())

    def test_cache_fifo_stale_and_no_reorder(self):
        sock = self.server.connect()
        original = self.exchange(sock, login(), 0)
        for rid in range(2, 33):
            self.exchange(sock, login(rid), 1005)
        self.assertEqual(self.exchange(sock, login(), 0), original)
        self.exchange(sock, login(33), 1005)
        self.exchange(sock, login(), 1007)  # Replay did not refresh FIFO order.
        self.exchange(sock, login(2), 1005)  # Stale did not evict another entry.
        self.exchange(sock, login(34), 1005)
        self.exchange(sock, login(2), 1007)

    def test_first_arbitrary_id_and_no_wrap(self):
        sock = self.server.connect()
        raw = self.exchange(sock, login(0xFFFFFFFF), 0)
        self.assertEqual(self.exchange(sock, login(0xFFFFFFFF), 0), raw)
        self.exchange(sock, login(1), 1007)

    def test_all_login_split_points(self):
        sock = self.server.connect()
        for split in range(1, 64):
            request = login(split, password="wrongpw")
            sock.sendall(request[:split])
            self.assertFalse(select.select([sock], [], [], .002)[0])
            sock.sendall(request[split:])
            self.assertEqual(status(receive(sock)), 1004)

    def test_byte_fragments_and_slow_sender(self):
        slow = self.server.connect()
        request = login()
        slow.sendall(request[:1])
        start = time.monotonic()
        self.exchange(self.server.connect(), login(name="user2"), 0)
        self.assertLess(time.monotonic() - start, 1)
        for byte in request[1:]:
            slow.sendall(bytes([byte]))
            time.sleep(.001)
        self.assertEqual(status(receive(slow)), 0)

    def test_coalesced_and_trailing_fragment(self):
        sock = self.server.connect()
        last = login(4)
        sock.sendall(login(1, password="wrongpw") + login(2) + login(3) + last[:9])
        self.assertEqual([status(receive(sock)) for _ in range(3)], [1004, 0, 1005])
        self.assertFalse(select.select([sock], [], [], .02)[0])
        sock.sendall(last[9:])
        self.assertEqual(status(receive(sock)), 1005)

    def test_bad_padding_and_fields(self):
        sock = self.server.connect()
        self.assertEqual(self.exchange(sock, VECTORS["login_bad_padding"], 1001),
                         VECTORS["login_invalid_message"])
        good = login()[16:]
        invalid = [b"", good[:-1], good + b"x", b"a" * 16 + good[16:],
                   b"\0" * 16 + good[16:], b"@" + good[1:],
                   good[:16] + b"\0" * 32, good[:16] + b"p" * 32,
                   good[:16] + b" " + good[17:], good[:16] + b"\xff" + good[17:]]
        for rid, payload in enumerate(invalid, 43):
            self.exchange(sock, frame(rid, payload), 1001)
        self.exchange(sock, login(100), 0)

    def test_flags_types_and_max_payload(self):
        sock = self.server.connect()
        for rid, flags in enumerate((1, 2, 3, 4, 0x8000, 0xFFFF), 1):
            self.exchange(sock, frame(rid, login()[16:], flags=flags), 1001)
        self.exchange(sock, frame(7, kind=127), 1001)
        self.exchange(sock, frame(8, b"x" * 4096, kind=254), 1001)
        self.exchange(sock, login(9), 0)

    def test_header_errors_priority_and_close(self):
        for request, code in ((frame(magic=b"BAD!", version=2), None),
                              (frame(rid=0, version=2), None),
                              (frame(version=2, length=0xFFFFFFFF), 9002),
                              (frame(length=4097), 9001)):
            sock = self.server.connect()
            sock.sendall(request)
            if code is not None:
                self.assertEqual(status(receive(sock)), code)
            self.assertEqual(sock.recv(1), b"")

    def test_truncated_frames_no_session(self):
        for end in (1, 15, 16, 17, 63):
            sock = self.server.connect()
            sock.sendall(login()[:end])
            sock.shutdown(socket.SHUT_WR)
            self.assertEqual(sock.recv(1), b"")
        self.exchange(self.server.connect(), login(), 0)

    def test_complete_login_write_half_close(self):
        sock = self.server.connect()
        sock.sendall(login(42))
        sock.shutdown(socket.SHUT_WR)
        self.assertEqual(receive(sock), VECTORS["login_success"])
        self.assertEqual(sock.recv(1), b"")
        raw = self.relogin(self.server.connect())
        self.assertGreater(struct.unpack("!I", raw[16:20])[0], 1001)

    def test_pipeline_write_half_close_drains_responses(self):
        sock = self.server.connect()
        sock.sendall(login(1, password="wrongpw") + login(2) + login(2) + login(3))
        sock.shutdown(socket.SHUT_WR)
        responses = [receive(sock) for _ in range(4)]
        self.assertEqual([status(raw) for raw in responses], [1004, 0, 0, 1005])
        self.assertEqual(responses[1], responses[2])
        self.assertEqual(sock.recv(1), b"")
        self.relogin(self.server.connect())

    def test_pipeline_queue_resumes_in_order(self):
        sock = self.server.connect()
        count = 5000
        sock.sendall(b"".join(frame(rid, kind=254) for rid in range(1, count + 1)))
        for rid in range(1, count + 1):
            raw = receive(sock)
            self.assertEqual(status(raw), 1001)
            self.assertEqual(struct.unpack("!I", raw[8:12])[0], rid)

    def test_slow_reader_does_not_block_others(self):
        slow = self.server.connect(receive_buffer=1024)
        slow.setsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF, 4096)
        slow.setblocking(False)
        stop = threading.Event()
        started = threading.Event()
        stats = {"bytes": 0, "blocked": 0}

        def flood():
            chunk = frame(kind=254) * 4096
            offset = 0
            started.set()
            while not stop.is_set():
                try:
                    size = slow.send(chunk[offset:])
                    stats["bytes"] += size
                    offset = (offset + size) % len(chunk)
                except BlockingIOError:
                    stats["blocked"] += 1
                    select.select([], [slow], [], .01)

        worker = threading.Thread(target=flood)
        worker.start()
        try:
            self.assertTrue(started.wait(1))
            time.sleep(.5)
            start = time.monotonic()
            self.exchange(self.server.connect(), login(name="user3"), 0)
            latency = time.monotonic() - start
            self.assertLess(latency, 1)
        finally:
            stop.set()
            worker.join(timeout=2)
        self.assertFalse(worker.is_alive())
        self.assertGreater(stats["bytes"], 16 * 1000)
        self.assertGreater(stats["blocked"], 0)
        slow.settimeout(3)
        for _ in range(1000):
            self.assertEqual(status(receive(slow)), 1001)
        print(f"slow-reader: sent={stats['bytes']} bytes, send-would-block={stats['blocked']}, "
              f"other-login={latency * 1000:.2f}ms", flush=True)

    def test_twenty_connections_one_winner(self):
        sockets = [self.server.connect() for _ in range(20)]
        for sock in sockets:
            sock.sendall(login())
        codes = [status(receive(sock)) for sock in sockets]
        self.assertEqual(codes.count(0), 1)
        self.assertEqual(codes.count(1003), 19)

    def test_connection_limit_preserves_existing_clients(self):
        first = self.server.connect()
        for _ in range(127):
            self.server.connect()
        # Ensure readiness probe EOF was processed before the capacity assertion.
        self.exchange(first, login(), 0)
        excess = self.server.connect()
        self.assertEqual(excess.recv(1), b"")
        self.exchange(first, login(), 0)

    def test_port_validation(self):
        for arg in ("0", "65536", "-1", "abc", "24020x", "", " 24020", "9" * 30):
            result = subprocess.run([str(BINARY), arg], capture_output=True, timeout=2)
            self.assertNotEqual(result.returncode, 0)
        result = subprocess.run([str(BINARY), "--help"], capture_output=True, timeout=2)
        self.assertEqual(result.returncode, 0)
        self.assertIn(b"24020", result.stdout)


if __name__ == "__main__":
    unittest.main(verbosity=2)
