#!/usr/bin/python3
"""Local time, evidence and PDF helpers. No access to WhatsApp or networking."""
from datetime import datetime, timezone, timedelta, date
from pathlib import Path
from zoneinfo import ZoneInfo
import json, os, re, sys, subprocess, shutil, tempfile
HERE=Path(__file__).resolve().parent
BASE=HERE.parents[1]
DATA=HERE/'日志'
DEST=BASE/'output'/'pdf'/'WhatsApp'
TEMP=BASE/'tmp'/'pdfs'
UTC=timezone.utc
NZ=ZoneInfo('Pacific/Auckland')
ZONES={'蒙古':ZoneInfo('Asia/Ulaanbaatar'),'塔吉克斯坦':ZoneInfo('Asia/Dushanbe'),'阿富汗':ZoneInfo('Asia/Kabul')}
CLOSES=tuple(range(60,781,60))+(810,)
FIRST=date(2026,12,23)
FLAGS={'已发送','已送达','已读','仅翻译','待决定','待核','待发','已定时','客户已答','复核回执','暂停','无需回复','已人工处理','待复听','待核发送'}
os.umask(0o077)

def dump(x):
    print(json.dumps(x,ensure_ascii=False,indent=1))
def absolute(d,m):
    return datetime(d.year,d.month,d.day,tzinfo=UTC)+timedelta(minutes=m)
def utcmin(t):
    t=t.astimezone(UTC)
    return t.hour*60+t.minute
def stamp(t):
    return t.astimezone(UTC).strftime('%Y%m%dT%H%MZ')
def parse(s):
    return datetime.strptime(s,'%Y%m%dT%H%MZ').replace(tzinfo=UTC)
def local(t,z=NZ):
    return t.astimezone(z).strftime('%H:%M')
def local_range(a,b,z=NZ):
    start=a.astimezone(z)
    end=b.astimezone(z)
    return start.strftime('%Y.%m.%d %H:%M')+' - '+end.strftime('%m.%d %H:%M' if start.date()!=end.date() else '%H:%M')
def market(t):
    return [k for k,z in ZONES.items() if '08:00'<=local(t,z)<='18:00']
