"""ZCZ Motors 单机客户管理。只读取原台账。编辑和历史单独保存在此目录。"""
import os,sys,json,sqlite3,re,hashlib,tempfile,datetime as dt
from contextlib import closing
from pathlib import Path
from http.server import ThreadingHTTPServer,BaseHTTPRequestHandler
from urllib.parse import urlsplit
from collections import Counter,defaultdict
from whatsapp_events import is_test_number
os.umask(0o077)
ROOT=Path(__file__).resolve().parent
SRC=ROOT.parent/'WhatsApp翻译'
RUN=SRC/'三国值班'
DATA=ROOT/'资料'
sys.path.insert(0,str(RUN))
import 复联 as plan
DB=ROOT/'本机记录.sqlite3'
PORT=28761
ADDR=f'127.0.0.1:{PORT}'
BASE='http://'+ADDR
NZ=plan.NZ
LABEL={'reply':'末轮待答','supply':'已回待补','progress':'可并行推进','waiting':'等客户','manual':'人工接手','hold':'待核或暂停','stop':'停止跟进','done':'已完成'}
REG={'992':'塔吉克','976':'蒙古','93':'阿富汗','7':'+7 号码','92':'+92 号码','966':'沙特号','971':'阿联酋号'}
ROLE=['Frank','Derek','Henry','值班','采购','产品','物流','待分配']
MASKED=set()
STOP=set()
SEED=json.loads((DATA/'逐客复核.json').read_text())
VIDEO={item['key']:item for item in json.loads((DATA/'video.json').read_text())}
PIN=''
VERSION='2.0'
PROFILE=('alias','phone','channel','company','budget','qty','language','tags',
         'dueTime','callAt','dealStage','value')
SEED_FIELDS=('model','tags','qty','dealStage','language','budget')
CALLS=('','催拨','等约','已约','未接','已完成','已处理')
RECEIPT={'s':'已发送','d':'已送达','r':'已读'}
KEY_RE=r'[1-9][0-9]{0,3}-[0-9]{4}[A-Z]?'
DATE_RE=r'[0-9]{4}-[0-9]{2}-[0-9]{2}'
TIME_RE=r'(?:[01][0-9]|2[0-3]):[0-5][0-9]'
# 尾号转写、跨区号码均来自已核对的旧表。没有明确归属的日志不能分派给 A/B。
ALIASES={}
def date_field(value):
 if not re.fullmatch(DATE_RE,value):return ''
 try:return dt.date.fromisoformat(value).isoformat()
 except ValueError:return ''
def local_minute(value):
 if not value or len(value)<16:return ''
 try:return plan.stamp(value.replace('Z','+00:00')).astimezone(NZ).isoformat(timespec='minutes')[:16]
 except ValueError:return ''
def now():return dt.datetime.now(NZ)
def slim(t):
 t=re.sub(r'\[([^\]]+)\]\([^)]+\)',r'\1',str(t))
 return re.sub(r'(?<!\w)\+(992|976|93|971|966|7|92)[ -]?(?:\d[ -]?){4,9}(\d{4})\b',r'+\1 …\2',t)
def signature(x):
 return hashlib.sha256(json.dumps(x,ensure_ascii=False,sort_keys=True).encode()).hexdigest()[:18]
def table(idx):
 out={}
 for n,line in enumerate((SRC/'跟进表.md').read_text().splitlines(),1):
  if not line.startswith('| ') or not re.search(r'\d',line.split('|')[1]): continue
  cells=[slim(t.strip()) for t in line.strip('|').split('|')]
  if len(cells)!=10:raise ValueError(f'跟进表第{n}行列数异常')
  tail=re.sub(r'^[^0-9]+','',cells[0])
  keys=[k for k in idx if k.split('-')[1]==tail]
  region=next((c for p,c in [('阿富汗','93'),('蒙古','976'),('塔吉克','992'),('沙特号','966'),('阿联酋号','971'),('+7','7'),('+92','92')] if p in cells[1]),'')
  if region:key=ALIASES.get(region+'-'+tail,region+'-'+tail)
  elif len(keys)==1:key=keys[0]
  else:raise ValueError(f'跟进表第{n}行缺少可区分的区号或重号后缀')
  if key in out: raise ValueError('重复代号，先核原表 '+key)
  out[key]=(cells,n)
 return out
