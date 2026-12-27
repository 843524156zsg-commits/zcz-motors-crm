"""仅给已核实的历史单条消息附上实际图片、视频。读取不建库，不使用暂存原件代替实发副本。

/usr/bin/python3 -B 客户管理/history_media.py part
  stdin JSON {key,id,part}，0 起，每块 256 KiB，data 为标准 Base64。
/usr/bin/python3 -B 客户管理/history_media.py import --verified [--final]
  stdin JSON {key,phone,at,side,original,files:[{path,sha256},...]}。
  phone 必须是核过的完整国际号码，at 为奥克兰 YYYY-MM-DDTHH:MM，
  original 精确填写档案中的原文；原文为空时须再提供该行 zh。
  --verified 表示已逐项核对原会话和文件 SHA-256。一次提交该条完整有序文件组。
  out 必须加 --final 确认是当时实发的最终副本，二手车已核整牌遮挡；
  若来自代回队列，另给 job 字段。不会向外发送、修改档案或更新跟进时间。
"""
import base64
from collections import Counter, defaultdict
from contextlib import closing
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import sqlite3
import stat
import sys
from urllib.parse import parse_qs

import crm
import whatsapp_events as wa
from last_turn import _at
from reply_media import EXT, MB, UNIT, valid_header

_ID = re.compile(r'[0-9a-f]{64}')
_SKIP = re.compile(r'摘要|备注|草稿|内部|回执|核查|待发|未发|定时|待核发送|发送中|发送待核|发送失败|排队|未确认|手记|建议回复|拟回复|撤销|广告正文|待处理|已撤回|已删除')
_MIMES = {'.'+ext:m for m,ext in EXT.items()}
_MIMES['.jpeg'] = 'image/jpeg'


def _require(ok):
    if not ok:
        raise ValueError('历史附件未核实或不可用。')


def _hash(raw):
    return sha256(raw).hexdigest()


def _identity(*values):
    return _hash(json.dumps(values, ensure_ascii=False, separators=(',', ':')).encode())


def _path():
    folder = crm.DB.parent/'私有附件'
    _require(not folder.is_symlink())
    return folder/'历史媒体.sqlite3'


def _safe(path):
    _require(not path.is_symlink() and path.is_file() and path.stat().st_nlink == 1)


def _reader(path):
    _safe(path)
    return sqlite3.connect(path.resolve().as_uri()+'?mode=ro', uri=True, timeout=5)


def _metadata(digest, mime, size):
    _require(isinstance(digest, str) and _ID.fullmatch(digest) and mime in EXT)
    kind = mime.split('/')[0]
    _require(type(size) is int and 0 < size <= (10 if kind == 'image' else 32)*MB)
    return {'id':digest, 'kind':kind, 'mime':mime, 'size':size}


def _bound(row):
    key, phone = row.get('key'), row.get('phone')
    try:
        return bool(row.get('waLinked') is True and phone and re.fullmatch(crm.KEY_RE,key)
                    and crm.normalize_phone(key, phone) == phone)
    except (ValueError, TypeError):
        return False


def _eligible(m):
    if m.get('side') not in ('in','out') or len(_at(m.get('at'))) != 16:
        return False
    if _SKIP.search((m.get('kind') or '')+' '+(m.get('state') or '')):
        return False
    return bool((m.get('original') or m.get('zh')) and
                not re.match(r'^(?:仅预览|建议回复|未发送|草稿|拟回复|待发送)', m.get('zh') or ''))


def _hint(m):
    # “请发视频”和“我想看照片”是文字。仅接受独立占位、明确媒体标签和平台配文。
    kind = m.get('kind') or ''
    for typ, words in (('image',r'图片|照片|相片|image|photo'), ('video',r'视频|影片|video')):
        if re.search('(?:'+words+')(?:配文|附件|消息|来信)',kind, re.I):
            return typ
        for value in (m.get('original') or '', m.get('zh') or ''):
            if (re.fullmatch(words,value.strip(),re.I) and
                    re.search(r'客户发来|内容待核|媒体来信|平台 App 外发媒体',(m.get('zh') or '')+' '+kind)):
                return typ
            if re.match(r'^(?:[\[【<（(](?:'+words+r')(?:组)?(?:[\]】>）)]|\s*[·:：])|(?:'+words+r')(?:待核|已省略|待补|原件待补)$)',value,re.I):
                return typ
    return ''


