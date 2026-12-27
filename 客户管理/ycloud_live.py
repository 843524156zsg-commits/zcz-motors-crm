"""ZCZ CRM live receiver. No outbox. No public CRM routes or customer logs."""
from datetime import datetime
from hashlib import sha256
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import hmac, http.client, json, os, re, secrets, signal, ssl, struct, subprocess, threading, time
import ycloud_account as account
import ycloud_crm as crm
import ycloud_tunnel as tunnel
import ycloud_vault as vault
import inbound_assets

ROOT=Path(__file__).resolve().parent
OWN='+642100006501'
ADMIN='127.0.0.1:28779'
SITE='https://notify.example.invalid'
import shutil
NODE=Path(shutil.which('node') or Path.home()/'.local/bin/node')
def mac(key,s):
    return hmac.digest(key,s.encode(),'sha256').hex()

def unseal(key,nonce,aad,data):
    extra=aad.encode('ascii')
    blob=bytes.fromhex(mac(key,'delivery-v1'))+bytes.fromhex(nonce)+struct.pack('>I',len(extra))+extra+data
    r=subprocess.run([str(NODE),str(ROOT/'ycloud_unseal.mjs')],input=blob,stdout=subprocess.PIPE,
                     stderr=subprocess.DEVNULL,cwd=ROOT,env={'PATH':'/usr/bin:/bin'},timeout=4)
    if r.returncode or not r.stdout:
        raise PermissionError
    return r.stdout

def post(origin,path,obj,key):
    if origin!=SITE or path not in ('/gate','/probe'):
        raise ValueError
    raw=json.dumps(obj,separators=(',',':'))
    c=http.client.HTTPSConnection(origin[8:],443,timeout=10,context=ssl.create_default_context())
    try:
        c.request('POST',path,raw.encode(),{'Content-Type':'application/json','X-ZCZ-Auth':mac(key,path+'\n'+raw)})
        r=c.getresponse()
        val=r.read(128)
        expected=mac(key,'registered\n'+raw if path=='/gate' else 'verified\n'+obj['challenge'])
        if r.status!=200 or not hmac.compare_digest(expected.encode(),val):
            raise ConnectionError('拒绝中转响应',r.status)
    finally:
        c.close()