def events(idx=None):
 logs=defaultdict(list)
 for f in sorted((RUN/'日志').glob('????????/????????T????Z.json')):
  z=json.loads(f.read_text())
  for a in z.get('events',[]):
   code=plan.MARKETS.get(a['market'])
   if not code:continue
   key=code+'-'+a['id']
   key=ALIASES.get(key,key)
   if idx and key not in idx and any(i.startswith(key) for i in idx):continue
   a=plan.message_event(a,key)
   logs[key].append(dict(at=(a.get('confirmed_at') or z.get('checked',''))[:16],what=slim(a.get('detail','')),state=a.get('state',''),confirmed=bool(a.get('confirmed_at')),inbound=bool(a.get('incoming')),sent=bool(a.get('sent')),when=local_minute(a.get('confirmed_at') or z.get('checked'))))
   # 仅接受按完整会话核准的逐句记录。不能把正文摘要、计划或草稿当成已发原文。
   pairs=a.get('dialog')
   if not isinstance(pairs,list): continue
   for pair in pairs:
    if not isinstance(pair,dict) or pair.get('key')!=key:continue
    way=pair.get('side')
    if way not in ('in','out') or not a.get('incoming' if way=='in' else 'sent'):continue
    state=pair.get('state','')
    if way=='out' and state not in ('已发送','已送达','已读'):continue
    if not all(isinstance(pair.get(col),str) and pair[col].strip() for col in ('at','original','zh')):continue
    at=local_minute(pair['at'])
    if not at:continue
    logs[key][-1].setdefault('dialog',[]).append(dict(at=at,side=way,original=slim(pair['original']),zh=slim(pair['zh']),kind='对照译文',source='值班逐句记录 '+f.stem,state=state if way=='out' else ''))
 # 全天同步只归档。不得写值班次数、冒充本轮发送或把同步时间当成消息时间。
 import shift
 seen={(k,m['at'],m['side'],m['original']):m for k,acts in logs.items() for a in acts for m in a.get('dialog',[])}
 levels={'':0,'已发送':1,'已送达':2,'已读':3}
 by_minute={}
 for f in sorted((RUN/'同步日志').glob('????????/????????T????Z.json')):
  try:
   z=json.loads(f.read_text())
   if z.get('kind')!='archive-only' or z.get('slot')!=f.stem or z.get('result') not in ('ok','partial'):continue
   checked=plan.stamp(z['checked'])
   acts=[shift.sync_event(a,checked) for a in z['events']]
  except (OSError,ValueError,KeyError,AttributeError,TypeError,OverflowError):continue
  for a in acts:
   key=a['key']
   if idx and key not in idx and any(i.startswith(key) for i in idx):continue
   grouped=defaultdict(list)
   for pair in a['dialog']:
    at=local_minute(pair['at'])
    side=pair['side']
    msg=dict(at=at,side=side,original=slim(pair['original']),zh=slim(pair['zh']),kind='对照译文',source='全天同步 '+f.stem,state=pair['state'])
    token=(key,at,side,msg['original'])
    if token in seen:
     old=seen[token]
     if levels[msg['state']]>levels[old['state']]:old['state']=msg['state']
     continue
    seen[token]=msg
    grouped[at].append(msg)
   # 同一分钟内按核对顺序保留，避免界面倒序排列日志时翻转双方的先后。
   for at,messages in grouped.items():
    ways={m['side'] for m in messages}
    # 后一轮可以补录同一分钟的下一条。不能让倒序展示的活动把来信和回复颠倒。
    group=by_minute.get((key,at))
    if group is None:
     group=dict(at=at,when=at,what='',state='仅归档',confirmed=True,inbound=False,sent=False,observedOut=False,archiveOnly=True,dialog=[])
     by_minute[key,at]=group
     logs[key].append(group)
    group['dialog'].extend(messages)
    group['inbound'] |= 'in' in ways
    group['observedOut'] |= 'out' in ways
 return logs
def verified_marks():
 # 登记时间仅供核对，不当作收发时间。复核待办、挑选客户等不计入沟通。
 marks=defaultdict(list)
 if plan.MARKS.exists():
  with plan.MARKS.open() as f:
   for line in f:
    if not line.strip():continue
    item=json.loads(line)
    if item.get('action') not in ('refresh','add'):continue
    at=local_minute(item.get('at'))
    if at:marks[item['key']].append((at,item.get('state')))
 return marks