def _index(row):
    result = defaultdict(list)
    for m in row.get('dialog',[]):
        if _eligible(m):
            result[_at(m['at']), m['side'], m.get('original') or ''].append(m)
    return result


def _ref(row,m):
    return _identity(row['key'],row['phone'],m['at'],m['side'],m.get('original') or '',
                     '' if m.get('original') else m.get('zh'))


def _jobs():
    if not crm.DB.is_file():
        return
    with closing(_reader(crm.DB)) as c:
        if not c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='aq_jobs'").fetchone():
            return
        # 读取首次成功回执时刻，不能拿后来的送达、已读时间匹配配文。
        query = """SELECT j.id,j.client,j.payload,e.updated,e.foreign_text
            FROM aq_jobs j JOIN aq_events e ON e.seq=(
              SELECT MIN(seq) FROM aq_events WHERE job=j.id AND state IN ('sent','delivered','read'))
            WHERE j.mode='reply' AND j.payload LIKE '%"mediaIds"%'
            AND (SELECT state FROM aq_events WHERE job=j.id ORDER BY seq DESC LIMIT 1)
              IN ('sent','delivered','read')"""
        for job,key,raw,sent,text in c.execute(query):
            try:
                obj=json.loads(raw)
                files=obj['_attachments']
                if (obj['key']!=key or obj['id']!=job or obj['mode']!='reply' or
                        not files or obj['mediaIds']!=[f['id'] for f in files] or
                        not re.fullmatch('aq_[a-f0-9]{20}',job)):
                    continue
                types={_metadata(f['sha256'], f['mime'], f['size'])['kind'] for f in files}
                if len(types)==1 and len(_at(sent))==16:
                    yield key,job,_at(sent),text,types.pop(),obj
            except (ValueError,KeyError,TypeError):
                continue


def _receipts(rows):
    if not rows:
        return {}
    import assistant_queue
    found = defaultdict(list)
    for key,job,at,text,kind,obj in _jobs():
        r=rows.get(key)
        if r and obj.get('_binding')==assistant_queue._binding(r,job):
            found[key,at,'out',text].append((job,kind,len(obj['mediaIds'])))
    return {k:v[0] for k,v in found.items() if len(v)==1}


def _links(keys):
    path=_path()
    if not path.is_file():
        return {}
    links=defaultdict(list)
    with closing(_reader(path)) as c:
        for key,ref,digest,mime,size in c.execute(
              'SELECT b.client,b.ref,b.asset,a.mime,a.size FROM binding b JOIN asset a ON a.id=b.asset ORDER BY b.ref,b.pos'):
            if key in keys:
                links[key,ref].append(_metadata(digest,mime,size))
    return links


def _inbox():
    con=wa._database(crm.DB.parent)
    if con is None:
        return None
    try:
        if con.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='inbound_assets'").fetchone():
            return con
    except Exception:
        con.close()
        raise
    con.close()


def _incoming(bound):
    """与 wa.grouped 使用同一顺序。未下载、无附件及同文纯文字也须占位，不能向前错配。"""
    phones,_=wa._links(list(bound.values()))
    if not phones:
        return {}
    db=_inbox()
    if db is None:
        return {}
    groups=defaultdict(list)
    with closing(db) as c:
        for peer,stamp,text,zh,kind,digest,mime,size,media_kind in c.execute("""
                SELECT m.peer,m.stamp,m.original,m.zh,m.kind,a.sha256,a.mime,a.size,a.kind
                FROM messages m LEFT JOIN inbound_assets a ON a.mid=m.mid AND a.status='ready'
                WHERE m.side='in' ORDER BY m.stamp,m.mid"""):
            if peer not in phones or kind.endswith('占位'):
                continue
            token=(phones[peer],wa._at(stamp),text.strip(),zh)
            entries=groups[token]
            if entries:
                kind+=' · 同分钟第 '+str(len(entries)+1)+' 条'
            meta=None
            if digest:
                try:
                    item=_metadata(digest,mime,size)
                    if item['kind']==media_kind==_hint({'kind':kind,'zh':zh}):
                        meta=item
                except ValueError:
                    pass
            entries.append((kind,meta))
    return groups


