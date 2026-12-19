#!/usr/bin/env python3
"""Deterministic listener syscall failures; fake fd, no network required."""
import subprocess
import sys
expected = {'sigaction1':'sigaction', 'sigaction2':'sigaction', 'socket':'socket',
            'getfl':'fcntl', 'setfl':'fcntl', 'poll':'poll', 'nval':'poll',
            'pollerr':'poll', 'hup':'poll', 'recv':'recvmsg',
            'spurious':None, 'signal_gap':None, 'idle':None, 'eintr':None}
failed=[]
for case, operation in expected.items():
    try:
        p=subprocess.run([sys.argv[1],case],capture_output=True,text=True,timeout=4)
        assert p.returncode==0,(p.returncode,p.stdout,p.stderr)
        assert f'PASS listener fault {case}\n' in p.stdout
        if operation: assert p.stderr.startswith(f'ERROR {operation}:'),p.stderr
        else: assert 'STOP\n' in p.stdout and not p.stderr,(p.stdout,p.stderr)
        print('PASS',case)
    except (AssertionError,subprocess.TimeoutExpired) as error:
        failed.append(case);print('FAIL',case,str(error))
if failed: sys.exit(f'FAILED listener syscall checks: {failed}')
print('PASS 14 listener syscall/stop/cleanup checks')
