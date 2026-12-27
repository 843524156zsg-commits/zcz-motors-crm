"""仅在本机核查与占用一次首接机会。无发信、解锁、计时重试或客户档案写入。"""
import argparse
from contextlib import closing
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import sqlite3
import sys
from zoneinfo import ZoneInfo

import crm
import last_turn
from 首接话术 import compose, TEMPLATES

START = '2026-12-27T16:11'  # Pacific/Auckland
DB = Path(__file__).resolve().parent / '.首接锁.sqlite3'
OWNERS = ('Derek', 'Henry', 'Frank', '待分配')
ZONES = {'976': 'Asia/Ulaanbaatar', '992': 'Asia/Dushanbe', '93': 'Asia/Kabul'}
BLOCK = re.compile(r'停联|拒绝联系|拒收|明确拒绝|不需要了|不要再联系|不再回复|勿扰|暂停|人工接手|'
                   r'已人工处理|已代回|待核发送|待发送|已定时|待复听|未读占位|旧价|身份不明|'
                   r'转人工|找真人|真人客服|人工客服|不要机器人|待补译|待译|已撤回')
DUP = '已占用首接机会，不重复发送。请真人核对原会话。'


def _inbound(row):
    return [m for m in row.get('dialog') or [] if m.get('side') == 'in']


def _invalid(row):
    key = row.get('key') or ''
    if not re.fullmatch(crm.KEY_RE, key) or key.split('-')[0] not in ZONES:
        return '市场或客户编号待核'
    try:
        phone = row.get('phone')
        if not phone or row.get('waLinked') is not True or crm.normalize_phone(key, phone) != phone:
            return '完整号码未唯一绑定'
    except ValueError:
        return '号码与编号不一致'
    if (row.get('locked') or row.get('guard') or row.get('lastProtected')
            or row.get('category') not in ('reply','waiting','progress')
            or row.get('firstInquiryStatus') == 'excluded'
            or BLOCK.search(' '.join(row.get(k) or '' for k in ('stage','need','next','timeState')))):
        return '保护、暂停、接手或状态待核'
    if (row.get('lastOut') or row.get('receipt') or row.get('pendingReceipt')
            or row.get('lastReadBeforeIn') or row.get('lastSide') != 'in'
            or row.get('lastCheck') != 'reply'
            or any(m.get('side') not in ('in','note') or m.get('state') in
                   ('已发送','已送达','已读','待发','待核发送','已定时','发送中','已人工回复')
                   for m in row.get('dialog') or [])
            or any(a.get('sent') or a.get('observedOut') or a.get('state') in
                   ('已发送','已送达','已读','已人工处理','待发','待核发送','已定时','暂停')
                   for a in row.get('acts') or [])):
        return '已有外发或末轮未能确认是待答首条'
    messages = _inbound(row)
    if len(messages) != 1:
        return '不是唯一一条客户来信'
    msg = messages[0]
    at = last_turn._at(msg.get('at'))
    if (len(at) != 16 or not START <= at <= crm.now().isoformat()[:16]
            or at != row.get('lastAt') or row.get('lastIn') not in (None,'',at)
            or row.get('firstInquiry') not in (None,'',at[:10])
            or any(a.get('inbound') and a.get('confirmed') and last_turn._at(a.get('at') or a.get('when')) < at
                   for a in row.get('acts') or [])
            or any(m.get('at') and last_turn._at(m['at'])[:10] < at[:10]
                   for m in row.get('dialog') or [])):
        return '首询早于启用时刻或时间记录不一致'
    if (msg.get('key',key) != key or not (msg.get('original') or '').strip()
            or not (msg.get('zh') or '').strip() or BLOCK.search(msg['zh'])
            or re.fullmatch(r'(不需要|不用了|不感兴趣|别再发了|拒绝|退订)[。！! ]*',msg['zh'].strip())
            or re.search('摘要|回执|自动问候|系统通知|待复听|待核', msg.get('kind') or '')):
        return '需复核原话、译文或来信性质'
    return ''


def _tokens(row, seed):
    return tuple(hashlib.blake2b((k+'='+row[k]).encode(), key=seed, digest_size=32).digest()
                 for k in ('key','phone'))


def _taken(db, row):
    seed = db.execute('SELECT seed FROM salt WHERE id=1').fetchone()
    if not seed:
        raise ValueError('首接锁无法核验，停止首接。')
    tokens = _tokens(row,seed[0])
    return db.execute('SELECT 1 FROM claims WHERE client=? OR phone=?',tokens).fetchone() is not None


def reason(row):
    """空串只表示本机候选，不能用作外发授权。只读且不加载其他档案。"""
    issue = _invalid(row)
    if issue or not DB.exists():
        return issue
    try:
        with closing(sqlite3.connect(DB.as_uri()+'?mode=ro',uri=True,timeout=5)) as db:
            return DUP if _taken(db,row) else ''
    except (ValueError, sqlite3.Error, OSError):
        return '首接锁无法核验，停止首接。'


def eligible(row):
    return reason(row) == ''