def _attach_incoming(row,groups):
    if not groups:
        return
    candidates=defaultdict(list)
    def token(m):
        text=(m.get('original') or '').strip()
        return row['key'],_at(m.get('at')),text,'' if text else m.get('zh')
    for m in row.get('dialog',[]):
        if m.get('side')=='in' and _eligible(m):
            candidates[token(m)].append(m)
    observed=defaultdict(list)
    for act in row.get('acts',[]):
        for m in act.get('dialog',[]):
            if m.get('side')=='in' and (m.get('source') or '').startswith(wa.SOURCE):
                observed[token(m)].append(m.get('kind'))
    for identity,lines in candidates.items():
        entries=groups.get(identity)
        if not entries or len(entries)!=len(lines):
            continue
        expected=[kind for kind,_ in entries]
        # 平台原话有人工译文时来源和标签会被覆盖，须有同一条原始观察佐证。
        if any((m.get('kind')!=kind or not (m.get('source') or '').startswith(wa.SOURCE))
               and not (i==0 and identity[2] and m.get('zh') and observed[identity]==expected)
               for i,(m,kind) in enumerate(zip(lines,expected))):
            continue
        for m,(_,meta) in zip(lines,entries):
            if meta and not m.get('media'):
                m['media']=[meta]
                m.pop('mediaMissing',None)


def annotate(rows):
    """只给当前返回值补元数据。绝不把媒体写回原逐句记录、归档依据或联系权限。"""
    phones=Counter(r.get('phone') for r in rows)
    keys=Counter(r['key'] for r in rows)
    bound={r['key']:r for r in rows if _bound(r) and r.get('firstInquiryStatus')!='excluded'
           and phones[r['phone']]==keys[r['key']]==1}
    try:
        links=_links(bound)
    except (sqlite3.Error, OSError, ValueError):
        links={}
    try:
        jobs=_receipts(bound)
    except (sqlite3.Error, OSError, ValueError):
        jobs={}
    try:
        incoming=_incoming(bound)
    except (sqlite3.Error, OSError, ValueError):
        incoming={}
    for row in rows:
        key=row['key']
        # 人工版译文优先时，原平台消息的图片／视频配文标记仍是有效依据。
        observations=defaultdict(set)
        for act in row.get('acts',[]):
            for line in act.get('dialog',[]):
                if line.get('original') and _eligible(line) and _hint(line):
                    observations[_at(line['at']),line['side'],line['original']].add(_hint(line))
        for m in row.get('dialog',[]):
            m.pop('media',None)
            m.pop('mediaMissing',None)
        for identity, matches in _index(row).items():
            for m in matches:
                hint=_hint(m)
                if hint:
                    m['mediaMissing']=hint
            if len(matches)!=1:
                continue
            m=matches[0]
            if len(observations[identity])==1:
                m.setdefault('mediaMissing',next(iter(observations[identity])))
            if key not in bound:
                continue
            job=jobs.get((key,*identity))
            if job and (identity[-1] or m.get('kind','').startswith(('附件','平台 App 外发媒体'))):
                m.setdefault('mediaMissing',job[1])
            files=links.get((key,_ref(row,m)))
            if files:
                m['media']=files
                m.pop('mediaMissing',None)
        if key in bound:
            _attach_incoming(row,incoming)


