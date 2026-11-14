#!/usr/bin/env python3
"""Exercise the real C CLI, with a real server and controlled TCP peers.

Python only drives stdin and faults; all login requests in these tests are
encoded/sent by mcm-client. No real user credentials or external hosts.
"""
import contextlib
import importlib.util
import os
import pty
from pathlib import Path
import re
import select
import signal
import socket
import struct
import subprocess
import sys
import threading
import termios
import time
import unittest

ROOT = Path(__file__).resolve().parents[1]
SERVER = Path(sys.argv.pop(1)).resolve()
CLIENT = Path(sys.argv.pop(1)).resolve()
# Reuse the existing child-server lifecycle/cleanup without running its tests.
spec = importlib.util.spec_from_file_location("server_harness", ROOT / "src/server/tests/test_network.py")
harness = importlib.util.module_from_spec(spec)
saved_argv = sys.argv[:]
sys.argv = [sys.argv[0], str(SERVER)]
try:
    spec.loader.exec_module(harness)
finally:
    sys.argv = saved_argv


class Client:
    def __init__(self, port, timeout=1500):
        self.process = subprocess.Popen([str(CLIENT), "127.0.0.1", str(port), str(timeout)],
                                        stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                        stderr=subprocess.STDOUT, bufsize=0)
        self.buffer = b""
        self.history = b""

    def send(self, text):
        self.process.stdin.write(text.encode())
        self.process.stdin.flush()

    def expect(self, pattern, timeout=5):
        deadline = time.monotonic() + timeout
        while True:
            match = re.search(pattern.encode(), self.buffer)
            if match:
                self.buffer = self.buffer[match.end():]
                return match.group().decode()
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise AssertionError(f"timeout waiting for {pattern!r}: {self.history!r}")
            ready, _, _ = select.select([self.process.stdout], [], [], remaining)
            if not ready:
                continue
            part = os.read(self.process.stdout.fileno(), 4096)
            if not part:
                raise AssertionError(f"EOF waiting for {pattern!r}: {self.history!r}")
            self.buffer += part
            self.history += part

    def login(self, name, password="demo123"):
        self.send(f"login\n{name}\n{password}\n")
        return self.expect(r"LOGIN_(?:OK|ERROR)[^\n]*\n")

    def quit(self):
        self.send("quit\n")
        self.expect("BYE")
        assert self.process.wait(timeout=3) == 0

    def close(self):
        try:
            if self.process.poll() is None:
                self.process.terminate()
            try:
                self.process.wait(timeout=3)
            except subprocess.TimeoutExpired:
                self.process.kill()
                self.process.wait(timeout=3)
                raise AssertionError("client did not stop on SIGTERM")
            tail = self.process.stdout.read()
            self.history += tail
            assert b"demo123" not in self.history and b"wrongpw" not in self.history
            assert b"AddressSanitizer" not in self.history and b"runtime error:" not in self.history
        finally:
            self.process.stdin.close()
            self.process.stdout.close()


class Peer:
    """One controlled loopback peer; propagate worker failures into the test."""
    def __init__(self, handler):
        self.listener = socket.socket()
        self.listener.bind(("127.0.0.1", 0))
        self.listener.listen(1)
        self.listener.settimeout(3)
        self.port = self.listener.getsockname()[1]
        self.handler = handler
        self.error = None
        self.thread = threading.Thread(target=self.run)
        self.thread.start()

    def run(self):
        try:
            with self.listener.accept()[0] as connection:
                connection.settimeout(3)
                self.handler(connection)
        except BaseException as error:
            self.error = error
        finally:
            self.listener.close()

    def close(self):
        self.thread.join(timeout=4)
        if self.thread.is_alive():
            self.listener.close()
            raise AssertionError("peer did not stop")
        if self.error:
            raise self.error


def request(connection):
    head = harness.exact(connection, 16)
    magic, version, kind, flags, rid, length = struct.unpack("!4sBBHII", head)
    assert (magic, version, kind, flags, length) == (b"MCM1", 1, 1, 0, 48)
    return rid, head + harness.exact(connection, length)


def success(rid):
    return harness.frame(rid, struct.pack("!II", 1001, 1), flags=1)


