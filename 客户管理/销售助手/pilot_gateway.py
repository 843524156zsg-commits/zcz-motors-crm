"""Isolated test callbacks. No UI, static files, control operations or real business inbox on this listener."""
import hmac, secrets, time, threading, json, re, os, subprocess, http.client, ssl, sys, signal
import socket, ipaddress
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit
import ycloud_in as yc
from pilot_media import MediaVault
from pilot_subscription import Subscription, NEED_CHECK
from pilot_channel import Pilot, TEST_PHONE, PilotError, ClockAhead
ROOT=Path(__file__).resolve().parent
OWN='+642100006501'
def pinned_account():
    path=ROOT/'var'/'pilot'/'expected-waba'
    if not path.is_symlink() and path.is_file() and not path.stat().st_mode & 0o077:
        v=path.read_text(encoding='ascii').strip()
        if re.fullmatch(r'[0-9]{1,32}',v):return v
    raise PilotError('本机未设置已核实的企业编号，请先核对 ZCZ Motors。')

def open_probe(host):
    # The local resolver may still cache a negative answer for a newly allocated name.
    # This fallback is limited to our own public challenge. Never used for API traffic.
    if not re.fullmatch(r'[a-z0-9-]+\.trycloudflare\.com',host):raise ValueError
    conn=http.client.HTTPSConnection(host,timeout=8,context=ssl.create_default_context())
    try:conn.connect()
    except socket.gaierror:
        dns=http.client.HTTPSConnection('cloudflare-dns.com',timeout=5)
        try:
            dns.request('GET','/dns-query?name='+host+'&type=A',headers={'Accept':'application/dns-json'})
            resp=dns.getresponse()
            if resp.status!=200:raise ValueError
            records=json.loads(resp.read(16384))['Answer']
            addr=next(ipaddress.IPv4Address(x['data']) for x in records if x['type']==1 and
                      x['name'].rstrip('.')==host and ipaddress.IPv4Address(x['data']).is_global)
        finally:dns.close()
        raw=socket.create_connection((str(addr),443),timeout=8)
        try:conn.sock=ssl.create_default_context().wrap_socket(raw,server_hostname=host)
        except Exception:
            raw.close()
            raise
    return conn
class SafeHTTP(ThreadingHTTPServer):
    request_queue_size=12
    daemon_threads=True
    def __init__(self, port, handler, bridge):
        self.bridge=bridge
        self.seats=threading.BoundedSemaphore(12)
        super().__init__(('127.0.0.1',port),handler)
    def process_request(self,request,client_address):
        if not self.seats.acquire(False):
            self.shutdown_request(request)
            return
        try:super().process_request(request,client_address)
        except BaseException:
            self.seats.release()
            raise
    def process_request_thread(self,*a):
        try:super().process_request_thread(*a)
        finally:self.seats.release()
    def handle_error(self,*a):pass
class Base(BaseHTTPRequestHandler):
    server_version='ZCZ'
    sys_version=''
    def setup(self):
        super().setup()
        self.connection.settimeout(8)
    def log_message(self,*a):pass
    def reply(self,status=204,body=b'',mime='application/json'):
        if not isinstance(body,bytes):body=json.dumps(body,ensure_ascii=False).encode()
        self.close_connection=True
        self.send_response(status)
        self.send_header('Cache-Control','no-store')
        self.send_header('X-Content-Type-Options','nosniff')
        self.send_header('Referrer-Policy','no-referrer')
        self.send_header('Content-Security-Policy',"default-src 'self'; img-src 'self' blob:; media-src 'self' blob:; object-src 'none'; frame-ancestors 'none'; form-action 'none'; base-uri 'none'")
        self.send_header('Content-Type',mime if mime.startswith(('image/','video/')) else mime+'; charset=utf-8')
        self.send_header('Content-Length',str(len(body)))
        self.end_headers()
        if body:self.wfile.write(body)
    def send_error(self,code,*a,**kw):self.reply(code)
    def json_bytes(self,maximum):
        sizes=self.headers.get_all('Content-Length',[])
        if (self.headers.get_all('Transfer-Encoding') or self.headers.get_all('Content-Encoding')
             or len(sizes)!=1 or not re.fullmatch(r'[0-9]{1,8}',sizes[0])
             or not 0<int(sizes[0])<=maximum or self.headers.get_content_type()!='application/json'):
            raise ValueError
        raw=self.rfile.read(int(sizes[0]))
        if len(raw)!=int(sizes[0]):raise ValueError
        return raw
