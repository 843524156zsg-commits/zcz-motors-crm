"""本人手机与本机工作台之间的本地操作入口。这里只登记交办，绝不发送。

python3 -B mobile_actions.py export 只读，号码仅放在本人可见的 rows。
python3 -B mobile_actions.py 从 stdin 接收 {items:[{id,op,body}]}。
编辑和交办须原样传回手机快照的 ver 和 revision，重试沿用同一 UUID。
"""
import json
import re
import sqlite3
import sys
import uuid
from contextlib import closing

import archive
import assistant_queue as aq
import crm
import first_ad
import last_turn


_ITEM = ('id', 'key', 'mode', 'state', 'created', 'updated', 'reviewOnce',
         'text', 'answer', 'foreign', 'firstAdModel', 'firstAdVerified','mediaIds')
_SAVE = set(crm.PROFILE) | {'key', 'create', 'ver', 'revision', 'stamp', 'category', 'transferSales',
                            'owner', 'priority', 'due', 'model', 'need', 'next', 'note', 'call'}
_TRANSCRIPT = {'key', 'ver', 'revision', 'at', 'side', 'kind', 'original', 'zh'}
_CURRENCY = r'(?:USD|RMB|CNY|美金|美元|元|دالر|دلار|доллар|\$|¥)'
_RANGE = r'\d{1,3}[ \u00a0]?\d{3}\s*[-–—]\s*\d{1,3}[ \u00a0]?\d{3}'
_NUMBER = re.compile(
    r'(?P<ordinary>(?<!\d)(?:20\d\d-(?:0[1-9]|1[0-2])-(?:0[1-9]|[12]\d|3[01])'
    rf'|{_CURRENCY}\s*{_RANGE}|{_RANGE}(?=\s*{_CURRENCY}))(?!\d))'
    r'|(?:[+＋]\s*|\d[ \t().\-‐‑–\u00a0]*)(?:\d[ \t().\-‐‑–\u00a0]*){6,}\d', re.I)
_SECRET = re.compile(r'(?i)\b(?:bearer\s+|(?:authorization|api[_-]?key|(?:access[_-]?)?token|'
                     r'password|secret)\s*[:=]\s*(?:bearer\s+)?)[^\s,;，。]+')


def _safe(text):
    return _NUMBER.sub(lambda match: match['ordinary'] or '〔号码已隐藏〕',
                       _SECRET.sub('〔已隐藏〕', text))


def _public(job):
    # 不把上下文副本、首询证据、绑定校验、随机令牌或原号码带回任务列表。
    result = {k: job[k] for k in _ITEM if k in job}
    for field in ('text', 'answer', 'foreign', 'firstAdModel'):
        if field in result:
            result[field] = _safe(result[field])
    return result


def _manual(key):
    """与 archive.sync 合并同一批手工记录，但导出绝不创建档案或更新视图。"""
    directory = crm.DB.parent/'客户档案'
    path = directory/(key+'.sqlite3')
    if not archive.KEY.fullmatch(key) or directory.is_symlink() or path.is_symlink():
        raise ValueError('客户档案路径异常，请核对')
    if not path.exists():
        return []
    if not path.is_file() or path.stat().st_nlink != 1:
        raise ValueError('请核对本机客户档案')
    with closing(sqlite3.connect(path.resolve().as_uri()+'?mode=ro', uri=True, timeout=8)) as con:
        con.row_factory = sqlite3.Row
        con.execute('BEGIN')
        identity = con.execute('SELECT client FROM identity WHERE id=1').fetchone()
        if not identity or identity[0] != key:
            raise ValueError('客户档案编号与内容不符，请核对')
        return [dict(m) for m in con.execute(
            'SELECT at,side,original,zh,source,kind,state FROM messages WHERE manual=1 ORDER BY id DESC')]


def _rows(snapshot, only=None):
    """按本机 /list 判断最新对话和保护。手机版本还覆盖绑定、首询与手工补录。"""
    contacts = {r['key']: (r['phone'], r['waLinked']) for r in snapshot['rows']}
    grouped = archive.sources(crm.without_numbers(snapshot), crm.DB.parent)
    import sales_gate
    reply_mode, epoch = sales_gate.read(crm.DB.parent)
    verified = first_ad.reviewed_ads()
    rows = []
    for row in snapshot['rows']:
        key = row['key']
        if only and key != only:
            continue
        row['phone'], row['waLinked'] = contacts[key]
        row['dialog'] = archive.merge(_manual(key), grouped[key])
        row['mobileRevision'] = crm.signature([
            row['revision'], contacts[key], first_ad.fields(key, verified), row['dialog']] + ([reply_mode,epoch] if epoch else []))
        if only and epoch: row['_replyPhase']=(reply_mode,epoch)
        row.update(first_ad.fields(key, verified))
        rows.append(row)
    import sales, history_media
    rows = sales.annotate_all(last_turn.annotate(rows))
    history_media.annotate(rows)
    return rows


def _access(row):
    for once in (False, True):
        try:
            aq._reply_guard(row, once)
            return 'once' if once else 'open'
        except ValueError:
            continue
    return 'blocked'


def export():
    rows = [dict(key=r['key'], replyAccess=_access(r), waLinked=r['waLinked'],
                 phone=r['phone'] if r['waLinked'] else '', ver=r['ver'], revision=r['mobileRevision'])
            for r in _rows(crm.snapshot())]
    return dict(rows=rows, items=[_public(j) for j in aq.agenda()['items']])