class StageOneTests(unittest.TestCase):
    def setUp(self):
        self.stack = contextlib.ExitStack()
        self.addCleanup(self.stack.close)
        self.server = self.stack.enter_context(harness.Server())

    def client(self, port=None, timeout=1500):
        client = Client(self.server.port if port is None else port, timeout)
        self.stack.callback(client.close)
        client.expect("CONNECTED")
        return client

    def peer(self, handler):
        peer = Peer(handler)
        self.stack.callback(peer.close)
        return peer

    def test_three_real_c_clients_and_duplicate(self):
        seller, buyer1, buyer2 = [self.client() for _ in range(3)]
        for client, name, uid in [(seller, "demo_seller", 1), (buyer1, "demo_buyer1", 2),
                                  (buyer2, "demo_buyer2", 3)]:
            line = client.login(name)
            self.assertIn("LOGIN_OK", line)
            self.assertIn(f"user_id={uid} ", line)
            client.send("status\n")
            self.assertIn(f"user_id={uid}", client.expect(r"STATUS authenticated=1[^\n]*\n"))
        duplicate = self.client()
        self.assertIn("code=1003", duplicate.login("demo_seller"))
        for client in (seller, buyer1, buyer2, duplicate):
            client.quit()

    def test_wrong_password_retry_already_authenticated(self):
        client = self.client()
        self.assertIn("code=1004", client.login("demo_seller", "wrongpw"))
        client.send("status\n")
        client.expect("STATUS authenticated=0")
        self.assertIn("request_id=2", client.login("demo_seller"))
        self.assertIn("code=1005", client.login("demo_buyer1"))
        client.send("status\n")
        client.expect(r"STATUS authenticated=1[^\n]*user_id=1\n")
        client.quit()

    def test_disconnect_then_relogin(self):
        first = self.client()
        old = first.login("demo_seller")
        old_id = int(re.search(r"session_id=(\d+)", old).group(1))
        first.quit()
        second = self.client()
        for _ in range(50):
            line = second.login("demo_seller")
            if "LOGIN_OK" in line:
                break
            self.assertIn("code=1003", line)
            time.sleep(.01)
        else:
            self.fail("disconnected account remained online")
        self.assertGreater(int(re.search(r"session_id=(\d+)", line).group(1)), old_id)
        second.quit()

    def test_local_validation_does_not_send_or_advance_id(self):
        client = self.client()
        client.send("login\n\ndemo123\n")
        client.expect("INPUT_ERROR invalid login fields")
        client.send("login\n" + "a" * 40 + "\n")
        client.expect("INPUT_ERROR student_id too long")
        client.send("login\ndemo_seller\n" + "b" * 80 + "\n")
        client.expect("INPUT_ERROR password too long")
        self.assertIn("request_id=1", client.login("demo_seller"))
        client.quit()

    def test_max_length_crlf_and_terminal_password_echo(self):
        client = self.client()
        client.send("login\r\n" + "a" * 15 + "\r\n" + "b" * 31 + "\r\n")
        client.expect(r"LOGIN_ERROR code=1004[^\n]*request_id=1\n")
        client.quit()
        master, slave = pty.openpty()
        terminal = Client.__new__(Client)
        terminal.buffer = terminal.history = b""
        terminal.process = subprocess.Popen([str(CLIENT), "127.0.0.1", str(self.server.port)],
                                            stdin=slave, stdout=subprocess.PIPE,
                                            stderr=subprocess.STDOUT, bufsize=0)
        try:
            terminal.expect("CONNECTED")
            os.write(master, b"login\ndemo_seller\n")
            terminal.expect("password: ")
            deadline = time.monotonic() + 1
            while termios.tcgetattr(slave)[3] & termios.ECHO:
                self.assertLess(time.monotonic(), deadline)
                time.sleep(.001)
            while select.select([master], [], [], 0)[0]:
                os.read(master, 4096)  # discard preceding command/account echo
            os.write(master, b"demo123\n")
            terminal.expect("LOGIN_OK")
            self.assertTrue(termios.tcgetattr(slave)[3] & termios.ECHO)
            echo = b""
            while select.select([master], [], [], 0)[0]:
                echo += os.read(master, 4096)
            self.assertNotIn(b"demo123", echo)
            # SIGINT during another password prompt must restore terminal echo.
            os.write(master, b"login\ndemo_seller\n")
            terminal.expect("password: ")
            deadline = time.monotonic() + 1
            while termios.tcgetattr(slave)[3] & termios.ECHO:
                self.assertLess(time.monotonic(), deadline)
                time.sleep(.001)
            terminal.process.send_signal(signal.SIGINT)
            terminal.expect("BYE")
            self.assertEqual(terminal.process.wait(timeout=2), 0)
            self.assertTrue(termios.tcgetattr(slave)[3] & termios.ECHO)
            self.assertNotIn(b"demo123", terminal.history)
        finally:
            if terminal.process.poll() is None:
                terminal.process.kill()
            terminal.process.wait(timeout=2)
            terminal.process.stdout.close()
            os.close(master); os.close(slave)

    def test_slow_fragmented_c_request_does_not_block_other_client(self):
        partial = threading.Event()
        release = threading.Event()
        def proxy(connection):
            with socket.create_connection(("127.0.0.1", self.server.port), timeout=3) as upstream:
                _, raw = request(connection)
                upstream.sendall(raw[:3])
                partial.set()
                if not release.wait(3):
                    raise AssertionError("test did not release slow request")
                for byte in raw[3:]:
                    upstream.sendall(bytes([byte]))
                response = harness.receive(upstream)
                for byte in response:
                    connection.sendall(bytes([byte]))
                    time.sleep(.001)
                # Hold the connection until the client quits.
                self.assertEqual(connection.recv(1), b"")
        peer = self.peer(proxy)
        self.stack.callback(release.set)
        slow = self.client(peer.port)
        slow.send("login\ndemo_seller\ndemo123\n")
        self.assertTrue(partial.wait(2))
        other = self.client()
        self.assertIn("LOGIN_OK", other.login("demo_buyer1"))
        release.set()
        slow.expect("LOGIN_OK")
        slow.quit(); other.quit()

    def test_timeout(self):
        def silent(connection):
            request(connection)
            self.assertEqual(connection.recv(1), b"")
        peer = self.peer(silent)
        client = self.client(peer.port, 150)
        client.send("login\ndemo_seller\ndemo123\n")
        client.expect("ERROR timeout")
        self.assertEqual(client.process.wait(timeout=2), 1)

    def test_idle_server_disconnect(self):
        client = self.client()
        self.assertIn("LOGIN_OK", client.login("demo_seller"))
        self.server.stop_child()
        client.expect("ERROR disconnected")
        self.assertEqual(client.process.wait(timeout=2), 1)

    def test_truncated_response(self):
        def truncated(connection):
            rid, _ = request(connection)
            connection.sendall(success(rid)[:19])
        peer = self.peer(truncated)
        client = self.client(peer.port)
        client.send("login\ndemo_seller\ndemo123\n")
        client.expect("ERROR truncated frame")
        self.assertEqual(client.process.wait(timeout=2), 1)

    def test_rejects_mismatched_or_invalid_responses(self):
        cases = {
            "request_id": lambda rid: success(rid + 1),
            "zero_identity": lambda rid: harness.frame(rid, bytes(8), flags=1),
            "original_type": lambda rid: harness.frame(rid, struct.pack("!HBB", 1004, 0x42, 0), kind=127, flags=3),
            "wrong_direction": lambda rid: harness.frame(rid, struct.pack("!II", 1001, 1), flags=0),
            "oversized": lambda rid: harness.frame(rid, flags=1, length=4097),
            "unknown_type": lambda rid: harness.frame(rid, kind=0x42, flags=1),
            "bad_error_text": lambda rid: harness.frame(rid, struct.pack("!HBB", 1004, 1, 1) + b"\0", kind=127, flags=3),
        }
        for name, reply in cases.items():
            with self.subTest(name=name):
                def invalid(connection, reply=reply):
                    rid, _ = request(connection)
                    connection.sendall(reply(rid))
                peer = self.peer(invalid)
                client = self.client(peer.port)
                client.send("login\ndemo_seller\ndemo123\n")
                client.expect("ERROR protocol error")
                self.assertEqual(client.process.wait(timeout=2), 1)

    def test_cli_validation_and_stdin_eof(self):
        for args in [("127.0.0.1", "0"), ("127.0.0.1", "65536"),
                     ("127.0.0.1", "24020", "0"), ("127.0.0.1", "24020", "60001"),
                     ("127.0.0.1", "-1"), ("invalid-ip",)]:
            result = subprocess.run([str(CLIENT), *args], input=b"", capture_output=True, timeout=2)
            self.assertNotEqual(result.returncode, 0)
        result = subprocess.run([str(CLIENT), "--help"], capture_output=True, timeout=2)
        self.assertEqual(result.returncode, 0)
        result = subprocess.run([str(CLIENT), "127.0.0.1", str(self.server.port)],
                                input=b"", capture_output=True, timeout=2)
        self.assertEqual(result.returncode, 0)
        self.assertIn(b"BYE", result.stdout)


if __name__ == "__main__":
    unittest.main(verbosity=2)
