#!/usr/bin/env python3
"""Local S2 v1 development simulator, NOT the production C server.

Standard library only. State survives disconnect, not process restart.
Default bind is loopback. One lock makes business transitions atomic.
"""
import argparse
from collections import OrderedDict
import json
import socket
import socketserver
import struct
import threading

MAGIC = 0x4D434D31
ACCOUNTS = {'demo_seller': 1, 'demo_buyer1': 2, 'demo_buyer2': 3}
SIZES = {1: 48, 0x10: 324, 0x11: 8, 0x20: 8, 0x21: 4, 0x22: 4,
         0x23: 4, 0x24: 12, 0x25: 12}
MESSAGES = {1001: 'invalid message', 1002: 'login required', 1003: 'duplicate login',
            1004: 'invalid credentials', 1005: 'already authenticated',
            1006: 'request ID conflict', 1007: 'stale request ID',
            2001: 'not found', 2002: 'invalid state', 2003: 'item not available',
            2004: 'forbidden', 2005: 'pending offer exists', 2006: 'resource limit',
            9001: 'payload too large', 9002: 'unsupported version', 9999: 'internal error'}


class Rejected(Exception):
    def __init__(self, code):
        self.code = code


def require(ok, code=1001):
    if not ok:
        raise Rejected(code)


def packet(kind, flags, rid, payload):
    return struct.pack('!IBBHII', MAGIC, 1, kind, flags, rid, len(payload)) + payload


def error(kind, rid, code):
    text = MESSAGES[code].encode('ascii')
    return packet(127, 3, rid, struct.pack('!HBB', code, kind, len(text)) + text)


def fixed(raw, required=False, ascii_kind=None):
    end = raw.find(b'\0')
    require(end >= 0 and not any(raw[end:]))
    try:
        text = raw[:end].decode('ascii' if ascii_kind else 'utf-8')
    except UnicodeDecodeError:
        raise Rejected(1001) from None
    if ascii_kind:
        require(bool(text))
        require(all(c.isascii() and (c.isalnum() or c in '_-') for c in text)
                if ascii_kind == 'id' else all(0x21 <= ord(c) <= 0x7e for c in text))
    else:
        require(all(ord(c) > 31 and not 127 <= ord(c) <= 159 for c in text))
        require(not required or bool(text.strip(' \u3000')))
    return text


def cents(value):
    require(1 <= value <= 9999999)
    return value


def decode(kind, data):
    require(kind in SIZES and len(data) == SIZES[kind])
    if kind == 1:
        return fixed(data[:16], ascii_kind='id'), fixed(data[16:], ascii_kind='password')
    if kind == 0x10:
        return fixed(data[:64], True), fixed(data[64:320]), cents(struct.unpack('!I', data[320:])[0])
    if kind == 0x11:
        after, limit, state, reserved = struct.unpack('!IHBB', data)
        require(1 <= limit <= 10 and state <= 3 and reserved == 0)
        return after, limit, state
    if kind == 0x20:
        item, price = struct.unpack('!II', data)
        require(item != 0)
        return item, cents(price)
    if kind in (0x21, 0x22, 0x23):
        key, = struct.unpack('!I', data)
        require(key != 0)
        return key,
    item, scope, state, limit, after = struct.unpack('!IBBHI', data)
    require(1 <= limit <= 10)
    require((scope <= 1 and state <= 4) if kind == 0x24
            else (scope <= 2 and state in (0, 2, 3)))
    return item, scope, state, limit, after


def text_wire(text, size):
    return text.encode('utf-8').ljust(size, b'\0')


def item_wire(r):
    return struct.pack('!IIIB3x', r['id'], r['seller'], r['price'], r['state']) + \
        text_wire(r['title'], 64) + text_wire(r['description'], 256)


def offer_wire(r):
    return struct.pack('!IIIIIB3x', r['id'], r['item'], r['buyer'], r['price'], r['trade'], r['state'])


def trade_wire(r):
    return struct.pack('!IIIIIIBBBx', r['id'], r['item'], r['offer'], r['seller'], r['buyer'],
                       r['price'], r['state'], r['sc'], r['bc'])


def page(records, after, limit, encode):
    rows = sorted((r for r in records if r['id'] > after), key=lambda r: r['id'])
    selected = rows[:limit]
    cursor = selected[-1]['id'] if len(rows) > limit else 0
    return struct.pack('!IH2x', cursor, len(selected)) + b''.join(map(encode, selected))