class Bridge:
    def __init__(self,route,config,root=ROOT):
        if route['origin']!=SITE: raise ValueError('未登记的服务')
        self.route=route
        self.key=bytes.fromhex(route['route_key'])
        self.config=config
        self.root=root
        self.guard=threading.RLock()
        self.stop=threading.Event()
        self.changed=threading.Event()
        self.media_wake=threading.Event()
        self.media_key=None
        self.media_counts=None
        self.media_error=''
        self.media_auth_error=''
        self.target=None
        self.challenge=None
        self.error=''
        self.net_error=''
        # Track only exact event body digests. A retry can have a new
        # transport nonce and signature. Never retain failed customer data.
        self.failed_events=set()
        self.busy=False
        self.connected=self.active=False
        self.last_check=self.test_at=self.last_at=0
        self.test_ms=-1
        self.counts=dict(messages=0,receipts=0,duplicates=0)
        self.stage='idle'
        self.probe_stage='none'
        self.seen={}
        self.slots=threading.BoundedSemaphore(6)
        self.expected=(root/'销售助手/var/pilot/expected-waba').read_text().strip()
        if not re.fullmatch('[0-9]{1,32}',self.expected) or config and config['waba_id']!=self.expected:
            raise ValueError('原号配置需要核对')
        self.pending=root/'.接收待核'
    @property
    def event_error(self):
        n=len(self.failed_events)
        return f'{n} 条通知尚未核对成功，等待重试或人工核查。' if n else ''
    def state(self):
        sync=0
        try:
            d=json.loads((self.root/'.同步回执.json').read_text())
            if d.get('ok') and d['last']['ok'] and d['last']['published']:
                sync=int(datetime.fromisoformat(d['last']['published'].replace('Z','+00:00')).timestamp())
        except Exception: pass
        with self.guard:
            return dict(route=bool(self.target and 0<=time.time()-self.last_check<65),
                checkAt=self.last_check,connected=self.connected,active=self.active,busy=self.busy,
                media=self.media_counts,mediaAuthorized=bool(self.media_key),
                mediaError=self.media_auth_error or self.media_error,
                error=self.error or self.net_error or self.event_error,testAt=self.test_at,testMs=self.test_ms,
                lastAt=self.last_at,phoneSynced=sync,configured=bool(self.config),**self.counts)
    def media_auth(self,key=None):
        # Separate from enabling notifications. Never write the API key to disk.
        with self.guard:
            if self.busy:return
            self.media_key=None
            self.media_auth_error=''
            if key is None:return
            cfg=self.config
            if not cfg or self.stop.is_set():
                self.media_auth_error='请先核验原业务号。'
                return
            self.busy=True
        try:
            identity=account.verify(key,self.expected,OWN)
            with self.guard:
                if (identity!=(cfg['waba_id'],cfg['phone_number_id'])
                        or self.config!=cfg or self.stop.is_set()):
                    self.media_auth_error='业务号码不一致，未授权下载。'
                    return
                self.media_key=key
                self.media_wake.set()
        except Exception:
            self.media_auth_error='下载授权核验失败，请核对企业账号和密钥。'
        finally:
            with self.guard:
                self.busy=False
    def process_media(self):
        # Drain on restart and on each inbound wakeup. Timed wakeups check
        # the private local retry queue only. Never wait inside accept().
        while not self.stop.is_set():
            self.media_wake.clear()
            try:
                while not self.stop.is_set():
                    if not inbound_assets.process_one(self.root,api_key=self.media_key):break
                self.media_counts=inbound_assets.stats(self.root)
                self.media_error=''
            except Exception:
                self.media_error='附件队列暂不可用，将自动重试。'
            self.media_wake.wait(10)
    def connect(self,key):
        with self.guard:
            if self.busy or not self.state()['route']:return
            self.busy=True
            self.media_key=None
            self.connected=self.active=False
            self.error=''
        try:
            waba,line=account.verify(key,self.expected,OWN)
            url=SITE+'/hooks/ycloud/'+self.route['hook']
            self.connected=True
            cfg=self.config
            if not cfg:
                if self.pending.exists():
                    raise account.AccountError('上次创建通知的结果未核实，已暂停重复创建。')
                with self.pending.open('x') as f:f.write('请核对通知状态，暂勿重复创建。')
                endpoint,secret=account.provision(key,url)
                cfg=dict(endpoint_id=endpoint,secret=secret,waba_id=waba,phone_number_id=line)
                vault.save_config(cfg)
                if vault.load_config()!=cfg:raise vault.VaultError('钥匙串回读失败。')
                self.config=cfg
                self.pending.unlink()
            if cfg['waba_id']!=waba or cfg['phone_number_id']!=line:
                self.connected=False
                raise account.AccountError('号码标识发生变化，已停止。')
            if not self.state()['route']:
                raise account.AccountError('连接暂时中断，请在恢复后重新核实。')
            self.active=account.set_active(key,url,cfg['endpoint_id'],True)
        except (account.AccountError,vault.VaultError) as e:
            self.error=str(e)
        except Exception:self.error='连接结果待核，请先检查本机接收状态。'
        finally:
            key=None
            self.busy=False
    def target_changed(self,origin):
        with self.guard:
            self.target=origin
            self.last_check=0
            self.changed.set()
    def pulse(self):
        next_renew=0
        prev=None
        while not self.stop.is_set():
            self.changed.clear()
            target=self.target
            delay=3
            if target:
                try:
                    self.stage='register'
                    if target!=prev or time.monotonic()>=next_renew:
                        post(SITE,'/gate',dict(ts=int(time.time()*1000),target=target),self.key)
                        next_renew=time.monotonic()+110
                        prev=target
                    self.stage='probe'
                    self.challenge=secrets.token_hex(16)
                    post(SITE,'/probe',dict(ts=int(time.time()*1000),challenge=self.challenge),self.key)
                    with self.guard:
                        if self.target==target:
                            self.net_error=''
                            self.last_check=int(time.time())
                            self.stage='ok'
                            delay=25
                except Exception as e:
                    self.net_error='正在重新连接专用收件通道。'
                    self.last_check=0
                    self.stage+='-'+type(e).__name__+('-'+str(e.args[1]) if len(e.args)>1 and type(e.args[1])==int else '')
                    delay=8
                finally:self.challenge=None
            self.changed.wait(delay)
    def accept(self,headers,cipher):
        def one(name):
            items=headers.get_all(name,[])
            if len(items)!=1:raise PermissionError
            return items[0]
        kind,now,iv,proof=map(one,['X-Kind','X-Now','X-Nonce','X-Proof'])
        if kind not in ('check','event') or not re.fullmatch('[0-9]{13}',now) or abs(int(now)-time.time()*1000)>45000:raise PermissionError
        if not re.fullmatch('[0-9a-f]{24}',iv) or len(proof)>4096 or not proof.isascii():raise PermissionError
        proof='' if proof=='-' else proof
        aad='\n'.join((kind,now,iv,proof))
        if not self.slots.acquire(blocking=False):raise OSError
        try:
            raw=unseal(self.key,iv,aad,cipher)
        finally:self.slots.release()
        with self.guard:
            if iv in self.seen:raise PermissionError
            self.seen={k:v for k,v in self.seen.items() if time.monotonic()-v<100}
            self.seen[iv]=time.monotonic()
            if kind=='check':
                if not self.challenge or proof or not hmac.compare_digest(raw,self.challenge.encode()):raise PermissionError
                self.challenge=None
            else:
                cfg=self.config
                if not cfg:raise OSError
                try:
                    info=crm.receive(raw,{'Content-Type':'application/json','YCloud-Signature':proof},
                        secret=cfg['secret'],waba_id=cfg['waba_id'],phone_number_id=cfg['phone_number_id'],own=OWN,root=self.root)
                except (ValueError,OSError):
                    self.failed_events.add(sha256(raw).digest())
                    raise
                t=time.time()
                if info['test'] and info['kind']=='in':
                    stamp=info['stamp']
                    if stamp>getattr(self,'test_stamp',0):
                        self.test_at=int(t)
                        self.test_stamp=stamp
                        self.test_ms=round((t-stamp)*1000)
                if not info['ignored']:
                    if info['kind']=='in':self.media_wake.set()
                    for k in self.counts:self.counts[k]+=info[k]
                    self.last_at=int(t)
                    # Only a verified commit (or a verified duplicate) of
                    # this exact event can resolve its own outstanding error.
                    if self.failed_events and any(info[k] for k in self.counts):
                        self.failed_events.discard(sha256(raw).digest())
                if not info['ignored'] or info['test']:self.active=self.connected=True
            return mac(self.key,'ok\n'+aad)

