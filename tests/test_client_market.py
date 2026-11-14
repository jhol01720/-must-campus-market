#!/usr/bin/env python3
"""Real C facade over TCP; mock flow and adversarial responses stay separate."""
from contextlib import contextmanager
import json
from pathlib import Path
import socket
import struct
import subprocess
import sys
import threading
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
from stage2_mock_server import MockServer, packet, recv_exact, error

PROBE, CLIENT = map(lambda x: str(Path(x).resolve()), sys.argv[1:3])
vectors = {v['id']: bytes.fromhex(v['hex']) for v in json.loads((ROOT / 'tests/fixtures/stage2/vectors.json').read_text())['vectors']}
passed = 0


def run(args, stdin=None):
    result = subprocess.run(args, input=stdin, text=True, capture_output=True, timeout=20)
    assert result.returncode == 0, (args, result.returncode, result.stdout, result.stderr)
    assert 'AddressSanitizer' not in result.stderr and 'runtime error:' not in result.stderr, result.stderr
    return result.stdout


@contextmanager
def simulator():
    with MockServer() as server:
        thread = threading.Thread(target=server.serve_forever, kwargs={'poll_interval': 0.01}, daemon=True)
        thread.start()
        try:
            yield server.server_address[1]
        finally:
            server.shutdown()
            thread.join(timeout=2)


def frame(name, rid=1):
    data = bytearray(vectors[name])
    data[8:12] = struct.pack('!I', rid)
    return bytes(data)


def changed(data, offset, raw):
    data = bytearray(data)
    data[offset:offset + len(raw)] = raw
    return bytes(data)


def check(name, op, response, expected=0, code=0, next_id=1, mode='normal'):
    global passed
    failures = []
    with socket.socket() as listener:
        listener.bind(('127.0.0.1', 0))
        listener.listen()
        listener.settimeout(3)
        def serve():
            try:
                conn, _ = listener.accept()
                with conn:
                    conn.settimeout(3)
                    if mode == 'no-send':
                        assert conn.recv(1) == b''
                        return
                    header = recv_exact(conn, 16)
                    assert header is not None
                    magic, version, kind, flags, rid, size = struct.unpack('!IBBHII', header)
                    assert (magic, version, flags, rid) == (0x4d434d31, 1, 0, next_id)
                    payload = recv_exact(conn, size)
                    assert payload is not None
                    expected_kind = {'post': 16, 'offer': 32, 'accept': 33, 'reject': 34, 'confirm': 35}.get(op,
                                    36 if op.startswith('offers') else 37 if op.startswith('trades') else 17)
                    assert kind == expected_kind
                    if mode == 'timeout':
                        time.sleep(0.3)
                        return
                    if mode == 'fragment':
                        # Splits header, UTF-8 and records; includes maximum page.
                        for offset in range(0, len(response), 37):
                            conn.sendall(response[offset:offset + 37])
                    elif mode == 'drip':
                        for byte in response:
                            conn.sendall(bytes([byte])); time.sleep(0.04)
                    else:
                        conn.sendall(response)
            except (BrokenPipeError, ConnectionResetError):
                if mode != 'drip':
                    failures.append('unexpected reset')
            except Exception as exc:
                failures.append(repr(exc))
        thread = threading.Thread(target=serve, daemon=True)
        thread.start()
        run([PROBE, 'call', str(listener.getsockname()[1]), op, str(expected), str(code), str(next_id)])
        thread.join(timeout=4)
        assert not thread.is_alive() and not failures, (name, failures)
    passed += 1


with simulator() as port:
    print(run([PROBE, 'flow', str(port)]).strip())
passed += 1
with simulator() as port:
    output = run([CLIENT, '127.0.0.1', str(port)], 'login\ndemo_seller\ndemo123\nstatus\nquit\n')
    assert 'LOGIN_OK' in output and 'authenticated=1' in output and 'BYE' in output
passed += 1

