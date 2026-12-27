"""Single-peer YCloud pilot, independent of both the desk and production CRM.

No environment reads, listeners, registration, background work or automatic sends.
The caller supplies the signed raw webhook bytes and explicit operator actions.
Only pre-reviewed synthetic images and videos may be passed to upload().
https://docs.ycloud.com/api-reference/whatsapp-phone-numbers/list-phone-numbers
https://docs.ycloud.com/api-reference/whatsapp-messages/send-a-message-directly
https://docs.ycloud.com/en/api-reference/guides/whatsapp-platform/upload-whatsapp-media
"""
from contextlib import closing, contextmanager
from hashlib import sha256
import http.client
import json
import os
from pathlib import Path
import re
import secrets
import sqlite3
import ssl
import stat
import threading
import time
from urllib.parse import quote

import whatsapp_events as wa
import ycloud_in as yc

TEST_PHONE = '+64210005701'
_DAY = 86400
_LIMIT = 10
_MAX_RESPONSE = 512 * 1024
_RANK = dict(uncertain=-1, held=0, accepted=0, sent=1, failed=2, delivered=3, read=4)
_REMOVALS = ('PARTNER_REMOVED','PARTNER_APP_UNINSTALLED','DISABLED_UPDATE',
             'ACCOUNT_OFFBOARDED','ACCOUNT_DISCONNECTED','ACCOUNT_RESTRICTION')
_SCHEMA = (
    "CREATE TABLE binding (scope TEXT PRIMARY KEY)",
    """CREATE TABLE messages (
        mid TEXT UNIQUE, at INTEGER NOT NULL, receivedAt INTEGER NOT NULL,
        side TEXT NOT NULL, source TEXT NOT NULL, kind TEXT NOT NULL,
        text TEXT NOT NULL, mediaId TEXT NOT NULL, state TEXT NOT NULL,
        receiptAt INTEGER NOT NULL DEFAULT 0, nonce TEXT UNIQUE, fingerprint TEXT UNIQUE)""",
    """CREATE TABLE receipts (mid TEXT NOT NULL, state TEXT NOT NULL, at INTEGER NOT NULL,
        receivedAt INTEGER NOT NULL, PRIMARY KEY(mid,state))""",
    "CREATE TABLE replays (nonce TEXT PRIMARY KEY, fingerprint TEXT NOT NULL)",
    """CREATE TABLE uploads (digest TEXT PRIMARY KEY, kind TEXT NOT NULL,
        mediaId TEXT UNIQUE, at INTEGER NOT NULL)""",
)


class PilotError(ValueError):
    """Errors are local explanations. Never expose a request, response or key."""

class QueryError(PilotError):
    """Only a fixed local description of an HTTP status."""

class ClockAhead(RuntimeError):
    """Ask the provider to retry a just-arrived message with a slightly future timestamp."""


def _check(ok, message):
    if not ok:
        raise PilotError(message)


def _hash(value):
    return sha256(value.encode('utf-8')).hexdigest()


def _digits(value):
    return isinstance(value, str) and bool(re.fullmatch('[0-9]{1,32}', value))


def _provider(value):
    if value is None:
        return None
    _check(isinstance(value,str) and re.fullmatch(r'[!-~]{1,256}', value)
           and not value.startswith('wamid.'), '平台消息标识无效')
    return _hash(value)


def _milliseconds(value):
    seconds = int(yc._stamp(value))
    fraction = re.search(r'[.]([0-9]+)', value)
    return seconds * 1000 + (int((fraction[1]+'000')[:3]) if fraction else 0)


def _migrate(db):
    # Preserve earlier reservations, failure holds and global send limits. Old rows
    # intentionally have no session and cannot unlock or demonstrate a fresh run.
    for table, additions in (
            ('messages', (('session','TEXT'),('provider','TEXT'),('latencyMs','INTEGER'),
                          ('sentAt','INTEGER DEFAULT 0'),('receiptReceivedAt','INTEGER DEFAULT 0'))),
            ('receipts', (('session','TEXT'),('sentAt','INTEGER DEFAULT 0')))):
        columns = {r['name'] for r in db.execute('PRAGMA table_info('+table+')')}
        for name, decl in additions:
            if name not in columns:
                db.execute(f'ALTER TABLE {table} ADD COLUMN {name} {decl}')
    db.execute('CREATE UNIQUE INDEX IF NOT EXISTS provider_id ON messages(provider)')
    db.execute('CREATE TABLE IF NOT EXISTS replays (nonce TEXT PRIMARY KEY, fingerprint TEXT NOT NULL)')
    db.execute('CREATE TABLE IF NOT EXISTS inbox (eid TEXT PRIMARY KEY, digest TEXT NOT NULL)')
    db.execute('''CREATE TABLE IF NOT EXISTS early (
        session TEXT, mid TEXT, provider TEXT, state TEXT, at INTEGER, receivedAt INTEGER, sentAt INTEGER)''')


