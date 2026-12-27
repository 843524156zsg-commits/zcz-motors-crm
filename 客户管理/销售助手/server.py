"""Local synthetic demo. Never bind a LAN or public address. No external client."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from http.cookies import SimpleCookie, CookieError
from urllib.parse import urlsplit, unquote, parse_qs
import time, threading, secrets, os, json, sqlite3, base64, hashlib, select, hmac
from desk import Desk, ROOT, ROLES, require, packed
import support

PORT=18769
FILES={'/':('static/index.html','text/html'),'/static/app.js':('static/app.js','text/javascript'),
       '/static/voice.js':('static/voice.js','text/javascript'),
       '/static/style.css':('static/style.css','text/css'),'/库存模板.csv':('库存模板.csv','text/csv'),
       '/历史示例.csv':('历史示例.csv','text/csv')}
def io_loop(app,stop):
    while not stop.is_set():
        try:
            app.tick()
            app.fault=False
        except Exception:
            app.fault=True
            stop.wait(1)
        stop.wait(.18)
class Local(ThreadingHTTPServer):
    daemon_threads=True
    allow_reuse_address=True
    def __init__(self,app,port=PORT,token='',identity='访客',test_key=b''):
        super().__init__(('127.0.0.1',port),Handler)
        self.app=app
        self.addr='127.0.0.1:'+str(self.server_port)
        self.origin='http://'+self.addr
        self.lock=threading.RLock()
        self.sessions={}
        self.role_epoch={}
        self.stop=threading.Event()
        self.token=token.encode()
        self.identity=identity
        self.test_key=test_key
        self.worker=threading.Thread(target=io_loop,args=(app,self.stop),daemon=True)
        self.worker.start()
    def server_close(self):
        if hasattr(self,'stop'):
            self.stop.set()
            self.app.notify()
            self.worker.join(3)
        super().server_close()
    def handle_error(self,request,client_address):
        # No customer text or secrets in logs.
        pass
class Handler(BaseHTTPRequestHandler):
    server_version='ZCZ-Demo'
    sys_version=''
    protocol_version='HTTP/1.1'
    def log_message(self,*a):pass
    def setup(self):
        super().setup()
        self.connection.settimeout(10)
    def respond(self,body,status=200,mime='application/json'):
        data=body if isinstance(body,bytes) else packed(body).encode()
        self.send_response(status)
        self.send_header('Cache-Control','no-store')
        self.send_header('X-Content-Type-Options','nosniff')
        self.send_header('Referrer-Policy','no-referrer')
        self.send_header('Content-Security-Policy',"default-src 'self'; connect-src 'self' ws://"+self.server.addr+"; img-src 'self' data:; object-src 'none'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'")
        self.send_header('Content-Type',mime+'; charset=utf-8')
        if getattr(self,'new_session',False):
            self.send_header('Set-Cookie','desk='+self.sid+'; HttpOnly; SameSite=Strict; Path=/')
            self.new_session=False
        self.send_header('Content-Length',str(len(data)))
        self.end_headers()
        self.wfile.write(data)
    def fail(self,text,status=400):
        self.close_connection=True
        self.respond({'error':text},status)
    def session(self,create=False):
        s=self.server
        cookies=SimpleCookie()
        try:cookies.load(self.headers.get('Cookie',''))
        except CookieError:return None
        self.sid=cookies['desk'].value if 'desk' in cookies else ''
        with s.lock:
            if self.sid not in s.sessions:
                if not create:return None
                self.sid=secrets.token_urlsafe(32)
                self.new_session=True
                if len(s.sessions)>=100:
                    oldest=next(iter(s.sessions))
                    s.sessions.pop(oldest)
                    s.role_epoch.pop(oldest,None)
                s.sessions[self.sid]='管理员'
                s.role_epoch[self.sid]=0
            self.epoch=s.role_epoch[self.sid]
            return s.sessions[self.sid]
    def valid(self):
        return self.headers.get_all('Host')==[self.server.addr] and self.headers.get('Origin',self.server.origin)==self.server.origin
    def do_GET(self):
        try:
            if not self.valid():return self.fail('仅允许本机访问',403)
            url=urlsplit(self.path)
            route=unquote(url.path)
            if route=='/health':return self.respond({'id':'zcz-local-demo','ok':not self.server.app.fault})
            if route in FILES:
                if route=='/':self.session(True)
                file,mime=FILES[route]
                return self.respond((ROOT/file).read_bytes(),200,mime)
            if route=='/api/state':
                snapshot=self.server.app.state(self.session(True))
                snapshot['user']['epoch']=self.epoch
                return self.respond(snapshot)
            if route=='/ws' and self.session() and self.headers.get('Origin')==self.server.origin:
                return self.ws(int(parse_qs(url.query).get('cursor',['0'])[0]))
            return self.fail('页面不存在',404)
        except (ValueError,OverflowError):self.fail('请求参数无效')
        except (sqlite3.Error,KeyError):self.fail('工作台读取失败，请刷新',503)
    def ws(self,cursor):
        s=self.server
        key=self.headers.get('Sec-WebSocket-Key','')
        if (self.headers.get('Upgrade','').lower()!='websocket' or
            self.headers.get('Sec-WebSocket-Version')!='13' or not key.isascii() or
            len(base64.b64decode(key,validate=True))!=16):
            return self.fail('握手失败')
        accept=base64.b64encode(hashlib.sha1((key+'258EAFA5-E914-47DA-95CA-C5AB0DC85B11').encode()).digest()).decode()
        self.send_response(101)
        self.send_header('Upgrade','websocket')
        self.send_header('Connection','Upgrade')
        self.send_header('Sec-WebSocket-Accept',accept)
        self.end_headers()
        self.close_connection=True
        # Read-only, pushes a change number only. Re-read an authorized snapshot on any change.
        try:
            while not s.stop.is_set() and self.sid in s.sessions:
                if select.select([self.connection],[],[],0)[0]:
                    self.wfile.write(b'\x88\x00')
                    return
                after=s.app.cursor()
                if cursor!=after:
                    data=packed({'cursor':after}).encode()
                    self.wfile.write(bytes([129,len(data)])+data)
                    cursor=after
                with s.app.changed:s.app.changed.wait(.4)
        except (OSError,sqlite3.Error):pass
    def do_POST(self):
        s=self.server
        if not self.valid() or self.headers.get('Transfer-Encoding'):return self.fail('来源无效',403)
        if self.headers.get_content_type()!='application/json':return self.fail('需要 JSON',415)
        try:
            sizes=self.headers.get_all('Content-Length',[])
            if len(sizes)!=1 or not 0<int(sizes[0])<=3000000:return self.fail('请求过大或不完整',413)
            raw=self.rfile.read(int(sizes[0]))
            if self.path=='/mock/ycloud':
                if len(s.test_key)<32:return self.fail('测试接口关闭',403)
                import ycloud_demo
                try:res=ycloud_demo.receive(s.app,raw,self.headers,s.test_key)
                except (PermissionError,ValueError):return self.fail('模拟事件被拒绝',403)
                return self.respond(res)
            b=json.loads(raw.decode())
            require(isinstance(b,dict),'请输入有效内容')
            if self.path=='/mcp':
                if len(s.token)<32 or s.identity not in ROLES or not hmac.compare_digest(
                        self.headers.get('Authorization','').encode(),b'Bearer '+s.token):
                    return self.fail('只读接口未授权',403)
                res=support.rpc(b,s.app.state(s.identity))
                return self.respond(res) if res is not None else self.respond(b'',202)
            if self.path!='/api/action':return self.fail('接口不存在',404)
            actor=self.session()
            if self.headers.get_all('Origin')!=[s.origin] or not actor:return self.fail('请在本机重新打开试用页',403)
            if self.headers.get('X-Desk-Actor')!=ROLES[actor]+'.'+str(list(ROLES).index(actor)):
                return self.fail('模拟身份已切换，请刷新后核对',409)
            if self.headers.get('X-Desk-Epoch',str(self.epoch))!=str(self.epoch):
                return self.fail('已切换过模拟身份，请刷新后重新核对',409)
            if b.get('action')=='stop_local':
                require(actor=='管理员' and b.get('confirm')=='stop-local-demo','只有管理员可确认停止本机试用')
                s.app.act(actor,{'action':'pause','paused':True})
                self.close_connection=True
                self.respond({'ok':True})
                threading.Thread(target=s.shutdown,daemon=True).start()
                return
            if b.get('action')=='role':
                require(b.get('name') in ROLES,'未识别的模拟身份')
                with s.lock:
                    require(self.epoch==s.role_epoch.get(self.sid),'身份已变化，请刷新')
                    s.sessions[self.sid]=b['name']
                    s.role_epoch[self.sid]+=1
                return self.respond({'ok':True})
            if b.get('action')=='compose':
                result=s.app.act(actor,b)
                with s.lock:
                    changed=(self.epoch!=s.role_epoch.get(self.sid) or s.sessions.get(self.sid)!=actor)
                if changed:return self.fail('身份已切换，已放弃本次预览',409)
                return self.respond(result)
            self.respond(s.app.act(actor,b))
        except (json.JSONDecodeError,UnicodeError,OverflowError,KeyError,TypeError,AttributeError,RecursionError,IndexError):
            self.fail('请核对必填内容及格式')
        except ValueError as e:self.fail(str(e) if any('\u4e00'<=x<='\u9fff' for x in str(e)) else '请求参数无效')
        except sqlite3.Error:self.fail('保存状态待核，请刷新后核实，避免重复操作',409)

if __name__=='__main__':
    os.umask(0o077)
    app=Desk(ROOT/'var'/'demo.sqlite3',seed=True)
    with Local(app,token=os.getenv('ZCZ_LOCAL_MCP_TOKEN',''),identity=os.getenv('ZCZ_LOCAL_MCP_ROLE','访客'),
               test_key=os.getenv('ZCZ_SYNTHETIC_SIGNING_KEY','').encode()) as srv:
        import inbox_translation
        threading.Thread(target=inbox_translation.run,args=(app,srv.stop),daemon=True).start()
        print('虚构试用，真实收发关闭。按 Control + C 停止。',srv.origin,flush=True)
        try:srv.serve_forever()
        except KeyboardInterrupt:pass