class Market:
    def __init__(self, seed=False):
        self.items, self.offers, self.trades = {}, {}, {}
        self.active = set()
        self.session_id = 0
        self.lock = threading.Lock()
        if seed:
            for i in range(1, 12):
                self.items[i] = dict(id=i, seller=1, price=20000, state=1,
                                     title=f'演示商品{i}', description='九成新')
            self.offers[1] = dict(id=1, item=1, buyer=2, price=18000, trade=0, state=1)
            self.offers[2] = dict(id=2, item=1, buyer=3, price=19000, trade=0, state=1)

    @staticmethod
    def get(rows, key):
        require(key in rows, 2001)
        return rows[key]

    def dispatch(self, handler, kind, args):
        uid = handler.uid
        if kind == 1:
            require(uid == 0, 1005)
            name, password = args
            require(name in ACCOUNTS and password == 'demo123', 1004)
            uid = ACCOUNTS[name]
            require(uid not in self.active, 1003)
            self.active.add(uid)
            self.session_id += 1
            handler.uid = uid
            return struct.pack('!II', self.session_id, uid)
        require(uid != 0, 1002)
        if kind == 0x10:
            title, description, price = args
            require(len(self.items) < 1024, 2006)
            key = len(self.items) + 1
            row = dict(id=key, seller=uid, price=price, state=1, title=title, description=description)
            self.items[key] = row
            return item_wire(row)
        if kind == 0x11:
            after, limit, state = args
            return page((r for r in self.items.values() if not state or r['state'] == state), after, limit, item_wire)
        if kind == 0x20:
            key, price = args
            item = self.get(self.items, key)
            require(item['seller'] != uid, 2004)
            require(item['state'] == 1, 2003)
            require(not any(r['item'] == key and r['buyer'] == uid and r['state'] == 1
                            for r in self.offers.values()), 2005)
            require(len(self.offers) < 8192, 2006)
            offer_id = len(self.offers) + 1
            row = dict(id=offer_id, item=key, buyer=uid, price=price, state=1, trade=0)
            self.offers[offer_id] = row
            return offer_wire(row)
        if kind in (0x21, 0x22):
            offer = self.get(self.offers, args[0])
            item = self.items[offer['item']]
            require(item['seller'] == uid, 2004)
            if kind == 0x22:
                if offer['state'] == 3:
                    return offer_wire(offer)
                require(offer['state'] == 1, 2002)
                require(item['state'] == 1, 2003)
                offer['state'] = 3
                return offer_wire(offer)
            if offer['state'] == 2:
                return trade_wire(self.trades[offer['trade']])
            require(item['state'] == 1, 2003)
            require(offer['state'] == 1, 2002)
            require(len(self.trades) < 1024, 2006)
            key = len(self.trades) + 1
            row = dict(id=key, item=item['id'], offer=offer['id'], seller=uid,
                       buyer=offer['buyer'], price=offer['price'], state=2, sc=0, bc=0)
            self.trades[key] = row
            item['state'] = 2
            for other in self.offers.values():
                if other['item'] == item['id'] and other['state'] == 1:
                    other['state'] = 4
            offer['state'], offer['trade'] = 2, key
            return trade_wire(row)
        if kind == 0x23:
            row = self.get(self.trades, args[0])
            require(uid in (row['seller'], row['buyer']), 2004)
            row['sc' if uid == row['seller'] else 'bc'] = 1
            if row['sc'] and row['bc']:
                row['state'] = 3
                self.items[row['item']]['state'] = 3
            return trade_wire(row)
        item_id, scope, state, limit, after = args
        item = self.get(self.items, item_id) if item_id else None
        if kind == 0x24:
            if item and scope == 0:
                require(item['seller'] == uid, 2004)
            rows = (r for r in self.offers.values()
                    if (r['buyer'] == uid if scope == 1 else self.items[r['item']]['seller'] == uid))
            encoder = offer_wire
        else:
            rows = (r for r in self.trades.values() if uid in (r['seller'], r['buyer'])
                    and (scope != 1 or r['seller'] == uid) and (scope != 2 or r['buyer'] == uid))
            encoder = trade_wire
        return page((r for r in rows if (not item_id or r['item'] == item_id)
                     and (not state or r['state'] == state)), after, limit, encoder)


def recv_exact(sock, size):
    data = bytearray()
    while len(data) < size:
        chunk = sock.recv(size - len(data))
        if not chunk:
            return None
        data.extend(chunk)
    return bytes(data)


class Handler(socketserver.BaseRequestHandler):
    def handle(self):
        self.uid = 0
        cache, highest = OrderedDict(), 0
        market = self.server.market
        self.request.settimeout(None)
        try:
            while True:
                header = recv_exact(self.request, 16)
                if header is None:
                    break
                magic, version, kind, flags, rid, size = struct.unpack('!IBBHII', header)
                if magic != MAGIC or rid == 0:
                    break
                if version != 1 or size > 4096:
                    self.request.sendall(error(kind, rid, 9002 if version != 1 else 9001))
                    break
                payload = recv_exact(self.request, size)
                if payload is None:
                    break
                request = header + payload
                closing = False
                if rid in cache:
                    old_request, response = cache[rid]
                    if old_request != request:
                        response, closing = error(kind, rid, 1006), True
                elif rid <= highest:
                    response = error(kind, rid, 1007)
                else:
                    try:
                        require(flags == 0)
                        args = decode(kind, payload)
                        with market.lock:
                            body = market.dispatch(self, kind, args)
                        response = packet(kind, 1, rid, body)
                    except Rejected as e:
                        response = error(kind, rid, e.code)
                    cache[rid] = (request, response)
                    highest = rid
                    if len(cache) > 32:
                        cache.popitem(last=False)
                self.request.sendall(response)
                if closing:
                    break
        except (ConnectionError, OSError):
            pass
        finally:
            with market.lock:
                market.active.discard(self.uid)


class MockServer(socketserver.ThreadingTCPServer):
    allow_reuse_address = True
    daemon_threads = True

    def __init__(self, address=('127.0.0.1', 0), seed=False):
        super().__init__(address, Handler)
        self.market = Market(seed)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--port', type=int, default=24022)
    parser.add_argument('--seed-demo', action='store_true', help='11 items and two pending offers')
    args = parser.parse_args()
    with MockServer(('127.0.0.1', args.port), args.seed_demo) as server:
        print(json.dumps({'service': 'S2 MOCK ONLY', 'host': '127.0.0.1',
                          'port': server.server_address[1], 'seed_demo': args.seed_demo}), flush=True)
        try:
            server.serve_forever(poll_interval=0.05)
        except KeyboardInterrupt:
            pass


if __name__ == '__main__':
    main()
