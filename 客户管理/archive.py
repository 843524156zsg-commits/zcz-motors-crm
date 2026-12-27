"""每客一库，保留历次档案和对话依据。手工补录只写本机，不修改原始对话。"""
from contextlib import closing
from datetime import datetime, timezone
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import sqlite3
import tempfile
from threading import RLock
from zoneinfo import ZoneInfo

import history_sources
from whatsapp_events import SOURCE as PLATFORM

ROOT = Path(__file__).resolve().parent
NZ = ZoneInfo('Pacific/Auckland')
KEY = re.compile(r'[1-9][0-9]{0,3}-[0-9]{4}[A-Z]?')
MINUTE = re.compile(r'[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}')
FIELDS = ('at', 'side', 'original', 'zh', 'source', 'kind', 'state')
LOCK = RLock()
SCHEMA = (
    'CREATE TABLE identity(id INTEGER PRIMARY KEY CHECK(id=1), client TEXT NOT NULL UNIQUE)',
    'CREATE TABLE profiles(id INTEGER PRIMARY KEY, saved TEXT NOT NULL, signature TEXT NOT NULL, body TEXT NOT NULL)',
    'CREATE VIEW current_profile AS SELECT * FROM profiles ORDER BY id DESC LIMIT 1',
    '''CREATE TABLE messages(
       id INTEGER PRIMARY KEY, fingerprint TEXT NOT NULL UNIQUE, manual INTEGER NOT NULL,
       active INTEGER NOT NULL, recorded TEXT NOT NULL, at TEXT NOT NULL,
       side TEXT NOT NULL CHECK(side IN ('in','out','note')), original TEXT NOT NULL,
       zh TEXT NOT NULL, source TEXT NOT NULL, kind TEXT NOT NULL, state TEXT NOT NULL)''',
    'CREATE VIEW dialog AS SELECT at,side,original,zh,source,kind,state FROM messages WHERE active=1 ORDER BY at,id'
)


def dump(obj):
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(',', ':'))


def digest(obj):
    return sha256(dump(obj).encode()).hexdigest()


def message(at, side, zh, source, kind, original='', state=''):
    return dict(at=at, side=side, original=original, zh=zh, source=source, kind=kind, state=state)


def summaries(row):
    """摘要没有精确时间或发言方时作为说明保留，不按逐句来往计数。"""
    if row.get('history'):
        yield message('', 'note', row['history'], '跟进表.md L'+str(row.get('row', '')), '完整台账摘录')
    if row.get('original') or row.get('source'):
        yield message('', 'note', row.get('need', ''), row.get('source') or '逐客复核',
                      '原话与需求摘要' if row.get('original') else '需求摘要', row.get('original', ''))
    video = row.get('video') or {}
    if video.get('need') or video.get('original'):
        yield message('', 'note', video.get('need', ''), video.get('source') or '视频复核',
                      '视频相关摘要', video.get('original', ''))
    for a in row.get('acts', []):
        if not a.get('what'):
            continue
        incoming, sent = a.get('inbound'), a.get('sent')
        # 两个方向混写、检查回执及仅有登记时刻的日志不能伪装为单条消息。
        side = 'note'
        if a.get('confirmed') and bool(incoming) != bool(sent):
            side = 'in' if incoming else 'out'
        source = '三国值班日志' + ('' if a.get('confirmed') else '（登记时间）')
        kind = '收发摘要' if incoming and sent else '沟通摘要' if incoming or sent else '核查记录'
        yield message(a.get('at', ''), side, a['what'], source, kind, state=a.get('state', ''))
    for edit in reversed(row.get('edits', [])):
        if edit.get('note'):
            yield message(edit.get('saved', '')[:16], 'note', edit['note'],
                          '本机跟进记录 #'+str(edit['ver']), '内部手记')


def compact(s):
    return re.sub(r'\s+', '', s).strip('「」“”。.，,！!？?')


_REPEAT = re.compile(r' · 同分钟第 [0-9]+ 条')
_RECEIPT_RANK = {'':0, '已发送':1, '发送失败':2, '已送达':3, '已读':4}