def _result(row, duplicate):
    return dict(ok=row['state'] not in ('uncertain', 'failed'), duplicate=duplicate,
                state=row['state'], mid=row['mid'] or '')


class Pilot:
    def __init__(self, root, *, own, api_key='', secret=b'', enabled=False,
                 clock=time.time, connection_factory=None, expected_waba=None):
        self._path = Path(root).absolute() / 'pilot.sqlite3'
        self._own = own
        self._expected_waba = expected_waba
        self.number_connected = False
        self._key = api_key
        self._secret = secret.encode() if isinstance(secret, str) else secret
        self._enabled = enabled is True
        self._clock = clock
        self._factory = connection_factory or http.client.HTTPSConnection
        self._identity = None
        self._verified_at = 0
        self._session = ''
        self._start_ms = 0
        self._lock = threading.RLock()
        # Network and outbound operations never own the callback/state lock.
        self._outbound = threading.RLock()
        self._posting = False

    def _request(self, method, path, body=None, content_type='application/json'):
        _check(self._enabled, '试点连接未开启')
        conn = None
        try:
            # No proxy, location following, debug traces or automatic retry.
            context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
            context.load_default_certs()
            conn = self._factory('api.ycloud.com', 443, context=context, timeout=12)
            conn.set_debuglevel(0)
            headers = {'X-API-Key': self._key, 'Accept': 'application/json',
                       'Accept-Encoding': 'identity', 'Connection': 'close'}
            if body is not None:
                headers['Content-Type'] = content_type
            conn.request(method, path, headers=headers, body=body)
            r = conn.getresponse()
            if method=='GET' and path.startswith('/v2/whatsapp/') and r.status in (401,403,404,429):
                raise QueryError({401:'密钥未通过验证。',403:'当前账号无权查询，请核对 YCloud 权限。',
                                  404:'当前密钥查不到指定记录，请核对是否选中 ZCZ Motors。',
                                  429:'平台暂时限制查询频率，请稍后再试。'}[r.status])
            if r.status != 200 or r.getheader('Content-Type','').split(';')[0].strip().lower() != 'application/json':
                raise ValueError
            length = r.getheader('Content-Length')
            raw = r.read(_MAX_RESPONSE + 1)
            if len(raw) > _MAX_RESPONSE or (length is not None and
                    (not re.fullmatch('[0-9]{1,10}', length) or int(length) != len(raw))):
                raise ValueError
            data = json.loads(raw.decode(), object_pairs_hook=yc._pairs, parse_constant=yc._invalid)
            if isinstance(data, dict) and not any(k in data for k in ('error','errors','errorCode','errorMessage')):
                return data
        except QueryError:
            raise
        except Exception:
            pass
        finally:
            if conn is not None:
                try:
                    conn.close()
                except Exception:
                    pass
        raise PilotError('未取得可核实的 YCloud 响应，请核对平台记录')

    def _query_identity(self, path, label):
        try:
            return self._request('GET', path)
        except QueryError as exc:
            raise PilotError(label+'查询失败。'+str(exc)) from None
        except PilotError:
            raise PilotError(label+'查询失败，请检查网络、密钥和 ZCZ Motors 访问权限。') from None

    def _lookup(self):
        self.number_connected = False
        _check(self._enabled and isinstance(self._own, str)
               and re.fullmatch(r'\+64[1-9][0-9]{6,10}', self._own) and self._own != TEST_PHONE,
               '请启用试点并配置完整的新西兰业务号码')
        _check(type(self._key) is str and re.fullmatch('[!-~]{1,8192}', self._key), '请配置有效的 API 凭据')
        if self._expected_waba is not None:
            # Official single-number lookup. Bind to the WABA checked in the console.
            # codeVerificationStatus describes OTP only, not the live connection.
            _check(_digits(self._expected_waba), '本机尚未核对企业账号编号。')
            url = '/v2/whatsapp/phoneNumbers/'+self._expected_waba+'/'+quote(self._own,safe='')
            match = self._query_identity(url, '指定业务号')
            _check(match.get('wabaId') == self._expected_waba, '返回的业务账号与 ZCZ Motors 不符，已停止。')
        else:
            match = self._lookup_list()
        _check(match is not None, '当前账号的号码列表没有指定的业务号，请核对企业账号。')
        _check(match.get('phoneNumber') == self._own, '返回的完整号码与指定业务号不符，已停止。')
        _check(_digits(match.get('wabaId')), '平台未提供有效的业务账号编号。')
        _check(_digits(match.get('id')), '平台未提供有效的 WhatsApp 号码编号。')
        _check(match.get('status') != 'PENDING', '平台显示号码仍在等待连接。请保留原手机，不要重复绑定。')
        _check(match.get('status') == 'CONNECTED', '平台尚未确认该号码为已连接状态。')
        _check(match.get('updateEvent') not in _REMOVALS, '平台提示号码停用或解绑，请核对。')
        self.number_connected = True
        account = self._query_identity('/v2/whatsapp/businessAccounts/' + match['wabaId'], '业务账号')
        _check(account.get('id') == match['wabaId'], '号码已连接，但业务账号编号不一致，已停止。')
        _check(not account.get('restrictions') and account.get('decision','APPROVED') == 'APPROVED'
               and account.get('updateEvent') not in _REMOVALS
               and not any(obj.get('banState') in ('DISABLE','SCHEDULE_FOR_DISABLE')
                           or any(obj.get(k) for k in ('removed','removedReason','removedTime','removedInitiatedBy'))
                           for obj in (account,match)), '号码已连接，但业务账号有限制或停用提示，未开启收发。')
        review = account.get('accountReviewStatus')
        _check(review != 'PENDING', 'API 已核对业务号。WhatsApp 业务账号仍在审核中，暂不启用收发。')
        _check(review != 'REJECTED', 'API 已核对业务号。WhatsApp 业务账号审核未通过，请查看平台提示。')
        _check(review == 'APPROVED', 'API 已核对业务号，未取得明确的账号审核结果。')
        return match['wabaId'], match['id']

    def _lookup_list(self):
        match = None
        total = None
        offset = 0
        for page in range(1, 101):
            data = self._request('GET', f'/v2/whatsapp/phoneNumbers?page={page}&limit=100&includeTotal=true')
            items = data.get('items')
            if total is None:
                total = data.get('total')
            _check(type(total) is int and 0 <= total <= 10000 and data.get('total') == total
                   and data.get('offset') == offset and data.get('limit') == 100
                   and isinstance(items, list) and len(items) == data.get('length') == min(100, total-offset)
                   and all(isinstance(item, dict) for item in items), '业务号码列表不完整')
            for item in items:
                if item.get('phoneNumber') != self._own:
                    continue
                _check(match is None, '业务号码存在多重绑定')
                match = item
            offset += len(items)
            if offset == total:
                break
        return match

    @contextmanager
    def _db(self, initial=None):
        identity = initial or self._identity
        _check(identity and self._enabled, '请先核验业务号码')
        scope = _hash('/'.join((*identity, self._own, TEST_PHONE)))
        path = self._path
        if initial:
            path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        _check(not path.parent.is_symlink() and not path.is_symlink(), '试点存储路径无效')
        if initial and not path.exists():
            os.close(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))
        st = path.stat()
        _check(stat.S_ISREG(st.st_mode) and st.st_nlink == 1 and not st.st_mode & 0o077
               and st.st_uid == os.getuid(), '试点存储权限异常')
        with closing(sqlite3.connect(path.as_uri() + '?mode=rw', uri=True)) as db, db:
            db.row_factory = sqlite3.Row
            db.execute('PRAGMA trusted_schema=OFF')
            db.execute('BEGIN IMMEDIATE')
            if initial and not db.execute('SELECT 1 FROM sqlite_master LIMIT 1').fetchone():
                for sql in _SCHEMA:
                    db.execute(sql)
                db.execute('INSERT INTO binding VALUES (?)', (scope,))
            rows = db.execute('SELECT scope FROM binding').fetchall()
            _check(len(rows) == 1 and rows[0][0] == scope, '试点存储与业务号码不匹配')
            if initial:
                _migrate(db)
            yield db

    def verify(self):
        """A refresh preserves an active run. A disconnected or new instance starts clean."""
        with self._outbound:
            try:
                identity = self._lookup()
                with self._db(initial=identity):
                    pass
                with self._lock:
                    now_ms = int(self._clock()*1000)
                    if not self._identity:
                        self._session = secrets.token_hex(16)
                        self._start_ms = now_ms
                    self._identity = identity
                    self._verified_at = now_ms//1000
                    return self.state()
            except Exception:
                with self._lock:
                    self._identity = None
                    self._verified_at = self._start_ms = 0
                    self._session = ''
                raise

    def _window(self, db, now):
        at = db.execute("""SELECT MAX(at) FROM messages WHERE side='in' AND source='webhook'
                        AND session=?""", (self._session,)).fetchone()[0]
        n = db.execute("SELECT count(*) FROM messages WHERE source='api' AND at>?", (now-_DAY,)).fetchone()[0]
        blocked = db.execute("SELECT 1 FROM messages WHERE state IN ('uncertain','accepted','held') LIMIT 1").fetchone()
        return dict(windowUntil=at+_DAY if at else 0, remaining=max(0, _LIMIT-n), attempts24h=n,
                    canSend=bool(at and 0 <= now-at < _DAY and n < _LIMIT and not blocked
                                 and isinstance(self._secret, bytes) and self._secret.strip()))

    def state(self):
        """Current-session evidence only. Rate limits and unresolved attempts survive restarts."""
        with self._lock:
            counts = dict(inbound=0, echo=0, receipt=0, attempts=0)
            result = dict(ok=True, verified=bool(self._identity), verifiedAt=self._verified_at,
                          session=self._session, sessionStartedAt=self._start_ms//1000,
                          peerTail=TEST_PHONE[-4:], windowUntil=0, canSend=False, remaining=_LIMIT,
                          attempts24h=0, lateCount=0, latencyMs=None, messages=[], counts=counts, receivedAt=0)
            if not self._identity:
                return result
            now = int(self._clock())
            scope = (self._session, now-_DAY)
            with self._db() as db:
                result.update(self._window(db, now))
                rows = db.execute("""SELECT coalesce(mid,'') mid,at,receivedAt,side,kind,text,
                      mediaId,state,source,receiptAt,latencyMs,sentAt,receiptReceivedAt,
                      CASE WHEN source='api' THEN at ELSE 0 END submittedAt
                      FROM messages WHERE session=? AND receivedAt>? ORDER BY at DESC,rowid DESC LIMIT 200""", scope)
                result['messages'] = list(reversed([dict(row) for row in rows]))
                for row in db.execute("""SELECT source,count(*),max(receivedAt) FROM messages
                        WHERE session=? AND receivedAt>? GROUP BY source""",scope):
                    counts[{'app':'echo','webhook':'inbound','api':'attempts'}[row[0]]] = row[1]
                    if row[0]!='api':
                        result['receivedAt'] = max(result['receivedAt'],row[2])
                receipt = db.execute("""SELECT count(*), max(r.receivedAt) FROM receipts r
                    JOIN messages m ON coalesce(m.mid,'provider:'||m.provider)=r.mid
                    WHERE r.session=? AND r.receivedAt>? AND m.session=r.session""",
                    scope).fetchone()
                counts['receipt'] = receipt[0]
                result['receivedAt'] = max(result['receivedAt'], receipt[1] or 0)
                timings = db.execute("""SELECT latencyMs FROM messages WHERE session=? AND receivedAt>?
                         AND source='webhook' ORDER BY receivedAt DESC,rowid DESC""",scope).fetchall()
                if timings:
                    result['latencyMs'] = timings[0][0]
                    result['lateCount'] = sum(1 for row in timings if row[0] is not None and row[0]>60000)
            return result

    def receive(self, raw, headers):
        # Record arrival before any lock, JSON work or I/O. 5 minutes limits the
        # signature age, not delivery latency. Earlier sessions never open a window.
        arrived = int(self._clock()*1000)
        now = arrived//1000
        with self._lock:
            if not self._identity or not isinstance(self._secret, bytes) or not self._secret.strip():
                raise PermissionError('试点回调未开启')
            identity, session, start = self._identity, self._session, self._start_ms
        event = yc._signed_event(raw, headers, self._secret, now)
        ignored = dict(ok=True, kind='ignored')
        if event.get('type') == yc.HISTORY:
            return ignored
        typ, source, sender, recipient, _ = yc._bound_event(event, *identity, self._own)
        if (sender if typ == yc.INBOUND else recipient) != TEST_PHONE:
            return ignored
        eid = event.get('id')
        _check(isinstance(eid,str) and 6<=len(eid.strip())<=128 and event.get('apiVersion')=='v2',
               '事件编号或版本无效')
        created = _milliseconds(event.get('createTime'))
        if created > arrived + 300000:
            return ignored
        provider = _provider(source.get('id'))
        if typ == yc.UPDATE:
            state = source.get('status')
            if state=='accepted':
                return ignored
            _check(isinstance(state,str) and state in wa.RECEIPTS, '无法识别的回执')
            _check(state=='failed' or not any(source.get(k) for k in ('errorCode','errorMessage','error','errors')),
                   '回执状态与平台错误信息冲突')
            token = source.get('wamid')
            if token is None and state=='failed' and provider:
                mid = None
            else:
                _check(isinstance(token,str) and re.fullmatch(r'wamid[.][!-~]{1,1018}',token),
                       '回执缺少可核实的消息标识')
                mid = _hash(token)
            # updateTime and createTime describe bookkeeping, not delivery or read time.
            field = {'sent':'sendTime','delivered':'deliverTime','read':'readTime'}.get(state)
            at = int(yc._stamp(source[field])) if field and source.get(field) else 0
            sent = int(yc._stamp(source['sendTime'])) if source.get('sendTime') else 0
            if now < max(at,sent) <= now+5:
                raise ClockAhead
            if max(at,sent) > now or (at and sent>at):
                return ignored
        else:
            payload = json.loads(yc._encode_event(event,*identity,self._own))
            [(_, message)] = wa._events(payload,*identity)
            mid, _, at, side, text, _, _, asset = message
            kind = source['type']
            sent_ms = _milliseconds(source['sendTime'])
            if kind in ('text','image','video') and arrived < sent_ms <= arrived + 5000:
                raise ClockAhead
            if kind not in ('text','image','video') or not start <= sent_ms <= arrived:
                return ignored
            media = asset[4] if asset else ''
            if kind != 'text' and not media:
                return ignored
            _check(len(text) <= (4096 if kind=='text' else 1024), '消息过长')
        digest = _hash(json.dumps(event,sort_keys=True,separators=(',',':')))
        eid = _hash(eid)
        with self._lock:
            _check(session==self._session and self._identity==identity, '试点会话已变更')
            with self._db() as db:
                seen = db.execute('SELECT digest FROM inbox WHERE eid=?',(eid,)).fetchone()
                if seen:
                    _check(seen[0]==digest, '同一事件编号的内容发生变化')
                    return dict(ok=True, kind='receipt' if typ==yc.UPDATE else 'message',
                                mid=mid or '', duplicate=True)
                if typ == yc.UPDATE:
                    result = self._receipt(db,mid,provider,state,at,now,sent)
                    if result['kind']=='ignored':
                        return ignored
                else:
                    old = db.execute('SELECT * FROM messages WHERE mid=?',(mid,)).fetchone()
                    if old:
                        _check((old['side'],old['text'],old['kind'],old['mediaId']) == (side,text,kind,media)
                               and (old['source']=='api' or old['at']==at)
                               and (not provider or not old['provider'] or old['provider']==provider),
                               '重复消息与原记录不一致')
                    else:
                        label, state = ('webhook','received') if side=='in' else ('app','sent')
                        db.execute("""INSERT INTO messages (mid,at,receivedAt,side,source,kind,text,mediaId,state,
                              session,provider,latencyMs,sentAt) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                              (mid,at,now,side,label,kind,text,media,state,session,provider,
                               arrived-sent_ms if side=='in' else None,at if side=='out' else 0))
                    result = dict(ok=True, kind='message', mid=mid, duplicate=bool(old))
                db.execute('INSERT INTO inbox VALUES (?,?)',(eid,digest))
                return result

    def _receipt(self, db, mid, provider, state, at, now, sent, *, early=False):
        ignored = dict(ok=True, kind='ignored')
        rows = db.execute('SELECT rowid,* FROM messages WHERE mid=? OR provider=?',(mid,provider)).fetchall()
        if not rows and self._posting and not early:
            # A signed webhook can beat the HTTP response. Never count it until
            # the independently returned message identifiers agree.
            db.execute('INSERT INTO early VALUES (?,?,?,?,?,?,?)',
                       (self._session,mid,provider,state,at,now,sent))
            return dict(ok=True,kind='pending',duplicate=False)
        if len(rows)!=1:
            return ignored
        row = rows[0]
        if (row['side']!='out' or (mid and row['mid'] and mid!=row['mid'])
                or (provider and row['provider'] and provider!=row['provider'])
                or (at and at<row['at']) or (sent and sent<row['at']) or now<row['at']):
            return ignored
        if not row['mid']:
            # A valid HTTP acceptance without a WhatsApp ID remains uncertain.
            # Only the exact, previously returned YCloud ID plus an authenticated
            # WhatsApp ID can establish success. Provider-only failures stay failures.
            if not provider or provider!=row['provider'] or row['state']!='uncertain':
                return ignored
            if mid:
                db.execute('UPDATE messages SET mid=? WHERE rowid=?',(mid,row['rowid']))
            elif state!='failed':
                return ignored
        actual = row['mid'] or mid
        mid = actual or 'provider:'+provider
        changed = db.execute("""INSERT OR IGNORE INTO receipts (mid,state,at,receivedAt,session,sentAt)
                                VALUES (?,?,?,?,?,?)""",(mid,state,at,now,self._session,sent)).rowcount
        if not changed and at:
            db.execute('UPDATE receipts SET at=?,sentAt=? WHERE mid=? AND state=? AND at=0',
                       (at,sent,mid,state))
        if sent and not row['sentAt']:
            db.execute('UPDATE messages SET sentAt=? WHERE rowid=?',(sent,row['rowid']))
        best = max(db.execute('SELECT state,at,receivedAt FROM receipts WHERE mid=?',(mid,)),
                   key=lambda r:_RANK[r['state']])
        if _RANK[best['state']] >= _RANK[row['state']]:
            db.execute('UPDATE messages SET state=?,receiptAt=?,receiptReceivedAt=? WHERE rowid=?',
                       (best['state'],best['at'],best['receivedAt'],row['rowid']))
        return dict(ok=True,kind='receipt',mid=actual or '',duplicate=not changed)

    def _ready(self):
        _check(self._identity, '请先核验试点业务号码')
        if not 0 <= int(self._clock())-self._verified_at < 300:
            self.verify()
        now = int(self._clock())
        with self._db() as db:
            _check(self._window(db, now)['canSend'], '无有效测试来信、已达上限或上一条仍待核实')

    def upload(self, kind, data, mime):
        """Only fixed file names and MIME types. Callers must pre-review synthetic assets."""
        formats = {('image','image/jpeg'):('jpg',5), ('image','image/png'):('png',5),
                   ('video','video/mp4'):('mp4',16)}
        _check(isinstance(kind,str) and isinstance(mime,str) and (kind,mime) in formats,
               '仅支持 JPEG、PNG 和 MP4 测试素材')
        ext, mb = formats[kind,mime]
        _check(type(data) is bytes and 12 <= len(data) <= mb*1000000 and
               ((ext=='jpg' and data.startswith(b'\xff\xd8\xff') and data.endswith(b'\xff\xd9')) or
                (ext=='png' and data.startswith(b'\x89PNG\r\n\x1a\n')) or
                (ext=='mp4' and data[4:8]==b'ftyp')), '测试素材的大小或内容类型不符')
        digest = sha256(data).hexdigest()
        with self._outbound:
            self._ready()
            now = int(self._clock())
            with self._db() as db:
                old = db.execute('SELECT * FROM uploads WHERE digest=?', (digest,)).fetchone()
                if old:
                    _check(old['mediaId'] and 0 <= now-old['at'] < 30*_DAY, '原上传结果待核或已过期')
                    return dict(ok=True, mediaId=old['mediaId'], kind=kind, duplicate=True)
                db.execute('INSERT INTO uploads VALUES (?,?,NULL,?)', (digest,kind,now))
            boundary = 'zcz-' + secrets.token_hex(24)
            header = (f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="test.{ext}"'
                      f'\r\nContent-Type: {mime}\r\n\r\n').encode()
            body = header + data + f'\r\n--{boundary}--\r\n'.encode()
            res = self._request('POST','/v2/whatsapp/media/'+self._own+'/upload',body,
                                'multipart/form-data; boundary='+boundary)
            media = res.get('id')
            _check(_digits(media), '平台上传未确认，请人工核对')
            with self._db() as db:
                db.execute('UPDATE uploads SET mediaId=? WHERE digest=?', (media,digest))
            return dict(ok=True, mediaId=media, kind=kind, duplicate=False)

    def send(self, *, nonce, kind='text', text='', media_id=''):
        _check(type(nonce) is str and re.fullmatch('[A-Za-z0-9_.:-]{1,128}', nonce), '交办编号无效')
        _check(type(kind) is str and type(text) is str and type(media_id) is str and '\0' not in text,
               '测试消息不完整')
        if kind == 'text':
            _check(text.strip() and not media_id and len(text)<=4096, '请填写完整测试文字')
            content = dict(body=text)
        else:
            _check(kind in ('image','video') and _digits(media_id) and len(text)<=1024, '请核对测试素材和配文')
            content = dict(id=media_id)
            if text:
                content['caption'] = text
        body = json.dumps({'from':self._own,'to':TEST_PHONE,'type':kind,kind:content},
                          ensure_ascii=False,separators=(',',':')).encode()
        nonce = _hash(nonce)
        fingerprint = sha256(body).hexdigest()
        with self._outbound:
            with self._db() as db:
                replay = db.execute('SELECT fingerprint FROM replays WHERE nonce=?', (nonce,)).fetchone()
                _check(not replay or replay[0] == fingerprint, '交办编号已用于另一条消息')
                old = db.execute('SELECT * FROM messages WHERE nonce=? OR fingerprint=?',
                                 (nonce,fingerprint)).fetchall()
                if old:
                    _check(len(old)==1 and old[0]['fingerprint']==fingerprint, '交办编号已用于另一条消息')
                    if old[0]['nonce'] != nonce and not replay:
                        db.execute('INSERT INTO replays VALUES (?,?)', (nonce,fingerprint))
                    return _result(old[0], True)
            self._ready()
            # Commit before the network call. A crash or timeout is never retried, even after restart.
            with self._db() as db:
                now = int(self._clock())
                _check(self._window(db,now)['canSend'], '测试窗口已改变，请检查上一条')
                if media_id:
                    _check(db.execute('SELECT 1 FROM uploads WHERE mediaId=? AND kind=? AND at>? AND at<=?',
                                      (media_id,kind,now-30*_DAY,now)).fetchone(), '只能使用本试点刚核验的素材')
                db.execute("""INSERT INTO messages
                    (at,receivedAt,side,source,kind,text,mediaId,state,nonce,fingerprint,session)
                    VALUES (?,?,'out','api',?,?,?,'uncertain',?,?,?)""",
                           (now,now,kind,text,media_id,nonce,fingerprint,self._session))
            mid = provider = None
            with self._lock:
                self._posting = True
            try:
                data = self._request('POST','/v2/whatsapp/messages/sendDirectly',body)
                wamid = data.get('wamid')
                meta = data.get('metaMessageStatus','accepted')
                if (data.get('from')==self._own and data.get('to')==TEST_PHONE and data.get('type')==kind
                        and data.get('wabaId')==self._identity[0]
                        and data.get('phoneNumberId', self._identity[1])==self._identity[1]
                        and data.get('status')=='accepted' and meta in ('accepted','held_for_quality_assessment')
                        and data.get('id') and ('wamid' not in data or
                             type(wamid) is str and re.fullmatch(r'wamid[.][!-~]{1,1018}',wamid))):
                    provider = _provider(data['id'])
                    state = 'uncertain'
                    if wamid:
                        mid = _hash(wamid)
                        state = 'held' if meta=='held_for_quality_assessment' else 'accepted'
            except PilotError:
                pass
            finally:
                with self._lock:
                    self._posting = False
                    with self._db() as db:
                        if provider and not db.execute(
                                'SELECT 1 FROM messages WHERE mid=? OR provider=?',(mid,provider)).fetchone():
                            db.execute('UPDATE messages SET mid=?,provider=?,state=? WHERE nonce=?',
                                       (mid,provider,state,nonce))
                            for r in db.execute("""SELECT mid,provider,state,at,receivedAt,sentAt
                                    FROM early WHERE session=? AND (mid=? OR provider=?)""",
                                    (self._session,mid,provider)).fetchall():
                                self._receipt(db,*r,early=True)
                        db.execute('DELETE FROM early WHERE session=?',(self._session,))
                        result = _result(db.execute('SELECT * FROM messages WHERE nonce=?',(nonce,)).fetchone(),False)
            return result