def contact_details(e,journal,marks):
 # 日志有时把来信和回复合并成一条。没有核实的时刻不作为最后联系时间。
 marks=list(marks)
 latest=local_minute(e.get('latest'))
 if latest and e.get('source')!='登记':
  marks.append((latest,e.get('state')))
 inbound=outbound=receipt=''
 level={'':0,'已发送':1,'已送达':2,'已读':3}
 evidence=[]
 for a in journal:
  state,detail=a['state'],a['what']
  if not a['sent'] and state=='复核回执':
   # 只采用无否定、无冲突的回执。明确由单勾升级的单条回执可采用。
   check=re.sub('由单勾(?:变为|转为|转)','',detail)
   if not re.search('未读|未送达|冲突|待核|单勾|不确定|未确认|未见送达',check):
    if '已读' in check:state='已读'
    elif re.search('已送达|转送达',check):state='已送达'
  # events 已按客户、方向和回执筛过逐句记录，收发时间分别采用原句时间。
  # 合并日志的 confirmed_at 通常只代表最后一次回复，不可覆盖来信。
  has_in=has_out=False
  for msg in a.get('dialog',[]):
   at=local_minute(msg.get('at'))
   if not at:continue
   if msg.get('side')=='in' and a['inbound']:
    evidence.append((at,False,True,'',True,detail))
    has_in=True
   elif msg.get('side')=='out' and (a['sent'] or a.get('observedOut')) and msg.get('state') in RECEIPT.values():
    # 只接受同一发出时刻的事件回执升级，不能延后发出时间。
    best=msg['state']
    if a['confirmed'] and at==a['when'] and level.get(state,0)>level[best]:best=state
    evidence.append((at,True,False,best,True,''))
    has_out=True
  if not has_out:
   evidence.append((a['when'],a['sent'],a['inbound'] and not has_in,state,a['confirmed'],detail))
 for at,state in marks:
  if state in RECEIPT:evidence.append((at,True,False,RECEIPT[state],True,''))
  elif state=='i':evidence.append((at,False,True,'',True,''))
 # 同一分钟先取原始日志，再用已核的索引修正。复核回执绝不延后收发时间。
 last_event=''
 for at,sent,incoming,state,confirmed,detail in sorted(evidence,key=lambda a:a[0]):
  if not at:continue
  if sent:
   if at!=last_event:receipt=outbound=''
   last_event=at
   if confirmed:outbound=at
   if incoming:
    # 仅当详情开头明确给出客户来信时刻，且后文与核实的回复时刻吻合时拆分。
    if not confirmed:inbound=''
    times=re.findall(r'(?<![0-9])('+TIME_RE+r')(?![0-9])',detail)
    if (confirmed and len(times)==2 and times[0]<times[1]==at[11:] and
        re.match(TIME_RE+r'\s*(?:[「“]|回|答|发来|客户|询|问|说|索|要求|确认)',detail)):
     inbound=max(inbound,at[:11]+times[0])
   if level.get(state,0)>level[receipt]:receipt=state
  elif incoming:
   inbound=at if confirmed else ''
   # 不能从收到新消息推断上一条已读，只接受明确指向上一条的核实记录。
   if last_event and at[:10]==last_event[:10]:
    match=re.search(re.escape(last_event[11:])+r'[^。，、\d]{0,12}(已读|已送达)',detail)
    if match and not re.search('未确认|未见|冲突|待核|可能|疑似',match[0]):state=match[1]
    elif detail.startswith('回复已读，'):state='已读'
    else:continue
    if level.get(state,0)>level[receipt]:receipt=state
  elif last_event and level.get(state,0)>level[receipt]:
   receipt=state
 # 如果只有列表日期，保留回执证据，不能虚构具体时分。
 if e.get('state') in RECEIPT and e.get('latest') and (not last_event or e['latest'][:10]>last_event[:10]):
  receipt=RECEIPT[e['state']];outbound=''
 if latest and e.get('state')=='i' and e.get('source')!='登记' and not inbound:
  inbound=latest
 return dict(lastIn=inbound,lastOut=outbound,receipt=receipt,pendingReceipt=receipt=='已发送')

def connect():
 con=sqlite3.connect(DB,timeout=8)
 con.row_factory=sqlite3.Row
 con.execute('CREATE TABLE IF NOT EXISTS actions(id INTEGER PRIMARY KEY, client TEXT NOT NULL, saved TEXT NOT NULL, stamp TEXT NOT NULL, body TEXT NOT NULL)')
 return con

def readonly():
 con=sqlite3.connect(DB.resolve().as_uri()+'?mode=ro',uri=True,timeout=8)
 con.row_factory=sqlite3.Row
 return con

def personal(con=None):
 edits=defaultdict(list)
 if con is None:
  if not DB.exists():return edits
  with closing(readonly()) as reader:return personal(reader)
 for r in con.execute('SELECT * FROM actions ORDER BY id DESC'):
  edits[r['client']].append(dict(ver=r['id'],saved=r['saved'],stamp=r['stamp'],**json.loads(r['body'])))
 return edits

def local_contacts(con=None):
 # 旧库可只读打开。第一次实际绑定时才添加号码表，备份仍是修改前的原库。
 if con is None:
  if not DB.exists():return {},{}
  with closing(readonly()) as reader,reader:
   reader.execute('BEGIN')
   return local_contacts(reader)
 edits=personal(con)
 if not con.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='wa_numbers'").fetchone():
  return edits,{}
 return edits,{row[0]:row[1] or '' for row in con.execute('SELECT client,phone FROM wa_numbers')}

def put_phone(con,key,phone):
 if is_test_number(phone):raise ValueError('测试号码不能绑定正式客户')
 # NULL 明确表示解除绑定，旧版跟进历史中的号码不能因此恢复。
 con.execute('CREATE TABLE IF NOT EXISTS wa_numbers(client TEXT PRIMARY KEY NOT NULL, phone TEXT UNIQUE)')
 try:
  con.execute('INSERT INTO wa_numbers(client,phone) VALUES(?,?) '
              'ON CONFLICT(client) DO UPDATE SET phone=excluded.phone '
              'WHERE wa_numbers.phone IS NOT excluded.phone',(key,phone or None))
 except sqlite3.IntegrityError as err:
  raise ValueError('该号码已绑定其他客户，请先核对。') from err

MOBILE_LENGTH={'992':9,'976':8,'93':9,'7':10,'92':10,'966':9,'971':9}
def normalize_phone(key,raw):
 if raw=='':return ''
 if is_test_number(raw):raise ValueError('测试号码不能绑定正式客户')
 if not isinstance(raw,str) or len(raw)>64:raise ValueError('请检查国际号码格式')
 phone=re.sub(r'[ ()\-]','',raw)
 if not re.fullmatch(r'\+[1-9][0-9]{6,14}',phone):
  raise ValueError('请输入带 + 和区号的完整国际号码')
 code,tail=key.split('-')
 if not phone.startswith('+'+code) or not phone.endswith(tail[:4]):
  raise ValueError('电话的区号或后四位与客户编号不符，请核对')
 size=len(phone)-len(code)-1
 if code in MOBILE_LENGTH and size!=MOBILE_LENGTH[code]:
  raise ValueError(f'+{code} 后应有 {MOBILE_LENGTH[code]} 位手机号，请核对')
 if size<6:raise ValueError('请核对完整国际号码')
 return phone