def _combine_observation(first, other):
    """保留人工确认的译文。平台只补足同侧、同分钟、同原文的回执。"""
    if not first['original'] or first['original']!=other['original']:
        return
    state = first['state']
    if (first['side']=='out' and state in _RECEIPT_RANK
            and _RECEIPT_RANK.get(other['state'],-1)>_RECEIPT_RANK[state]):
        state = other['state']
    if not first['zh'] and other['zh']:
        first.update(other)
    if state!=first['state']:
        first['state']=state
        # 逐句记录还会再和手工补录合并。仅真正提升回执时补充来源，不改旧有强回执。
        if first['side']=='out' and state and PLATFORM not in first['source']:
            first['source'] = (first['source']+' · ' if first['source'] else '')+PLATFORM


def merge(*groups):
    """优先手工对照。相同短答在不同时刻可独立存在。"""
    result = []
    originals, exact, timed = set(), {}, set()
    for group in groups:
        for raw in group:
            m = {f: str(raw.get(f) or '').strip() for f in FIELDS}
            if m['side'] not in ('in', 'out', 'note'):
                raise ValueError('对话方向无效，请核对来源')
            if not m['zh'] and not m['original']:
                continue
            orig, zh = compact(m['original']), compact(m['zh'])
            slot = m['at'], m['side']
            token = orig or zh or m['original'] or m['zh']
            if orig and not m['at'] and orig in originals and m['side'] == 'note':
                # 已有该句的单独译文时，不重复展示原句，保留不同的复核要点。
                if not zh or any(zh == compact(x['zh']) for x in result):
                    continue
                m['original'] = orig = ''
                if m['kind'] == '原话与需求摘要':
                    m['kind'] = '需求摘要'
                token = zh
            if m['kind'] == '内部手记':
                token = (token, m['source'])
            platform = PLATFORM in m['source']
            if platform:
                repeat = _REPEAT.search(m['kind'])
                if repeat:
                    token = (token,repeat[0])
            prior = exact.get((slot,token))
            if prior and (platform or PLATFORM in prior['source']):
                # 平台原文不因标点或空格相近就合并，例如“可以？”与“可以！”。
                if prior['original']!=m['original']:
                    token = (token,'原文',m['original'])
                    prior = exact.get((slot,token))
                if prior:
                    _combine_observation(prior,m)
            if prior:
                continue
            if not platform and not orig and len(m['at']) == 16 and slot in timed and m['side'] != 'note':
                continue
            if (not orig and m['source'].startswith('三国值班日志') and m['side'] != 'note'
                    and any((x['at'], x['side']) == slot for x in result)):
                continue
            if not orig and m['at'] and m['kind'] != '内部手记' and len(zh) > 10 and any(
                other['at'] == m['at'] and len(compact(other['zh'])) > 10
                and (zh in compact(other['zh']) or compact(other['zh']) in zh)
                for other in result
            ):
                continue
            if orig:
                originals.add(orig)
                timed.add(slot)
            exact[slot, token] = m
            result.append(m)
    return sorted(result, key=lambda m: m['at'])