def _customer(key, *, allow_live=False):
    """单客只读校验。读分块不更新 CRM，不触发全量档案重建。"""
    _require(isinstance(key,str) and re.fullmatch(crm.KEY_RE,key))
    folder=crm.DB.parent/'客户档案'
    _require(not folder.is_symlink())
    path=folder/(key+'.sqlite3')
    if allow_live and not path.is_symlink() and not path.exists():
        # 刚绑定的客户可能先到手机再开电脑。仅复核在当前工作台可查的客户，
        # 不创建档案，不允许这种临时投影导入或读取手工历史附件。
        import handoff
        _safe(crm.DB)
        current=[r for r in crm.snapshot()['rows'] if r.get('key')==key]
        _require(len(current)==1 and _bound(current[0]) and handoff.lookup_allowed(current[0]))
        r=current[0]
        _require(r.get('salesVisible') or r.get('directOnly') or handoff.lookup_enabled())
        return dict(r,dialog=[])
    with closing(_reader(path)) as c:
        c.row_factory=sqlite3.Row
        c.execute('BEGIN')
        _require(c.execute('SELECT client FROM identity WHERE id=1').fetchone()[0]==key)
        r=json.loads(c.execute('SELECT body FROM current_profile').fetchone()[0])
        _require(r['key']==key)
        r['dialog']=[dict(m) for m in c.execute('SELECT * FROM dialog')]
    _safe(crm.DB)
    edits,phones=crm.local_contacts()
    for k,items in edits.items():
        if items:
            phones.setdefault(k,items[0].get('phone',''))
    r['phone']=phones.get(key,'')
    r['waLinked']=bool(r['phone'] and list(phones.values()).count(r['phone'])==1)
    # 已过首问门槛及仅供手查的档案都可以只读。号码要求与 handoff.workspace(lookup=True) 一致。
    _require(_bound(r) and r.get('firstInquiryStatus')!='excluded')
    return r


def _readfile(f):
    _require(type(f) is dict and set(f)=={'path','sha256'} and isinstance(f['path'],str))
    path=Path(f['path'])
    _safe(path)
    mime=_MIMES.get(path.suffix.lower())
    with os.fdopen(os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK),'rb') as stream:
        st=os.fstat(stream.fileno())
        _require(stat.S_ISREG(st.st_mode) and st.st_nlink==1)
        meta=_metadata(f['sha256'],mime,st.st_size)
        data=stream.read(st.st_size+1)
        _require(len(data)==st.st_size and _hash(data)==meta['id'] and valid_header(mime,data))
    return meta,data


def ingest(body, *, verified=False, final=False):
    _require(verified is True and type(body) is dict and
             {'key','phone','at','side','original','files'}<=set(body)<=
             {'key','phone','at','side','original','zh','files','job'})
    key,at,side,orig=(body[k] for k in ('key','at','side','original'))
    _require(side=='in' or (side=='out' and final is True))
    _require(isinstance(orig,str) and _at(at)==at and len(at)==16)
    row=_customer(key)
    _require(row['phone']==body['phone'])
    matches=_index(row).get((at,side,orig),[])
    _require(len(matches)==1)
    m=matches[0]
    _require('摘录' not in m['kind'] and (orig or m['zh']==body.get('zh')))
    if 'zh' in body:
        _require(body['zh']==m['zh'])
    hint=_hint(m)
    receipt=_receipts({key:row}).get((key,at,side,orig))
    if 'job' in body or receipt:
        _require(receipt and body.get('job')==receipt[0] and len(body['files'])==receipt[2])
        hint=receipt[1]
    if side=='out':
        _require(m.get('state') in ('已发送','已送达','已读','已人工回复') or receipt)
    files=body['files']
    _require(type(files) is list and 1<=len(files)<=100)
    if '附件' in m['kind']:
        amount=re.search(r'(\d+)\s*张',m.get('zh') or '')
        if amount:
            _require(len(files)==int(amount[1]))
    ref=_ref(row,m)
    path=_path()
    path.parent.mkdir(exist_ok=True,mode=0o700)
    if path.exists():
        _safe(path)
    else:
        _require(not path.is_symlink())
    manifest=[]
    with closing(sqlite3.connect(path,timeout=10)) as c,c:
        c.execute('BEGIN IMMEDIATE')
        c.execute('CREATE TABLE IF NOT EXISTS asset(id TEXT PRIMARY KEY,mime TEXT,size INTEGER)')
        c.execute('CREATE TABLE IF NOT EXISTS chunk(asset TEXT,n INTEGER,digest TEXT,raw BLOB,PRIMARY KEY(asset,n))')
        c.execute('CREATE TABLE IF NOT EXISTS binding(client TEXT,ref TEXT,pos INTEGER,asset TEXT,PRIMARY KEY(client,ref,pos))')
        before=[v[0] for v in c.execute('SELECT asset FROM binding WHERE client=? AND ref=? ORDER BY pos',(key,ref))]
        for pos,file in enumerate(files):
            meta,raw=_readfile(file)
            digest=meta['id']
            _require(not hint or meta['kind']==hint)
            _require(not any(i['id']==digest for i in manifest))
            manifest.append(meta)
            c.execute('INSERT OR IGNORE INTO asset VALUES (?,?,?)',(digest,meta['mime'],meta['size']))
            _require(c.execute('SELECT mime,size FROM asset WHERE id=?',(digest,)).fetchone()==(meta['mime'],len(raw)))
            for n,start in enumerate(range(0,len(raw),UNIT)):
                part=raw[start:start+UNIT]
                c.execute('INSERT OR IGNORE INTO chunk VALUES (?,?,?,?)',(digest,n,_hash(part),part))
                _require(c.execute('SELECT digest,raw FROM chunk WHERE asset=? AND n=?',(digest,n)).fetchone()==(_hash(part),part))
            if not before:
                c.execute('INSERT INTO binding VALUES (?,?,?,?)',(key,ref,pos,digest))
        _require(not before or before==[x['id'] for x in manifest])
    return {'key':key,'media':manifest}


