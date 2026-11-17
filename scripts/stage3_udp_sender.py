#!/usr/bin/env python3
"""Independent standard-library MCU3 v1 fixtures and IPv4 UDP sender."""
import argparse
import socket
import struct
import time
import zlib

SIZE = 100

def packet(kind=1, event=1, item=1, trade=0, seller=1001, buyer=0,
           cents=8800, title='二手显示器'):
    raw = title.encode('utf-8')
    if len(raw) > 63:
        raise ValueError('title exceeds 63 UTF-8 bytes')
    prefix = struct.pack('!4sBBH6I64s', b'MCU3', 1, kind, SIZE,
                         event, item, trade, seller, buyer, cents, raw)
    return prefix + struct.pack('!I', zlib.crc32(prefix))

def changed(wire, offset, data, checksum=True):
    raw = bytearray(wire)
    raw[offset:offset+len(data)] = data
    if checksum:
        raw[96:100] = struct.pack('!I', zlib.crc32(raw[:96]))
    return bytes(raw)

def fixtures():
    new = packet()
    reserved = packet(2, 2, trade=1, buyer=1002, cents=8000)
    completed = packet(3, 3, trade=1, buyer=1002, cents=8000)
    # (name, bytes, expected decoder result); sequences intentionally retain duplicates.
    return [
        ('new', new, 'OK'), ('reserved', reserved, 'OK'),
        ('completed', completed, 'OK'),
        ('chinese', packet(event=4, title='中文书籍与校园交易', cents=1), 'OK'),
        ('boundary', packet(event=4294967295, item=4294967295,
                            seller=4294967295, cents=9999999, title='界'*21), 'OK'),
        ('bad-version', changed(new, 4, b'\x02'), 'VERSION'),
        ('unknown-type', changed(new, 5, b'\xff'), 'TYPE'),
        ('empty', b'', 'LENGTH'), ('overlong', new + b'X', 'LENGTH'),
        ('huge', new + b'X'*4000, 'LENGTH'), ('truncated', new[:-1], 'LENGTH'),
        ('bad-magic', changed(new, 0, b'XXXX'), 'MAGIC'),
        ('bad-length', changed(new, 6, b'\x00\x63'), 'LENGTH'),
        ('bad-crc', changed(new, 99, bytes([new[99] ^ 1]), False), 'CHECKSUM'),
        ('bad-utf8', changed(new, 32, b'\xc0\xaf'), 'FIELDS'),
        ('control', changed(new, 32, b'\x1b'), 'FIELDS'),
        ('no-nul', changed(new, 32, b'A'*64), 'FIELDS'),
        ('bad-padding', changed(new, 95, b'A'), 'FIELDS'),
        ('zero-event', changed(new, 8, b'\0'*4), 'FIELDS'),
        ('zero-price', changed(new, 28, b'\0'*4), 'FIELDS'),
        ('bad-association', changed(reserved, 24, struct.pack('!I', 1001)), 'FIELDS'),
        ('duplicate-1', reserved, 'OK'), ('duplicate-2', reserved, 'OK'),
        ('out-of-order-3', completed, 'OK'), ('out-of-order-1', new, 'OK'),
    ]

def expected_line(wire):
    _, _, kind, _, event, item, trade, seller, buyer, cents, title = struct.unpack('!4sBBH6I64s', wire[:96])
    title = title.split(b'\0', 1)[0].decode('utf-8')
    return (f'EVENT {("NEW_ITEM", "RESERVED", "COMPLETED")[kind-1]} '
            f'event={event} item={item} trade={trade} seller={seller} buyer={buyer} '
            f'price={cents//100}.{cents%100:02d} title={title}')

def port(value):
    if not value or not value.isascii() or not value.isdecimal() or not 1 <= int(value) <= 65535:
        raise argparse.ArgumentTypeError('port must be decimal 1..65535')
    return int(value)

def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--host', default='127.0.0.1', help='numeric destination IPv4')
    p.add_argument('--port', type=port, default=24021)
    p.add_argument('--broadcast', action='store_true', help='enable SO_BROADCAST explicitly')
    p.add_argument('--scenario', choices=['all', 'normal'] + [x[0] for x in fixtures()], default='normal')
    args = p.parse_args()
    try:
        socket.inet_pton(socket.AF_INET, args.host)
    except OSError:
        p.error('host must be numeric IPv4')
    selected = fixtures()
    if args.scenario == 'normal': selected = selected[:3]
    elif args.scenario != 'all': selected = [x for x in selected if x[0] == args.scenario]
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        if args.broadcast: sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        for name, wire, result in selected:
            sock.sendto(wire, (args.host, args.port))
            print(f'SENT {name} bytes={len(wire)} expected={result}', flush=True)
            time.sleep(0.04)
    print('SENT is not a delivery acknowledgement; verify receiver output.')

if __name__ == '__main__':
    main()