def ticket(t):
    return t.astimezone(UTC).replace(minute=(t.minute//5)*5,second=0,microsecond=0)
def logfile(t):
    return DATA/stamp(t)[:8]/(stamp(t)+'.json')
def sync_ticket(t):
    """只读归档按实际开始的 UTC 分钟登记，独立于五分钟值班。"""
    if t.tzinfo is None:raise ValueError('请提供带时区的实查时间')
    return t.astimezone(UTC).replace(second=0,microsecond=0)
def syncfile(t):
    return DATA.parent/'同步日志'/stamp(t)[:8]/(stamp(t)+'.json')
def read(p):
    return json.loads(p.read_text())
def rows(d):
    return [read(p) for p in sorted((DATA/d.strftime('%Y%m%d')).glob('*.json')) if re.fullmatch(r'\d{8}T\d{4}Z',p.stem)]
def span(d,m):
    a=0 if m==60 else (780 if m==810 else m-60)
    return absolute(d,a),absolute(d,m),list(range(a+(5 if a else 0),m+1,5))
def ident(d,m):
    return stamp(absolute(d,m))
def output(b):
    return DEST/b.strftime('%Y-%m-%d')/('ZCZ-'+b.astimezone(NZ).strftime('%Y%m%d-%H%M')+'-NZ.pdf')
def source(b):
    return DATA/stamp(b)[:8]/('report-'+stamp(b)+'.json')
def post_record(b):
    return source(b).with_name('posted-'+stamp(b)+'.json')
def needs_post_check(t):
    # A local PDF alone says nothing about the final chat response.
    result=[]
    for src in sorted(DATA.glob('????????/report-????????T????Z.json')):
        b=parse(src.stem[7:])
        pdf=output(b)
        if b>t or not pdf.is_file() or utcmin(b) not in CLOSES:continue
        rec=post_record(b)
        if rec.exists() and read(rec).get('mtime_ns')==pdf.stat().st_mtime_ns:continue
        result.append(stamp(b))
    return result
def verify_posts(t,turns):
    """Check only final assistant messages returned by read_thread. Store no chat text."""
    verified=[]
    for key in needs_post_check(t):
        b=parse(key)
        pdf=output(b)
        path=str(pdf)
        for turn in turns:
            if turn.get('status')!='completed' or not turn.get('id'):continue
            found=False
            for item in turn.get('items',[]):
                if item.get('type')!='agentMessage' or item.get('phase')!='final_answer':continue
                body=item.get('text','')
                if '<heartbeat>' in body and '<decision>NOTIFY</decision>' not in body:continue
                link=']('+path+')' in body or '](<'+path+'>)' in body
                card=':codex-file-citation{path="'+path+'" purpose="output"}' in body
                if link or card:
                    found=True
                    break
            if not found:continue
            rec={'slot':key,'turn':turn['id'],'mtime_ns':pdf.stat().st_mtime_ns,'verified':t.astimezone(NZ).isoformat(timespec='seconds')}
            dest=post_record(b)
            with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
                stage=Path(tmp)/'entry'
                stage.write_text(json.dumps(rec,ensure_ascii=False))
                os.replace(stage,dest)
            verified.append(key)
            break
    return {'已核最终回复含报告入口':verified,'待核对话附档':needs_post_check(t)}
def pending(t):
    result=[]
    for d in [t.date()-timedelta(days=1),t.date()]:
        if d<FIRST:continue
        if d!=t.date() and not (DATA/d.strftime('%Y%m%d')).exists():continue
        for m in CLOSES:
            b=absolute(d,m)
            if t>=b and not output(b).exists():
                result.append(stamp(b))
    return result
def status(t):
    q=ticket(t)
    p=logfile(q)
    live=market(t)
    info={'奥克兰':t.astimezone(NZ).isoformat(timespec='seconds'),'当地时刻':{k:local(t,z) for k,z in ZONES.items()},'可检查':live,'slot':stamp(q),'已登记':p.exists(),'到期报告':pending(t)}
    info['待核对话附档']=needs_post_check(t)
    minute=sync_ticket(t)
    info.update({'同步时点':stamp(minute),'同步已登记':syncfile(minute).exists()})
    if live:
        recent=[]
        for f in sorted(DATA.glob('????????/????????T????Z.json'),reverse=True):
            rec=read(f)
            if rec['result']=='ok' and rec['slot']<stamp(q):
                for k in rec['covered']:
                    if k in live and not any(k==n for n,_ in recent):recent.append([k,rec['checked']])
                if len(recent)==len(live):break
        info['各市场上次完整检查']=dict(recent)
        info['未记录的市场起点']='未留完整检查记录时，请先核实原始会话与回执。'
    return info

def ambiguous(key):
    """An unsuffixed tail must not shadow a suffixed key in the private baseline."""
    if key[-1:].isalpha():
        return False
    source=DATA.parent/'复联基线.tsv'
    if not source.is_file():
        return False
    import csv
    with source.open(encoding='utf-8-sig') as f:
        return any(re.fullmatch(re.escape(key)+'[A-Z]', row['key'])
                   for row in csv.DictReader(f,delimiter='\t'))

def sync_event(ev,t):
    """仅登记已目视核实的双方原话，绝不把观察到的历史消息计为值班发送。"""
    if not isinstance(ev,dict) or set(ev)-{'key','detail','state','dialog','sent','incoming','observedOut'} or ev.get('sent',False) is not False:
        raise ValueError('同步仅归档，不接受发送或市场操作')
    k=ev.get('key','')
    if not isinstance(k,str) or not re.fullmatch(r'[1-9][0-9]{0,3}-[0-9]{4}[A-Z]?',k) or ambiguous(k):
        raise ValueError('请核实完整档案代号、区号及重号后缀')
    state=ev.get('state','仅归档')
    pairs=ev.get('dialog',[])
    if state not in ('仅归档','仅翻译','待核','待复听','待核发送') or not isinstance(pairs,list) or not isinstance(ev.get('detail'),str) or not ev['detail'].strip():
        raise ValueError('请核实归档状态、详情和逐句记录')
    if not pairs and state in ('仅归档','仅翻译'):raise ValueError('缺原话请标待核')
    clean=[]
    for m in pairs:
        if not isinstance(m,dict) or m.get('key')!=k or m.get('side') not in ('in','out') or not all(isinstance(m.get(f),str) and m[f].strip() for f in ('at','original','zh')):
            raise ValueError('逐句核实代号、方向、时间、原话及中文')
        at=datetime.fromisoformat(m['at'].replace('Z','+00:00'))
        if not at.tzinfo or at>t:raise ValueError('请写有时区的真实收发时间')
        side=m['side']
        receipt=m.get('state','')
        if (side=='out' and receipt not in ('已发送','已送达','已读')) or (side=='in' and receipt!=''):
            raise ValueError('仅归档确已发出的回复，回执限我方')
        clean.append(dict(key=k,side=side,at=at.isoformat(),original=m['original'],zh=m['zh'],state=receipt))
    return dict(key=k,state=state,detail=ev['detail'],dialog=clean,sent=False,
                incoming=any(m['side']=='in' for m in clean),observedOut=any(m['side']=='out' for m in clean))

def sync_batch(key,entry,t):
    if not isinstance(entry,dict) or set(entry)-{'result','note','events'}:raise ValueError('仅允许同步结果、备注和记录')
    res,note,events=entry.get('result'),entry.get('note',''),entry.get('events',[])
    if res not in ('ok','partial','blocked') or not isinstance(note,str) or (res!='ok' and not note.strip()) or not isinstance(events,list) or (res=='blocked' and events):
        raise ValueError('同步范围不完整须注明原因，受阻不得写入收发')
    clean=[sync_event(ev,t) for ev in events]
    if res=='ok' and any(ev['state'].startswith('待') for ev in clean):raise ValueError('有待核记录请用 partial 并说明原因')
    return dict(kind='archive-only',slot=key,checked=t.astimezone(NZ).isoformat(),result=res,note=note,events=clean)

def sync_dialogs(ordered):
    # CRM 按记录倒序展示。同一客分批核实的同分钟收发须放在同一个 dialog 里，
    # 否则会颠倒客户来信与我方回复。原批次仍逐条保留。
    result=[]
    grouped={}
    for b in ordered:
        for ev in b['events']:
            k=ev['key']
            if not ev['dialog']:
                result.append(ev)
                continue
            if k not in grouped:
                grouped[k]=dict(ev,dialog=list(ev['dialog']))
                result.append(grouped[k])
                continue
            main=grouped[k]
            main['dialog'].extend(ev['dialog'])
            main['incoming'] |= ev['incoming']
            main['observedOut'] |= ev['observedOut']
            if ev['state'].startswith('待'):
                result.append(dict(ev,dialog=[],incoming=False,observedOut=False))
            elif ev['detail']!=main['detail']:
                main['detail']+='\n'+ev['detail']
    return result

def sync_rollup(batches):
    # 保留每批的原始登记时间和结果。CRM 仍从同名文件读取整轮 events。
    # 受阻只记尝试，不能把上次实查推进到失败时刻。
    ordered=sorted(batches,key=lambda b:datetime.fromisoformat(b['checked'].replace('Z','+00:00')).astimezone(UTC))
    valid=[b for b in ordered if b['result']!='blocked']
    doc=dict((valid or ordered)[-1],batches=batches)
    doc['events']=sync_dialogs(ordered)
    doc['note']='\n'.join(b['note'] for b in ordered if b['note'])
    if valid and (ordered[-1]['result']=='blocked' or any(e['state'].startswith('待') for e in doc['events'])):
        doc['result']='partial'
    return doc

def sync_batches(old,key,q):
    """旧的单批五分钟档案可以原样作为首批。既有记录不一致时保留原文件。"""
    bad='原同步记录不完整，请先核对，未更改原文件'
    if not isinstance(old,dict):raise ValueError(bad)
    batches=old.get('batches',[old])
    if not isinstance(batches,list) or not batches:raise ValueError(bad)
    for b in batches:
        if (not isinstance(b,dict) or b.get('kind')!='archive-only' or b.get('slot')!=key or
                not isinstance(b.get('checked'),str) or not all(f in b for f in ('result','note','events'))):
            raise ValueError(bad)
        checked=datetime.fromisoformat(b['checked'].replace('Z','+00:00'))
        if not checked.tzinfo or not q<=checked<=q+timedelta(minutes=60):raise ValueError(bad)
        clean=sync_batch(key,{k:b[k] for k in ('result','note','events')},checked)
        if clean['events']!=b['events']:raise ValueError(bad)
    if 'batches' in old and sync_rollup(batches)!=old:raise ValueError(bad)
    return batches

def write_sync(key,entry,t,*,append=False):
    import fcntl
    q=parse(key)
    if stamp(q)!=key or not t.tzinfo or q>t or t-q>timedelta(minutes=60):
        raise ValueError('请用真实同步开始时 status 给出的同步时点')
    batch=sync_batch(key,entry,t)
    p=syncfile(q)
    p.parent.mkdir(exist_ok=True,parents=True)
    # 同一分钟可先归档急件，再补其余对话。独立锁配合原子替换，读者看不到半份日志。
    with (p.parent/'.sync.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX)
        exists=p.exists()
        keys=[e['key'] for e in batch['events'] if e['dialog']]
        doc=sync_rollup([batch]) if len(keys)!=len(set(keys)) else batch
        if exists:
            if not append:raise FileExistsError('此分钟已登记。确有新实查批次时使用 --append')
            if p.is_symlink():raise ValueError('同步日志路径异常')
            batches=sync_batches(read(p),key,q)
            for b in batches:
                if all(b[k]==batch[k] for k in ('result','note','events')):
                    return {'同步登记':key,'归档条数':0,'已登记':True,'批次':len(batches),'登记时间':b['checked']}
            doc=sync_rollup(batches+[batch])
        with tempfile.TemporaryDirectory(dir=p.parent) as tmp:
            stage=Path(tmp)/'event'
            stage.write_text(json.dumps(doc,ensure_ascii=False))
            if exists:os.replace(stage,p)
            else:os.link(stage,p)
    return {'同步登记':key,'归档条数':sum(len(ev['dialog']) for ev in batch['events']),
            '批次':len(doc.get('batches',[batch])),'登记时间':batch['checked']}

def write_record(key,entry,t):
    q=parse(key)
    if not market(q) or q>t or t-q>timedelta(minutes=60) or q!=ticket(q):raise ValueError('请用真实检查开始时 status 给出的开放时点')
    res=entry['result']
    if res not in ('ok','partial','blocked'):raise ValueError('result')
    covered=entry.get('covered',market(q) if res=='ok' else [])
    if set(covered)-set(market(q)) or (res=='ok' and set(covered)!=set(market(q))) or (res=='blocked' and covered):raise ValueError('检查范围不符')
    events=entry.get('events',[])
    if res!='ok' and not entry.get('note'):raise ValueError('不完整检查必须注明原因')
    for event in events:
        if event['market'] not in market(q)+['待核'] or event['state'] not in FLAGS or not re.fullmatch(r'\d{4}[A-Z]?',event['id']):raise ValueError('核对市场、尾号和状态')
        if not event.get('detail') or not isinstance(event.get('incoming'),bool):raise ValueError('每位客户需写处理详情和有无实际来信')
        if any(not isinstance(event.get(k,False),bool) for k in ('sent','escalated')):raise ValueError('sent 和 escalated 只能是 true 或 false')
        if event.get('sent',False) and event['state'] not in ('已发送','已送达','已读'):raise ValueError('只能统计确认已发的消息')
    p=logfile(q)
    p.parent.mkdir(exist_ok=True,parents=True)
    doc={'slot':key,'checked':t.astimezone(NZ).isoformat(timespec='seconds'),'result':res,'covered':covered,'note':entry.get('note',''),'events':events}
    with tempfile.TemporaryDirectory(dir=p.parent) as tmp:
        stage=Path(tmp)/'event'
        stage.write_text(json.dumps(doc,ensure_ascii=False))
        os.link(stage,p)
    return {'登记':key,'到期报告':pending(t)}
def aggregate(b):
    m=utcmin(b)
    if m not in CLOSES:raise ValueError('报告截止点不符')
    a,b,slots=span(b.date(),m)
    evidence={utcmin(parse(r['slot'])):r for r in rows(b.date()) if utcmin(parse(r['slot'])) in slots}
    by_client={}
    gaps=[]
    complete=0
    incoming=set()
    sent=set()
    review=set()
    for s in slots:
        r=evidence.get(s)
        when=local(absolute(b.date(),s))
        if r is None:
            gaps.append(when+' 缺记录')
            continue
        if r['result']=='ok':complete+=1
        elif r['result']!='ok':gaps.append(when+' '+r.get('note','未完整核实'))
        for ev in r['events']:
            label=ev['market']+' '+ev['id']
            if ev['incoming']:incoming.add(label)
            if ev.get('sent'):sent.add(label)
            if ev['state'] in ('待决定','仅翻译','待复听','暂停','待核发送') or ev.get('escalated'):review.add(label)
            txt=when+' '+ev.get('model','')+' '+ev['state']+'。'+ev['detail']
            by_client.setdefault(label,[]).append(txt)
    activity=[[k,'\n'.join(v)] for k,v in by_client.items()]
    coverage=[]
    for k,z in ZONES.items():
        points=[absolute(b.date(),s) for s in slots if k in market(absolute(b.date(),s))]
        if not points:continue
        checked=sum(k in r['covered'] for r in evidence.values())
        coverage.append(k+' '+local(points[0],z)+' 至 '+local(points[-1],z)+' 完整核对 '+str(checked)+'/'+str(len(points)))
    return {'时段':local_range(a,b),'检查':str(complete)+'/'+str(len(slots)),'来信客户':len(incoming),'回复客户':len(sent),'提请关注':len(review),'沟通':activity,'覆盖':coverage,'缺口':gaps,'补充':[local(absolute(b.date(),s))+' '+r['note'] for s,r in sorted(evidence.items()) if r.get('note') and r['result']=='ok']}
def build(b,editorial):
    if output(b).exists():raise ValueError('该时段已生成，请核对最终回复，缺附件时补发原文件')
    g=aggregate(b)
    if not all(editorial.get(f) for f in ('summary','next','wording','decision')):raise ValueError('需填写摘要、优先建议、话术建议和决策事项')
    details=g['沟通'] or [['本时段','已核范围内没有需要记录的客户互动。' if g['检查'].split('/')[0]!='0' else '没有完整检查记录，来信和实际发送情况不能确认。']]
    notes=[['当地时段','。'.join(g['覆盖'])+'。各市场在同一轮检查，次数不累加。']]
    if g['缺口']:notes.append(['检查缺口','、'.join(g['缺口'])+'。缺口不视为无消息。'])
    if g['补充']:notes.append(['其他工作','。'.join(g['补充'])])
    counts=[['完整检查',g['检查']]]+[[k,'待核' if g['缺口'] and not g[k] else str(g[k])] for k in ('来信客户','回复客户','提请关注')]
    doc={'title':'WhatsApp 销售工作小时报' if utcmin(b)!=810 else 'WhatsApp 销售工作收班简报','subtitle':'奥克兰时间  /  蒙古、塔吉克斯坦及阿富汗  /  客户按市场和尾号去重，仅统计已核实的收发','period':g['时段'],'summary':editorial['summary'],'metrics':counts,'sections':[{'heading':'客户沟通与处理结果','rows':details},{'heading':'需决定的事项和下一步','rows':[['请 Frank 确认',editorial['decision']],['优先跟进',editorial['next']]]},{'heading':'话术复盘','rows':[['建议与依据',editorial['wording']]]},{'heading':'检查记录','rows':notes}]}
    src=source(b)
    src.parent.mkdir(exist_ok=True,parents=True)
    # The PDF font lacks thumbs-up reactions. Preserve the original in the shift log.
    report_text=json.dumps(doc,ensure_ascii=False,indent=1)
    src.write_text(re.sub(r'👍\ufe0f?[\U0001F3FB-\U0001F3FF]?', '点赞', report_text))
    subprocess.run([sys.executable,str(HERE/'render.py'),str(src),str(output(b))],check=True)
    TEMP.mkdir(exist_ok=True,parents=True)
    pop=shutil.which('pdftoppm')
    if not pop:
        return {'PDF':str(output(b)), '预览':[], '提示':'如需预览图，请安装 Poppler。'}
    prefix=TEMP/('wa-'+stamp(b))
    subprocess.run([pop,'-scale-to','1020','-png',str(output(b)),str(prefix)],check=True)
    return {'PDF':str(output(b)),'预览':[str(f) for f in sorted(TEMP.glob(prefix.name+'-*.png'))]}
def main(args):
    t=datetime.now(UTC)
    cmd=args[0] if args else 'status'
    if cmd=='status':return status(t)
    if cmd=='verify':return verify_posts(t,json.load(sys.stdin))
    if cmd=='log':return write_record(args[1],json.load(sys.stdin),t)
    if cmd=='sync-log':
        if len(args)<2 or args[2:] not in ([],['--append']):raise ValueError('sync-log SLOT [--append]')
        return write_sync(args[1],json.load(sys.stdin),t,append=len(args)==3)
    if cmd in ('review','report'):
        b=parse(args[1])
        if b>t or b.date()<FIRST:raise ValueError('不能预写未到期的小时报')
        if cmd=='review':return aggregate(b)
        return build(b,json.load(sys.stdin))
    raise ValueError('status | verify | log SLOT | sync-log SLOT | review END | report END')
if __name__=='__main__':dump(main(sys.argv[1:]))