def checked_phone(key,raw,rows):
 phone=normalize_phone(key,raw)
 if phone and any(r['key']!=key and r['phone']==phone for r in rows):
  raise ValueError('该号码已记录，请先查找现有客户')
 return phone

def bind_phone(body):
 """仅更新本机号码。previous 必须与读取时的 r.phone 相同，空 phone 解除绑定。"""
 if not isinstance(body,dict) or set(body)!={'key','phone','previous'} or not all(
    isinstance(v,str) for v in body.values()) or not re.fullmatch(KEY_RE,body['key']):
  raise ValueError('请核对客户编号、完整号码和原绑定信息')
 key=body['key']
 with closing(connect()) as con,con:
  con.execute('BEGIN IMMEDIATE')
  rows=snapshot(con=con)['rows']
  old=next((r for r in rows if r['key']==key),None)
  if old is None:raise ValueError('未找到客户，请刷新核对')
  if old['phone']!=body['previous']:raise ValueError('绑定号码刚有变动，请刷新核对后再试')
  phone=checked_phone(key,body['phone'],rows)
  if old['phone']!=phone:
   daily_backup(now().date().isoformat())
   put_phone(con,key,phone)
 return {'ok':True,'key':key,'phone':phone,'waLinked':bool(phone)}

def daily_backup(day):
 # 写事务已经持有 RESERVED 锁，用独立的只读连接取得这一天首笔修改前的快照。
 folder=DB.parent/'备份'
 folder.mkdir(mode=0o700,exist_ok=True)
 if folder.is_symlink() or not folder.is_dir():raise ValueError('请检查本机备份目录')
 folder.chmod(0o700)
 dest=folder/('本机记录-'+day+'.sqlite3')
 if dest.is_symlink():raise ValueError('请检查备份文件位置')
 if dest.exists():
  if not dest.is_file() or dest.stat().st_size==0:raise ValueError('当日备份异常，请核对')
  return
 handle,path=tempfile.mkstemp(dir=folder,suffix='.tmp')
 os.close(handle)
 try:
  with closing(readonly()) as src,closing(sqlite3.connect(path)) as dst:
   src.backup(dst)
   if dst.execute('PRAGMA quick_check').fetchone()[0]!='ok':raise ValueError('备份校验失败，未保存')
  os.link(path,dest)
 finally:
  Path(path).unlink(missing_ok=True)

def category(k,entry,cells):
 stage,who=cells[2],cells[4]
 if k in MASKED:return 'manual'
 if k in STOP or entry.get('block') in ('停联','起点前','求职'):return 'stop'
 if k==PIN or re.search('暂停|暂缓|待核|核手机|等 Frank|末句|停止|关闭',stage+' '+who) or not cells[1]:return 'hold'
 if who.startswith(('等资料','我方补证','核运费','待Frank','等极氪')):return 'supply'
 if entry.get('state')=='i' and who not in ('等客户','等外部','等接车地','等反馈'):return 'hold'
 return 'waiting'
