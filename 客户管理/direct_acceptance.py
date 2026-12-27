"""Mac-only, reviewed test pairs to the owner's test number. No real CRM writes."""
from pathlib import Path
from hashlib import sha256
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
import json,http.client,re,threading,time,os
import ycloud_account as account
import ycloud_outbound as out
import ycloud_vault as vault
import direct_language as lang
import direct_voice as speech
import phone_voice
from direct_worker import _parts,_receipt

HOST='127.0.0.1:28781'
ROOT=Path(__file__).resolve().parent
HOME=Path.home()/'Library/Application Support/ZCZ Example'
FIXTURES=ROOT/'销售助手'/'pilot_assets'
CASES=(
 ('中文文字','这是消息同步测试，请不用回复。','This is a message sync test. No reply is needed.','','',''),
 ('图片和配文','这是车辆的照片。','This is a photo of the vehicle.','card.png','image/png','e168089f2b27b2cbe2c9f13c384f18a7dc3a2106b94f9b704a0ddf62c0e94b18'),
 ('视频和配文','这是车辆的视频。','This is a video of the vehicle.','clip.mp4','video/mp4','18a5d6b07597ef3817e70cd924a52329143582b2275b0d46b10b40c1993aaedf'),
 ('语音转文字','请问您需要什么颜色？','What color do you need?','','',''))
LABEL={'unknown':'待测','accepted':'平台已受理','sent':'已发出，待送达','delivered':'已送达','read':'已读','held':'平台审核中','uncertain':'结果待核，勿重发','failed':'未送达'}
DONE=('delivered','read')
SPOKEN={CASES[3][1]:CASES[3][2],'哈喽哈喽':'Hello, hello.'}
def require(v):
    if not v:raise ValueError('请核对验收条件。')

def source():
    """Local production bridge only exposes counters and verified inbound test timings."""
    c=http.client.HTTPConnection('127.0.0.1',28779,timeout=2)
    try:
        c.request('GET','/state')
        r=c.getresponse()
        require(r.status==200)
        d=json.loads(r.read(8192))
        require(all(d[k] is True for k in ('route','active','configured','connected')) and
                not d['error'] and not d['busy'] and 0<=time.time()-d['checkAt']<65)
        at,ms=d['testAt'],d['testMs']
        require(type(at) is int and type(ms) is int and at>0 and 0<=ms<60000)
        # Receiver stores floor(received) and round((received - sendTime)*1000).
        # A whole second boundary may round up. Use an earlier bound in that case.
        stamp=at-ms//1000
        require(0<=time.time()-stamp<86300)
        return stamp
    finally:c.close()

def prepare(i,spoken):
    title,zh,en,file,mime,digest=CASES[i]
    if i==3:
        require(spoken in SPOKEN)
        zh,en=spoken,SPOKEN[spoken]
    foreign=lang.translate(zh,'en')
    require(foreign==en)
    assets=[]
    if file:
        data=(FIXTURES/file).read_bytes()
        require(sha256(data).hexdigest()==digest)
        assets=[(mime,data)]
    job='zc-direct-5701-v1-'+str(i)
    part,=_parts(job,foreign,assets)
    out._review(part['kind'],part['text'],part['data'],part['mime'],digest)
    return job,part,digest

def nonce(i):return 'zc-direct-5701-v1-'+str(i)+'.1'

def receipt(sender,token,key,provider):
    """Read back ONLY the ID returned by this in-memory, one-shot send. Never replay POST."""
    require(type(provider) is str and re.fullmatch('[A-Za-z0-9_-]{1,128}',provider))
    obj=account._request(key,'GET','/v2/whatsapp/messages/'+provider)
    require(obj.get('id')==provider and obj.get('status') in ('accepted','sent','delivered','read','failed')
            and obj.get('from')==out.OWN and obj.get('to')==out.TEST
            and obj.get('wabaId')==sender._waba and obj.get('phoneNumberId',sender._line)==sender._line
            and obj.get('recipientType','individual')=='individual')
    ph,mh=out._identifiers(obj)
    state=obj['status']
    with sender._db() as db:
        sender._bound(db)
        row=sender._lookup(db,out._nonce(token))
        require(row and row['kind']==obj.get('type') and row['provider']==ph and row['mid'] and row['mid']==mh)
        if state!='accepted':
            sender._receipt(db,row['fp'],ph,mh,state)
    return sender.status(token),obj.get('wamid')

