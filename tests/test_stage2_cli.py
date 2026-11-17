#!/usr/bin/env python3
"""Mock acceptance for the business CLI; cannot pass on the login-only starter.

Output markers are specified in docs/stage2-client-api.md. The simulator is
independent of the C codecs. This is not production-server integration.
"""
import re
from pathlib import Path
import subprocess
import sys
import threading
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
from stage2_mock_server import MockServer

client = str(Path(sys.argv[1]).resolve())
help_result = subprocess.run([client, '--help'], text=True, capture_output=True, timeout=3)
required = ['post', 'items', 'offer', 'offers', 'accept', 'reject', 'trades', 'confirm']
missing = [word for word in required if not re.search(r'\b' + word + r'\b', help_result.stdout)]
if missing:
    print('PENDING A CLI: missing commands ' + ', '.join(missing), file=sys.stderr)
    sys.exit(2)

with MockServer() as server:
    thread = threading.Thread(target=server.serve_forever, kwargs={'poll_interval': 0.01}, daemon=True)
    thread.start()
    port = str(server.server_address[1])
    try:
        def cli(account, commands):
            result = subprocess.run([client, '127.0.0.1', port],
                input='login\n' + account + '\ndemo123\n' + commands + 'quit\n',
                capture_output=True, text=True, timeout=15)
            assert result.returncode == 0, result.stdout + result.stderr
            assert 'LOGIN_OK' in result.stdout and 'BYE' in result.stdout, result.stdout
            assert 'AddressSanitizer' not in result.stderr and 'runtime error:' not in result.stderr
            for _ in range(200):
                with server.market.lock:
                    inactive = not server.market.active
                if inactive:
                    break
                time.sleep(0.005)
            else:
                raise AssertionError('mock session not released')
            return result.stdout

        def expect(text, *patterns):
            for pattern in patterns:
                assert re.search(pattern, text), (pattern, text)

        out = cli('demo_seller', 'items\n' + 'post\n显示器\n\n200.50\n' * 11 +
                  'items\nitems 10 10 0\nitems 999 10 0\noffer 1 100\n')
        assert out.count('POST_OK') == 11, out
        expect(out, r'ITEMS_OK count=0 next_after_id=0', r'ITEMS_OK count=10 next_after_id=10',
               r'ITEMS_OK count=1 next_after_id=0', r'price=200\.50', r'BUSINESS_ERROR code=2004')
        out = cli('demo_buyer1', 'offer 1 180\noffers sent\noffer 1 181\n')
        expect(out, r'OFFER_OK offer_id=1', r'OFFERS_OK count=1 next_after_id=0', r'BUSINESS_ERROR code=2005')
        out = cli('demo_buyer2', 'offer 1 190\naccept 1\n')
        expect(out, r'OFFER_OK offer_id=2', r'BUSINESS_ERROR code=2004')
        out = cli('demo_seller', 'offers received\nreject 2\n')
        expect(out, r'OFFERS_OK count=2 next_after_id=0', r'REJECT_OK offer_id=2')
        out = cli('demo_buyer2', 'offer 1 195\n')
        expect(out, r'OFFER_OK offer_id=3')
        out = cli('demo_seller', 'accept 1\ntrades\nconfirm 1\n')
        expect(out, r'ACCEPT_OK trade_id=1', r'TRADES_OK count=1 next_after_id=0',
               r'CONFIRM_OK trade_id=1', r'seller_confirmed=1', r'buyer_confirmed=0')
        out = cli('demo_buyer2', 'offers sent\ntrades\nconfirm 1\n')
        expect(out, r'state=INVALIDATED', r'TRADES_OK count=0 next_after_id=0', r'BUSINESS_ERROR code=2004')
        out = cli('demo_buyer1', 'trades\nconfirm 1\nconfirm 1\n')
        expect(out, r'TRADES_OK count=1 next_after_id=0', r'CONFIRM_OK trade_id=1', r'state=COMPLETED',
               r'seller_confirmed=1', r'buyer_confirmed=1')
        out = cli('demo_seller', 'accept 1\nitems 0 10 3\n')
        expect(out, r'state=COMPLETED', r'ITEMS_OK count=1 next_after_id=0')
        out = cli('demo_buyer1', 'offer 0 1\noffer 2 -1\noffer 2 1.001\nitems 0 0\nconfirm nope\n')
        assert out.count('INPUT_ERROR') >= 5, out
        print('A stage-2 CLI acceptance passed: 8 commands, 3 accounts, pagination, states, errors and reconnect')
    finally:
        server.shutdown()
        thread.join(timeout=2)
