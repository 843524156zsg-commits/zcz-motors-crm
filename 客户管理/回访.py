"""一轮静默最多一次轻回访。仅本机核验及排重，绝不调用发送端。"""
import argparse
from contextlib import contextmanager, closing
from datetime import datetime, timedelta, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import sqlite3
import sys
import threading
from zoneinfo import ZoneInfo

import assistant_queue as queue
import crm
from last_turn import _at, _PENDING, _UNCLEAR, _AUTO_ACK
import 首接

DB = Path(__file__).resolve().parent / '.回访.sqlite3'
OWNERS = 首接.OWNERS[:3]
AUTO = re.compile(r'自动(?:问候|欢迎|回复|回访|追问)|AI\s*(?:销售)?(?:助手|接待|首接|回复|追问)|'
                  r'轻(?:回访|跟进)|复联|已追问|\bAI (?:sales )?assistant|ИИ[- ]?помощник|'
                  r'хиймэл оюунт туслах|ёвари зеҳни сунъӣ?|د مصنوعي ځیرکتیا|دستیار هوش مصنوعی',re.I)
HOLD = re.compile(r'停联|暂停|拒收|拒绝|不需要了|不感兴趣|不(?:再)?(?:联系|跟进|追问|催|重发|再发)|'
                  r'勿扰|勿催|退订|已成交|已购|已售|人工专属|人工接手|无需回复|无需追|结案|待核|待发|'
                  r'待补|待复听|待查|未核|身份不明|发出存疑|已定时|未处理|待译|已撤回|待报价|'
                  r'我方(?:仍|还)?(?:欠|需|待)|等\s*(?:我方|我们|Frank|Derek|Henry)|承诺|稍后发|'
                  r'(?:明天|稍后|尽快|会再|回头|我会|我们会).{0,15}(?:发|查|确认|提供|核|报价|回复)|'
                  r'不接受|不买了|取消订单|别再发|别再联系|不考虑了|已经买了|不用了|不要再|再联系我时|'
                  r'已明确不跟进|不主动联系|不再追|不打扰|勿联系|等客户主动|不要跟进|要求.{0,5}(?:人工|真人)|已收款|退款|定金|汇款|贷款|投诉|争议|轻跟进|已回访|复联|已追问')
RECEIVED = ('已读','已送达')
UTC=timezone.utc
_MUTEX=threading.RLock()

@contextmanager
def _db(write=False):
    if not write and not DB.exists():
        yield None
        return
    if write:
        try:os.close(os.open(DB,os.O_CREAT|os.O_EXCL|os.O_RDWR|os.O_NOFOLLOW,0o600))
        except FileExistsError:
            if DB.is_symlink():raise ValueError('需核实回访记录位置。')
    with closing(sqlite3.connect(DB if write else DB.as_uri()+'?mode=ro',uri=not write,timeout=8)) as c, c:
        if write:
            c.execute('BEGIN IMMEDIATE')
            c.execute('CREATE TABLE IF NOT EXISTS salt(id INTEGER PRIMARY KEY,seed BLOB NOT NULL)')
            c.execute('CREATE TABLE IF NOT EXISTS proof(client BLOB, phone BLOB, at TEXT, msg BLOB, PRIMARY KEY(client,phone,at))')
            c.execute('CREATE TABLE IF NOT EXISTS claim(client BLOB, phone BLOB, cycle TEXT, outbound TEXT, owner TEXT, mark TEXT, PRIMARY KEY(client,cycle), UNIQUE(phone,cycle))')
            if not c.execute('SELECT 1 FROM salt WHERE id=1').fetchone():
                if c.execute('SELECT 1 FROM claim UNION ALL SELECT 1 FROM proof LIMIT 1').fetchone():
                    raise ValueError('回访记录无法确认，停止回访。')
                c.execute('INSERT INTO salt VALUES (1,?)',(secrets.token_bytes(32),))
            # 首次拒绝不能把表结构随占用一起回滚。随后在新写事务内重新核实。
            c.commit()
            c.execute('BEGIN IMMEDIATE')
        seed=c.execute('SELECT seed FROM salt WHERE id=1').fetchone()
        if not seed: raise ValueError('缺少回访核验信息。')
        yield c,seed[0]

