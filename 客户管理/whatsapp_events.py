"""WhatsApp Business Platform 本机收件库。无监听、网络、环境读取或发送功能。

receive 接受调用方传入的原始 POST 字节和请求头，只在事务提交后确认收妥。
异常时调用方不得确认成功，也不应记录请求体、请求头或密钥。
在 archive.sources 中以 grouped(snapshot['rows'], root) 只读取得逐句记录。
"""
from collections import Counter, defaultdict
from contextlib import closing
from datetime import datetime
from hashlib import sha256
import hmac
import json
import os
from pathlib import Path
import re
import sqlite3
import unicodedata
from zoneinfo import ZoneInfo


ROOT = Path(__file__).resolve().parent
NZ = ZoneInfo('Pacific/Auckland')
LIMIT = 3 * 1024 * 1024
SOURCE = 'WhatsApp Business Platform'
MEDIA = {'image':'图片', 'video':'视频', 'document':'文件', 'audio':'语音',
         'voice':'语音', 'sticker':'贴纸', 'location':'位置', 'contacts':'名片'}
RECEIPTS = {'sent': '已发送', 'failed': '发送失败', 'delivered': '已送达', 'read': '已读'}
SCHEMA = (
    'CREATE TABLE IF NOT EXISTS account (singleton INTEGER PRIMARY KEY CHECK(singleton=1), scope TEXT NOT NULL)',
    '''CREATE TABLE IF NOT EXISTS messages (
        mid TEXT PRIMARY KEY, peer TEXT NOT NULL, stamp INTEGER NOT NULL, side TEXT NOT NULL,
        original TEXT NOT NULL, zh TEXT NOT NULL, kind TEXT NOT NULL)''',
    '''CREATE TABLE IF NOT EXISTS receipts (
        mid TEXT NOT NULL, peer TEXT NOT NULL, status TEXT NOT NULL, stamp INTEGER NOT NULL,
        PRIMARY KEY(mid, peer, status, stamp))''',
)


def inbox_root(root):
    """Only an explicitly paired Mac CRM uses the login service's private store."""
    root=Path(root).resolve()
    marker=root/'.正式收件'
    if root!=ROOT or not marker.exists():
        return root
    installed=Path.home()/'Library/Application Support/ZCZ Example/WhatsApp Receiver'
    if (marker.is_symlink() or marker.read_text().strip()!=str(root) or
            (root/'私有推送'/'收件.sqlite3').exists() or installed.is_symlink() or
            installed.resolve()!=installed or installed.stat().st_uid!=os.getuid() or
            installed.stat().st_mode & 0o077):
        raise ValueError('收件目录需复核，请勿同时启用两个数据库')
    return installed