def snapshot(seed=False,empty=False,con=None,*,receipt_keys=()):
 idx=plan.load()
 tab=table(idx)
 logs=events(idx)
 verified=verified_marks()
 edits,phones=({},{}) if empty else local_contacts(con)
 baseline={} if seed else json.loads((DATA/'核查基线.json').read_text())
 # 逐客复核可独立更新，刷新时与基线一起读取。
 verified_file=DATA/'逐客复核.json'
 reviewed=json.loads(verified_file.read_text()) if verified_file.exists() else SEED
 out=[]; marks={};tm=now();excluded=set()
 for k in sorted(set(tab)|set(idx)|set(reviewed)|set(edits)|set(logs)):
  code,tail=k.split('-',1)
  e=idx.get(k,{})
  cells,n=tab.get(k,(['']*10,0))
  raw,stage,hist,nxt=cells[1],cells[2],cells[8],cells[9]
  vehicle=re.sub('^(塔吉克|阿富汗|蒙古|阿联酋号|沙特号|\\+7)\\s*·\\s*','',raw)
  entry=reviewed.get(k,{})
  journal=logs.get(k,[])
  latest=e.get('latest') or ''
  stamp=signature([cells,latest,[(a['at'],a['what']) for a in journal if not a.get('archiveOnly') and (a['inbound'] or a['sent'])]])
  marks[k]=stamp
  # 先按原始文件顺序生成兼容旧版的核查标记，再按真实事件时间展示。
  journal=[dict(a,at=a['when']) for a in sorted(journal,key=lambda x:x['when'])]
  contact=contact_details(e,journal,verified.get(k,[]))
  updated=bool(not seed and baseline.get(k)!=stamp and (n or journal or e))
  if updated:entry={}
  cat=entry.get('category',category(k,e,cells))
  note=entry.get('need') or (hist[-132:] if hist else '尚无逐客摘要，请先核对原会话。')
  step=entry.get('next') or nxt or '核对来源、身份和末句，暂不主动联络。'
  kind=entry.get('kind') or stage or '索引待核'
  if updated:
   recent=next((a for a in reversed(journal) if a['inbound'] or a['sent']),None)
   if recent and recent['at']>=latest[:16] and recent['what'] and recent['at'][:16]>'2026-12-25T16:40':
    note=recent['what']
   if e.get('state')=='i' and cat not in ('stop','manual'):
    cat='hold';kind='新来信待复判';step='有新互动。核对末句、已发与待发，再更新状态。'
   elif k in reviewed and reviewed[k]['category'] in ('reply','supply','progress') and cat not in ('stop','manual','supply'):
    cat='hold';kind='有更新待复判';step='核对新记录是否解决上次待办。'+step
  if not vehicle:vehicle=next((a['kind'] for a in [entry] if a.get('kind')),'未确认车型')
  vehicle=entry.get('model') or vehicle
  edit=edits.get(k,[]);last=edit[0] if edit else {}
  owner=entry.get('owner','值班' if cat in ('waiting','progress') else '待分配')
  d=dict(key=k,code=code,tail=tail,market=REG.get(code,'其他'),model=vehicle,category=cat,kind=kind,priority=entry.get('priority','C'),rank=entry.get('rank',99),need=note,next=step,original=entry.get('original',''),source=entry.get('source',''),owner=owner,due=entry.get('due',''),stage=stage,history=hist,row=n,latest=latest[:16],guard=e.get('block') or '',timeState=plan.classify(e,tm.astimezone(plan.UTC)) if e else '未入索引',video=VIDEO.get(k,{}),acts=journal[::-1],sourceDue=date_field(cells[5]),**contact,edits=edit,ver=last.get('ver',0),stamp=stamp,updated=updated,stale=False,alias='',locked='')
  d['revision']=signature([stamp,d['guard'],contact,entry])
  # 仅供队列内部核对旧版本。只回推同一发出时刻的回执，其余输入逐项保持当前值。
  if k in receipt_keys and contact['lastOut'] and contact['receipt'] in ('已送达','已读'):
   earlier=('已发送',) if contact['receipt']=='已送达' else ('已发送','已送达')
   d['_receiptRevisions']={s:signature([stamp,d['guard'],
      dict(contact,receipt=s,pendingReceipt=s=='已发送'),entry]) for s in earlier}
  d['latest']=local_minute(latest) or latest[:10]
  observed=max((a['when'] for a in journal if a.get('archiveOnly')),default='')
  if observed and observed>d['latest']:
   d.update(contact,latest=observed)
   latest='' # 不按旧值班索引提示已到主动复联时间。
  # 保留手填的档案和预约，台账有新收发时重新核定工作状态，历史手记始终可见。
  for name in PROFILE:
   default=str(entry.get(name,'') or '') if name in SEED_FIELDS else ''
   d[name]=last.get(name,default)
  d['phone']=phones.get(k,d['phone'])
  # 在剥离号码之前隔离旧绑定，工作台、直达查询、档案投影及分母都使用同一批记录。
  if is_test_number(d['phone']):
   excluded.add(k)
   marks.pop(k,None)
   continue
  # 即便是旧库也不再把联系方式附在每条手记上。
  for a in edit:
   if 'phone' in a:a['phone']=''
  if last:
   d['stale']=last['stamp']!=stamp
   d['owner']=last.get('owner') or d['owner']
   d['due']=last.get('due','')
   if not d['stale']:
    for name in ('category','priority','next','need','model'):
     if name in last:d[name]=last[name]
    d['rank']=99
   else:
    if last['category'] in ('stop','manual','hold'):d['category']=last['category']
    if last.get('manualModel'):d['model']=last['model']
  guard=d['guard']
  if k in STOP or guard in ('停联','起点前','求职'):
   d.update(locked='停止跟进',category='stop',owner=owner)
  elif k in MASKED or guard in ('人工','人工优先待核'):
   d.update(locked='人工接手',category='manual',owner='Frank')
  elif k==PIN:
   d.update(locked='明确暂停',category='hold',owner='Frank')
  elif guard in ('暂停','表内暂停','重号待核','旧价') and not entry and not last:
   d['category']='hold'
  # 只把真实的通话状态放入通话栏。历史提议、短片及误联不算待回拨。
  call=VIDEO.get(k,{}).get('status','')
  if call not in ('催拨','等约','已约','未接','已完成'):call=''
  d['call']=last.get('call',call)
  if d['category']=='stop' and d['call'] not in ('已完成','已处理'):d['call']=''
  if latest and not d['pendingReceipt'] and len(latest)>10 and d['timeState']=='到时待核' and d['category']=='waiting' and not d['locked'] and not d['stale'] and not re.search('不催|不再|不联系|不追|暂停|不主动|等银行|报关行|已邀|已答复后|不会|末句待核',d['next']+d['stage']) and not d['guard'] and not last:
   d['review']=True
  out.append(d)
 seen=Counter(r['phone'] for r in out if r['phone'])
 for r in out:
  number=r['phone']
  try:r['waLinked']=bool(number and normalize_phone(r['key'],number)==number and seen[number]==1)
  except ValueError:r['waLinked']=False
 # 客户等级和首询只读同一批已归属对话。先于拆分桌面、手机与 CSV 建立统一口径。
 import inquiries,archive,mobile_actions,demands
 import whatsapp_events
 platform=whatsapp_events.journal(out, DB.parent)
 for r in out:
  k=r['key']
  if not platform.get(k):continue
  events_all=sorted(r['acts']+platform[k],key=lambda a:a['when'])
  r['acts']=list(reversed(events_all))
  r.update(contact_details(idx.get(k,{}),events_all,verified.get(k,[])))
  r['latest']=max(r['latest'],r['lastIn'],r['lastOut'])
  sequence=[(m['at'],m['side'],m['original']) for a in platform[k] for m in a['dialog']]
  r['revision']=signature([r['revision'],sequence])
  if '_receiptRevisions' in r:
   r['_receiptRevisions']={s:signature([rev,sequence]) for s,rev in r['_receiptRevisions'].items()}
 grouped=archive.sources({'rows':out},DB.parent)
 if not empty and (DB.parent/'客户档案').is_dir():
  for r in out:
   k=r['key']
   try:manual=mobile_actions._manual(k)
   except ValueError as ex:
    if '编号与内容不符' in str(ex):raise ValueError('客户档案编号与文件不符，已停止同步 '+k) from ex
    raise
   if manual:grouped[k]=archive.merge(manual,grouped[k])
 inquiries.annotate(out,reviewed,RUN,tm.date().isoformat(),grouped,baseline)
 demands.annotate(out,grouped)
 demands.priorities(out,grouped)
 import sales,handoff
 manual_lookup=handoff.one_offs(DATA)
 for r in out:
  r['salesVisible']=bool(handoff.qualified_at(r,grouped.get(r['key'],[])))
  if handoff.allow_direct(r,manual_lookup):r['directOnly']=True
  assigned=sales.route(dict(r,dialog=grouped.get(r['key'],[])))
  r.update(salesOwner=assigned,salesCategory=sales.TEAMS.get(assigned,'待分配'))
 if seed:
  with (DATA/'核查基线.json').open('x') as f:json.dump(marks,f,ensure_ascii=False,indent=2)
 return dict(rows=out,labels=LABEL,roles=ROLE,generated=tm.isoformat(timespec='seconds'),index=len(idx.keys()-excluded),tracked=len(tab.keys()-excluded),version=VERSION,baseline='12/25 16:54',updatedFile=dt.datetime.fromtimestamp((SRC/'跟进表.md').stat().st_mtime,NZ).isoformat(timespec='minutes'))