class Webhook(Base):
    def do_GET(self):self.reply(404)
    def do_POST(self):
        b=self.server.bridge
        if self.path!=b.route:return self.reply(404)
        stage='format'
        try:
            raw=self.json_bytes(yc.wa.LIMIT)
            if raw==b.challenge:
                try:yc._verify(raw,self.headers,b.probe_secret,None)
                except PermissionError:return self.reply(403)
                return self.reply(200,{'proof':hmac.digest(b.probe_secret,raw,'sha256').hex()})
            client=b.client
            if client is None or not client._secret:raise PermissionError
            vault=b.vault
            stage='payload'
            result=client.receive(raw,self.headers)
            if vault and client is b.client and not result.get('duplicate') and result.get('kind')=='message':
                vault.note(raw,result)
        except ClockAhead:
            b.record('clock');return self.reply(503)
        except PermissionError:
            b.record('auth');return self.reply(403)
        except (ValueError,UnicodeError,TypeError,KeyError):
            b.record(stage);return self.reply(400)
        except Exception:
            b.record('internal');return self.reply(503)
        b.record('filtered' if result.get('kind')=='ignored' else
                 'duplicate' if result.get('duplicate') else 'saved')
        self.reply(200,{'ok':True})
class Bridge:
    def __init__(self):
        self.route='/hooks/ycloud/'+secrets.token_hex(18)
        self.challenge=json.dumps({'check':secrets.token_hex(20)}).encode()
        self.probe_secret=secrets.token_bytes(32)
        self.origin=''
        self.health=0
        self.client=None
        self.vault=None
        self.tunnel=None
        self.done=threading.Event()
        self.gate=threading.Lock()
        self.started=int(time.time())
        self.sub=None
        self.warning=''
        self.issue=''
        self.matched=False
        self.stats_lock=threading.Lock()
        self.reset_stats()
    def reset_stats(self):
        with self.stats_lock:
            self.stats=dict.fromkeys(('format','payload','auth','clock','internal','filtered','duplicate','saved'),0)
            self.active_at=0
    def record(self,name):
        # Fixed counters only. Never log request bodies, numbers, headers, URLs or exceptions.
        with self.stats_lock:self.stats[name]+=1
    def boot(self,port):
        binary=ROOT/'var'/'pilot-tools'/'cloudflared'
        if not binary.is_file():return
        # No account, no persistent config, no request logging. Tunnel points only to Webhook.
        self.tunnel=subprocess.Popen([str(binary),'tunnel','--no-autoupdate','--protocol','http2',
                     '--url','http://127.0.0.1:'+str(port)],stdin=subprocess.DEVNULL,
                     stderr=subprocess.STDOUT,stdout=subprocess.PIPE,env={'PATH':'/usr/bin:/bin','HOME':str(binary.parent)})
        for line in self.tunnel.stdout:
            match=re.search(rb'https://[a-z0-9-]+\.trycloudflare\.com\b',line)
            if match and not self.origin:
                self.origin=match[0].decode()
                threading.Thread(target=self.check_loop,daemon=True).start()
            if self.done.is_set():break
        self.health=0
    def check_loop(self):
        while not self.done.wait(4 if not self.health else 60):
            if self.tunnel.poll() is not None:break
            try:
                t=str(int(time.time()))
                s=hmac.digest(self.probe_secret,t.encode()+b'.'+self.challenge,'sha256').hex()
                conn=open_probe(urlsplit(self.origin).hostname)
                try:
                    conn.request('POST',self.route,self.challenge,{'Content-Type':'application/json','YCloud-Signature':'t='+t+',s='+s})
                    response=conn.getresponse()
                    if response.status==200 and hmac.compare_digest(json.loads(response.read(256))['proof'],
                             hmac.digest(self.probe_secret,self.challenge,'sha256').hex()):
                        self.health=int(time.time())
                finally:conn.close()
            except Exception:pass
    def online(self):
        return bool(self.health and 0<=time.time()-self.health<100 and self.tunnel and self.tunnel.poll() is None)
    def disconnect(self):
        try:
            if self.sub:self.sub.stop()
        except PilotError:
            self.warning=NEED_CHECK
            print(NEED_CHECK,flush=True)
        finally:
            self.client=None
            self.vault=None
            self.sub=None
            self.matched=False
            self.issue=''
            self.reset_stats()
    def close(self):
        self.done.set()
        with self.gate:self.disconnect()
        if self.tunnel and self.tunnel.poll() is None:
            self.tunnel.terminate()
            try:self.tunnel.wait(timeout=4)
            except subprocess.TimeoutExpired:self.tunnel.kill()
        self.client=None
        self.vault=None