def _database(root, create=False):
    directory = inbox_root(root) / '私有推送'
    db = directory / '收件.sqlite3'
    if create:
        directory.mkdir(mode=0o700, exist_ok=True)
    if directory.is_symlink() or db.is_symlink():
        raise ValueError('收件库路径异常')
    if not create and not db.exists():
        return None
    if directory.stat().st_mode & 0o077:
        raise ValueError('收件目录须仅本机本人可访问')
    if create:
        try:
            fd = os.open(db, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        except FileExistsError:
            pass
        else:
            os.close(fd)
    info = db.stat()
    if not db.is_file() or info.st_nlink != 1 or info.st_mode & 0o077:
        raise ValueError('收件库文件或权限异常')
    return sqlite3.connect(db.as_uri() + ('?mode=rw' if create else '?mode=ro'), uri=True, timeout=8)


def _validate(body, headers, secret, waba, business):
    if not isinstance(body, bytes) or not 0 < len(body) <= LIMIT:
        raise ValueError('需要限长的原始请求字节')
    if not all(isinstance(v, str) and re.fullmatch('[0-9]{1,32}', v) for v in (waba,business)):
        raise ValueError('未指定合法业务账户及号码 ID')
    if isinstance(secret, str):
        secret = secret.encode('utf-8')
    if not isinstance(secret, bytes) or not secret.strip():
        raise ValueError('缺少签名验证配置')
    def header(name):
        values = [v for k,v in headers.items() if str(k).lower()==name]
        return values[0] if len(values)==1 and isinstance(values[0],str) else ''
    if header('content-type').split(';',1)[0].strip().lower() != 'application/json':
        raise ValueError('仅接收 JSON')
    signature = header('x-hub-signature-256')
    if not re.fullmatch('sha256=[a-fA-F0-9]{64}', signature) or not hmac.compare_digest(
            hmac.digest(secret,body,'sha256'), bytes.fromhex(signature[7:])):
        raise PermissionError('签名验证未通过')


def _object(value):
    if not isinstance(value, dict):
        raise ValueError('推送项格式有误')
    return value


def _items(value):
    if not isinstance(value, list):
        raise ValueError('需要推送数组')
    return map(_object,value)


def is_test_number(value):
    """只隔离指定的新西兰测试全号。客户编号、四位尾号和自由文本均不作号码匹配。"""
    if not isinstance(value, str):
        return False
    digits = re.sub(r'[\s().\-\u200e\u200f\u2010-\u2014]', '', unicodedata.normalize('NFKC', value))
    return bool(re.fullmatch(r'(?:0|(?:\+|00)?640?)210005701', digits))


def _number(value):
    if not isinstance(value,str):
        return ''
    normalized = re.sub(r'[ ()-]', '', value)
    return '+' + normalized.lstrip('+') if re.fullmatch(r'\+?[1-9][0-9]{6,14}', normalized) else ''


def _identity(event):
    mid = event.get('id')
    at = event.get('timestamp')
    if (not isinstance(mid,str) or not mid.strip() or len(mid)>1024 or
            not re.fullmatch('[1-9][0-9]{0,9}', str(at))):
        raise ValueError('消息 ID 或原始秒数缺失')
    # 消息 ID 可能含号码，不将原 ID 带入档案。
    return sha256(mid.encode()).hexdigest(), int(at)


def _content(m, side):
    typ = m.get('type')
    if not isinstance(typ,str):
        raise ValueError('缺少消息类型')
    label = '平台来信' if side=='in' else '平台 App 外发'
    if typ=='text':
        text = _object(m.get('text')).get('body')
    elif typ=='button':
        text = _object(m.get('button')).get('text')
    elif typ=='interactive':
        reply = _object(m.get('interactive'))
        section = reply.get('type')
        if section not in ('list_reply','button_reply'):
            return '', '互动消息待核', '平台互动占位'
        text = _object(reply.get(section)).get('title')
    elif typ in MEDIA:
        media = m.get(typ)
        caption = media.get('caption') if isinstance(media,dict) else None
        if caption is None or (isinstance(caption,str) and not caption.strip()):
            return '', MEDIA[typ]+'待核', '媒体来信' if side=='in' else '平台 App 外发媒体'
        text = caption
        label += MEDIA[typ]+'配文'
    else:
        # 系统提示、编辑、撤回或未知事件只作占位，不假造客户来信或我方回复。
        return '', '其他平台事件待核', '平台事件占位'
    if not isinstance(text,str) or not text.strip() or '\x00' in text:
        raise ValueError('原文无效')
    return text, '', label+'原文待译'


def _events(payload,waba,business,*,ignored=None):
    if _object(payload).get('object')!='whatsapp_business_account' or not payload.get('entry'):
        raise ValueError('不是业务账户事件')
    for entry in _items(payload['entry']):
        if entry.get('id')!=waba:
            raise PermissionError('业务账户不匹配')
        for change in _items(entry.get('changes')):
            field = change.get('field')
            if field not in ('messages','smb_message_echoes'):
                continue
            value = _object(change.get('value'))
            meta = _object(value.get('metadata'))
            if value.get('messaging_product')!='whatsapp' or meta.get('phone_number_id')!=business:
                raise PermissionError('业务号码不匹配')
            if is_test_number(meta.get('display_phone_number')):
                raise PermissionError('测试号码不能作为正式业务号')
            own = _number(meta.get('display_phone_number'))
            if 'display_phone_number' in meta and not own:
                raise ValueError('业务号码格式无效')
            outgoing = field=='smb_message_echoes'
            if value.get('messages' if outgoing else 'message_echoes'):
                raise ValueError('消息方向与订阅字段冲突')
            for m in _items(value.get('message_echoes' if outgoing else 'messages',[])):
                mid,stamp = _identity(m)
                side = 'out' if outgoing else 'in'
                raw_peer = m.get('to' if outgoing else 'from')
                source = m.get('from' if outgoing else 'to')
                if is_test_number(source):
                    raise PermissionError('测试号码不能作为正式业务号')
                if is_test_number(raw_peer):
                    if ignored is not None:ignored['test']+=1
                    continue
                peer = _number(raw_peer)
                if (not peer or peer==own or (outgoing and not _number(source))
                        or (own and source is not None and _number(source)!=own)):
                    raise ValueError('无法确定一对一消息方向或号码')
                text,zh,kind = _content(m,side)
                yield 'message',(mid,peer,stamp,side,text,zh,kind)
            for status in _items(value.get('statuses',[])):
                mid,stamp = _identity(status)
                if is_test_number(status.get('recipient_id')):
                    if ignored is not None:ignored['test']+=1
                    continue
                peer = _number(status.get('recipient_id'))
                state = status.get('status')
                if not peer or peer==own:
                    raise ValueError('回执收件号码不明')
                if not isinstance(state,str) or state not in RECEIPTS:
                    raise ValueError('尚不支持该回执状态')
                yield 'receipt',(mid,peer,state,stamp)


def receive(body, headers, *, app_secret, waba_id, phone_number_id, root=ROOT):
    """验证、原子持久化。一个私有目录只接一个 WABA 和业务号码，不保存签名或凭证。"""
    _validate(body,headers,app_secret,waba_id,phone_number_id)
    try:
        payload = json.loads(body.decode('utf-8'))
    except (UnicodeError,ValueError,RecursionError):
        raise ValueError('无效 JSON') from None
    ignored = Counter()
    events = list(_events(payload,waba_id,phone_number_id,ignored=ignored))
    if not 0<len(events)+ignored['test']<=1000:
        raise ValueError('没有可处理的受支持事件或一次提交过多')
    if not events:
        return dict(accepted=True,messages=0,receipts=0,duplicates=0)
    return _commit(events,waba_id,phone_number_id,root)


def _reply_echo(saved, echo):
    # 仅同一条已核实真人文字代回可匹配稍后到达的未翻译 App 回显。
    return (saved[6]=='CRM 真人代回' and bool(saved[5]) and saved[3]=='out'
            and echo[5:]==('', '平台 App 外发原文待译')
            and saved[:2]==echo[:2] and saved[3:5]==echo[3:5]
            and abs(saved[2]-echo[2])<=60)


def _commit(events,waba_id,phone_number_id,root,*,attach=None):
    """仅供已验签、已核业务身份且已由 _events 解析的正式事件共用。"""
    if not 0<len(events)<=1000 or any(is_test_number(values[1]) for _,values in events):
        raise ValueError('不支持的正式收件批次')
    if attach is not None and (len(events)!=1 or events[0][0]!='message' or events[0][1][3]!='in'):
        raise ValueError('附件只可关联本次唯一的客户来信')
    scope = sha256((waba_id+'/'+phone_number_id).encode()).hexdigest()
    counts = Counter()
    with closing(_database(root,True)) as con, con:
        con.execute('BEGIN IMMEDIATE')
        for statement in SCHEMA:
            con.execute(statement)
        con.execute('INSERT OR IGNORE INTO account VALUES (1,?)',(scope,))
        if con.execute('SELECT scope FROM account').fetchone()!=(scope,):
            raise PermissionError('收件库已绑定另一业务账户或号码')
        for event,values in events:
            mid,peer = values[:2]
            existing = con.execute('SELECT * FROM messages WHERE mid=?',(mid,)).fetchone()
            if con.execute('SELECT 1 FROM receipts WHERE mid=? AND peer<>?',(mid,peer)).fetchone():
                raise ValueError('回执与消息的客户不一致')
            if event=='message':
                if existing and existing!=values and not _reply_echo(existing,values):
                    raise ValueError('同一消息 ID 的内容或归属冲突')
                if values[3]=='in' and con.execute('SELECT 1 FROM receipts WHERE mid=?',(mid,)).fetchone():
                    raise ValueError('回执方向冲突')
                if not existing:
                    con.execute('INSERT INTO messages VALUES (?,?,?,?,?,?,?)',values)
                    counts['messages']+=1
                if attach is not None:
                    attach(con,mid)
            else:
                if existing and (existing[1]!=peer or existing[3]!='out'):
                    raise ValueError('回执归属或方向冲突')
                counts['receipts']+=con.execute('INSERT OR IGNORE INTO receipts VALUES (?,?,?,?)',values).rowcount
    return dict(accepted=True,messages=counts['messages'],receipts=counts['receipts'],
                duplicates=len(events)-sum(counts.values()))


def _at(stamp):
    return datetime.fromtimestamp(stamp,NZ).strftime('%Y-%m-%dT%H:%M')


def _links(rows):
    by_phone = defaultdict(list)
    keys = Counter()
    for row in rows:
        if is_test_number(row.get('phone')):
            continue
        key = row.get('key','')
        keys[key]+=1
        peer = _number(row.get('phone'))
        if peer:
            by_phone[peer].append(row)
    result = {}
    for peer,group in by_phone.items():
        row = group[0]
        key = row.get('key','')
        code,_,tail = key.partition('-')
        if (len(group)==1 and keys[key]==1 and row.get('waLinked') is True
                and re.fullmatch(r'[1-9][0-9]{0,3}-[0-9]{4}[A-Z]?',key)
                and peer.startswith('+'+code) and peer.endswith(tail[:4])):
            result[peer]=key
    return result,by_phone


def _records(root):
    db = _database(root)
    if db is None:
        return []
    with closing(db) as con:
        # 允许回执先到。没有外发原文时绝不依回执造出一轮外发。
        if not con.execute("SELECT 1 FROM sqlite_master WHERE name='messages'").fetchone():
            return []
        return con.execute('''SELECT m.peer,m.stamp,m.side,m.original,m.zh,m.kind,
            MAX(CASE r.status WHEN 'read' THEN 4 WHEN 'delivered' THEN 3
                WHEN 'failed' THEN 2 WHEN 'sent' THEN 1 ELSE 0 END)
            FROM messages m LEFT JOIN receipts r ON r.mid=m.mid AND r.peer=m.peer
            GROUP BY m.mid ORDER BY m.stamp,m.mid''').fetchall()


def grouped(rows, root=ROOT):
    """仅已唯一绑定的完整号码。时间按推送内的业务时间排序，绝不使用到达时间。"""
    links,_ = _links(rows)
    if not links:
        return {}
    records = _records(root)
    sides = defaultdict(set)
    for peer,stamp,side,*_ in records:
        sides[peer,stamp].add(side)
    result = {}
    occurrences = Counter()
    for peer,stamp,side,text,zh,kind,rank in records:
        key = links.get(peer)
        if not key:
            continue
        # 同秒双方都有消息，不能根据推送先后猜顺序，交给 handoff 的多来源保护。
        source = SOURCE + (' · 同秒待核 '+side if len(sides[peer,stamp])>1 else '')
        state = '' if side=='in' else ('已发送','已发送','发送失败','已送达','已读')[rank]
        if kind.endswith('占位'):
            side,state = 'note',''
        at = _at(stamp)
        # 同一分钟发出两次相同原话，两个平台消息 ID 均须留下。无需把 ID 暴露给工作台。
        token = key,at,side,text.strip(),zh
        occurrences[token]+=1
        if occurrences[token]>1:
            kind += ' · 同分钟第 '+str(occurrences[token])+' 条'
        result.setdefault(key,[]).append(dict(at=at,side=side,original=text,zh=zh,
                                               source=source,kind=kind,state=state))
    return result


def journal(rows, root=ROOT):
    """按原始时间顺序投影到 CRM 的只读归档。外发回传只作观察，绝不标为值班实发。"""
    result = {}
    for key,lines in grouped(rows,root).items():
        events = result[key] = []
        for line in lines:
            at = line['at']
            if not events or events[-1]['at']!=at:
                events.append(dict(at=at,when=at,what='',state='仅归档',confirmed=True,
                                   inbound=False,sent=False,observedOut=False,archiveOnly=True,dialog=[]))
            current = events[-1]
            current['dialog'].append(line)
            if line['side']=='in':
                current['inbound']=True
            if line['side']=='out' and line['state'] in ('已发送','已送达','已读'):
                current['observedOut']=True
    return result


def candidates(rows, root=ROOT):
    """仅内部查漏。号码未绑定或有歧义的来信单列，不建档、不输出全文或完整号码。"""
    links,known = _links(rows)
    result = {}
    for peer,stamp,side,_,_,kind,_ in _records(root):
        if is_test_number(peer) or peer in links or side!='in' or kind.endswith('占位'):
            continue
        item = result.setdefault(peer,dict(tail=peer[-4:],firstAt=_at(stamp),incoming=0,
                                           reason='绑定待核' if peer in known else '新号待核'))
        item['incoming']+=1
        item['lastAt']=_at(stamp)
    return list(result.values())
