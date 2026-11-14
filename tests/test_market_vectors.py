#!/usr/bin/env python3
"""Golden bytes and independent invalid/edge payloads against compiled C codecs."""
import json
from pathlib import Path
import struct
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
fixture = json.loads((ROOT / 'tests/fixtures/stage2/vectors.json').read_text())
cases = []
by_id = {}
for v in fixture['vectors']:
    wire = bytes.fromhex(v['hex'])
    magic, version, kind, flags, rid, size = struct.unpack('!IBBHII', wire[:16])
    e = v['expected']
    assert (magic, version, kind, flags, rid, size) == (0x4d434d31, 1, e['message_type'], e['flags'], e['request_id'], e['payload_length'])
    assert len(wire) == 16 + size
    cases.append((v['id'], kind, flags, wire[16:], e['valid_payload']))
    by_id[v['id']] = (kind, flags, wire[16:])


def add(name, kind, flags, payload, valid=False):
    cases.append((name, kind, flags, bytes(payload), valid))


def mutate(base, offset, raw, name, valid=False):
    kind, flags, original = by_id[base]
    data = bytearray(original)
    data[offset:offset + len(raw)] = raw
    add(name, kind, flags, data, valid)


for name, (kind, flags, payload) in list(by_id.items()):
    if next(v for v in fixture['vectors'] if v['id'] == name)['expected']['valid_payload']:
        for size in {0, 1, max(0, len(payload) - 1)}:
            add(name + f'-short-{size}', kind, flags, payload[:size])
        add(name + '-trailing', kind, flags, payload + b'\0')

for raw in (b'', b' ', '\u3000'.encode(), b' \xe3\x80\x80', b'\xc0\xaf', b'\xed\xa0\x80', b'\xf4\x90\x80\x80',
            b'\xf0\x80\x80\x80', b'\x80', b'\xe4\xb8', b'a\x7f', b'a\xc2\x80', b'a\n', b'a\t'):
    mutate('post_item_request', 0, raw.ljust(64, b'\0'), 'invalid UTF8/title ' + raw.hex())
for raw in (b'x' * 63, '中'.encode() * 21, '\U0001f4da'.encode() * 15 + b'abc'):
    mutate('post_item_request', 0, raw.ljust(64, b'\0'), 'max title ' + raw.hex(), True)
mutate('post_item_request', 0, b'x' * 64, 'unterminated title')
mutate('post_item_request', 0, b'x\0y'.ljust(64, b'\0'), 'nonzero title padding')
mutate('post_item_request', 64, b'x' * 255 + b'\0', 'max description', True)
mutate('post_item_request', 64, b'\0' * 256, 'empty description', True)
mutate('post_item_request', 64, b'x' * 256, 'unterminated description')
for price in (0, 10000000, 0xffffffff, 1, 9999999):
    mutate('post_item_request', 320, struct.pack('!I', price), f'price {price}', 1 <= price <= 9999999)
for base, reserved in [('post_item_success', 13), ('make_offer_success', 21), ('accept_offer_success', 27),
                       ('list_items_request', 7), ('list_items_success', 6)]:
    mutate(base, reserved, b'\1', base + ' reserved')
for base, offset in [('post_item_success', 0), ('post_item_success', 4), ('make_offer_request', 0),
                     ('accept_offer_request', 0), ('confirm_trade_request', 0), ('make_offer_success', 0),
                     ('make_offer_success', 4), ('make_offer_success', 8), ('accept_offer_success', 0),
                     ('accept_offer_success', 4), ('accept_offer_success', 8), ('accept_offer_success', 12)]:
    mutate(base, offset, b'\0' * 4, base + f' zero ID {offset}')
for limit in (0, 11, 65535):
    mutate('list_items_request', 4, struct.pack('!H', limit), f'limit {limit}')
    mutate('list_offers_request', 6, struct.pack('!H', limit), f'offer limit {limit}')
    mutate('list_trades_request', 6, struct.pack('!H', limit), f'trade limit {limit}')
for base, offset, values in [('list_items_request', 6, [4, 255]), ('list_offers_request', 4, [2, 255]),
                            ('list_trades_request', 4, [3, 255]), ('list_trades_request', 5, [1, 4]),
                            ('post_item_success', 12, [0, 4]), ('make_offer_success', 20, [0, 5])]:
    for value in values:
        mutate(base, offset, bytes([value]), f'{base} enum {offset}/{value}')
mutate('make_offer_success', 16, struct.pack('!I', 1), 'pending with trade')
mutate('make_offer_success', 20, b'\2', 'accepted without trade')
mutate('accept_offer_success', 16, struct.pack('!I', 1), 'self trade')
mutate('accept_offer_success', 24, b'\3', 'completed without confirms')
mutate('accept_offer_success', 25, b'\2', 'invalid confirm bit')
mutate('confirm_trade_success', 24, b'\2', 'reserved with both confirms')
mutate('list_items_full_page', 4, struct.pack('!H', 11), 'count over max')
mutate('list_items_empty_page', 0, struct.pack('!I', 1), 'empty with cursor')
mutate('list_items_full_page', 0, struct.pack('!I', 9), 'wrong cursor')
mutate('list_items_full_page', 8 + 336, struct.pack('!I', 1), 'duplicate ID')
mutate('list_items_full_page', 8 + 336, struct.pack('!I', 0), 'zero page ID')
mutate('list_items_full_page', 0, b'\0' * 4, 'exact full final page', True)

input_text = ''.join(f'{kind} {flags} {payload.hex()}\n' for _, kind, flags, payload, _ in cases)
result = subprocess.run([sys.argv[1], '--vectors'], input=input_text, text=True, capture_output=True, timeout=30)
assert result.returncode == 0, result.stdout + result.stderr
lines = result.stdout.splitlines()
assert len(lines) == len(cases), (len(lines), len(cases), result.stderr)
for (name, _, _, payload, valid), line in zip(cases, lines):
    assert line == (payload.hex() if valid else 'INVALID'), (name, line)
print(f'market codec vectors and boundaries: {len(cases)}/{len(cases)} passed (30 original golden vectors)')
