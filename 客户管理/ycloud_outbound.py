"""仅用于指定测试号的单次交办。没有联网默认值、API 密钥、队列或自动重试。

受信调用方逐次核实本人授权、免费额度和最终的脱敏测试素材。不得让浏览器
决定审核结果。传入 verify(waba_id, own) 返回已由账号接口核实的 (waba, line)；
request(method,path,body,content_type) 只向官方服务发一次，仅 HTTP 200 返回字典。
observe 单独接收原始签名通知。测试号不进入客户档案。不能与其他发送器并用。
"""
from contextlib import contextmanager
from hashlib import sha256
import http.client
import json
import os
from pathlib import Path
import re
import secrets
import sqlite3
import ssl
import threading
import time

if __package__:
    from .销售助手 import ycloud_in as yc
else:
    from 销售助手 import ycloud_in as yc


OWN = '+642100006501'
TEST = '+64210005701'
_DAY, _LIMIT = 86400, 10
_RANK = dict(uncertain=0, accepted=1, held=1, sent=2, failed=3, delivered=4, read=5)
_FORMAT = {('image','image/jpeg'): ('jpg',5_000_000), ('image','image/png'): ('png',5_000_000),
           ('video','video/mp4'): ('mp4',16_000_000)}
_SCHEMA = (
    'CREATE TABLE IF NOT EXISTS scope (slot INTEGER PRIMARY KEY CHECK(slot=1), identity TEXT)',
    'CREATE TABLE IF NOT EXISTS jobs (fp TEXT PRIMARY KEY, at INTEGER, kind TEXT, state TEXT, '
    'provider TEXT UNIQUE, mid TEXT UNIQUE)',
    'CREATE TABLE IF NOT EXISTS tokens (nonce TEXT PRIMARY KEY, fp TEXT NOT NULL)',
    'CREATE TABLE IF NOT EXISTS early (fp TEXT, provider TEXT, mid TEXT, state TEXT, '
    'PRIMARY KEY(fp,provider,mid,state))',
)


class Blocked(ValueError):
    """只暴露固定提示，不含请求、密钥、电话或回包。"""


def _require(ok, reason='本次测试条件不符，未发送。'):
    if not ok:
        raise Blocked(reason)


def _hash(text):
    return sha256(text.encode()).hexdigest()


def _id(value):
    return type(value) is str and re.fullmatch('[0-9]{1,32}',value)


def _nonce(value):
    _require(type(value) is str and re.fullmatch('[A-Za-z0-9_.:-]{1,128}',value))
    return _hash(value)


def _identifiers(source):
    provider,mid=source.get('id'),source.get('wamid')
    _require(type(provider) is str and re.fullmatch('[!-~]{1,256}',provider)
             and not provider.startswith('wamid.'))
    _require(mid is None or type(mid) is str and re.fullmatch(r'wamid[.][!-~]{1,1018}',mid))
    return _hash(provider),_hash(mid) if mid else None


def _review(kind,text,media,mime,digest):
    _require(type(kind) is str and type(text) is str and '\0' not in text and type(mime) is str
             and type(digest) is str and not re.search('[\ud800-\udfff]',text))
    if kind=='text':
        _require(text.strip() and len(text)<=4096 and media is None and not mime and not digest)
        return ''
    _require((kind,mime) in _FORMAT and len(text)<=1024 and (not text or text.strip()))
    ext,limit=_FORMAT[kind,mime]
    _require(type(media) is bytes and 12<=len(media)<=limit and sha256(media).hexdigest()==digest
             and ((ext=='jpg' and media.startswith(b'\xff\xd8\xff') and media.endswith(b'\xff\xd9'))
                  or (ext=='png' and media.startswith(b'\x89PNG\r\n\x1a\n'))
                  or (ext=='mp4' and media[4:8]==b'ftyp')),
             '请先核实已审核测试副本、文件格式、大小与摘要。')
    return ext


def _upload(request,media,mime,ext):
    boundary='zcz-'+secrets.token_hex(24)
    body=(f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="test.{ext}"'
          f'\r\nContent-Type: {mime}\r\n\r\n').encode()+media+f'\r\n--{boundary}--\r\n'.encode()
    result=request('POST','/v2/whatsapp/media/'+OWN+'/upload',body,'multipart/form-data; boundary='+boundary)
    _require(type(result) is dict and _id(result.get('id')) and 'error' not in result)
    return result['id']