ASSETS={'image':('card.png','image/png','e168089f2b27b2cbe2c9f13c384f18a7dc3a2106b94f9b704a0ddf62c0e94b18'),
        'video':('clip.mp4','video/mp4','18a5d6b07597ef3817e70cd924a52329143582b2275b0d46b10b40c1993aaedf')}
def test_asset(kind):
    import hashlib
    name,mime,digest=ASSETS[kind]
    raw=(ROOT/'pilot_assets'/name).read_bytes()
    if not hmac.compare_digest(hashlib.sha256(raw).hexdigest(),digest):raise PilotError('测试样本已变化，停止上传')
    return raw,mime
def status(b):
    online=b.online()
    client=b.client
    sub=b.sub
    mode=sub.status if sub else ('manual' if client and client._secret else 'off')
    state=client.state() if client else Pilot(ROOT/'var'/'pilot',own=OWN).state()
    fields=('side','kind','at','receivedAt','receiptAt','receiptReceivedAt','sentAt','state','source','latencyMs')
    events=[]
    vault=b.vault
    for m in state['messages']:
        row={k:m.get(k) for k in fields}
        if m['source']=='webhook' and m['side']=='in' and m['kind'] in ('image','video'):
            row['caption']=m['text']
            if vault and vault.available(m['mid']):row['preview']=m['mid']
        events.append(row)
    delivered={r['kind'] for r in events if r['side']=='out' and r['source']=='api'
               and r['state'] in ('delivered','read') and r['receiptReceivedAt']}
    round_id=str(state['sessionStartedAt']) if state['verified'] else ''
    with b.stats_lock:
        diag=dict(b.stats)
        active_at=b.active_at
    return dict(ok=True,transport=online,checked=b.health,url=b.origin+b.route if online else '',
                diagnostics=diag,activeAt=active_at,verifiedAt=state['verifiedAt'],hasClient=client is not None,
                verified=state['verified'],canSend=online and state['canSend'] and mode in ('active','manual'),remaining=state['remaining'],
                events=events,counts=state['counts'],subscription=mode,
                numberConnected=client.number_connected if client else b.matched,identityIssue=b.issue,
                failure=b.warning or (NEED_CHECK if mode=='unknown' else '' if online else '测试接收地址尚未通过外网回程验证'),
                expiresAt=b.started+7200,run=round_id,late=state['lateCount'],latencyMs=state['latencyMs'],
                delivered=sorted(delivered),attempts24h=state['attempts24h'],
                textConfirmed=bool(online and state['verified'] and state['counts']['inbound'] and 'text' in delivered))

