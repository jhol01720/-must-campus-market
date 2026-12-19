#!/usr/bin/env python3
"""Check persistence and UDP delivery with a loopback receiver."""
import contextlib
import os
from pathlib import Path
import socket
import struct
import subprocess
import sys
import tempfile
import time
import unittest
import zlib

PRODUCTION, FAULT = (Path(sys.argv.pop(1)).resolve() for _ in range(2))
args = sys.argv[:]
sys.argv = [args[0], str(PRODUCTION), str(PRODUCTION)]
import test_market_server as market
sys.argv = args
Peer, post, items, query, record, page = market.Peer, market.post, market.items, market.query, market.record, market.page
ID = lambda n: struct.pack('!I', n)


def snapshot(path):
    wire = Path(path).read_bytes()
    assert wire[:8] == b'MCMS\0\1\0\x30'
    length, ic, oc, tc, li, lo, lt, event, reserved, crc = struct.unpack('!10I', wire[8:48])
    assert reserved == 0 and length == len(wire) == 48 + ic*336 + oc*24 + tc*28
    assert zlib.crc32(wire[:44] + bytes(4) + wire[48:]) == crc
    at, result = 48, []
    for count, kind, width, last in ((ic,'item',336,li),(oc,'offer',24,lo),(tc,'trade',28,lt)):
        rows = [record(wire[at+i*width:at+(i+1)*width],kind) for i in range(count)]
        assert (rows[-1][0] if rows else 0) == last
        result.append(rows)
        at += count*width
    assert event == sum(p[3] for p in result[0])
    return (li,lo,lt,event), result


class Server:
    def __init__(self, directory, udp_port, binary=PRODUCTION, env=None, options=()):
        self.directory, self.binary = directory, binary
        self.options = ['--udp-port', str(udp_port)] if not options else list(options)
        self.env = dict(os.environ, **(env or {}))
        self.sockets, self.process, self.output = [], None, ''

    def __enter__(self):
        self.log = tempfile.TemporaryFile()
        try:
            with socket.socket() as probe:
                probe.bind(('127.0.0.1',0)); self.port = probe.getsockname()[1]
            self.process = subprocess.Popen([str(self.binary), str(self.port), *self.options],
                                            cwd=self.directory, env=self.env, stdout=self.log, stderr=self.log)
            deadline = time.monotonic()+5
            while time.monotonic()<deadline:
                if self.process.poll() is not None:
                    self.log.seek(0); raise AssertionError(self.log.read().decode())
                try:
                    with socket.create_connection(('127.0.0.1',self.port),.1):
                        return self
                except OSError:
                    time.sleep(.01)
            raise AssertionError('bounded server startup timed out')
        except BaseException:
            self.cleanup()
            raise

    def connect(self, receive_buffer=None):
        sock = socket.socket(); self.sockets.append(sock); sock.settimeout(3)
        if receive_buffer: sock.setsockopt(socket.SOL_SOCKET,socket.SO_RCVBUF,receive_buffer)
        sock.connect(('127.0.0.1',self.port)); return sock

    def stop(self):
        if self.process and self.process.poll() is None:
            self.process.terminate()
            try: self.process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self.process.kill(); self.process.wait(timeout=3)
                raise AssertionError('server ignored SIGTERM')

    def cleanup(self):
        try: self.stop()
        finally:
            for sock in self.sockets: sock.close()
            self.log.seek(0); self.output = self.log.read().decode(errors='replace'); self.log.close()

    def __exit__(self,*unused):
        self.cleanup()
        assert self.process.returncode == 0, self.output
        assert 'Sanitizer' not in self.output and 'runtime error:' not in self.output, self.output
        assert 'test123' not in self.output