def _wire(path,body,content_type):
    _require(type(body) is bytes and type(path) is str and type(content_type) is str)
    if path=='/v2/whatsapp/messages/sendDirectly':
        _require(content_type=='application/json' and 0<len(body)<65536)
        obj=json.loads(body.decode(),object_pairs_hook=yc._pairs,parse_constant=yc._invalid)
        kind=obj['type']
        _require(kind in ('text','image','video') and set(obj)=={'from','to','type',kind}
                 and obj['from']==OWN and obj['to']==TEST and type(obj[kind]) is dict)
        value=obj[kind]
        if kind=='text':
            _require(set(value)=={'body'})
            _review('text',value['body'],None,'','')
        else:
            caption=value.get('caption','')
            _require(set(value)<={'id','caption'} and _id(value.get('id'))
                     and type(caption) is str and len(caption)<=1024 and '\0' not in caption)
        return
    _require(path=='/v2/whatsapp/media/'+OWN+'/upload')
    match=re.fullmatch('multipart/form-data; boundary=(zcz-[0-9a-f]{48})',content_type)
    _require(match and len(body)<=16_001_024)
    boundary=b'--'+match[1].encode()
    head,_,media=body.partition(b'\r\n\r\n')
    tail=b'\r\n'+boundary+b'--\r\n'
    _require(media.endswith(tail) and body.count(boundary)==2)
    for (kind,mime),(ext,_) in _FORMAT.items():
        if head==boundary+(f'\r\nContent-Disposition: form-data; name="file"; filename="test.{ext}"'
                           f'\r\nContent-Type: {mime}').encode():
            media=media[:-len(tail)]
            _review(kind,'',media,mime,sha256(media).hexdigest())
            return
    raise Blocked('测试素材请求无效。')


def transport(api_key):
    """只在内存使用。一次调用至多一个 HTTPS 请求，不跟随跳转，不重试。"""
    _require(type(api_key) is str and re.fullmatch('[!-~]{1,8192}',api_key))
    def request(method,path,body,content_type):
        conn=None
        try:
            _require(type(method) is str and method=='POST')
            _wire(path,body,content_type)
            ctx=ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
            ctx.load_default_certs()
            conn=http.client.HTTPSConnection('api.ycloud.example.invalid',443,timeout=12,context=ctx)
            conn.set_debuglevel(0)
            conn.request('POST',path,body=body,headers={'X-API-Key':api_key,'Content-Type':content_type,
                         'Accept':'application/json','Accept-Encoding':'identity','Connection':'close'})
            res=conn.getresponse()
            _require(res.status==200 and re.fullmatch(r'application/json(?:;[^,]*)?',
                     res.getheader('Content-Type','').strip().lower()))
            size=res.getheader('Content-Length')
            limit=512*1024
            raw=res.read(limit+1)
            _require(0<len(raw)<=limit and (size is None or
                     re.fullmatch('[0-9]{1,10}',size) and int(size)==len(raw)))
            result=json.loads(raw.decode(),object_pairs_hook=yc._pairs,parse_constant=yc._invalid)
            _require(type(result) is dict and not any(result.get(k) for k in ('error','errors','errorCode')))
            return result
        except Exception:
            raise Blocked('测试请求未获确认，请核实平台状态，不要重发。') from None
        finally:
            if conn is not None:
                try:
                    conn.close()
                except Exception:
                    pass
    return request