class Admin(Base):
    PAGES={'/':('pilot.html','text/html'),'/pilot.css':('pilot.css','text/css'),'/pilot.js':('pilot.js','text/javascript')}
    def allowed(self,write=False):
        host='127.0.0.1:'+str(self.server.server_port)
        landing=(not write and self.path=='/' and self.headers.get('Sec-Fetch-Mode')=='navigate'
                 and self.headers.get('Sec-Fetch-Dest')=='document')
        return (self.headers.get_all('Host')==[host] and not self.headers.get('X-Forwarded-For')
           and (landing or self.headers.get('Sec-Fetch-Site','none') in ('same-origin','none'))
           and (not write or (self.headers.get_all('Origin')==['http://'+host] and self.headers.get_all('X-ZCZ-Pilot')==['1'])))
    def do_GET(self):
        if not self.allowed():return self.reply(403)
        if self.path=='/status':
            try:return self.reply(200,status(self.server.bridge))
            except Exception:return self.reply(503,dict(error='状态待核，请稍后刷新'))
        if self.path not in self.PAGES:return self.reply(404)
        page,mime=self.PAGES[self.path]
        try:raw=(ROOT/'static'/page).read_bytes()
        except OSError:return self.reply(503)
        self.reply(200,raw,mime)
    def do_POST(self):
        if not self.allowed(True):return self.reply(403)
        b=self.server.bridge
        try:
            data=json.loads(self.json_bytes(20000))
            if not isinstance(data,dict):raise ValueError
            with b.gate:
                if b.done.is_set():raise PilotError('本轮测试已结束')
                if self.path=='/disconnect':
                    b.disconnect()
                    if b.warning:raise PilotError(b.warning)
                    return self.reply(200,dict(ok=True))
                if self.path=='/recheck':
                    if not b.client or set(data)!={'run'} or not data['run'] or data['run']!=status(b)['run']:
                        raise PilotError('请刷新后核对本轮账号')
                    try:
                        b.client.verify()
                    except PilotError as err:
                        b.issue=str(err)
                        raise
                    b.issue=''
                    return self.reply(200,dict(ok=True))
                if self.path!='/connect' and not b.online():raise PilotError('测试接收地址离线，请先恢复连接')
                if self.path=='/subscribe':
                    if (not b.client or b.sub or b.warning or set(data)!={'run','confirm'}
                            or data['confirm']!='temporary_whatsapp_all_events_5701_only'
                            or data['run']!=str(b.client.state()['sessionStartedAt'])
                            or b.client._secret or time.time()-b.started>6900):
                        raise PilotError('请确认本轮业务号及接收范围，临近到期请重新启动')
                    b.sub=Subscription(b.client,b.origin+b.route)
                    b.sub.enable()
                    with b.stats_lock:b.active_at=int(time.time())
                    return self.reply(200,dict(ok=True))
                if self.path=='/connect':
                    if b.client:raise PilotError('已有连接，切换前请先断开')
                    if set(data) not in ({'key'},{'key','secret'}) or any(not isinstance(x,str) or not re.fullmatch('[!-~]{12,8192}',x)
                                                           for x in data.values()):raise PilotError('请完整填写凭据')
                    if data['key']==data.get('secret'):raise PilotError('两个凭据不应相同')
                    b.matched=False
                    b.issue=''
                    client=Pilot(ROOT/'var'/'pilot',own=OWN,api_key=data['key'],secret=data.get('secret',''),
                                 enabled=True,expected_waba=pinned_account())
                    try:
                        client.verify()
                    except PilotError as err:
                        b.issue=str(err)
                        b.matched=client.number_connected
                        raise
                    b.reset_stats()
                    b.vault=MediaVault(data['key'])
                    b.client=client
                    return self.reply(200,dict(ok=True))
                if self.path=='/preview':
                    if not b.client or not b.vault or set(data)!={'id','run'} or not isinstance(data['id'],str):
                        raise PilotError('测试未连接或素材不可用')
                    current=b.client.state()
                    if data['run']!=str(current['sessionStartedAt']) or not any(
                            row['mid']==data['id'] and row['source']=='webhook' and row['side']=='in'
                            and row['kind'] in ('image','video') for row in current['messages']):
                        raise PilotError('素材不属于本轮测试')
                    raw,mime=b.vault.fetch(data['id'])
                    return self.reply(200,raw,mime)
                if self.path!='/test':return self.reply(404)
                if not b.client or set(data)!={'kind','run','free'} or data['kind'] not in ('text','image','video'):
                    raise PilotError('只允许指定测试样本')
                kind=data['kind']
                client=b.client
                current=client.state()
                run=str(current['sessionStartedAt'])
                if b.sub and b.sub.status!='active':raise PilotError('通知状态未核实')
                if data['free'] is not True:raise PilotError('请先核对免费额度')
                if data['run']!=run or not current['canSend']:raise PilotError('请检查本轮测试号来信、回执和测试窗口')
                if any(x['kind']==kind and x['source']=='api' for x in current['messages']):
                    return self.reply(200,dict(ok=True,duplicate=True))
                file_id=''
                if kind!='text':
                    raw,mime=test_asset(kind)
                    file_id=client.upload(kind,raw,mime)['mediaId']
                r=client.send(nonce='test-'+run+'-'+kind,kind=kind,text='ZCZ CRM · '+kind+' test #'+run,media_id=file_id)
                return self.reply(200,dict(ok=r['ok'],duplicate=r['duplicate'],state=r['state']))
        except PilotError as e:return self.reply(400,dict(error=str(e)))
        except (ValueError,TypeError):return self.reply(400,dict(error='请求无效，请核对设置'))
        except Exception:return self.reply(503,dict(error='结果待核，请先查平台回执，不要重复发送'))
def main():
    os.umask(0o077)
    b=Bridge()
    with SafeHTTP(18773,Admin,b) as admin, SafeHTTP(0,Webhook,b) as receive:
        def quit_now(*args):b.done.set()
        for sig in (signal.SIGINT,signal.SIGTERM):signal.signal(sig,quit_now)
        for srv in (admin,receive):threading.Thread(target=srv.serve_forever,daemon=True).start()
        threading.Thread(target=b.boot,args=(receive.server_port,),daemon=True).start()
        print('ZCZ pilot · local status http://127.0.0.1:18773/ · 5701 only',flush=True)
        try:
            while not b.done.wait(1):
                if int(time.time())-b.started>7200:break
        finally:
            b.close()
            for srv in (admin,receive):srv.shutdown()
if __name__=='__main__':
    raise SystemExit('交接版仅支持离线测试，未启用外部服务。')
