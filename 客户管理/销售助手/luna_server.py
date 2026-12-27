"""Fixed fictional templates only. The local translator never gets a CRM database or channel client."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from http.cookies import SimpleCookie
from pathlib import Path
import json,os,re,secrets,signal,sys,threading,time
from trial_terms import REGIONAL, BUDGET
from luna_trial import Trial
import motor_language as motor
from luna_runner import CASES, MODEL, Stop, run
ROOT=Path(__file__).resolve().parent
HOST='127.0.0.1'
PORT=18778
LIMIT=16

class Engine:
    def __init__(self,invoke=run):
        self.invoke=invoke
        self.serial=threading.Lock()
        self.message='尚未在本进程验证。真实客户资料不参与。'
        self.verified=False
        self.attempts=0
        self.sample=[]
        self.ready_at=0
    def info(self):
        ready=self.verified and time.monotonic()-self.ready_at<7200
        detail=self.message if ready or not self.verified else '本轮已结束。请重新启动试用。'
        return dict(model='GPT-6 Luna',modelId=MODEL,verified=ready,detail=detail,
                    usage=f'ChatGPT Pro 普通速度 · 本轮请求 {self.attempts}/{LIMIT} · 单次费用未知。')
    def _call(self,name,background=()):
        if self.attempts>=LIMIT:
            self.message='已到本轮试译上限。请先核对用量。'
            self.verified=False
            return
        self.attempts+=1
        try:
            d=self.invoke(name,background=background) if background else self.invoke(name)
            if d['resolved']!=MODEL or d['selected']!=MODEL or d['provider']!='openai':
                raise Stop('客户端模型不符。已停用。')
            self.sample.append((name,d['elapsedMs']))
            return d['result']
        except Stop as e:self.message=str(e)
        except Exception:self.message='试译失败，未切换其他接口。'
        self.verified=False
    def start(self):
        with self.serial:
            self.verified=False
            for case in ('in','out'):
                if not self._call(case):return False
            self.message=('本轮英文询盘和中文报价实测分别用时 %.2f 秒、%.2f 秒。仅试译预设询盘、报价、预算及汽车座位问句。'%
                          (self.sample[-2][1]/1000,self.sample[-1][1]/1000))
            self.ready_at=time.monotonic()
            self.verified=True
            return True
    def translate(self,text,source,target,context=()):
        # Neither browser input nor histories leave the process. Rebuild fixtures solely from CASES.
        name=next((k for k,v in CASES.items() if v==(text,source,target)),None)
        if name is None:return None
        with self.serial:
            if self.info()['verified']:
                # Context is rebuilt from allowed IDs, never browser free text.
                allowed={v[0]:k for k,v in CASES.items() if (target if source=='zh-CN' else source) in v[1:]}
                prior=tuple(allowed[t] for t in context[-6:] if isinstance(t,str) and t in allowed and t!=text)
                return self._call(name,prior) if prior and self.invoke is run else self._call(name)

class Server(ThreadingHTTPServer):
    daemon_threads=True
    allow_reuse_address=False
    def __init__(self,engine,port=PORT):
        self.engine=engine
        self.sessions={}
        self.lock=threading.Lock()
        super().__init__((HOST,port),Handler)
        self.host=HOST+':'+str(self.server_port)
    def get_session(self,sid,new=False):
        with self.lock:
            if sid in self.sessions:return sid,self.sessions[sid]
            if not new or len(self.sessions)>=16:return None,None
            sid=secrets.token_hex(32)
            a=self.sessions[sid]=Trial(self.engine)
            return sid,a
    def handle_error(self,*a):pass
    def server_close(self):
        with self.lock:
            for t in self.sessions.values():t.close()
            self.sessions.clear()
        super().server_close()

class Handler(BaseHTTPRequestHandler):
    def setup(self):
        super().setup();self.connection.settimeout(6)
    def log_message(self,*a):pass
    def reply(self,code,data=None,mime='application/json',cookie=None):
        if data is None:data={'ok':False,'error':'请在本机重新打开试用页面。'}
        if not isinstance(data,bytes):data=json.dumps(data,ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header('Content-Type',mime+'; charset=utf-8')
        self.send_header('Content-Length',str(len(data)))
        self.send_header('Cache-Control','no-store')
        self.send_header('Referrer-Policy','no-referrer')
        self.send_header('X-Content-Type-Options','nosniff')
        self.send_header('Content-Security-Policy',"default-src 'none'; style-src 'self'; script-src 'self'; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'")
        if cookie:self.send_header('Set-Cookie',f'zcz_luna={cookie}; Path=/; HttpOnly; SameSite=Strict')
        self.end_headers();self.wfile.write(data)
    def valid(self,write=False):
        h=self.headers
        if h.get_all('Host')!=[self.server.host] or h.get('X-Forwarded-For') or h.get('Forwarded'):return False
        if not write and self.path=='/':return True
        if h.get('Sec-Fetch-Site','none') not in ('none','same-origin'):return False
        return not write or (h.get_all('Origin')==['http://'+self.server.host] and h.get_all('X-ZCZ-Trial')==['1'])
    def session(self,create=False):
        try:k=SimpleCookie(self.headers.get('Cookie',''))['zcz_luna'].value
        except Exception:k=''
        return self.server.get_session(k,create)
    def do_GET(self):
        if not self.valid():return self.reply(403)
        files={'/':('luna.html','text/html'),'/luna.js':('luna.js','text/javascript'),'/luna.css':('luna.css','text/css')}
        if self.path=='/api/state':
            _,s=self.session()
            if not s:return self.reply(403)
            return self.reply(200,s.state())
        if self.path=='/api/examples':
            _,s=self.session()
            if not s:return self.reply(403)
            return self.reply(200,dict(regional={k:v[0] for k,v in REGIONAL.items()},budget=BUDGET,vehicles={k:v[0] for k,v in motor.EXAMPLES.items()},seats=motor.SEATS))
        if self.path not in files:return self.reply(404)
        sid=None
        if self.path=='/':
            sid,s=self.session(True)
            if not s:return self.reply(429)
        file,mime=files[self.path]
        self.reply(200,(ROOT/'static'/file).read_bytes(),mime,sid)
    def do_POST(self):
        if not self.valid(True):return self.reply(403)
        if self.path!='/api/action':return self.reply(404)
        _,s=self.session()
        if not s:return self.reply(403)
        h=self.headers
        if ('Transfer-Encoding' in h or 'Content-Encoding' in h or h.get_content_type()!='application/json' or
            len(h.get_all('Content-Length',[]))!=1 or not re.fullmatch('[1-9][0-9]{0,4}',h['Content-Length'])
            or int(h['Content-Length'])>18000):return self.reply(400)
        try:body=json.loads(self.rfile.read(int(h['Content-Length'])).decode())
        except Exception:return self.reply(400)
        try:self.reply(200,s.act(body))
        except ValueError as e:self.reply(400,dict(ok=False,error=str(e)[:180]))
        except Exception:self.reply(503)
def main():
    os.umask(0o077)
    engine=Engine()
    with Server(engine) as srv:
        if '--check-fixtures' in sys.argv:
            if not engine.start():print('实测暂停',engine.message,flush=True)
            else:print('双向试译已完成',engine.sample,flush=True)
        print('ZCZ · 双向翻译 · 仅在本机打开 http://'+srv.host+'/',flush=True)
        srv.serve_forever()
if __name__=='__main__':
    raise SystemExit('交接版仅支持离线测试，未启用外部服务。')