def read_part(body):
    _require(type(body) is dict and set(body)=={'key','id','part'})
    key,digest,n=(body[k] for k in ('key','id','part'))
    _require(isinstance(digest,str) and _ID.fullmatch(digest) and type(n) is int and 0<=n<128)
    row=_customer(key,allow_live=True)
    # 手机同步可能早于独立档案刷新，直接复核实收行的完整号码和方向。
    db=_inbox()
    if db is not None:
        with closing(db) as c:
            item=c.execute("""SELECT a.mime,a.size,a.raw,a.kind,m.kind,m.zh
                FROM inbound_assets a JOIN messages m ON m.mid=a.mid
                WHERE m.peer=? AND m.side='in' AND a.status='ready' AND a.sha256=?
                AND a.size BETWEEN 1 AND ? LIMIT 1""",(row['phone'],digest,32*MB)).fetchone()
        if item:
            mime,size,raw,kind,label,zh=item
            meta=_metadata(digest,mime,size)
            total=(size+UNIT-1)//UNIT
            _require(not wa.is_test_number(row['phone']) and kind==meta['kind']==_hint({'kind':label,'zh':zh}))
            _require(n<total and len(raw)==size and valid_header(mime,raw) and _hash(raw)==digest)
            return dict(meta,key=key,part=n,total=total),raw[n*UNIT:(n+1)*UNIT]
    refs={_ref(row,v[0]) for v in _index(row).values() if len(v)==1}
    with closing(_reader(_path())) as c:
        c.execute('BEGIN')
        _require(any(ref in refs for ref, in c.execute('SELECT ref FROM binding WHERE client=? AND asset=?',(key,digest))))
        found=c.execute('SELECT a.mime,a.size,p.digest,p.raw FROM asset a JOIN chunk p ON a.id=p.asset WHERE a.id=? AND p.n=?',(digest,n)).fetchone()
        _require(found)
        mime,size,checksum,raw=found
        meta=_metadata(digest,mime,size)
        total=(size+UNIT-1)//UNIT
        _require(n<total and len(raw)==min(UNIT,size-UNIT*n) and _hash(raw)==checksum)
        return dict(meta,key=key,part=n,total=total),raw


def part(body):
    meta,raw=read_part(body)
    return dict(meta,data=base64.b64encode(raw).decode('ascii'))


def http_part(query):
    params=parse_qs(query,strict_parsing=True,keep_blank_values=True,max_num_fields=3)
    _require(set(params)=={'key','id','part'} and all(len(v)==1 for v in params.values()))
    q={k:v[0] for k,v in params.items()}
    _require(re.fullmatch('0|[1-9][0-9]{0,2}',q['part']))
    q['part']=int(q['part'])
    return read_part(q)


def main(argv):
    body=json.load(sys.stdin)
    if argv==['part']:
        return part(body)
    _require(argv in (['import','--verified'],['import','--verified','--final']))
    return ingest(body,verified=True,final='--final' in argv)


if __name__=='__main__':
    try:
        result=main(sys.argv[1:])
        print(json.dumps(result,ensure_ascii=False,separators=(',',':')))
    except Exception:
        sys.exit('未能核实历史附件。请核对完整账号、原话、方向、时间和文件。')
