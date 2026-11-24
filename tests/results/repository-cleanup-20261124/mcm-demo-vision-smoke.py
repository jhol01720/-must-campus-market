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

with running(ai=True):
    for _ in range(150):
        try:
            ready=httpx.get('http://127.0.0.1:11435/api/version',timeout=1)
            if ready.status_code==200:break
        except httpx.HTTPError:pass
        time.sleep(.1)
    else:raise AssertionError('Ollama startup timeout')
    with client('user3') as user:
        photo=root/'tests/enhanced/fixtures/book.jpg'
        with photo.open('rb') as f:
            response=user.post('/api/images',files={'file':('book.jpg',f,'image/jpeg')})
        assert response.status_code==200,response.text
        ref=response.json()['ref']
        job=post(user,'/vision',{'images':[ref],'draft_id':'cleanup-check','version':1})
        start=time.monotonic()
        while time.monotonic()-start<100:
            response=user.get('/api/vision/'+job['job_id']);assert response.status_code==200,response.text
            status=response.json()
            if status['status']!='pending':break
            time.sleep(.5)
        assert status['status']=='done',status
        assert status['result']['title'] and isinstance(status['result']['description'],str)
        passed('real HTTP image upload and local Qwen draft generation')
        (logs/'vision-http.json').write_text(json.dumps({'result':'passed','sample':'tests/enhanced/fixtures/book.jpg (synthetic fixture)','draft':status['result'],'seconds':round(time.monotonic()-start,2),'model_weights':'reused already installed local Qwen weights','scope':'real local inference, not accuracy benchmark'},ensure_ascii=False,indent=2)+'\n')