def _id(r,store):
    return 首接._tokens(r,store[1])

def _finger(m,store):
    return hashlib.blake2b(m['original'].strip().encode(),key=store[1],digest_size=32).digest()

def _latest(store,r):
    if not store:return None
    return store[0].execute('SELECT mark,owner,client,phone FROM claim WHERE client=? OR phone=? ORDER BY mark DESC LIMIT 1',_id(r,store)).fetchone()

def _valid(r):
    k=r.get('key') or ''
    try:
        return bool(re.fullmatch(crm.KEY_RE,k) and k.split('-')[0] in 首接.ZONES and
                    r.get('waLinked') is True and r.get('phone') and
                    crm.normalize_phone(k,r['phone'])==r['phone'])
    except ValueError:return False

def _turn(r):
    if not _valid(r) or r.get('lastSide')!='out':return
    at=_at(r.get('lastAt'))
    if len(at)!=16 or at!=_at(r.get('lastOut')):return
    messages=r.get('dialog') or []
    last=[m for m in messages if m.get('side')=='out' and _at(m.get('at'))==at]
    if len(last)!=1:return
    m=last[0]
    if (m.get('key',r['key'])!=r['key'] or m.get('state') not in (*RECEIVED,'已发送','已人工回复') or
        not (m.get('original') or '').strip() or not (m.get('zh') or '').strip() or
        re.search('摘要|回执|草稿|待核|自动|核查|备注|拟回复',m.get('kind','')) or
        AUTO.search(' '.join(m.get(k) or '' for k in ('source','zh','original','kind')))):return
    for a in r.get('acts') or []:
        t=_at(a.get('at') or a.get('when'))
        if (not t or t>=at) and (a.get('state') in _PENDING or AUTO.search(a.get('what') or '')):return
    return m

def _paused(r,m):
    if (r.get('category')!='waiting' or r.get('guard') or r.get('locked') or r.get('lastProtected') or
        r.get('pendingReceipt') or r.get('lastCheck')!='out' or r.get('firstInquiryStatus')=='excluded' or
        r.get('demandAction') or r.get('salesOwner') not in OWNERS or
        (r.get('receipt') or m['state']) not in RECEIVED):return True
    evidence=' '.join(r.get(k) or '' for k in ('next','need','timeState','stage','demandNext','lastExcerpt','dealStage'))
    for a in r.get('acts') or []:
        if _at(a.get('at') or a.get('when'))>=_at(m['at']):evidence+=' '+(a.get('what') or '')
    return bool(HOLD.search(evidence+' '+m['zh']) or _UNCLEAR.search(evidence))

def _cycle(r,at):
    # 同一分钟方向有歧义，不自动回访。不得用读取、补录、回执或登记时间重置计时。
    incoming=[]
    for m in r.get('dialog') or []:
        if m.get('side') not in ('in','out'):continue
        t=_at(m.get('at'))
        if not t or t>at or len(t)==10 and t>=at[:10]:return ''
        if m['side']=='in':incoming.append((t,m))
    if not incoming:return ''
    t,m=max(incoming,key=lambda item:item[0])
    if len(t)!=16 or t>=at or r.get('lastIn') and _at(r['lastIn'])!=t:return ''
    for tm,msg in incoming:
        if tm==t and (not msg.get('original') or not msg.get('zh') or '摘要' in msg.get('kind','') or
                      HOLD.search(msg['zh']) or _UNCLEAR.search(msg['zh']) or _AUTO_ACK.fullmatch(msg['zh'])):return ''
    return t