class PersistenceAndEvents(unittest.TestCase):
    def setUp(self):
        self.stack = contextlib.ExitStack(); self.addCleanup(self.stack.close)
        self.directory = self.stack.enter_context(tempfile.TemporaryDirectory(prefix='mcm-persistence-'))
        self.path = Path(self.directory)/'data/runtime/market.snapshot'
        self.udp = self.stack.enter_context(socket.socket(socket.AF_INET,socket.SOCK_DGRAM))
        self.udp.bind(('127.0.0.1',0)); self.udp.settimeout(2)
        self.port = self.udp.getsockname()[1]

    def server(self, **kwargs): return Server(self.directory,self.port,**kwargs)

    def peers(self, server):
        return tuple(Peer(server,n) for n in ('user1','user2','user3'))

    def silent(self):
        self.udp.settimeout(.07)
        with self.assertRaises(socket.timeout): self.udp.recvfrom(101)
        self.udp.settimeout(2)

    def event(self, kind, event, item=1, trade=0, price=10000, title='中文教材'):
        w, source = self.udp.recvfrom(101)
        self.assertEqual(source[0],'127.0.0.1')
        self.assertEqual(len(w),100)
        self.assertEqual(w[:8],struct.pack('!4sBBH',b'MCU3',1,kind,100))
        self.assertEqual(struct.unpack('!6I',w[8:32]),(event,item,trade,1,2 if trade else 0,price))
        self.assertEqual(w[32:96],title.encode().ljust(64,b'\0'))
        self.assertEqual(zlib.crc32(w[:96]),struct.unpack('!I',w[96:])[0])
        self.assertEqual(snapshot(self.path)[0][-1],event)  # disk commit precedes notification

    def state(self,s,b,c):
        return (page(s.call(0x11,items()),'item')[1],page(s.call(0x24,query()),'offer')[1],
                page(s.call(0x25,query()),'trade')[1],page(b.call(0x24,query(role=1)),'offer')[1],
                page(c.call(0x24,query(role=1)),'offer')[1])

    def test_restart_every_transition_and_continue_ids(self):
        previous = None
        # Publish, quote, reject, new quotes, reserve, seller confirm, buyer confirm.
        for step in range(7):
            with self.server() as server:
                anonymous = Peer(server)
                anonymous.call(0x11,items(),1002)
                s,b,c = self.peers(server)
                if previous is not None: self.assertEqual(self.state(s,b,c),previous)
                if step==0:
                    s.call(0x10,post()); self.event(1,1)
                    s.sock.sendall(s.last_request)
                    self.assertEqual(market.receive(s.sock),s.last_response); self.silent()
                elif step==1: b.call(0x20,struct.pack('!II',1,7000)); self.silent()
                elif step==2:
                    s.call(0x22,ID(1)); s.call(0x22,ID(1)); self.silent()
                elif step==3:
                    b.call(0x20,struct.pack('!II',1,8000)); c.call(0x20,struct.pack('!II',1,9000)); self.silent()
                elif step==4:
                    s.call(0x21,ID(2)); self.event(2,2,trade=1,price=8000)
                    s.call(0x21,ID(2)); c.call(0x23,ID(1),2004); self.silent()
                elif step==5:
                    s.call(0x23,ID(1)); s.call(0x23,ID(1)); self.silent()
                else:
                    b.call(0x23,ID(1)); self.event(3,3,trade=1,price=8000)
                    b.call(0x23,ID(1)); s.call(0x21,ID(2)); self.silent()
                previous=self.state(s,b,c)
                _, disk=snapshot(self.path)
                self.assertEqual(tuple(disk),previous[:3])
                server.stop()
                self.assertEqual(s.sock.recv(1),b'')  # old connection is gone
        with self.server() as server:
            s,b,c=self.peers(server); self.assertEqual(self.state(s,b,c),previous)
            self.assertEqual(record(s.call(0x10,post()),'item')[0],2); self.event(1,4,item=2)
            self.assertEqual(record(b.call(0x20,struct.pack('!II',2,8000)),'offer')[0],4)
            self.assertEqual(record(s.call(0x21,ID(4)),'trade')[0],2); self.event(2,5,item=2,trade=2,price=8000)
            self.assertEqual(snapshot(self.path)[0],(2,4,2,5))
            self.assertEqual(self.path.stat().st_mode & 0o777,0o600)
            self.assertEqual(self.path.parent.stat().st_mode & 0o777,0o700)

    def test_disconnect_after_commit_before_reading_reply(self):
        with self.server() as server:
            s=Peer(server,'user1')
            s.sock.sendall(market.tcp.frame(2,post(),kind=0x10))
            self.event(1,1)  # persisted, committed and queued, but TCP response not read
            s.sock.setsockopt(socket.SOL_SOCKET,socket.SO_LINGER,struct.pack('ii',1,0))
            s.sock.close()
        with self.server() as server:
            s,b,c=self.peers(server)
            self.assertEqual(len(self.state(s,b,c)[0]),1)
            self.assertEqual(snapshot(self.path)[0],(1,0,0,1))

    def seed(self, action):
        with self.server(options=['--no-udp']) as server:
            s,b,c=self.peers(server); s.call(0x10,post())
            b.call(0x20,struct.pack('!II',1,8000))
            if action!='offer': c.call(0x20,struct.pack('!II',1,9000))
            if action in ('seller','buyer'): s.call(0x21,ID(1))
            if action=='buyer': s.call(0x23,ID(1))
            return self.state(s,b,c)

    def operation(self,action,s,b,status=0,rid=None):
        if action=='post': return s.call(0x10,post(),status,rid=rid)
        if action=='offer': return b.call(0x20,struct.pack('!II',1,9000),status,rid=rid)
        return (b if action=='buyer' else s).call(
            {'reject':0x22,'accept':0x21,'seller':0x23,'buyer':0x23}[action],ID(1),status,rid=rid)

    def test_fault_matrix_tcp_disk_memory_udp_and_recovery(self):
        for point in ('open','write','flush','close','rename'):
            for action in ('post','offer','reject','accept','seller','buyer'):
                with self.subTest(point=point,action=action):
                    if self.path.exists(): self.path.unlink()
                    before=self.seed(action); old=self.path.read_bytes()
                    with self.server(binary=FAULT,env={'MCM_TEST_SNAPSHOT_FAULT':point}) as server:
                        s,b,c=self.peers(server)
                        actor=c if action=='offer' else b
                        failed=self.operation(action,s,actor,9999)
                        self.assertEqual(failed[4:],b'snapshot save failed')
                        peer=actor if action in ('buyer','offer') else s
                        raw,reply=peer.last_request,peer.last_response
                        self.assertEqual(self.state(s,b,c),before)
                        self.assertEqual(self.path.read_bytes(),old); self.silent()
                        self.assertEqual(list(self.path.parent.glob('*.tmp.*')),[])
                        # Reload the unchanged old file in a second real process.
                        with self.server(options=['--no-udp']) as restored:
                            self.assertEqual(self.state(*self.peers(restored)),before)
                        peer.sock.sendall(raw); self.assertEqual(market.receive(peer.sock),reply)
                        self.assertEqual(self.path.read_bytes(),old); self.silent()
                        self.operation(action,s,actor)
                        if action=='post': self.event(1,2,item=2)
                        elif action=='accept': self.event(2,2,trade=1,price=8000)
                        elif action=='buyer': self.event(3,3,trade=1,price=8000)
                        else: self.silent()
                        after=self.state(s,b,c)
                        self.assertEqual(tuple(snapshot(self.path)[1]),after[:3])
                    self.assertIn('ERROR snapshot save',server.output)
                    with self.server(options=['--no-udp']) as restored:
                        self.assertEqual(self.state(*self.peers(restored)),after)

    def test_no_udp_send_failure_absent_receiver_and_production_no_fault_switch(self):
        # Environment hooks have no effect in production.
        with self.server(env={'MCM_TEST_SNAPSHOT_FAULT':'open','MCM_TEST_UDP_FAIL':'1'}) as server:
            s,b,c=self.peers(server); s.call(0x10,post()); self.event(1,1)
        with self.server(binary=FAULT,env={'MCM_TEST_UDP_FAIL':'1'}) as server:
            s,b,c=self.peers(server); s.call(0x10,post()); self.silent()
            self.assertEqual(len(self.state(s,b,c)[0]),2)
        self.assertIn('ERROR UDP send event=2 type=NEW_ITEM target=127.0.0.1:',server.output)
        with self.server(options=['--no-udp']) as server:
            s,b,c=self.peers(server); s.call(0x10,post()); self.silent()
            self.assertEqual(snapshot(self.path)[0],(3,0,0,3))
        self.udp.close()
        with self.server() as server:
            s,b,c=self.peers(server); s.call(0x10,post())
            self.assertEqual(len(self.state(s,b,c)[0]),4)
        with self.server(options=['--no-udp']) as server:
            self.assertEqual(len(self.state(*self.peers(server))[0]),4)

    def startup_failure(self, options, contains, env=None):
        result=subprocess.run([str(PRODUCTION),'24020',*options],cwd=self.directory,
            env=env,stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=5)
        self.assertNotEqual(result.returncode,0)
        self.assertIn(contains,result.stderr.decode())
        self.assertNotIn(b'Sanitizer',result.stderr)

    def test_arguments_paths_corruption_permissions_and_read_error(self):
        for options in (['--help','--no-udp'],['0'],['--snapshot'],['--snapshot',''],['--snapshot','--no-udp'],['--snapshot','--help'],['--udp-host','localhost'],
                        ['--udp-host','999.1.1.1'],['--udp-port','65536'],['--udp-port','+1'],['--udp-port'],
                        ['--snapshot','a','--snapshot','b'],['--udp-host','127.0.0.1','--udp-host','127.0.0.1'],
                        ['--udp-port','1','--udp-port','2'],['--udp-broadcast','--udp-broadcast'],
                        ['--no-udp','--no-udp'],['--no-udp','--udp-port','1'],
                        ['--no-udp','--udp-host','127.0.0.1'],['--no-udp','--udp-broadcast'],['--bad']):
            self.startup_failure(options,'ERROR arguments')
        self.assertEqual(subprocess.run([str(PRODUCTION),'--help'],capture_output=True,timeout=5).returncode,0)
        self.path.parent.mkdir(parents=True)
        (self.path.parent/'market.snapshot.tmp.abandoned').write_bytes(b'not a snapshot')
        with self.server() as server:
            s,b,c=self.peers(server); self.assertEqual(self.state(s,b,c)[0],[])
            s.call(0x10,post()); self.event(1,1)
        old=self.path.read_bytes()
        for bad in (b'',old[:-1],old+b'X',b'BAD!'+old[4:],old[:5]+b'\2'+old[6:]):
            self.path.write_bytes(bad)
            self.startup_failure(['--snapshot',str(self.path)],'ERROR snapshot load')
            self.assertEqual(self.path.read_bytes(),bad)
        self.path.write_bytes(old); self.path.chmod(0)
        try: self.startup_failure(['--snapshot',str(self.path)],'Permission denied')
        finally: self.path.chmod(0o600)
        self.startup_failure(['--snapshot',str(self.path.parent)],'ERROR snapshot load')
        fifo=Path(self.directory)/'fifo'; os.mkfifo(fifo)
        self.startup_failure(['--snapshot',str(fifo)],'ERROR snapshot load')
        # Real save permission error, not just injection; original snapshot intact.
        self.path.parent.chmod(0o500)
        try:
            with self.server() as server:
                s,b,c=self.peers(server); s.call(0x10,post(),9999); self.silent()
                self.assertEqual(len(self.state(s,b,c)[0]),1)
        finally: self.path.parent.chmod(0o700)
        self.assertEqual(self.path.read_bytes(),old)
        alternate=Path(self.directory)/'custom/deep/state'
        with self.server(options=['--snapshot','custom/deep/state','--no-udp']) as server:
            s,b,c=self.peers(server); s.call(0x10,post())
        self.assertEqual(snapshot(alternate)[0],(1,0,0,1))
        # Explicit broadcast configuration is accepted; no claim of broadcast delivery.
        with self.server(options=['--udp-host','127.0.0.1','--udp-port',str(self.port),'--udp-broadcast']): pass

    def test_recovered_uint32_id_exhaustion(self):
        for kind in ('item','offer','trade'):
            with self.subTest(kind=kind):
                if self.path.exists(): self.path.unlink()
                self.seed('seller' if kind=='trade' else 'accept')
                w=bytearray(self.path.read_bytes())
                if kind=='item':
                    struct.pack_into('!I',w,24,0xffffffff); struct.pack_into('!I',w,48,0xffffffff)
                    for at in (48+336+4,48+336+24+4): struct.pack_into('!I',w,at,0xffffffff)
                elif kind=='offer':
                    struct.pack_into('!I',w,28,0xffffffff)
                    struct.pack_into('!I',w,48+336+24,0xffffffff)
                else:
                    struct.pack_into('!I',w,32,0xffffffff)
                    struct.pack_into('!I',w,48+336+16,0xffffffff)
                    struct.pack_into('!I',w,48+336+48,0xffffffff)
                w[44:48]=bytes(4); struct.pack_into('!I',w,44,zlib.crc32(w)); self.path.write_bytes(w)
                with self.server() as server:
                    s,b,c=self.peers(server)
                    if kind=='item': s.call(0x10,post(),2006)
                    elif kind=='offer':
                        s.call(0x22,ID(1))
                        old=self.path.read_bytes()
                        b.call(0x20,struct.pack('!II',1,8000),2006)
                        self.assertEqual(self.path.read_bytes(),old)
                    else:
                        s.call(0x10,post()); self.event(1,3,item=2)
                        b.call(0x20,struct.pack('!II',2,8000))
                        old=self.path.read_bytes()
                        s.call(0x21,ID(3),2006)
                        self.assertEqual(self.path.read_bytes(),old)
                    self.silent()
                    self.assertEqual(snapshot(self.path)[0][{'item':0,'offer':1,'trade':2}[kind]],0xffffffff)

    def test_noop_retries_do_not_save_or_consume_event(self):
        self.seed('buyer')  # RESERVED with seller already confirmed
        old=self.path.read_bytes()
        with self.server(binary=FAULT,env={'MCM_TEST_SNAPSHOT_FAULT':'rename'}) as server:
            s,b,c=self.peers(server)
            s.call(0x21,ID(1)); s.call(0x23,ID(1)); self.silent()
            self.assertEqual(self.path.read_bytes(),old)
            b.call(0x23,ID(1),9999)  # fault still armed: retries did not attempt a save
            self.assertEqual(self.path.read_bytes(),old); self.silent()
            b.call(0x23,ID(1)); self.event(3,3,trade=1,price=8000)
            old=self.path.read_bytes()
        self.path.parent.chmod(0o500)
        try:
            with self.server() as server:
                s,b,c=self.peers(server)
                s.call(0x21,ID(1)); s.call(0x23,ID(1)); b.call(0x23,ID(1)); self.silent()
                self.assertEqual(self.path.read_bytes(),old)
        finally: self.path.parent.chmod(0o700)


if __name__=='__main__': unittest.main(verbosity=2)