class Run:
    def __init__(self,root,config):
        self.lock=threading.RLock()
        self.sender=out.Sender(root,**{k:config[k] for k in ('waba_id','phone_number_id','secret')})
        self.words=''
        self.expires=0
        self.busy=False
        self.notice='可直接测文字、图片和视频。语音可用 iPhone 录好后单独测试。'
        self.rows=[]
        self.ids={}
        self.start=None
        for i,(title,zh,en,*_) in enumerate(CASES):
            self.rows.append(dict(title=title,zh=zh,en=en,status=LABEL[self.sender.status(nonce(i))],ms=None))
        self.locked=not self._modes()
        if self.locked:
            self.notice='已有本轮记录，已停止重复测试。请核对每条回执。'
            if self.rows[3]['status']!='待测':
                self.rows[3].update(zh='语音原句仅在本次会话中显示',en='See WhatsApp for the original text.')
        elif self._modes()==('voice',):self.notice='前三条已送达。可以继续单独测试语音。'
    def _modes(self):
        states=[r['status'] for r in self.rows]
        if all(s==LABEL['unknown'] for s in states):return ('basic','all')
        if all(s in (LABEL['delivered'],LABEL['read']) for s in states[:3]) and states[3]==LABEL['unknown']:
            return ('voice',)
        return ()
    def state(self):
        try:online=bool(source())
        except Exception:online=False
        with self.lock:
            return dict(online=online,busy=self.busy,voice=bool(self.words and self.expires>time.monotonic()),
                        locked=self.locked,modes=self._modes() if not self.locked else (),
                        notice=self.notice,rows=[dict(r) for r in self.rows])
    def voice(self,data,phone=False):
        with self.lock:
            require(not self.locked and not self.busy)
            self.busy=True
            self.words=''
        try:
            if phone:
                data=phone_voice.normalize(data)
            heard=speech.transcribe(data)
            clean=re.sub(r'[ ，、,。？！.!?]','',heard)
            spoken=next((k for k in SPOKEN if k.rstrip('？')==clean),None)
            require(spoken and (spoken!='哈喽哈喽' or not re.search('[？?]',heard)))
            translated=lang.translate(spoken,'en')
            require(translated==SPOKEN[spoken])
            with self.lock:
                self.words=spoken
                self.rows[3].update(zh=spoken,en=translated)
                self.expires=time.monotonic()+900
                self.notice='本机听写通过。「'+spoken+'」译为 '+translated+' 只发译文，录音不外发。'
            return True
        except Exception:
            self.notice='录音未通过。请用 iPhone 的语音备忘录录下完整测试句，选择短录音再试。没有发送。'
            return False
        finally:
            with self.lock:self.busy=False
    def begin(self,data):
        require(type(data) is dict and set(data) in ({'key','free'},{'key','free','mode'},{'key','free','mode','spoken'}) and data['free'] is True)
        mode=data.get('mode','all')
        key=data.pop('key')
        require(type(key) is str and re.fullmatch('[!-~]{12,8192}',key))
        with self.lock:
            require(not self.locked and not self.busy and mode in self._modes())
            require(mode=='basic' or (self.words and self.expires>time.monotonic()))
            require(mode=='basic' or data.get('spoken',CASES[3][1])==self.words)
            self.busy=True
            self.start=time.monotonic()
            self.notice='正在核对业务号和最新来信。'
            threading.Thread(target=self.run,args=(key,mode),daemon=True).start()
    def run(self,key,mode='all'):
        s=self.sender
        try:
            require(mode in self._modes())
            selected={'basic':(0,1,2),'all':(0,1,2,3),'voice':(3,)}[mode]
            stamp=source()
            require(account.verify(key,s._waba,out.OWN)==(s._waba,s._line))
            s.restore_verified_window(own=out.OWN,peer=out.TEST,waba_id=s._waba,phone_number_id=s._line,stamp=stamp)
            # Preflight all pairs & media so any mismatch stops before the first send.
            checked={i:prepare(i,self.words) for i in selected}
            require(3 not in selected or self.expires>time.monotonic())
            post=out.transport(key)
            def request(method,path,body,ct):
                obj=post(method,path,body,ct)
                if path.endswith('/sendDirectly'):self.ids[i]=obj.get('id')
                return obj
            self.locked=True
            for i in selected:
                row=self.rows[i]
                require(source()==stamp and time.monotonic()-self.start<60)
                job,p,digest=checked[i]
                self.notice='正在核实'+row['title']+'的收发结果。'
                row['status']='提交中'
                result=s.send(nonce=p['nonce'],to=out.TEST,text=p['text'],kind=p['kind'],media=p['data'],
                              mime=p['mime'],reviewed_sha256=digest,approved=True,free=True,
                              verify=lambda w,n:account.verify(key,w,n),request=request)
                row['status']=LABEL[result['state']]
                require(not result['duplicate'] and result['state']=='accepted')
                while time.monotonic()-self.start<60:
                    time.sleep(1.1)
                    try:state,mid=receipt(s,p['nonce'],key,self.ids[i])
                    except account.AccountError:continue
                    row['status']=LABEL[state]
                    if state=='failed':raise ValueError
                    if state in DONE:
                        record=dict(nonce=p['nonce'],state=state,mid=mid)
                        evidence=dict(job=job,peer=out.TEST,verified=True,session='test5701',receipts=[record])
                        require(_receipt(evidence,job,out.TEST,'test5701',[p['nonce']])==state)
                        row['ms']=round((time.monotonic()-self.start)*1000)
                        break
                require(row['ms'] is not None and row['ms']<=60000)
            self.notice={'basic':'前三条均在一分钟内取得回执。接下来只测语音，不重发前三条。',
                         'voice':'语音转文字已取得送达或已读回执。前三条没有重发。',
                         'all':'四条均在一分钟内取得送达或已读回执。'}[mode]+' 计时从本机点击测试开始，不含手机提交耗时。'
        except Exception:
            for i,r in enumerate(self.rows):
                if r['status']=='提交中':r['status']=LABEL.get(s.status(nonce(i)),'请核对')
            self.notice=('验收暂停。请核对已提交的消息和回执，不会重发。' if self.locked
                         else '业务号、接收状态或测试条件未通过，请核对。没有发送。')
        finally:
            with self.lock:
                self.ids.clear()
                if mode!='basic':self.words=''
                self.locked=not self._modes()
                self.busy=False