def _current(body, con=None):
    rows = _rows(crm.snapshot(con=con), body['key'])
    if not rows:
        raise ValueError('未找到该客户，请刷新核对')
    row = rows[0]
    import handoff
    if handoff.lookup_enabled() and handoff.lookup_allowed(row) and not (row.get('directOnly') or handoff.qualified_at(row)):
        raise ValueError('此号码仅供查阅，未进入销售工作台。')
    if (type(body.get('ver')) is not int or body['ver'] != row['ver']
            or body.get('revision') != row['mobileRevision']
            or body.get('stamp', row['stamp']) != row['stamp']):
        raise ValueError('客户档案、对话或绑定已更新，请刷新核对后重试')
    return row


def _apply(uid, op, body):
    key = body['key']
    if op == 'assistant':
        if 'op' in body:
            raise ValueError('请核对交办类型')
        row = _current(body)
        if body.get('mode') == 'reply':
            aq._reply_guard(row, body.get('reviewOnce') is True)
            # 本机提交时会再次核对台账。此处也要检查逐句补录里的最新交车地。
            aq._destination(row, aq._text(body.get('text')))
        req = dict(body, revision=row['revision'])
        req.setdefault('nonce', 'mobile:'+uid)
        return aq.submit(req, mobile_revision=body['revision'])['item']
    if op == 'cancel':
        if body.get('op', 'cancel') != 'cancel':
            raise ValueError('请核对撤销类型')
        return aq.submit(dict(body, op='cancel'))['item']
    if op == 'save':
        if set(body) - _SAVE or type(body.get('create', False)) is not bool:
            raise ValueError('请核对建档或跟进字段')
        if not body.get('create'):
            row = _current(body)
            body = dict(body, revision=row['revision'], stamp=row['stamp'])
        crm.save(body)
    elif op == 'transcript':
        if set(body) - _TRANSCRIPT:
            raise ValueError('请核对补录字段')
        # 串行化本机跟进、号码绑定与手机补录。单客库另有逐句去重和事务。
        with archive.LOCK, closing(crm.connect()) as con, con:
            con.execute('BEGIN IMMEDIATE')
            _current(body, con)
            crm.transcript(body)
    elif op == 'phone':
        prev, phone = body.get('previous'), body.get('phone')
        if (set(body) - {'key', 'phone', 'previous', 'verified', 'ver', 'revision'}
                or not isinstance(phone,str) or not isinstance(prev,str)
                or prev == phone or body.get('verified', True) is not True
                or (prev and (body.get('verified') is not True or 'revision' not in body))):
            raise ValueError('请核对完整号码和原关联')
        if 'ver' in body or 'revision' in body:
            _current(body)
        crm.bind_phone(dict(key=key, phone=phone, previous=prev))
    else:
        raise ValueError('未知手机操作')


def _once(uid, op, body):
    # 独立事务串行化并发重试，不占用 CRM 的写锁。只存摘要和任务 ID。
    # 即便进程在业务提交后、回执落盘前退出，业务端仍有唯一键、版本与去重保护。
    path = crm.DB.with_name('手机操作回执.sqlite3')
    if path.is_symlink() or path.exists() and (not path.is_file() or path.stat().st_nlink != 1):
        raise ValueError('请检查本机操作回执文件')
    digest = archive.digest([op, body])
    with closing(sqlite3.connect(path, timeout=30)) as con, con:
        con.execute('BEGIN IMMEDIATE')
        con.execute('CREATE TABLE IF NOT EXISTS receipts('
                    'uid TEXT PRIMARY KEY, digest TEXT NOT NULL, job TEXT)')
        prev = con.execute('SELECT digest,job FROM receipts WHERE uid=?', (uid,)).fetchone()
        if prev:
            if prev[0] != digest:
                raise ValueError('操作编号已用于其他内容，请刷新核对')
            if prev[1]:
                with closing(crm.readonly()) as local:
                    return aq._read(local, prev[1])
            return
        job = _apply(uid, op, body)
        con.execute('INSERT INTO receipts VALUES(?,?,?)', (uid, digest, job and job['id']))
        return job


def _one(action):
    result = dict(id='', ok=False, key='')
    try:
        raw = action.get('id') if isinstance(action, dict) else None
        if not isinstance(raw, str) or not re.fullmatch(
                r'[a-f0-9]{8}-(?:[a-f0-9]{4}-){3}[a-f0-9]{12}', raw, re.I) or not uuid.UUID(raw).int:
            raise ValueError('操作编号须为 UUID')
        result['id'] = raw
        body = action.get('body')
        key = body.get('key') if isinstance(body, dict) else None
        if not isinstance(key, str) or not re.fullmatch(crm.KEY_RE, key):
            raise ValueError('请核对完整客户编号')
        result['key'] = key
        if set(action) != {'id', 'op', 'body'} or not isinstance(action['op'], str):
            raise ValueError('请核对手机操作字段')
        job = _once(raw.lower(), action['op'], body)
        if job:
            result['item'] = _public(job)
        result['ok'] = True
    except (UnicodeError, TypeError, OverflowError):
        result['error'] = '操作格式有误，请核对'
    except ValueError as exc:
        result['error'] = _safe(str(exc))[:180]
    except Exception:
        result['error'] = '本机暂时无法确认，请保留原操作编号重试'
    return result


def process(payload):
    if not isinstance(payload, dict) or set(payload) != {'items'} or not isinstance(payload['items'], list):
        raise ValueError('请输入操作列表')
    return dict(results=[_one(action) for action in payload['items']])


def main(args=None):
    args = sys.argv[1:] if args is None else args
    try:
        if args == ['export']:
            result = export()
        elif not args:
            result = process(json.load(sys.stdin))
        else:
            raise ValueError
        print(json.dumps(result, ensure_ascii=False, allow_nan=False))
        return 0
    except Exception:
        # 错误回执不包含路径、原始请求、认证信息和号码。
        print('{"error":"本机同步失败，请检查输入和本机档案"}')
        return 1


if __name__ == '__main__':
    sys.exit(main())
