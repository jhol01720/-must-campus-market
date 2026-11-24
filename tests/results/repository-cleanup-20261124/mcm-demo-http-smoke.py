from pathlib import Path
import contextlib,json,os,re,signal,socket,subprocess,sys,time,uuid
import httpx
root=Path.cwd()
logs=root/'tests/results/repository-cleanup-20261124'
data=root/'data/runtime/cleanup-smoke'
checks=[]
def free_port():
    with socket.socket() as s:
        s.bind(('127.0.0.1',0));return s.getsockname()[1]
port,tcp=free_port(),free_port()
url=f'http://127.0.0.1:{port}'
def passed(name):
    checks.append(name);print('PASS',name,flush=True)
@contextlib.contextmanager
def running(ai=False):
    args=[str(root/'.venv/bin/python'),'scripts/run_web_demo.py','--port',str(port),'--tcp-port',str(tcp),'--data-dir',str(data)]
    if not ai:args.append('--no-ai')
    with (logs/('startup-ai.log' if ai else 'startup.log')).open('w') as f:
        p=subprocess.Popen(args,stdout=f,stderr=subprocess.STDOUT)
        try:
            for _ in range(150):
                assert p.poll() is None,'launcher exited early'
                try:
                    if httpx.get(url+'/api/health',timeout=1).status_code==200:break
                except httpx.HTTPError:pass
                time.sleep(.1)
            else:raise AssertionError('startup timeout')
            yield
        finally:
            if p.poll() is None:p.send_signal(signal.SIGINT)
            p.wait(timeout=20)
            assert p.returncode==0,p.returncode
    for checkport in (port,tcp):
        with socket.socket() as s:
            assert s.connect_ex(('127.0.0.1',checkport))!=0,'leftover listener'
    passed('launcher stops HTTP and C child processes')
@contextlib.contextmanager
def client(name):
    c=httpx.Client(base_url=url,headers={'x-mcm-client':'web'},timeout=15)
    response=c.post('/api/login',json={'username':name,'password':'test123'})
    assert response.status_code==200,response.text
    try:
        yield c
    finally:
        c.close()
def post(c,path,payload=None,expected=200):
    r=c.post('/api'+path,json=payload or {},headers={'x-operation-id':str(uuid.uuid4())})
    assert r.status_code==expected,(path,r.status_code,r.text)
    return r.json()
with running():
    page=httpx.get(url)
    assert page.status_code==200 and '<html' in page.text.lower()
    assets=re.findall(r'(?:src|href)="(/assets/[^\"]+)"',page.text)
    assert assets and all(httpx.get(url+x).status_code==200 for x in assets)
    passed('HTTP homepage and production JS/CSS assets')
    with client('user1') as seller,client('user2') as buyer:
        passed('seller and buyer login through real HTTP')
        iid=post(seller,'/items',{'title':'运行验证台灯','description':'测试数据','price_cents':4000})['item_id']
        oid=post(buyer,f'/items/{iid}/inquiry')['offer_id'];base=f'/offers/{oid}'
        post(buyer,base+'/messages',{'text':'可以线下看一下吗？'})
        post(buyer,base+'/price',{'price_cents':3800,'version':0})
        post(seller,base+'/agree',{'version':1})
        post(buyer,base+'/price',{'price_cents':3500,'version':1})
        thread=buyer.get('/api'+base+'/conversation').json()
        assert thread['version']==2 and not thread['buyer_agreed'] and not thread['seller_agreed']
        post(seller,base+'/agree',{'version':1},409)
        assert post(seller,base+'/agree',{'version':2})['trade_id']==0
        tid=post(buyer,base+'/agree',{'version':2})['trade_id']
        assert tid
        passed('inquiry, chat, repricing clears consent, stale agreement rejected, two-party reservation')
        post(seller,f'/trades/{tid}/complete',expected=403)
        assert post(buyer,f'/trades/{tid}/complete')['state']==3
        passed('only buyer completes handoff')
        iid2=post(seller,'/items',{'title':'运行验证教材','price_cents':2500})['item_id']
        oid2=post(buyer,f'/items/{iid2}/offers',{'price_cents':2000})['offer_id']
        post(seller,f'/offers/{oid2}/agree')
        tid2=post(buyer,f'/offers/{oid2}/agree')['trade_id']
        assert post(buyer,f'/trades/{tid2}/cancel')['state']==4
        assert post(seller,f'/trades/{tid2}/relist')=={'item_id':iid2,'state':1}
        passed('cancel handoff and seller relists same item ID')
with running():
    with client('user1') as seller:
        state=seller.get('/api/market').json()
        trades={t['trade_id']:t for t in state['trades']}
        assert trades[tid]['state']==3 and trades[tid2]['state']==4
        passed('restart restores completed and cancelled transactions')
(logs/'http-smoke.json').write_text(json.dumps({'checks':checks,'result':'passed','base_url':url,'data':'isolated temporary data'},ensure_ascii=False,indent=2)+'\n')