class Handler(BaseHTTPRequestHandler):
    def log_message(self,*a):pass
    def reply(self,status,obj):
        html=type(obj) is bytes
        data=obj if html else json.dumps(obj,ensure_ascii=False).encode()
        self.send_response(status)
        for k,v in {'Content-Type':('text/html' if html else 'application/json')+'; charset=utf-8',
                    'Content-Length':str(len(data)),'Cache-Control':'no-store','Connection':'close',
                    'Content-Security-Policy':"default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; connect-src 'self'; img-src data:; frame-ancestors 'none'; base-uri 'none'; form-action 'none'",
                    'Permissions-Policy':'microphone=(self), camera=(), geolocation=()','Referrer-Policy':'no-referrer',
                    'X-Frame-Options':'DENY','X-Content-Type-Options':'nosniff'}.items():self.send_header(k,v)
        self.end_headers()
        self.wfile.write(data)
    def valid(self):
        return self.headers.get_all('Host')==[HOST] and self.client_address[0]=='127.0.0.1'
    def do_GET(self):
        if not self.valid():return self.reply(403,{})
        if self.path=='/':return self.reply(200,(ROOT/'界面'/'直发验收.html').read_bytes())
        if self.path=='/state' and self.headers.get('Sec-Fetch-Site','same-origin') in ('same-origin','none'):
            return self.reply(200,self.server.runner.state())
        self.reply(404,{})
    def do_POST(self):
        try:
            require(self.valid() and self.headers.get_all('Origin')==['http://'+HOST]
                and self.headers.get_all('X-ZCZ-App')==['direct'] and not self.headers.get_all('Transfer-Encoding')
                and len(self.headers.get_all('Content-Length',[]))==1 and len(self.headers.get_all('Content-Type',[]))==1)
            size=int(self.headers['Content-Length'])
            mime=self.headers.get_content_type()
            voice=self.path=='/voice' and mime=='audio/wav'
            phone=self.path=='/phone' and mime=='application/octet-stream'
            require((phone or voice or self.path=='/run' and mime=='application/json') and
                    0<size<=(phone_voice.MAX_BYTES if phone else 1985536 if voice else 16384))
            self.connection.settimeout(15)
            data=self.rfile.read(size)
            require(len(data)==size)
            runner=self.server.runner
            if phone:ok=runner.voice(data,phone=True)
            elif voice:ok=runner.voice(data)
            else:
                runner.begin(json.loads(data.decode(),object_pairs_hook=out.yc._pairs,parse_constant=out.yc._invalid))
                ok=True
            value=dict(ok=ok,notice=runner.notice)
        except Exception:return self.reply(400,dict(ok=False,notice='条件未满足或已提交，请核对页面。'))
        self.reply(200,value)

class Local(ThreadingHTTPServer):
    def handle_error(self,*a):pass

if __name__=='__main__':
    os.umask(0o077)
    with Local(('127.0.0.1',28781),Handler) as server:
        cfg=vault.load_config()
        require(cfg and cfg['waba_id']==(ROOT/'销售助手/var/pilot/expected-waba').read_text().strip())
        server.runner=Run(HOME,cfg)
        server.serve_forever()
