#!/usr/bin/env python3
"""Verify independent wire vectors against C, and actual sender datagrams."""
from pathlib import Path
import socket
import subprocess
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import stage3_udp_sender as sender

probe = str(Path(sys.argv[1]).resolve())
for name, wire, expected in sender.fixtures():
    # huge UDP tests exceed the probe buffer: decode a still-overlong 4096 bytes.
    data = wire[:4096]
    p = subprocess.run([probe, '--decode', data.hex()], capture_output=True, text=True, check=True)
    lines = p.stdout.splitlines()
    assert lines[0] == expected, (name, p.stdout, p.stderr)
    if expected == 'OK': assert lines[1] == wire.hex(), name
with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
    sock.bind(('127.0.0.1', 0)); sock.settimeout(5)
    proc = subprocess.Popen([sys.executable, 'scripts/stage3_udp_sender.py', '--port',
                             str(sock.getsockname()[1]), '--scenario', 'all'],
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    try:
        for name, wire, _ in sender.fixtures():
            received, _ = sock.recvfrom(65535)
            assert received == wire, name
        out, err = proc.communicate(timeout=5)
        assert proc.returncode == 0, err
        assert out.count('SENT ') == len(sender.fixtures()) + 1
    finally:
        if proc.poll() is None: proc.kill(); proc.wait()
for args in [['--port','0'], ['--host','localhost'], ['--scenario','missing']]:
    p = subprocess.run([sys.executable, 'scripts/stage3_udp_sender.py'] + args, capture_output=True)
    assert p.returncode == 2
print(f'PASS UDP tools: {len(sender.fixtures())} independent C/Python vectors; actual loopback sender; invalid CLI')
print('Dependency self-check only; A listener, LAN broadcast and cross-machine tests are not certified.')