class Sender:
    def __init__(self,root,*,waba_id,phone_number_id,secret,clock=time.time):
        _require(_id(waba_id) and _id(phone_number_id) and isinstance(secret,(str,bytes)) and secret.strip())
        self._waba,self._line,self._secret=waba_id,phone_number_id,secret
        self._scope=_hash('/'.join((waba_id,phone_number_id,OWN,TEST)))
        self._clock=clock
        self._inbound=0
        self._lock=threading.RLock()
        folder=Path(root)/'测试直发5701'
        _require(folder.parent.is_dir() and not folder.parent.is_symlink())
        folder.mkdir(mode=0o700,exist_ok=True)
        self._path=folder/'回执.sqlite3'
        with self._db() as db:
            for sql in _SCHEMA:
                db.execute(sql)
            db.execute('INSERT OR IGNORE INTO scope VALUES(1,?)',(self._scope,))
            self._bound(db)

    def _bound(self,db):
        row=db.execute('SELECT identity FROM scope WHERE slot=1').fetchone()
        _require(row and row[0]==self._scope,'收件与测试身份不符。')

    @contextmanager
    def _db(self):
        folder=self._path.parent
        _require(not folder.is_symlink() and folder.is_dir() and not folder.stat().st_mode&0o077)
        try:
            fd=os.open(self._path,os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600)
        except FileExistsError:
            pass
        else:
            os.close(fd)
        _require(not self._path.is_symlink() and self._path.is_file())
        info=self._path.stat()
        _require(info.st_nlink==1 and not info.st_mode&0o077)
        db=sqlite3.connect(self._path.resolve().as_uri()+'?mode=rw',uri=True,timeout=5)
        try:
            db.row_factory=sqlite3.Row
            with db:
                db.execute('BEGIN IMMEDIATE')
                yield db
        finally:
            db.close()

    def _window(self):
        with self._lock:
            now=int(self._clock())
            _require(self._inbound and 0<=now-self._inbound<_DAY,'须先收到本轮测试号签名来信，且仍在 24 小时窗口内。')
            return now

    def restore_verified_window(self,*,own,peer,waba_id,phone_number_id,stamp):
        """仅内部可信会话使用。stamp 必须是已完成验签的测试来信原始 sendTime 秒值。"""
        _require(all(type(v) is str for v in (own,peer,waba_id,phone_number_id))
                 and (own,peer,waba_id,phone_number_id)==(OWN,TEST,self._waba,self._line)
                 and type(stamp) is int and stamp>0 and 0<=int(self._clock())-stamp<_DAY,
                 '已核验的消息窗口不适用于本轮测试。')
        with self._lock:
            self._inbound=max(self._inbound,stamp)
            return self._inbound+_DAY

    def _observe(self,event,now):
        typ=event.get('type')
        _require(typ in (yc.INBOUND,yc.UPDATE) and event.get('apiVersion')=='v2'
                 and isinstance(event.get('id'),str) and 6<=len(event['id'].strip())<=128
                 and int(yc._stamp(event.get('createTime')))<=now)
        _,source,sender,recipient,_=yc._bound_event(event,self._waba,self._line,OWN)
        _require((sender if typ==yc.INBOUND else recipient)==TEST
                 and all(obj.get('recipientType','individual')=='individual' for obj in (source,event)))
        state=source.get('status')
        _require(typ==yc.UPDATE and state=='failed' or not any(source.get(k)
                 for k in ('error','errors','errorMessage','errorCode')))
        if typ==yc.INBOUND:
            _require(state in (None,'received') and source.get('type') in ('text','image','video'))
            yc._encode_event(event,self._waba,self._line,OWN)
            at=int(yc._stamp(source.get('sendTime')))
            _require(0<=now-at<_DAY)
            with self._lock:
                self._inbound=max(at,self._inbound)
            return 'in'
        _require(state in yc._TIMES)
        provider,mid=_identifiers(source)
        _require(mid or state=='failed')
        at=int(yc._stamp(source.get(yc._TIMES[state]) or source.get('updateTime') or event.get('createTime')))
        sent=int(yc._stamp(source['sendTime'])) if source.get('sendTime') else at
        _require(sent<=at<=now)
        with self._db() as db:
            self._bound(db)
            row=db.execute('SELECT * FROM jobs WHERE provider=?',(provider,)).fetchone()
            if not row:
                row=db.execute("SELECT * FROM jobs WHERE state='posting'").fetchone()
            _require(row and row['at']<=sent and source.get('type',row['kind'])==row['kind'])
            if row['state']=='posting':
                db.execute('INSERT OR IGNORE INTO early VALUES (?,?,?,?)',(row['fp'],provider,mid or '',state))
                return 'pending'
            self._receipt(db,row['fp'],provider,mid,state)
            return 'receipt'

    def observe(self,raw,headers):
        """只允许原始验签通知。重启后重新收到签名来信才开放新测试。"""
        try:
            now=int(self._clock())
            return self._observe(yc._signed_event(raw,headers,self._secret,now),now)
        except (ValueError,PermissionError,TypeError,KeyError,OverflowError,sqlite3.Error):
            raise Blocked('测试来信或回执未通过核实。') from None

    @staticmethod
    def _receipt(db,fp,provider,mid,state):
        row=db.execute('SELECT * FROM jobs WHERE fp=?',(fp,)).fetchone()
        # 平台失败通知可能只有平台编号。保留已有 WhatsApp 编号，成功仍须逐一匹配。
        _require(row and provider and row['provider']==provider and state in yc._TIMES
                 and ((mid and (not row['mid'] or row['mid']==mid)) or
                      (mid is None and state=='failed')))
        if _RANK[state]>_RANK[row['state']]:
            db.execute('UPDATE jobs SET state=?,mid=COALESCE(?,mid) WHERE fp=?',(state,mid,fp))
        elif mid and not row['mid']:
            # 乱序回执也能首次补齐消息编号。只锁定编号，不回退状态。
            db.execute('UPDATE jobs SET mid=? WHERE fp=?',(mid,fp))

    @staticmethod
    def _lookup(db,token):
        return db.execute('SELECT jobs.* FROM tokens JOIN jobs USING(fp) WHERE nonce=?',(token,)).fetchone()

    def status(self,nonce):
        with self._db() as db:
            self._bound(db)
            row=self._lookup(db,_nonce(nonce))
            return 'unknown' if not row else 'uncertain' if row['state']=='posting' else row['state']

    def _reserve(self,fp,token,kind):
        with self._db() as db:
            self._bound(db)
            row=self._lookup(db,token)
            _require(not row or row['fp']==fp,'交办编号已用于其他内容。')
            if not row:
                row=db.execute('SELECT * FROM jobs WHERE fp=?',(fp,)).fetchone()
            if not row:
                now=self._window()
                _require(not db.execute("SELECT 1 FROM jobs WHERE state NOT IN ('sent','delivered','read')").fetchone(),
                         '上一条尚无明确发出回执，请先核实，勿重发。')
                _require(db.execute('SELECT count(*) FROM jobs WHERE at>?',(now-_DAY,)).fetchone()[0]<_LIMIT,
                         '本轮测试已达上限。')
                db.execute("INSERT INTO jobs(fp,at,kind,state) VALUES(?,?,?,'uncertain')",(fp,now,kind))
            db.execute('INSERT OR IGNORE INTO tokens VALUES(?,?)',(token,fp))
            return bool(row)

    def _finish(self,fp,kind,data):
        _require(type(data) is dict and 'error' not in data and data.get('status')=='accepted'
                 and not any(data.get(k) for k in ('errors','errorMessage','errorCode'))
                 and data.get('recipientType','individual')=='individual'
                 and data.get('wabaId')==self._waba and data.get('phoneNumberId',self._line)==self._line
                 and data.get('from')==OWN and data.get('to')==TEST and data.get('type')==kind)
        meta=data.get('metaMessageStatus','accepted')
        _require(meta in ('accepted','held_for_quality_assessment'))
        provider,mid=_identifiers(data)
        state='uncertain' if not mid else 'accepted' if meta=='accepted' else 'held'
        with self._db() as db:
            self._bound(db)
            db.execute('UPDATE jobs SET provider=?,mid=?,state=? WHERE fp=?',(provider,mid,state,fp))
            for event in db.execute('SELECT * FROM early WHERE fp=? AND provider=?',(fp,provider)).fetchall():
                self._receipt(db,fp,provider,event['mid'] or None,event['state'])
            db.execute('DELETE FROM early WHERE fp=?',(fp,))

    def send(self,*,nonce,to,text,kind='text',media=None,mime='',reviewed_sha256='',approved=False,
             free=False,verify=None,request=None):
        """文字为最终外语。媒体配文只附一次。accepted 仅代表受理，uncertain 禁止重试。"""
        _require(type(to) is str and to==TEST and approved is True and free is True
                 and callable(verify) and callable(request),'只允许明确授权、已核免费且号码完全一致的单次测试。')
        token=_nonce(nonce)
        ext=_review(kind,text,media,mime,reviewed_sha256)
        fp=_hash(json.dumps([kind,text,reviewed_sha256],ensure_ascii=False))
        if self._reserve(fp,token,kind):
            return dict(state=self.status(nonce),duplicate=True)
        try:
            identity=verify(self._waba,OWN)
            _require(identity==(self._waba,self._line))
        except Exception:
            with self._db() as db:
                db.execute('DELETE FROM tokens WHERE fp=?',(fp,))
                db.execute('DELETE FROM jobs WHERE fp=?',(fp,))
            raise Blocked('本次业务号核验未通过，未上传或发送。') from None
        try:
            self._window()
            if kind=='text':
                content=dict(body=text)
            else:
                content=dict(id=_upload(request,media,mime,ext))
                if text:
                    content['caption']=text
            body=json.dumps({'from':OWN,'to':TEST,'type':kind,kind:content},
                            ensure_ascii=False,separators=(',',':')).encode()
            with self._db() as db:
                self._bound(db)
                changed=db.execute("UPDATE jobs SET at=?,state='posting' WHERE fp=? AND state='uncertain'",
                                   (self._window(),fp)).rowcount
                _require(changed==1)
            data=request('POST','/v2/whatsapp/messages/sendDirectly',body,'application/json')
            self._finish(fp,kind,data)
        except Exception:
            # 预占已落盘。网络中断或回包不一致不触发重试。
            with self._db() as db:
                db.execute("UPDATE jobs SET state='uncertain' WHERE fp=? AND state='posting'",(fp,))
                db.execute('DELETE FROM early WHERE fp=?',(fp,))
        return dict(state=self.status(nonce),duplicate=False)