for op, vector in [('post', 'post_item_success'), ('items', 'list_items_success'),
                   ('offer', 'make_offer_success'), ('accept', 'accept_offer_success'),
                   ('reject', 'reject_offer_success'), ('confirm', 'confirm_trade_success'),
                   ('offers', 'list_offers_success'), ('trades', 'list_trades_success')]:
    check('success ' + op, op, frame(vector))
check('fragmented maximum page', 'items', frame('list_items_full_page'), mode='fragment')
check('empty page', 'items', frame('list_items_empty_page'))
check('last request ID', 'items', frame('list_items_empty_page', 0xffffffff), next_id=0xffffffff)
check('ID exhausted', 'items', b'', -5, next_id=0, mode='no-send')
check('invalid local limit', 'items-invalid', b'', -1, mode='no-send')
for code in [1001, 1002, 1007, 2001, 2002, 2003, 2004, 2005, 2006, 9999, 1006, 9001, 9002]:
    check(f'business/closing error {code}', 'items', error(17, 1, code), 1, code)
valid = frame('list_items_success')
for name, data in [
    ('request ID', changed(valid, 8, struct.pack('!I', 2))),
    ('response type', changed(valid, 5, b'\x10')),
    ('request direction', changed(valid, 6, b'\0\0')),
    ('invalid flags', changed(valid, 6, b'\0\2')),
    ('bad magic', changed(valid, 0, b'BAD!')),
    ('bad version', changed(valid, 4, b'\2')),
    ('oversized payload', changed(valid[:16], 12, struct.pack('!I', 4097))),
    ('zero ID', changed(valid, 8, b'\0' * 4)),
    ('wrong error original', error(16, 1, 2001)),
    ('error has success flag', changed(error(17, 1, 2001), 6, b'\0\1')),
    ('unknown error', changed(error(17, 1, 2001), 16, b'\x08\x00')),
    ('bad record reserved', changed(valid, 16 + 8 + 13, b'\1')),
    ('bad page cursor', changed(valid, 16, struct.pack('!I', 99))),
]:
    check(name, 'items', data, -3)
check('empty response', 'items', b'', -2)
check('truncated header', 'items', valid[:10], -2)
check('truncated payload', 'items', valid[:-1], -2)
check('timeout', 'items', b'', -2, mode='timeout')
check('absolute deadline under drips', 'items', valid, -2, mode='drip')
check('count above requested limit', 'items-limit', frame('list_items_full_page'), -3)
check('record not after cursor', 'items-after', valid, -3)
check('record fails state filter', 'items-filter', valid, -3)
check('continuation below request limit', 'items', changed(valid, 16, struct.pack('!I', 1)), -3)
check('post wrong seller', 'post', changed(frame('post_item_success'), 16 + 4, struct.pack('!I', 2)), -3)
check('post wrong price', 'post', changed(frame('post_item_success'), 16 + 8, struct.pack('!I', 9)), -3)
check('offer wrong item', 'offer', changed(frame('make_offer_success'), 16 + 4, struct.pack('!I', 2)), -3)
check('offer wrong buyer', 'offer', changed(frame('make_offer_success'), 16 + 8, struct.pack('!I', 3)), -3)
check('accept wrong offer', 'accept', changed(frame('accept_offer_success'), 16 + 8, struct.pack('!I', 2)), -3)
check('reject wrong state', 'reject', packet(34, 1, 1, vectors['make_offer_success'][16:]), -3)
check('confirm missing my bit', 'confirm', packet(35, 1, 1, vectors['accept_offer_success'][16:]), -3)
check('offers wrong item', 'offers', changed(frame('list_offers_success'), 16 + 8 + 4, struct.pack('!I', 2)), -3)
check('offers wrong buyer', 'offers-sent', changed(frame('list_offers_success'), 16 + 8 + 8, struct.pack('!I', 3)), -3)
check('trade role filter', 'trades-buyer', frame('list_trades_success'), -3)
check('trade unrelated', 'trades', changed(frame('list_trades_success'), 16 + 8 + 12, struct.pack('!I', 3)), -3)
print(f'client API/mock checks: {passed}/{passed} passed; A stage-2 CLI implementation is separate')