def _live(key):
    if not re.fullmatch(crm.KEY_RE, key):
        raise ValueError('请使用区号、短横、尾号和原有字母后缀。')
    rows = crm.full_snapshot(include_phone=True)['rows']
    found = [r for r in rows if r['key'] == key]
    if len(found) != 1:
        raise ValueError('档案缺失或不唯一。')
    row = found[0]
    if 'salesOwner' not in row:
        import sales
        sales.annotate(row)
    return row


def _fingerprint(row):
    return (row.get('phone'),row.get('revision'),row.get('ver'),row.get('lastAt'),
            row.get('salesOwner'),row.get('firstAdModel'),row.get('model'),_inbound(row))


def _has_reply_job(key):
    import assistant_queue
    return any(j['key']==key and j['mode']=='reply' and j['state'] not in ('cancelled','needs_info')
               for j in assistant_queue.agenda()['items'])


def reserve(row, *, verified, owner):
    """核对最新快照后永久占用一次机会。失败、回执不明和意外退出均不自动重试。"""
    if verified is not True or owner not in OWNERS:
        raise ValueError('须先在原会话核实新客首条、完整号码、广告、分工和未回复状态。')
    issue = _invalid(row)
    if issue:
        raise ValueError(issue)
    live = _live(row['key'])
    if _invalid(live) or _fingerprint(live) != _fingerprint(row):
        raise ValueError('档案或对话已变动，请转真人核对。')
    if 'salesOwner' not in live or owner != (live['salesOwner'] or '待分配'):
        raise ValueError('负责人不符，须按当前分单核对。')
    if _has_reply_job(live['key']):
        raise ValueError('存在人工交办或实发记录，先由真人核实。')
    now = crm.now()
    local = now.astimezone(ZoneInfo(ZONES[live['key'].split('-')[0]]))
    if not '08:00' <= local.strftime('%H:%M') <= '18:00':
        raise ValueError('非当地营业时间，禁止首接。')
    try:
        # 不存号码、代号、来信或原话。两个唯一索引防止换号或换编号重复占用。
        try:os.close(os.open(DB,os.O_CREAT|os.O_EXCL|os.O_RDWR|os.O_NOFOLLOW,0o600))
        except FileExistsError:
            if DB.is_symlink():raise ValueError('需核实首接记录位置。')
        with closing(sqlite3.connect(DB,timeout=8)) as db, db:
            db.execute('BEGIN IMMEDIATE')
            db.execute('CREATE TABLE IF NOT EXISTS salt(id INTEGER PRIMARY KEY, seed BLOB NOT NULL)')
            db.execute('CREATE TABLE IF NOT EXISTS claims(client BLOB PRIMARY KEY NOT NULL, '
                       'phone BLOB UNIQUE NOT NULL, owner TEXT NOT NULL, at TEXT NOT NULL)')
            if not db.execute('SELECT 1 FROM salt WHERE id=1').fetchone():
                if db.execute('SELECT 1 FROM claims LIMIT 1').fetchone():
                    raise ValueError('缺少首接锁校验信息，请转真人处理。')
                db.execute('INSERT INTO salt VALUES (1,?)',(secrets.token_bytes(32),))
            seed = db.execute('SELECT seed FROM salt WHERE id=1').fetchone()[0]
            db.execute('INSERT INTO claims VALUES (?,?,?,?)',
                       (*_tokens(live,seed),owner,now.isoformat(timespec='seconds')))
    except sqlite3.IntegrityError:
        raise ValueError(DUP) from None
    except (sqlite3.Error,OSError):
        raise ValueError('首接锁无法写入，停止首接。') from None
    return True


def main():
    parser = argparse.ArgumentParser(description=__doc__,allow_abbrev=False)
    parser.add_argument('mode',choices=['check','reserve'])
    parser.add_argument('key')
    parser.add_argument('--owner',choices=OWNERS)
    parser.add_argument('--verified',action='store_true',help='已临发核验原会话、完整号码、广告、分单、仅新客首条、无人回复和无待发')
    parser.add_argument('--lang',choices=TEMPLATES,help='按会话语言选择，标准输入为单条无价正文，不含开场或收尾')
    parser.add_argument('--complete',action='store_true',help='车型和预算均已知，不再询问资料')
    args = parser.parse_args()
    try:
        row = _live(args.key)
        reply=compose(args.lang,sys.stdin.read(401),args.complete) if args.lang else None
        if args.mode=='reserve':
            if not reply:raise ValueError('缺少首接语言和正文，不能省略真人服务收尾。')
            reserve(row,verified=args.verified,owner=args.owner)
            result = {'message':reply,'reserved':True,'owner':args.owner,'note':'只限本次一条，未代发。对话变化、失败或不明立即停，不重试。'}
        else:
            issue = reason(row)
            result = {'candidate':not issue,'owner':row.get('salesOwner') or '待分配',
                      'note':issue or '仅本机候选。核实原会话后，临发前必须单独占用首接机会。'}
            if reply and not issue:result['preview']=reply
    except (ValueError,sqlite3.Error,OSError,ImportError) as exc:
        msg = str(exc) if isinstance(exc,ValueError) and not re.search(r'\d{6,}|\+',str(exc)) else '核验失败，停止首接。'
        print(json.dumps({'reserved':False,'note':msg},ensure_ascii=False))
        return 1
    print(json.dumps(result,ensure_ascii=False))
    return 0


if __name__=='__main__':
    sys.exit(main())
