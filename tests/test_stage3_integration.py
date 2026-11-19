#!/usr/bin/env python3
"""Actual C server + three C CLIs + A listener. B integration, loopback only."""
import contextlib
import os
from pathlib import Path
import queue
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest

SERVER, CLIENT, LISTENER, FAULT = (Path(sys.argv.pop(1)).resolve() for _ in range(4))
args=sys.argv[:]
try:
    sys.argv=[args[0],str(SERVER),str(CLIENT)]
    import test_client as h
    sys.argv=[args[0],str(SERVER),str(FAULT)]
    import test_stage3_server as b
finally:
    sys.argv=args

class Listener:
    def __init__(self,port=None):
        if port is None:
            with socket.socket(socket.AF_INET,socket.SOCK_DGRAM) as probe:
                probe.bind(('127.0.0.1',0));port=probe.getsockname()[1]
        self.port=port;self.process=None;self.threads=[];self.history=[]
        self.out=queue.Queue();self.err=queue.Queue();self.closed=False

    def read(self,stream,q):
        try:
            for text in stream:
                text=text.rstrip('\n');self.history.append(text);q.put(text)
        finally: q.put(None)

    def __enter__(self):
        self.process=subprocess.Popen([str(LISTENER),'--bind','127.0.0.1','--port',str(self.port)],
            stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True,encoding='utf-8')
        for stream,q in ((self.process.stdout,self.out),(self.process.stderr,self.err)):
            t=threading.Thread(target=self.read,args=(stream,q),daemon=True);t.start();self.threads.append(t)
        try: self.line(f'READY bind=127.0.0.1 port={self.port}')
        except BaseException:
            self.cleanup();raise
        return self

    def line(self,expected,stderr=False):
        q=self.err if stderr else self.out
        try: actual=q.get(timeout=5)
        except queue.Empty: raise AssertionError(f'listener timeout: {expected}; {self.history}')
        assert actual==expected,(actual,expected,self.history)

    def silent(self):
        for q in (self.out,self.err):
            try: extra=q.get(timeout=.08)
            except queue.Empty: continue
            raise AssertionError(f'unexpected listener output: {extra}; {self.history}')
        assert self.process.poll() is None

    def event(self,kind,event,item=1,trade=0,price='88.00'):
        self.line(f'EVENT {kind} event={event} item={item} trade={trade} seller=1 buyer={2 if trade else 0} price={price} title=二手显示器')

    def stop(self):
        if self.closed:return
        try:
            self.process.send_signal(signal.SIGTERM)
            assert self.process.wait(timeout=5)==0,self.history
            self.line('STOP');self.line(None);self.line(None,stderr=True)
        finally:self.cleanup()

    def cleanup(self):
        if self.closed:return
        self.closed=True
        if self.process.poll() is None:
            self.process.kill();self.process.wait(timeout=3)
        for t in self.threads:t.join(timeout=2);assert not t.is_alive()
        self.process.stdout.close();self.process.stderr.close()
        for line in self.history: print('LISTENER',line,flush=True)
        assert not any('Sanitizer' in line or 'runtime error:' in line for line in self.history)

    def __exit__(self,*unused):self.stop()