class Server(ThreadingHTTPServer):
    request_queue_size=32
    def handle_error(self,*args):pass

class Local(BaseHTTPRequestHandler):
    def log_message(self,*args):pass
    def setup(self):
        self.request.settimeout(10)
        super().setup()
    def write(self,status,body=b'',mime='text/plain',ack=None):
        self.send_response_only(status)
        self.send_header('Cache-Control','no-store')
        self.send_header('Connection','close')
        self.send_header('X-Content-Type-Options','nosniff')
        self.send_header('X-Frame-Options','DENY')
        self.send_header('Referrer-Policy','no-referrer')
        self.send_header('Content-Type',mime+'; charset=utf-8')
        self.send_header('Content-Length',str(len(body)))
        if ack:self.send_header('X-ZCZ-Ack',ack)
        self.end_headers()
        self.wfile.write(body)
        self.close_connection=True
    def body(self,mime,limit):
        sizes=self.headers.get_all('Content-Length',[])
        if (len(sizes)!=1 or self.headers.get_all('Content-Type')!=[mime] or
            self.headers.get('Transfer-Encoding') or not sizes[0].isdigit() or not 1<=int(sizes[0])<=limit):
            raise ValueError
        data=self.rfile.read(int(sizes[0]))
        if len(data)!=int(sizes[0]):raise ValueError
        return data
    def do_GET(self):self.write(404)