def validated(body,old,rows):
 # 旧版请求缺少新字段时保留原有记录。空字符串代表用户主动清空。
 data={}
 for name in ('category','priority','owner','due','model','need','next','note','call')+PROFILE:
  value=body.get(name,old.get(name,'') if old and name!='note' else '')
  if not isinstance(value,str) or '\x00' in value:raise ValueError('请检查输入格式')
  data[name]=value.strip()
 if any(len(v)>2400 for v in data.values()):raise ValueError('单栏请控制在 2400 字内')
 if data['call'] not in CALLS:raise ValueError('通话进度格式错误')
 if data['due'] and not date_field(data['due']):raise ValueError('请填写有效的复查日期')
 if data['dueTime'] and (not data['due'] or not re.fullmatch(TIME_RE,data['dueTime'])):
  raise ValueError('复查时间须为 HH:MM，请同时填写复查日期')
 if data['callAt']:
  at=data['callAt']
  if not re.fullmatch(DATE_RE+'T'+TIME_RE,at) or not date_field(at[:10]):
   raise ValueError('请填写有效的奥克兰通话日期和时间')
  local=dt.datetime.fromisoformat(at).replace(tzinfo=NZ)
  if local.astimezone(plan.UTC).astimezone(NZ)!=local:
   raise ValueError('夏令时切换期间没有该时刻，请调整通话时间')
 if data['value'] and not re.fullmatch(r'[0-9]{1,15}(?:\.[0-9]+)?',data['value']):
  raise ValueError('预计金额请填写非负美元数，例如 12000.50')
 if not old or data['phone']!=old['phone']:
  data['phone']=checked_phone(body['key'],data['phone'],rows)
  if old and data['phone']!=old['phone']:
   raise ValueError('请刷新后使用 WhatsApp 号码绑定功能修改电话')
 if data['category'] not in LABEL or data['priority'] not in ('A','B','C','D') or data['owner'] not in ROLE:
  raise ValueError('状态或负责人格式错误')
 if old and old['locked'] and (old['category']!=data['category'] or old['owner']!=data['owner']):
  raise ValueError('受保护记录保留原有分工')
 if not data['need'] or not data['model'] or not data['next']:raise ValueError('请填写车型、需求与下一步')
 # 复核预填值随基线失效，不应误当作手动录入。曾手填的空白同样保留。
 previous=old['edits'][0] if old and old['edits'] else {}
 if old:
  for name in SEED_FIELDS:
   if name!='model' and name not in previous and data[name]==old[name] and data[name]:
    del data[name]
 # 修改其他字段不冻结自动等级，人工改级在后续互动改变后仍优先。
 data['manualPriority']=not old or data['priority']!=old['priority'] or previous.get('manualPriority',bool(previous))
 transfer=body.get('transferSales',False)
 if type(transfer) is not bool or transfer and (data['owner'] not in ('Frank','Derek','Henry') or old and old['locked']):
  raise ValueError('请核实销售分工和客户保护状态')
 if transfer or not old or data['owner']!=old.get('owner'):
  data['salesAssignment']=data['owner'] if data['owner'] in ('Frank','Henry','Derek') else ''
 elif 'salesAssignment' in previous:data['salesAssignment']=previous['salesAssignment']
 data['manualModel']=not old or data['model']!=old['model'] or previous.get('manualModel',False)
 return data