def _open(r,at,now):
    zone=ZoneInfo(首接.ZONES[r['key'].split('-')[0]])
    if not '08:00'<=now.astimezone(zone).strftime('%H:%M')<='18:00':return False
    stamp=datetime.fromisoformat(at).replace(tzinfo=crm.NZ)
    if stamp.utcoffset()!=stamp.replace(fold=1).utcoffset():return False
    return now.astimezone(UTC).replace(second=0,microsecond=0)-stamp.astimezone(UTC)>timedelta(hours=24)

def _known(r,m,store,jobs):
    at=_at(m['at'])
    if store and store[0].execute('SELECT 1 FROM proof WHERE client=? AND phone=? AND at=? AND msg=?',
                                    (*_id(r,store),at,_finger(m,store))).fetchone():return True
    sent=[j for j in jobs if j['state'] in queue.RECEIPTS]
    if not sent:return False
    job=max(sent,key=lambda j:j['created'])
    if not (len(_at(job.get('created')))==16 and _at(job['created'])<=at and
            (job.get('foreign') or '').split()==m['original'].split()):return False
    # 真实交办还须校验原绑定，回执更新不延长实发时间。
    if job.get('id'):
        with closing(crm.readonly()) as con:
            saved=con.execute('SELECT payload FROM aq_jobs WHERE id=?',(job['id'],)).fetchone()
        if not saved or json.loads(saved[0]).get('_binding')!=queue._binding(r,job['id']):return False
    return True

def _eligible(r,store,items,now):
    if r.get('salesVisible') is False:return
    m=_turn(r)
    if not m or _paused(r,m):return
    at=_at(m['at'])
    cycle=_cycle(r,at)
    if not cycle or not _open(r,at,now):return
    previous=_latest(store,r)
    if previous and (cycle<=previous[0] or previous[2:]!=_id(r,store)):return
    jobs=[j for j in items if j.get('key')==r['key'] and j.get('mode')=='reply']
    if any(j['state'] not in (*queue.RECEIPTS,'cancelled') and
           (j['state']!='needs_info' or _at(j.get('created'))>=at) for j in jobs):return
    if any(j['state'] in queue.RECEIPTS and _at(j['created'])>at for j in jobs):return
    known=_known(r,m,store,jobs)
    if not known and not (('全天同步' in (m.get('source') or '') and at>=首接.START)
                           or re.search('人工实发|本人实发|真人实发',m.get('source') or '')):return
    return known,cycle,dict(key=r['key'],at=at,owner=r['salesOwner'])