def sources(snapshot, root):
    checked = {}
    for name in ('逐句对照','当日对照','早期对照','往期补充','会话补录'):
        file = root/'资料'/(name+'.json')
        group = json.loads(file.read_text(encoding='utf-8-sig')) if file.exists() else {}
        if not isinstance(group, dict):
            raise ValueError('逐句对照需要按客户编号分组')
        for who, msgs in group.items():
            if not isinstance(msgs, list):
                raise ValueError('对照格式须为列表 '+who)
            checked.setdefault(who, []).extend(msgs)
    keys = [row['key'] for row in snapshot['rows']]
    if len(set(keys)) != len(keys) or not all(KEY.fullmatch(k) for k in keys):
        raise ValueError('客户编号重复或格式不正确，未生成独立档案')
    history = history_sources.collect(snapshot)
    # 摘录翻译必须与原档逐项相符。若日后核到了整条消息，以完整原话为准。
    excerpts = {}
    path = root/'资料'/'摘录译文.json'
    if path.exists():
        for item in json.loads(path.read_text(encoding='utf-8-sig')):
            ref = tuple(item[f] for f in ('key','at','side','kind','original'))
            if ref in excerpts or not KEY.fullmatch(ref[0]) or not ref[-1] or not item['zh'].strip():
                raise ValueError('摘录对照重复或缺少内容，请核对 '+ref[0])
            excerpts[ref] = item['zh'].strip()
    result = {}
    for r in snapshot['rows']:
        key = r['key']
        verified = checked.get(key, [])
        if not isinstance(verified, list) or any(not isinstance(m, dict) or
                                                 m.get('key', key) != key for m in verified):
            raise ValueError('逐句对照客户编号不一致，请核对 '+key)
        # crm.snapshot 已按唯一完整号码把平台事件投影进 acts。这里只读，不二次查库或注入。
        lines = [m for event in r.get('acts',[]) for m in event.get('dialog',[])]
        shift_lines = (m for m in lines if PLATFORM not in (m.get('source') or ''))
        observed = (m for m in lines if PLATFORM in (m.get('source') or ''))
        result[key] = merge(verified, shift_lines, observed, history.get(key, []), summaries(r))
        for m in result[key]:
            translated = excerpts.get((key,m['at'],m['side'],m['kind'],m['original']))
            if not translated or m['kind'] in ('对照译文','语音听译','来信译文'):
                continue
            m['source'] += ' · '+m['kind']+(' · 原记录：'+m['zh'] if m['zh'] else '')
            if '自动问候' in m['kind'] or m['kind'] == '预填问句':
                m['kind'] += '译文'
            else:
                m['kind'] = '摘录译文'
            m['zh'] = translated
    return result


def directory(parent, name):
    folder = parent/name
    folder.mkdir(mode=0o700, exist_ok=True)
    if folder.is_symlink() or not folder.is_dir():
        raise ValueError('客户档案目录不安全，请核查')
    return folder


def backup(root, path, day):
    dest = directory(directory(directory(root, '备份'), '客户档案'), day)/path.name
    if dest.is_symlink():
        raise ValueError('请检查客户档案备份位置')
    if dest.exists():
        if not dest.is_file() or not dest.stat().st_size:
            raise ValueError('客户档案备份异常')
        return
    fd, temp = tempfile.mkstemp(dir=dest.parent, suffix='.tmp')
    os.close(fd)
    try:
        with closing(sqlite3.connect(path.as_uri()+'?mode=ro', uri=True)) as src, \
             closing(sqlite3.connect(temp)) as dst:
            src.backup(dst)
            if dst.execute('PRAGMA quick_check').fetchone()[0] != 'ok':
                raise ValueError('客户档案备份校验失败')
        os.link(temp, dest)
    finally:
        Path(temp).unlink(missing_ok=True)


def save_message(conn, m, manual, saved, active):
    fp = digest([manual, m])
    conn.execute('''INSERT INTO messages(fingerprint, manual, active, recorded, at, side,
                    original, zh, source, kind, state) VALUES(?,?,?,?,?,?,?,?,?,?,?)
                    ON CONFLICT(fingerprint) DO UPDATE SET active=excluded.active''',
                 (fp, manual, active, saved, *(m[f] for f in FIELDS)))