class Integration(unittest.TestCase):
    def setUp(self):
        self.stack=contextlib.ExitStack();self.addCleanup(self.stack.close)
        self.directory=self.stack.enter_context(tempfile.TemporaryDirectory(prefix='mcm-s3-integrated-'))

    def command(self,client,command,*expected):
        start=len(client.history);client.send(command+'\n');client.expect(r'mcm> ')
        result=client.history[start:].decode()
        print('CLI',command.splitlines()[0],'=>',result.strip(),flush=True)
        for text in expected:self.assertIn(text,result)
        return result

    def client(self,server,stack,name):
        client=h.Client(server.port,3000);stack.callback(client.close);client.expect(r'mcm> ')
        for _ in range(50):
            output=self.command(client,'login\n'+name+'\ndemo123')
            if 'LOGIN_OK' in output:return client
            self.assertIn('code=1003',output)
            time.sleep(.01)
        self.fail('old login was not released')

    def peers(self,server,stack):
        return tuple(self.client(server,stack,name) for name in ('demo_seller','demo_buyer1','demo_buyer2'))

    def post(self,seller,status='POST_OK'):
        return self.command(seller,'post\n二手显示器\n九成新\n88',status)

    def test_real_clients_listener_restart_and_lost_notification(self):
        with Listener() as listener:
            with b.Server(self.directory,listener.port) as server, contextlib.ExitStack() as clients:
                s,buyer,c=self.peers(server,clients)
                with socket.socket(socket.AF_INET,socket.SOCK_DGRAM) as noise:
                    noise.sendto(bytes(100),('127.0.0.1',listener.port))
                listener.line('DROP reason=MAGIC',stderr=True)
                self.post(s);listener.event('NEW_ITEM',1)
                self.command(buyer,'offer 1 80','OFFER_OK offer_id=1')
                self.command(c,'offer 1 82','OFFER_OK offer_id=2')
                self.command(s,'reject 2','REJECT_OK');self.command(s,'reject 2','REJECT_OK')
                self.command(c,'offer 1 83','OFFER_OK offer_id=3')
                listener.silent()
                self.command(s,'accept 1','ACCEPT_OK trade_id=1','state=RESERVED')
                listener.event('RESERVED',2,trade=1,price='80.00')
                self.command(c,'offers sent','state=REJECTED','state=INVALIDATED')
                self.command(s,'accept 1','ACCEPT_OK trade_id=1');listener.silent()
                self.command(c,'confirm 1','BUSINESS_ERROR code=2004')
                self.command(s,'confirm 1','seller_confirmed=1 buyer_confirmed=0')
                self.command(s,'confirm 1','seller_confirmed=1 buyer_confirmed=0');listener.silent()
                buyer.quit()
                buyer=self.client(server,clients,'demo_buyer1')
                self.command(buyer,'trades','trade_id=1','seller_confirmed=1 buyer_confirmed=0')
                for client in (s,buyer,c):client.quit()
            listener.silent()
            with b.Server(self.directory,listener.port) as server, contextlib.ExitStack() as clients:
                s,buyer,c=self.peers(server,clients)
                self.command(buyer,'trades','trade_id=1','price=80.00','seller_confirmed=1 buyer_confirmed=0')
                self.command(c,'offers sent','state=REJECTED','state=INVALIDATED')
                listener.silent()
                self.command(buyer,'confirm 1','state=COMPLETED','seller_confirmed=1 buyer_confirmed=1')
                listener.event('COMPLETED',3,trade=1,price='80.00')
                self.command(buyer,'confirm 1','state=COMPLETED');listener.silent()
                for client in (s,buyer,c):client.quit()
            with b.Server(self.directory,listener.port) as server, contextlib.ExitStack() as clients:
                s,buyer,c=self.peers(server,clients)
                self.command(s,'trades','state=COMPLETED','seller_confirmed=1 buyer_confirmed=1')
                self.post(s);listener.event('NEW_ITEM',4,item=2)
                listener.stop()
                self.post(s)  # event 5 deliberately unobserved: receiving endpoint is closed
                self.command(buyer,'items','count=3')
                with Listener(listener.port) as resumed:
                    resumed.silent()  # no backfill of missed events
                    self.post(s);resumed.event('NEW_ITEM',6,item=4);resumed.silent()
                self.assertEqual(b.snapshot(Path(self.directory)/'data/runtime/market.snapshot')[0],(4,3,1,6))
                for client in (s,buyer,c):client.quit()

    def test_save_failure_visible_to_real_cli_without_success_event(self):
        for action in ('post','accept','confirm'):
            with self.subTest(action=action), tempfile.TemporaryDirectory(prefix='mcm-s3-rollback-cli-') as directory, Listener() as listener:
                with b.Server(directory,listener.port,options=['--no-udp']) as server, contextlib.ExitStack() as clients:
                    s,buyer,c=self.peers(server,clients)
                    self.post(s);self.command(buyer,'offer 1 80','OFFER_OK')
                    if action=='confirm':
                        self.command(s,'accept 1','ACCEPT_OK');self.command(s,'confirm 1','CONFIRM_OK')
                    for client in (s,buyer,c):client.quit()
                path=Path(directory)/'data/runtime/market.snapshot';old=path.read_bytes();listener.silent()
                with b.Server(directory,listener.port,binary=FAULT,env={'MCM_TEST_SNAPSHOT_FAULT':'rename'}) as server, contextlib.ExitStack() as clients:
                    s,buyer,c=self.peers(server,clients)
                    who=buyer if action=='confirm' else s
                    command={'post':'post\n二手显示器\n九成新\n88','accept':'accept 1','confirm':'confirm 1'}[action]
                    result=self.command(who,command,'BUSINESS_ERROR code=9999','snapshot save failed')
                    self.assertNotIn({'post':'POST_OK','accept':'ACCEPT_OK','confirm':'CONFIRM_OK'}[action],result)
                    self.assertEqual(path.read_bytes(),old);listener.silent()
                    self.command(s,'items','count=1')
                    self.command(who,command,{'post':'POST_OK item_id=2','accept':'ACCEPT_OK trade_id=1','confirm':'CONFIRM_OK'}[action])
                    if action=='post':listener.event('NEW_ITEM',2,item=2)
                    elif action=='accept':listener.event('RESERVED',2,trade=1,price='80.00')
                    else:listener.event('COMPLETED',3,trade=1,price='80.00')
                    listener.silent()
                    for client in (s,buyer,c):client.quit()

if __name__=='__main__':unittest.main(verbosity=2)