class Intake(Local):
    def do_POST(self):
        if self.path!='/receive':return self.write(404)
        self.server.bridge.probe_stage='arrived'
        try:
            data=self.body('application/octet-stream',3145728+16)
            self.server.bridge.probe_stage='decoding'
            ack=self.server.bridge.accept(self.headers,data)
        except PermissionError:
            self.server.bridge.probe_stage='denied'
            return self.write(403)
        except ValueError:return self.write(400)
        except Exception as e:
            self.server.bridge.probe_stage=type(e).__name__
            return self.write(503)
        self.server.bridge.probe_stage='ack'
        self.write(200,ack=ack)

class Dashboard(Local):
    def check(self):
        return (self.headers.get_all('Host')==[ADMIN] and self.client_address[0]=='127.0.0.1'
            and self.headers.get('Sec-Fetch-Site','none') in ('none','same-origin') and
            (not self.headers.get_all('Origin') or self.headers.get_all('Origin')==['http://'+ADMIN]))
    def status_page(self):
        self.write(200,json.dumps(self.server.bridge.state()).encode(),'application/json')
    def do_GET(self):
        # Allow a normal top-level link from another tab to this static shell.
        # State, diagnostics and writes still require a same-origin request.
        if (self.path=='/' and self.headers.get_all('Host')==[ADMIN] and self.client_address[0]=='127.0.0.1'
                and self.headers.get('Sec-Fetch-Dest','document')=='document'):
            return self.write(200,(ROOT/'界面/接收.html').read_bytes(),'text/html')
        if not self.check():return self.write(403)
        if self.path=='/state':return self.status_page()
        if self.path=='/health':
            return self.write(200,(self.server.bridge.stage+' '+self.server.bridge.probe_stage).encode())
        self.write(404)
    def do_POST(self):
        if (self.path not in ('/connect','/media-auth','/media-stop') or not self.check() or self.headers.get_all('Origin')!=['http://'+ADMIN]
            or self.headers.get_all('X-ZCZ-App')!=['live']):return self.write(403)
        try:
            params=json.loads(self.body('application/json',10000))
            if self.path=='/media-stop':
                if params!={}:raise ValueError
            elif not isinstance(params,dict) or set(params)!= {'key'} or not isinstance(params['key'],str):raise ValueError
        except Exception:return self.write(400)
        if self.path=='/connect':self.server.bridge.connect(params.pop('key'))
        else:self.server.bridge.media_auth(params.pop('key',None))
        self.status_page()

def start():
    os.umask(0o077)
    bridge=Bridge(vault.load_route(),vault.load_config())
    servers=[Server(('127.0.0.1',28779),Dashboard),Server(('127.0.0.1',28780),Intake)]
    def launch(fn,*args):
        t=threading.Thread(target=fn,args=args,daemon=True)
        t.start()
        return t
    for server in servers:
        server.bridge=bridge
        launch(server.serve_forever)
    signal.signal(signal.SIGTERM,lambda *_:bridge.stop.set())
    signal.signal(signal.SIGINT,lambda *_:bridge.stop.set())
    launch(bridge.pulse)
    launch(bridge.process_media)
    th=launch(tunnel.run,28780,bridge.target_changed,bridge.stop)
    while not bridge.stop.wait(2):
        if not th.is_alive():raise RuntimeError('收件通道中断')
    bridge.changed.set()
    bridge.media_key=None
    bridge.media_wake.set()
    th.join(6)
    for s in servers:
        s.shutdown()
        s.server_close()
if __name__=='__main__':start()