def sync(root, row, imported, new=None):
    key = row['key']
    if not KEY.fullmatch(key):
        raise ValueError('客户编号格式无效')
    path = directory(root, '客户档案')/(key+'.sqlite3')
    if path.is_symlink() or (path.exists() and (not path.is_file() or path.stat().st_nlink != 1)):
        raise ValueError('客户档案路径异常，请核查 '+key)
    # 需求是对已归属对话的只读投影，规则调整不能产生新的客户档案版本。
    profile = {k:v for k,v in row.items() if k not in ('timeState','review','dialog','demands','demandAction','demandNext')}
    signature = digest([profile, imported])
    saved = datetime.now(NZ).isoformat(timespec='seconds')
    duplicate = False
    with closing(sqlite3.connect(path, timeout=8)) as conn, conn:
        conn.row_factory = sqlite3.Row
        conn.execute('BEGIN IMMEDIATE')
        first = not conn.execute("SELECT 1 FROM sqlite_master WHERE type='table'").fetchone()
        if first:
            path.chmod(0o600)
            for statement in SCHEMA:
                conn.execute(statement)
            conn.execute('INSERT INTO identity VALUES(1,?)', (key,))
        identity = conn.execute('SELECT client FROM identity WHERE id=1').fetchone()
        if identity is None or identity[0] != key:
            raise ValueError('客户档案编号与文件不符，已停止同步 '+key)
        last = conn.execute('SELECT signature FROM current_profile').fetchone()
        changed = not last or last[0] != signature
        manual = [dict(m) for m in conn.execute(
            'SELECT at,side,original,zh,source,kind,state FROM messages WHERE manual=1 ORDER BY id DESC')]
        if new:
            duplicate = any(all(m[f] == new[f] for f in ('at','side','original','zh'))
                            for m in manual + imported)
        if changed or (new and not duplicate):
            if not first:
                backup(root, path, saved[:10])
            if changed:
                conn.execute('INSERT INTO profiles(saved,signature,body) VALUES(?,?,?)',
                             (saved, signature, dump(profile)))
            if new and not duplicate:
                manual.insert(0, new)
            # 对照译文可取代同一句的旧摘要。旧导入和旧手记保留在 messages，
            # 视图 dialog 只列出与页面一致的有效记录。
            row['dialog'] = merge(manual, imported)
            conn.execute('UPDATE messages SET active=0 WHERE active=1')
            visible = {dump(m):m for m in row['dialog']}
            for is_manual, entries in ((1,manual), (0,imported)):
                for m in entries:
                    save_message(conn, m, is_manual, saved, visible.pop(dump(m),None) is not None)
            # 译文与外发回执可能来自两条证据。原记录保留，组合后的展示项不冒充手工原文。
            for m in visible.values():
                save_message(conn, m, 0, saved, True)
        else:
            row['dialog'] = merge(manual, imported)
    return duplicate


def enrich(snapshot, root=ROOT):
    root = Path(root).resolve()
    with LOCK:
        grouped = sources(snapshot, root)
        for row in snapshot['rows']:
            sync(root, row, grouped[row['key']])
    return snapshot


def append(body, snapshot, root=ROOT):
    if not isinstance(body, dict) or not all(isinstance(body.get(f, ''), str)
                      for f in ('key','side','at','original','zh','kind')):
        raise ValueError('请检查对话格式')
    key, side, at, original, zh, kind = (body.get(f,'').strip()
        for f in ('key','side','at','original','zh','kind'))
    if side not in ('in','out','note') or kind not in ('对照译文','语音听译','沟通摘要'):
        raise ValueError('请选择对话方向及记录类型')
    if not zh or (kind == '对照译文' and not original):
        raise ValueError('请填写中文内容，对照译文还需原文')
    if max(len(zh),len(original)) > 12000 or '\x00' in zh+original:
        raise ValueError('对话内容过长或格式异常')
    if not MINUTE.fullmatch(at):
        raise ValueError('请填写奥克兰日期和时间')
    try:
        stamp = datetime.fromisoformat(at).replace(tzinfo=NZ)
        if stamp.astimezone(timezone.utc).astimezone(NZ) != stamp:
            raise ValueError
    except ValueError:
        raise ValueError('请填写有效的奥克兰日期和时间') from None
    row = next((r for r in snapshot['rows'] if r['key']==key), None)
    if not row:
        raise ValueError('未找到该客户，请刷新核对')
    root = Path(root).resolve()
    with LOCK:
        group = sources(snapshot, root)[key]
        item = message(at, side, zh, '本机手工补录', kind, original)
        duplicate = sync(root, row, group, item)
    return {'ok':True, 'duplicate':duplicate}