def due():
    rows=crm.full_snapshot(include_phone=True)['rows']
    items=queue.agenda()['items']
    now=crm.now()
    pending,review=[],[]
    with _db() as store:
        for r in rows:
            result=_eligible(r,store,items,now)
            if result:(pending if result[0] else review).append(result[2])
    # 按班次轮转，无法核实的一条不会永远挡住同事的其他客户。
    def batch(group):
        result=[]
        for owner in OWNERS:
            pool=sorted((p for p in group if p['owner']==owner),key=lambda p:(p['at'],p['key']),reverse=True)
            if pool:result.append(pool[int(now.timestamp()//300)%len(pool)])
        return result
    return dict(due=batch(pending),total=len(pending),verifyHuman=batch(review),
                note='仅候选，逐客临发复核。verifyHuman 仅待查真人依据，不能发。')

def _live(key):
    if not re.fullmatch(crm.KEY_RE,key or ''):raise ValueError('请核对含字母的完整编号。')
    rows=crm.full_snapshot(include_phone=True)['rows']
    matches=[r for r in rows if r.get('key')==key]
    if len(matches)!=1 or not _valid(matches[0]):raise ValueError('编号或号码未唯一绑定。')
    row=matches[0]
    if sum(r.get('phone')==row['phone'] for r in rows)!=1:raise ValueError('多档案同号，停止核验。')
    return row

def human(key,at,*,verified=False):
    """仅登记有本人证据的手机直发。不可由客户自述、业务号气泡或负责人推断。"""
    if verified is not True:raise ValueError('必须先核实本人发送依据。')
    row=_live(key)
    m=_turn(row)
    if not m or _at(m['at'])!=at or at>crm.now().isoformat()[:16]:
        raise ValueError('不是可核实的最后一条真人实发。')
    with _MUTEX, _db(True) as store:
        identity=_id(row,store)
        prev=_latest(store,row)
        if prev and (_cycle(row,at)<=prev[0] or prev[2:]!=identity):
            raise ValueError('前次回访后没有可核实的新来信。')
        args=(*identity,at,_finger(m,store))
        c=store[0]
        c.execute('INSERT OR IGNORE INTO proof VALUES (?,?,?,?)',args)
        if not c.execute('SELECT 1 FROM proof WHERE client=? AND phone=? AND at=? AND msg=?',args).fetchone():
            raise ValueError('同一时刻原文有变化。')
    return True

def reserve(key,*,verified=False,at=None,owner=None):
    if verified is not True:raise ValueError('须先逐客核实原会话、本人实发、收发顺序、回执与未决事项。')
    row=_live(key)
    current=_live(key)
    if any(row.get(k)!=current.get(k) for k in ('phone','revision','ver','lastAt','dialog','firstAdModel','salesOwner')):
        raise ValueError('实发前档案已变动，停止回访。')
    try:
        with _MUTEX, _db(True) as store:
            items=queue.agenda()['items']
            now=crm.now()
            result=_eligible(current,store,items,now)
            if not result or not result[0]:
                raise ValueError('未达到回访条件或已占用，禁止重试。')
            _,cycle,p=result
            if at and at!=p['at'] or owner and owner!=p['owner']:
                raise ValueError('实发时刻或负责人已变化。')
            store[0].execute('INSERT INTO claim VALUES (?,?,?,?,?,?)',
                             (*_id(current,store),cycle,p['at'],p['owner'],now.astimezone(crm.NZ).isoformat()[:16]))
    except sqlite3.Error:
        raise ValueError('本轮占用无法核实，严禁重发。') from None
    return True

def return_map(rows):
    # 即使客户只说“好”，也将新来信送回同一负责人。占用不代表发出，不计入发信/成交统计。
    result={}
    try:
        with _db() as store:
            if not store:return result
            for r in rows:
                if not _valid(r) or r.get('lastSide')!='in':continue
                last=_latest(store,r)
                at=_at(r.get('lastAt'))
                if (last and last[2:]==_id(r,store) and len(at)==16 and at>=last[0]
                    and any(m.get('side')=='in' and _at(m.get('at'))==at for m in r.get('dialog') or [])):
                    result[r['key']]=last[1]
    except (ValueError,sqlite3.Error,OSError):
        # 保留普通人工队列，即使归属记录暂时不可用。
        print('回访记录暂不可读，请核对待处理来信。',file=sys.stderr)
    return result

def main():
    parser=argparse.ArgumentParser(description=__doc__,allow_abbrev=False)
    parser.add_argument('mode',choices=['due','reserve','human'])
    parser.add_argument('key',nargs='?')
    parser.add_argument('--at')
    parser.add_argument('--owner',choices=OWNERS)
    parser.add_argument('--verified',action='store_true')
    a=parser.parse_args()
    try:
        if a.mode=='due':out=due()
        elif a.mode=='human':out=dict(recorded=human(a.key,a.at,verified=a.verified),reserved=False)
        else:out=dict(reserved=reserve(a.key,verified=a.verified,at=a.at,owner=a.owner),
                      note='仅占用一次，尚未发信。现场未变才可发一条。中断或存疑转人工。')
    except (ValueError,OSError,sqlite3.Error,KeyError,TypeError):
        print(json.dumps(dict(reserved=False,note='未通过本轮核实，禁止回访，交真人核对。'),ensure_ascii=False))
        return 1
    print(json.dumps(out,ensure_ascii=False))
    return 0

if __name__=='__main__':sys.exit(main())
