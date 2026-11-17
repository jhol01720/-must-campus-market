#!/usr/bin/env python3
"""A acceptance gate. The starter MUST fail; no skips or placeholder passes."""
from pathlib import Path
import os
import queue
import signal
import socket
import subprocess
import sys
import threading
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import stage3_udp_sender as sender

exe = str(Path(sys.argv[1]).resolve())

def run(args):
    return subprocess.run([exe] + args, capture_output=True, text=True, timeout=4)

def reader(stream, q):
    for line in stream: q.put(line.rstrip('\n'))
    q.put(None)

def line(q, expected):
    try: actual = q.get(timeout=4)
    except queue.Empty: raise AssertionError(f'timeout waiting for {expected}')
    assert actual == expected, f'expected {expected!r}, got {actual!r}'

def start(args, ready):
    proc = subprocess.Popen([exe]+args, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                            text=True, encoding='utf-8')
    out, err = queue.Queue(), queue.Queue()
    for stream, q in [(proc.stdout,out),(proc.stderr,err)]:
        threading.Thread(target=reader,args=(stream,q),daemon=True).start()
    try: line(out, ready)
    except BaseException:
        if proc.poll() is None: proc.kill()
        proc.wait(); raise
    return proc,out,err

def stop(proc,out,err,sig):
    proc.send_signal(sig); assert proc.wait(timeout=4)==0
    line(out,'STOP'); line(out,None); line(err,None)

def main():
    p=run(['--help']); assert p.returncode==0 and '24021' in p.stdout and '--bind' in p.stdout
    bad=[['--port',v] for v in ['', '0','65536','-1','+1','1x',' 2','999999999999999999']]
    bad += [['--bind','localhost'],['--bind','999.1.1.1'],['--port'],['--bind'],
            ['--unknown'],['extra'],['--port','1','--port','2'],
            ['--bind','127.0.0.1','--bind','0.0.0.0'],['--help','extra']]
    for args in bad:
        p=run(args)
        assert p.returncode==2 and p.stderr.startswith('ERROR arguments:'), (args,p)
    with socket.socket(socket.AF_INET,socket.SOCK_DGRAM) as occupied:
        occupied.bind(('127.0.0.1',0)); port=occupied.getsockname()[1]
        p=run(['--bind','127.0.0.1','--port',str(port)])
        assert p.returncode==1 and p.stderr.startswith('ERROR bind:'), p
    args=['--bind','127.0.0.1','--port',str(port)]
    proc,out,err=start(args,f'READY bind=127.0.0.1 port={port}')
    try:
        with socket.socket(socket.AF_INET,socket.SOCK_DGRAM) as tx:
            for name,wire,result in sender.fixtures():
                tx.sendto(wire,('127.0.0.1',port))
                line(out if result=='OK' else err,
                     sender.expected_line(wire) if result=='OK' else f'DROP reason={result}')
                # Every bad packet must permit an immediately following good packet.
                if result!='OK':
                    good=sender.packet(event=17)
                    tx.sendto(good,('127.0.0.1',port)); line(out,sender.expected_line(good))
        stop(proc,out,err,signal.SIGINT)
    finally:
        if proc.poll() is None: proc.kill(); proc.wait()
    # Rebind same port and terminate while idle; no datagram needed to wake it.
    proc,out,err=start(args,f'READY bind=127.0.0.1 port={port}')
    try: stop(proc,out,err,signal.SIGTERM)
    finally:
        if proc.poll() is None: proc.kill(); proc.wait()
    # Actual defaults, including 0.0.0.0 and 24021. Occupancy is a failure, no skip.
    proc,out,err=start([], 'READY bind=0.0.0.0 port=24021')
    try: stop(proc,out,err,signal.SIGINT)
    finally:
        if proc.poll() is None: proc.kill(); proc.wait()
    print('PASS A listener: parameters, bind conflict, defaults, 25 fixtures, recovery, order, idle signals and rebind (loopback only)')

if __name__=='__main__':
    try: main()
    except (AssertionError,subprocess.TimeoutExpired,UnicodeError) as exc:
        sys.exit(f'FAIL A listener: {exc}')