def save(body):
 if not isinstance(body,dict):raise ValueError('请检查保存内容')
 key=body.get('key')
 if not isinstance(key,str) or not re.fullmatch(KEY_RE,key):
  raise ValueError('代号应为区号、短横和四位尾号，重号加大写字母')
 # 先持写锁再复核版本、唯一号码与源表状态，防止两个窗口同时建档或覆盖。
 with closing(connect()) as con,con:
  con.execute('BEGIN IMMEDIATE')
  rows=snapshot(con=con)['rows']
  old=next((a for a in rows if a['key']==key),None)
  if (old is None)!=bool(body.get('create')):raise ValueError('代号已存在或已改变，请刷新核对。')
  if not old and not key[-1].isalpha() and any(a['key'].startswith(key) for a in rows):
   raise ValueError('已有同区号同尾号档案，核对后请加大写字母区分')
  if old and (old['ver']!=body.get('ver') or old['stamp']!=body.get('stamp') or
              ('revision' in body and old['revision']!=body['revision'])):
   raise ValueError('档案刚有变动，请刷新核对再保存。')
  data=validated(body,old,rows)
  tm=now()
  daily_backup(tm.date().isoformat())
  # 兼容旧表单新建时填写号码。后续跟进不保存号码副本，也不能覆盖并发绑定。
  if data['phone']:put_phone(con,key,data['phone'])
  data['phone']=''
  stamp=old['stamp'] if old else signature([['']*10,'',[]])
  con.execute('INSERT INTO actions(client,saved,stamp,body) VALUES(?,?,?,?)',
              (key,tm.isoformat(timespec='seconds'),stamp,json.dumps(data,ensure_ascii=False)))
 return {'ok':True}

def without_numbers(model):
 # 本机号码只在工作台按需合并，不写进单客历史、离线网页或手机快照。
 for r in model['rows']:
  r['phone']=''
  r.pop('waLinked',None)
  for edit in r.get('edits',[]):
   if 'phone' in edit:edit['phone']=''
 return model

def full_snapshot(include_phone=False):
 # 档案存放位置取自主库，便于离线副本和临时测试独立运行。
 import archive,last_turn,first_ad
 with archive.LOCK:
  model=snapshot()
  contacts={r['key']:(r['phone'],r['waLinked']) for r in model['rows']}
  result=archive.enrich(without_numbers(model), DB.parent)
  # 末轮判断依赖合并后的逐句对话，不纳入单客档案的版本指纹。
  last_turn.annotate(result['rows'])
  verified_ads=first_ad.reviewed_ads()
  for r in result['rows']:r.update(first_ad.fields(r['key'],verified_ads))
  import sales
  for r in result['rows']:
   r['phone'],r['waLinked']=contacts[r['key']]
  sales.annotate_all(result['rows'])
  import history_media
  history_media.annotate(result['rows'])
  return result if include_phone else without_numbers(result)

def transcript(body):
 import archive
 with archive.LOCK:
  return archive.append(body,without_numbers(snapshot()),DB.parent)

def ensure_visible(key):
 if not any(r['key']==key and (r.get('salesVisible') or r.get('directOnly')) for r in snapshot()['rows']):
  raise ValueError('等待客户回复首条接待消息，暂不进入销售工作台。')

class Handler(BaseHTTPRequestHandler):
 def log_message(self,*args):pass
 def reply(self,body,typ='application/json',status=200):
  self.send_response(status)
  if typ=='application/json':body=json.dumps(body,ensure_ascii=False)
  binary=(body if isinstance(body,bytes) else body.encode()) if status!=204 else b''
  for name,value in getattr(self,'_list_headers',{}).items():self.send_header(name,value)
  self.send_header('Content-Type',typ if isinstance(body,bytes) else typ+'; charset=utf-8')
  self.send_header('Cache-Control','no-store')
  self.send_header('X-Content-Type-Options','nosniff')
  self.send_header('Referrer-Policy','no-referrer')
  self.send_header('Cross-Origin-Resource-Policy','same-origin')
  self.send_header('Content-Security-Policy',"default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; img-src data: blob:; media-src blob:; frame-ancestors 'none'; object-src 'none'; base-uri 'none'; form-action 'none'")
  self.send_header('Content-Length',str(len(binary)));self.end_headers();self.wfile.write(binary)
 def check(self):
  return self.headers.get('Host')==ADDR and self.headers.get('Sec-Fetch-Site','none') in ('none','same-origin')
 def do_GET(self):
  self._list_headers={}
  if self.headers.get('Host')!=ADDR:return self.reply({},status=403)
  p=urlsplit(self.path).path
  if p=='/':return self.reply((ROOT/'看板.html').read_text(),'text/html')
  if not self.check():return self.reply({},status=403)
  if p=='/history-media':
   if self.headers.get('Origin',BASE)!=BASE:return self.reply({},status=403)
   try:
    import history_media
    _,part=history_media.http_part(urlsplit(self.path).query)
   except Exception:return self.reply({},status=404)
   self._list_headers={'X-Zcz-Digest':hashlib.sha256(part).hexdigest()}
   return self.reply(part,'application/octet-stream')
  if p=='/check':return self.reply({'app':'zcz-motors-crm-1','version':VERSION})
  if p=='/assistant':
   try:
    import assistant_queue
    jobs=assistant_queue.agenda()
    if jobs['items']:
     visible={r['key'] for r in snapshot()['rows'] if r.get('salesVisible') or r.get('directOnly')}
     jobs['items']=[j for j in jobs['items'] if j['key'] in visible]
    return self.reply(jobs)
   except Exception as ex:return self.reply({'error':'读取助理任务失败。'+str(ex)},status=500)
  if p=='/list':
   try:
    import handoff
    result=handoff.workspace(full_snapshot(include_phone=True),lookup=handoff.lookup_enabled())
    import assistant_queue
    for r in result['rows']+result['directRows']:
     if r.get('lookupOnly') or not r.get('category'):
      r['replyAccess']='blocked'
      continue
     r['replyAccess']='open'
     try:assistant_queue._reply_guard(r,False)
     except ValueError:
      try:
       assistant_queue._reply_guard(r,True)
       r['replyAccess']='once'
      except ValueError:r['replyAccess']='blocked'
    if (ROOT/'sync_state.py').is_file():
     import sync_state
     result['syncState']=sync_state.describe(result['rows'],visible_only=True)
    version=hashlib.sha256(json.dumps({k:v for k,v in result.items() if k!='generated'},ensure_ascii=False,separators=(',',':')).encode()).hexdigest()
    self._list_headers={'X-Zcz-Viewer':'Frank','X-Zcz-Viewer-Key':'bbbbbbbbbbbbbbbb','X-Zcz-Revision':version}
    if self.headers.get('X-Zcz-Revision')==version:return self.reply(None,status=204)
    return self.reply(result)
   except Exception as ex:return self.reply({'error':'读取失败，请检查台账。'+str(ex)},status=500)
  return self.reply({},status=404)
 def do_POST(self):
  self._list_headers={}
  import assistant_queue
  if urlsplit(self.path).path=='/media':
   if not self.check() or self.headers.get('Origin')!=BASE or self.headers.get('X-Zcz-Action')!='owner-v1' or self.headers.get('Content-Type','').split(';')[0].lower()!='application/octet-stream':return self.reply({},status=403)
   import reply_media
   try:return self.reply(reply_media.upload(self,urlsplit(self.path)))
   except ValueError as ex:return self.reply({'error':str(ex)},status=409)
   except Exception:return self.reply({'error':'本机未收到完整附件，请重试。'},status=503)
  routes={'/save':save,'/transcript':transcript,'/phone':bind_phone,'/assistant':assistant_queue.submit}
  if not self.check() or self.headers.get('Origin')!=BASE or self.headers.get('Content-Type','').split(';')[0].strip().lower()!='application/json' or self.path not in routes:return self.reply({},status=403)
  try:
   length=int(self.headers.get('Content-Length','0'))
   if not 0<length<250000:raise ValueError('请求大小不符')
   body=json.loads(self.rfile.read(length))
   if self.path=='/assistant' and body.get('op')!='cancel':
    ensure_visible(body.get('key'))
   elif self.path in ('/phone','/save','/transcript') and not (self.path=='/save' and body.get('create') is True):
    import handoff
    if handoff.lookup_enabled() and any(row['key']==body.get('key') and handoff.lookup_allowed(row) and not
           (row.get('salesVisible') or row.get('directOnly')) for row in snapshot()['rows']):
     raise ValueError('此号码仅供查阅，未进入销售工作台。')
   result=routes[self.path](body)
   if self.path=='/assistant' and result.get('ok') and isinstance(body.get('nonce'),str):
    result=dict(result,nonce=body['nonce'])
   return self.reply(result)
  except Exception as ex:return self.reply({'error':str(ex)},status=409)
if __name__=='__main__':
 if '--seed' in sys.argv:
  if (DATA/'核查基线.json').exists():raise SystemExit('已有核查基线，未覆盖')
  store=snapshot(True,True)
  print(len(store['rows']),store['index'],store['tracked'],Counter((i['category']) for i in store['rows']))
 elif '--test' in sys.argv:
  with tempfile.TemporaryDirectory() as tmp:
   DB=Path(tmp)/'test.db'
   x=snapshot();d={i['key']:i for i in x['rows']}
   assert len(d)==len(x['rows'])
   print('OK',len(d),Counter(i['category'] for i in d.values()),sum(i.get('review',False) for i in d.values()))
 else:
  print('ZCZ Motors · 本机客户管理',BASE,flush=True)
  ThreadingHTTPServer(('127.0.0.1',PORT),Handler).serve_forever()
