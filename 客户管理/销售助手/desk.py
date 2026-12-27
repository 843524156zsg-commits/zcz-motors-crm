"""单店离线模拟器。没有真实 WhatsApp 发送实现，也没有云端回退。"""
import sqlite3, time, json, hashlib, uuid, re, threading, math
from pathlib import Path
from contextlib import contextmanager
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
import support, rules, local_translate, local_extra, local_voice
from scenarios import SAMPLES

ROOT=Path(__file__).resolve().parent
NZ=ZoneInfo("Pacific/Auckland")
ROLES={'管理员':'admin','Frank':'sales','Derek':'sales','Henry':'sales','访客':'viewer'}
MODES=('draft','auto','manual','translate')
STEPS={'未认领':'claim','已认领':'progress','处理中':'resolve'}
PRIORITIES=('P0','P1','P2','P3')
def uid(): return uuid.uuid4().hex
def packed(x): return json.dumps(x,ensure_ascii=False,sort_keys=True)
def one(c,sql,*p):
    r=c.execute(sql,p).fetchone()
    return dict(r) if r else None
def allrows(c,sql,*p):return [dict(r) for r in c.execute(sql,p)]
def require(ok,reason):
    if not ok:raise ValueError(reason)
def clip(x,n=3000):
    require(isinstance(x,str) and len(x)<=n and '\0' not in x,'内容格式有误或超长')
    return x.strip()
def target(now,p):
    if p=='P0':return now+300
    # 试用班次按奥克兰每天 08–18 点计算。无夜间自动触达。
    remaining={'P1':900,'P2':7200,'P3':36000}[p]
    t=datetime.fromtimestamp(now,NZ)
    while True:
        start=t.replace(hour=8,minute=0,second=0,microsecond=0)
        end=start+timedelta(hours=10)
        t=max(t,start)
        room=max(0,(end-t).total_seconds())
        if room>=remaining:return t.timestamp()+remaining
        remaining-=room
        t=start+timedelta(days=1)
def record(c,now,actor,op,cid='',detail=''):
    c.execute('INSERT INTO audit(at,actor,op,cid,detail) VALUES(?,?,?,?,?)',(now,actor,op,cid,detail))
def invalidate(c,cid,keep_inputs=False):
    c.execute("UPDATE drafts SET status='已失效' WHERE cid=? AND status IN ('待审批','待发送')",(cid,))
    if keep_inputs:
        c.execute('UPDATE work SET version=version+1,due=0 WHERE cid=?',(cid,))
    else:c.execute('DELETE FROM work WHERE cid=?',(cid,))
def chat(c,key):
    row=one(c,'SELECT * FROM conversations WHERE id=?',key)
    require(row,'会话不存在')
    return row
def task(c,cid):return one(c,'SELECT * FROM tasks WHERE cid=?',cid)
def paused(c):return c.execute("SELECT v FROM options WHERE k='paused'").fetchone()[0]=='1'
def access(r,t,user):
    if ROLES[user]!='sales' or r['owner']==user:return True
    if r['batch']:return False
    if r['owner']=='待分配':return True
    return bool(t and (t['assignee']==user or (t['status']!='已解决' and (t['shared'] or t['escalated']))))
def safe_time(x):
    val=float(x or 0)
    require(math.isfinite(val),'时间无效')
    return val
def take_task(c,r,now,p,why,nxt,evidence,summary,mid,shared=False):
    k=r['id']
    old=task(c,k)
    live=old and old['status']!='已解决'
    shared=shared or r['owner']=='待分配' or bool(re.search(r'投诉|纠纷|complain|dispute|reclamaci|queja|жалоб|шикоят|гомдол|شکایت',evidence,re.I)) or p=='P0' or bool(re.search('付款|投诉|诈骗|支付|退款|资金|汇款',why))
    if live and old['priority']<p:
        if shared:c.execute("UPDATE tasks SET shared=1 WHERE cid=?",(k,))
        return
    due=target(now,p)
    if p!='P0' and re.search(r'今天|今日|\btoday\b|\bhoy\b|сегодня|өнөөдөр|имрӯз|امروز|نن', evidence,re.I):
        # 未提供客户时区时，仅收紧内部目标，绝不向客户承诺。
        due=min(due,now+{'P1':900,'P2':7200,'P3':36000}[p])
    if live:due=min(old['due'],due)
    if live and p==old['priority'] and old['origin']==mid:
        if len(evidence)>len(old['evidence']) and old['evidence'] in evidence:
            c.execute("UPDATE tasks SET evidence=?,reason=?,next=? WHERE cid=?",(evidence,why,nxt,k))
        c.execute("UPDATE tasks SET summary=?,shared=max(shared,?) WHERE cid=?",(summary or old['summary'],int(shared),k))
        return
    if live:record(c,now,'系统','更新任务',k,old['priority']+'→'+p)
    c.execute('INSERT OR REPLACE INTO tasks VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
              (k,p,why,old['status'] if live else '未认领',nxt,due,old['assignee'] if live else '',
               evidence,summary,int(shared or (live and old['shared']) or False),mid,old['raised'] if live else now,now,int(live and old['escalated'] or False)))
    if p in ('P0','P1'):record(c,now,'系统','置顶提醒',k,p)
def save_draft(c,r,now,zh,foreign,origin,data=None):
    data=data or {}
    cid=r['id']
    invalidate(c,cid)
    key=uid()
    c.execute('INSERT INTO drafts VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)',(key,cid,r['version'],zh,foreign,0,int(bool(data.get('quote'))),data.get('sku',''),data.get('currency',''),data.get('scope',''),data.get('terms',''),safe_time(data.get('valid')), '', '待审批','',now,origin))
    record(c,now,origin,'生成草稿',cid,key)
    return key
def ingest(c,now,*,cid='',text='',side='in',lang='',name='',owner='待分配',mid=None,kind='text',channel='WhatsApp',account='demo'):
    require(side in ('in','out') and channel in ('WhatsApp','WeChat') and account=='demo','仅接受模拟消息')
    text=clip(text)
    require(text and kind in ('text','image','audio','file','video'),'需要消息或附件说明')
    mid=mid or uid()
    msgid=hashlib.sha256(packed([channel,account,mid,side]).encode()).hexdigest()
    if not c.execute('INSERT OR IGNORE INTO seen VALUES(?,?,?,?,?)',(channel,account,mid,side,now)).rowcount:
        return {'duplicate':True,'mid':msgid}
    lang=clip(lang,16) or rules.detect(text)
    if not cid:
        cid=uid()
        c.execute("INSERT INTO conversations(id,name,lang,owner,mode,channel,updated,intent) VALUES(?,?,?,?,?,?,?,?)",
                  (cid,clip(name,80) or '虚构访客 '+cid[:4],lang,owner,'draft',channel,now,'探索'))
    r=chat(c,cid)
    require(not r['batch'] and r['channel']==channel,'历史会话只读，不可混用渠道')
    lang=r['lang'] or lang
    known=json.loads(r['needs'])
    a=rules.analyze(text,lang,known)
    p=a.get('priority') or ''
    # 入库时先命中风险，翻译在后台进行。
    optout=r['optout'] or int(side=='in' and bool(a.get('optout')))
    if side=='in' and kind!='text':
        if not p or p>'P2':p='P2';a.update(reason='媒体尚未识别',action='核对原件，人工处理')
    mode='manual' if side=='out' or optout or p in ('P0','P1') else r['mode']
    owner=r['owner'] if r['owner'] not in ('','待分配') else a.get('owner') or '待分配'
    r['owner']=owner
    prev=one(c,'SELECT * FROM work WHERE cid=?',cid)
    invalidate(c,cid,side=='out')
    c.execute('UPDATE conversations SET updated=?,version=version+1,owner=?,last_in=?,optout=?,mode=? WHERE id=?',
              (now,owner,now if side=='in' else r['last_in'],optout,mode,cid))
    c.execute('INSERT INTO messages VALUES(?,?,?,?,?,?,?,?,?,?)',(msgid,cid,side,text,'',now,'待翻译' if kind=='text' else '待人工核实',kind,'live' if side=='in' else 'phone',''))
    c.execute("INSERT INTO analysis VALUES(?, 'pending',0,?,0)",(msgid,now))
    if side=='in':
        if optout:record(c,now,'系统','退订止发',cid)
        if p in PRIORITIES and (not optout or p=='P0'):
            take_task(c,r,now,p,a.get('reason') or '需人工',a.get('action') or '核对原话',text,'翻译中',msgid)
        first=prev['first'] if prev else now
        due=now if mode=='manual' or optout else min(now+4,first+12)
        c.execute('INSERT INTO work VALUES(?,?,?,?)',(cid,first,due,r['version']+1))
    record(c,now,'模拟渠道','客户来信' if side=='in' else '手机接管',cid,msgid)
    return {'cid':cid,'mid':msgid}
def receipt(c,now,mid,status):
    levels=['模拟已发','模拟送达','模拟已读']
    require(status in levels,'不支持的回执')
    row=one(c,"SELECT * FROM messages WHERE id=? AND source='desk'",mid)
    if not row or row['status'] not in levels or levels.index(row['status'])>=levels.index(status):return False
    c.execute('UPDATE messages SET status=? WHERE id=?',(status,mid))
    c.execute('UPDATE outbox SET status=? WHERE mid=?',(status,mid))
    record(c,now,'模拟渠道',status,row['cid'])
    return True

def translate_pending(c,now,translator):
    rows=allrows(c,"""SELECT m.*,a.attempt,r.lang FROM analysis a JOIN messages m ON m.id=a.mid
        JOIN conversations r ON r.id=m.cid WHERE a.state='pending' AND a.next<=? ORDER BY m.at LIMIT 32""",now)
    breaker=one(c,"SELECT v FROM options WHERE k='breaker'") or {'v':'0'}
    if float(breaker['v'])>now:return
    for m in rows:
        key=m['cid']
        lang=m['lang']
        raw=m['original']
        token=hashlib.sha256(packed(['v1',key,lang,raw]).encode()).hexdigest()
        memo=one(c,'SELECT zh FROM memo WHERE k=?',token)
        try:
            zh=(memo['zh'] if memo else (raw if lang=='zh' else translator(raw,lang))) if m['kind']=='text' else ''
        except Exception:
            attempt=m['attempt']+1
            c.execute("UPDATE analysis SET attempt=?,state=?,next=? WHERE mid=?",(attempt,'failed' if attempt>=3 else 'pending',now+2**attempt,m['id']))
            c.execute("UPDATE messages SET status='翻译失败' WHERE id=?",(m['id'],))
            record(c,now,'系统','翻译异常',key)
            count=c.execute("SELECT count(*) FROM audit WHERE op='翻译异常' AND at>=?",(now-60,)).fetchone()[0]
            if count>=3:
                c.execute("INSERT OR REPLACE INTO options VALUES('breaker',?)",(str(now+60),))
                record(c,now,'系统','翻译暂停一分钟')
                break
            continue
        if zh and not memo and lang!='zh':c.execute('INSERT OR IGNORE INTO memo VALUES(?,?)',(token,zh))
        state='done' if zh else 'failed'
        status=('已翻译' if lang!='zh' else '中文原文') if zh else '待人工核实'
        c.execute("UPDATE analysis SET state=?,done=? WHERE mid=?",(state,now,m['id']))
        c.execute('UPDATE messages SET zh=?,status=? WHERE id=?',(zh or '',status,m['id']))
        c.execute('INSERT OR REPLACE INTO usage VALUES(?,?,?,?,?)',(m['id'],key,now,int(bool(memo)),'本地规则'))
        c.execute("UPDATE tasks SET summary=? WHERE origin=?",(zh or '原文需人工核对',m['id']))
        record(c,now,'系统',status,key)
def process(c,now):
    for w in allrows(c,'SELECT * FROM work WHERE due<=? ORDER BY due LIMIT 32',now):
        cid=w['cid']
        c.execute('DELETE FROM work WHERE cid=?',(cid,))
        r=chat(c,cid)
        if r['version']!=w['version'] or r['optout']:continue
        batch=allrows(c,"SELECT * FROM messages WHERE cid=? AND side='in' AND at>=? AND source='live' ORDER BY at,rowid",cid,w['first'])
        if not batch:continue
        echo=one(c,"SELECT source FROM messages WHERE cid=? ORDER BY at DESC,rowid DESC LIMIT 1",cid)['source']=='phone'
        raw='\n'.join(m['original'] for m in batch)
        translated='\n'.join(m['zh'] or '待人工核对' for m in batch)
        known=json.loads(r['needs'])
        # 分开保存不同车型，保留改口前的每个字段及证据。
        for m in batch:
            change=rules.analyze(m['original'],r['lang'],known).get('needs') or {}
            if change.get('model') and known.get('model') and change['model']!=known['model']:known={}
            vehicle=change.get('model') or known.get('model') or '未指定'
            for k,v in change.items():
                if v is None or v=='':continue
                known[k]=v
                c.execute('INSERT OR IGNORE INTO changes VALUES(?,?,?,?,?,?,0)',(cid,m['id'],vehicle,k,str(v),m['at']))
        a=rules.analyze(raw,r['lang'],known)
        intent=a.get('intent') or r['intent']
        c.execute('UPDATE conversations SET needs=?,intent=? WHERE id=?',(packed(known),intent,cid))
        t=task(c,cid)
        p=a.get('priority')
        if not p and (r['mode']=='manual' or any(not m['zh'] for m in batch) or not a.get('draft')):
            p='P2'
        if echo and not t:
            record(c,now,'系统','手机接手保留需求',cid)
            continue
        if p:
            why=a.get('reason') or ('人工接管后有新来信' if r['mode']=='manual' else '需核对原文')
            take_task(c,r,now,p,why,a.get('action') or '核实后由销售处理',
                      raw,translated,batch[-1]['id'])
        elif r['mode'] in ('draft','auto') and (not t or t['status']=='已解决') and a.get('draft_zh'):
            if not one(c,"SELECT 1 FROM messages WHERE cid=? AND side='out' LIMIT 1",cid):
                a['draft_zh']=rules.reception(a['draft_zh'],'zh')
                a['draft']=rules.reception(a['draft'],r['lang'])
            issue=rules.guard(a['draft_zh'],a['draft'])
            if issue:take_task(c,r,now,'P2',issue,'人工核对译文',raw,translated,batch[-1]['id'])
            else:save_draft(c,r,now,a['draft_zh'],a['draft'],'离线助手')
        record(c,now,'系统','合并处理',cid,str(len(batch)))
    # 首次来信未回复，或者真人待回复的轮次过窗时，仅生成合规核查待办，不做提醒式外发。
    for r in allrows(c,"""SELECT * FROM conversations r WHERE r.batch='' AND r.optout=0
                AND r.channel='WhatsApp' AND r.last_in>0 AND r.last_in<=?
                AND EXISTS (SELECT 1 FROM drafts d WHERE d.cid=r.id AND d.status IN ('待审批','待发送'))""",now-86400):
        old=one(c,"SELECT * FROM messages WHERE cid=? AND side='in' ORDER BY at DESC,rowid DESC LIMIT 1",r['id'])
        invalidate(c,r['id'])
        c.execute("UPDATE conversations SET version=version+1,mode='manual' WHERE id=?",(r['id'],))
        if old:
            take_task(c,r,now,'P3','已超出 24 小时回复窗口','仅内部核实联系许可与模板，不自动联系',old['original'],old['zh'],old['id'])
        record(c,now,'系统','窗口关闭',r['id'])
    for t in allrows(c,"SELECT * FROM tasks WHERE due<=? AND (status='未认领' OR (priority='P0' AND status!='已解决')) AND escalated=0",now):
        c.execute("UPDATE tasks SET escalated=1,shared=1 WHERE cid=?",(t['cid'],))
        record(c,now,'系统','超时转三人共享',t['cid'],t['priority'])
def create_scenario(c,now,label):
    require(label in SAMPLES,'请选择模拟场景')
    name,lang,owner,lines=SAMPLES[label]
    cid=''
    for line in lines:
        cid=ingest(c,now,cid=cid,text=line,lang=lang,name=name,owner=owner)['cid']
    return {'cid':cid}
def authorize(c,r,actor,now):
    require(not one(c,"SELECT 1 FROM outbox WHERE cid=? AND status IN ('结果待核','发送中')",r['id']),'上次发件结果待核，请先核实，切勿重复提交')
    require(r['channel']=='WhatsApp','此模拟渠道仅供收件演练')
    require(not r['optout'] and not r['batch'],'退订或历史会话，已阻止外发')
    require(0<=now-r['last_in']<86400 and r['last_in']>0,'已超出客户来信后 24 小时窗口，仅保留内部待办')
    t=task(c,r['id'])
    if t and t['status']=='已解决' and t['assignee'] and t['assignee']!=actor:
        require(False,'上一项任务已有处理人，请先核对此次接管归属')
    if t and t['status']!='已解决':
        require(t['priority']!='P0','资金风险已冻结，先由人工核实并解决')
        require(t['assignee']==actor,'请由认领该任务的同事操作')
    require(r['mode']!='translate','仅翻译模式，请先接管')
def prepare(c,r,actor,now,b):
    require(b.get('version')==r['version'],'对话已更新，请核对最新消息')
    require(b.get('lang',r['lang'])==r['lang'],'客户语言已变化，请核对最新消息')
    require(not one(c,'SELECT 1 FROM work WHERE cid=?',r['id']),'正在合并来信，请稍后预览')
    require(not r['optout'] and r['mode']!='translate','当前对话已停止回复')
    zh=clip(b.get('zh',''))
    require(zh,'请输入给客户的中文')
    foreign=clip(b.get('foreign','')) or rules.outgoing(zh,r['lang'])
    require(foreign,'本地词库无对应译文，请人工填写并核对')
    issue=rules.guard(zh,foreign)
    require(not issue,issue or '译文待核')
    quote=bool(b.get('quote')) or rules.is_quote(zh+' '+foreign)
    data={'quote':quote}
    if quote:
        for k in ['sku','currency','scope','terms']:
            data[k]=clip(b.get(k,'') or '',240)
            require(data[k],'请补齐车源、币种、费用范围和贸易条款')
        require(re.fullmatch('[A-Z]{3}',data['currency']),'币种请用三位大写字母')
        vehicle=one(c,"SELECT * FROM support_stock WHERE sku=? AND status='在售'",data['sku'])
        require(vehicle,'只可使用在售的模拟车源')
        needs=json.loads(r['needs'])
        if needs.get('model'):
            require(needs['model'].casefold()==vehicle['model'].casefold(),'车源与当前需求车型不符')
            if needs.get('brand'):require(needs['brand'].casefold()==vehicle['brand'].casefold(),'车源品牌与当前需求不符')
        if needs.get('year') and vehicle['year'] and str(needs['year']).isdigit():
            require(str(needs['year'])==str(vehicle['year']),'车源年款与当前需求不符')
        data['valid']=safe_time(b.get('valid'))
        require(now<data['valid']<now+365*86400,'报价有效期无效')
        names={'USD':'美元|美金|USD|US\\$','CNY':'人民币|CNY|RMB','MNT':'蒙图|图格里克|MNT|₮'}
        require(re.search(names.get(data['currency'],data['currency']),zh,re.I),'报价币种与中文不符')
        if r['lang']=='mn' or needs.get('port') in ('扎门乌德','乌兰巴托','Zamyn-Uud','Ulaanbaatar'):
            require('扎门乌德' in data['scope'] and all(x in data['scope'] for x in ('清关','税','后运','买方')) and not re.search('乌兰巴托|包税|包清关|落地价',zh+data['scope']),'蒙古仅到扎门乌德进口清关前，清关、税费及后运须标明买方承担')
    return {'id':save_draft(c,r,now,zh,foreign,actor,data)}
def decision(c,r,actor,now,b):
    d=one(c,'SELECT * FROM drafts WHERE id=? AND cid=?',b.get('draft_id',''),r['id'])
    require(d and d['status'] in ('待审批','待发送') and d['version']==r['version'],'草稿已过期或已处理，不能重复发送')
    require(set(b)<=set(('cid','action','draft_id','version')),'只可处理已保存的指定版本')
    authorize(c,r,actor,now)
    if d['quote']:
        require(d['valid']>now and one(c,"SELECT sku FROM support_stock WHERE sku=? AND status='在售'",d['sku']),'报价已过期或车源状态变化')
    if b['action']=='approve':
        require(not d['approved'],'该版本已经审批')
        c.execute("UPDATE drafts SET approved=1,approver=?,status='待发送' WHERE id=?",(actor,d['id']))
        record(c,now,actor,'审批指定版本',r['id'],d['id'])
        return {}
    require(not paused(c),'已全局停发')
    require(d['approved'] and d['approver']==actor,'请本人核对并审批指定版本')
    require(not rules.guard(d['zh'],d['foreign']),'译文需要核实')
    # 模拟渠道在同一数据库内完成发件和回写，没有任何 HTTP 发送路径。
    mid=uid()
    c.execute("INSERT INTO outbox VALUES(?,?,?,'模拟已发',?,?)",(d['id'],r['id'],r['version'],now,mid))
    c.execute("UPDATE drafts SET actual=?,status='模拟已发' WHERE id=?",(d['foreign'],d['id']))
    c.execute("INSERT INTO messages VALUES(?,?,?,?,?,?,'模拟已发','text','desk','')",(mid,r['id'],'out',d['foreign'],d['zh'],now))
    c.execute("UPDATE conversations SET version=version+1,updated=?,mode='manual' WHERE id=?",(now,r['id']))
    invalidate(c,r['id'])
    record(c,now,actor,'模拟发件',r['id'],d['id'])
    return {'mid':mid}

class Desk:
    def __init__(self,path,seed=False,clock=time.time):
        self.path=Path(path)
        self.clock=clock
        self.translator=rules.translate
        self.fault=False
        self.changed=threading.Condition()
        self.path.parent.mkdir(mode=0o700,parents=True,exist_ok=True)
        with self.db() as c:
            version=c.execute('PRAGMA user_version').fetchone()[0]
            require(version in (0,1),'试用库版本不兼容，请先核对备份与程序版本')
            tables={x[0] for x in c.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            require(not tables or (version==1 and {'conversations','analysis','options','outbox','work','changes','memo','drafts'}<=tables),'文件不是本机试用库，未作改动')
            c.execute('PRAGMA journal_mode=WAL')
            c.executescript((ROOT/'schema.sql').read_text())
            support.init(c)
            c.execute('BEGIN IMMEDIATE')
            if seed and not one(c,"SELECT 1 FROM options WHERE k='seed'"):
                now=clock()
                for i,label in enumerate(['payment','quote','stock','truck','mongolia','pickup','spanish']):
                    create_scenario(c,now-195+i*27,label)
                c.execute("INSERT INTO options VALUES('seed','1')")
            c.execute("UPDATE outbox SET status='结果待核' WHERE status='发送中'")
            if seed and not paused(c):
                c.execute("UPDATE options SET v='1' WHERE k='paused'")
                record(c,clock(),'系统','重启后暂停模拟发件')
        self.tick()
    @contextmanager
    def db(self,write=False):
        c=sqlite3.connect(self.path,timeout=6,isolation_level=None)
        c.row_factory=sqlite3.Row
        try:
            if write:c.execute('BEGIN IMMEDIATE')
            yield c
            c.commit()
        except BaseException:
            c.rollback()
            raise
        finally:c.close()
    def tick(self):
        with self.db(True) as c:
            n=c.total_changes
            now=self.clock()
            translate_pending(c,now,self.translator)
            process(c,now)
            changed=c.total_changes!=n
        if changed:self.notify()
    def notify(self):
        with self.changed:self.changed.notify_all()
    def cursor(self):
        with self.db() as c:return c.execute('SELECT coalesce(max(seq),0) FROM audit').fetchone()[0]
    def _preview_target(self,user,b):
        # Check the live assignment and reply restrictions before and after
        # local speech/translation. Never hold a database lock while decoding.
        require(ROLES.get(user)=='sales','请切换为负责该会话的销售身份')
        cid=clip(b.get('cid'),120)
        with self.db() as c:
            c.execute('BEGIN')
            r=chat(c,cid)
            require(access(r,task(c,cid),user),'当前身份无权处理该会话')
            require(type(b.get('version')) is int and r['version']==b['version'] and
                    r['lang']==b.get('lang'),'对话或客户语言已更新，请重新核对')
            require(r['lang'] in rules.LANGS,'请先核实客户使用的语言')
            require(not one(c,'SELECT 1 FROM work WHERE cid=?',cid),'正在合并来信，请稍后预览')
            authorize(c,r,user,self.clock())
            saved=one(c,"SELECT id,status FROM drafts WHERE cid=? AND status IN ('待审批','待发送')",cid)
            return (r['owner'],r['mode'],saved)
    def compose(self,user,b):
        require(set(b)<=set(('action','cid','version','lang','zh','audio')),'试译只能使用本次中文或语音')
        before=self._preview_target(user,b)
        zh=clip(b.get('zh',''))
        lang=b['lang']
        warnings=[]
        seconds=0
        if 'audio' in b:
            require(not zh,'请先处理已输入的文字，再使用语音')
            voice=local_voice.transcribe(b['audio'])
            zh=voice['text']
            warnings=voice['warnings']
            seconds=voice['seconds']
            require(before==self._preview_target(user,b),'会话处理状态已变更，已放弃本次听写')
        require(zh and re.search(r'[\u3400-\u9fff]',zh),'请提供本次要试译的中文原话')
        issue=rules.guard(zh,zh)
        foreign=engine=back=''
        if not issue:
            foreign=rules.outgoing(zh,lang)
            if foreign:
                engine='中文原文' if lang=='zh' else '本机短语'
            else:
                backend=local_extra if lang in ('mn','tg','fa','ps') and local_extra.enabled() else local_translate
                candidate=backend.translate(zh,lang)
                if candidate.get('status')=='ready':
                    foreign=candidate['text']
                    engine=candidate['engine']
                    back=candidate.get('back','')
                else:
                    issue=candidate.get('reason') or '当前没有可靠译文，请手动填写并核对。'
        issue=issue or rules.guard(zh,foreign)
        require(before==self._preview_target(user,b),'会话处理状态已变更，已放弃本次预览')
        return dict(ok=True,cid=b['cid'],version=b['version'],lang=lang,zh=zh,
                    foreign='' if issue else foreign,back='' if issue else back,engine=engine,warnings=warnings,issue=issue,
                    seconds=seconds,quote=rules.is_quote(zh+' '+foreign))
    def act(self,user,b):
        require(user in ROLES and ROLES[user]!='viewer','该角色无写入权限')
        if b.get('action')=='compose':return self.compose(user,b)
        with self.db(True) as c:
            result=self._mutate(c,user,b) or {}
        self.notify()
        return {'ok':True,**result}
    def _mutate(self,c,user,b):
        op=b.get('action')
        now=self.clock()
        cid=b.get('cid') or ''
        admin=user=='管理员'
        if op=='pause':
            require(type(b.get('paused')) is bool and (admin or b['paused']),'仅管理员可解除全局暂停')
            c.execute("UPDATE options SET v=? WHERE k='paused'",('1' if b['paused'] else '0',))
            record(c,now,user,'全局暂停' if b['paused'] else '恢复模拟')
            return
        if op=='stock':
            require(user=='Frank','车源仅由 Frank 维护')
            result=support.stock(c,b,user)
            if result.get('success'):
                c.execute("UPDATE drafts SET status='已失效' WHERE quote=1 AND status IN ('待审批','待发送') AND sku IN (SELECT sku FROM support_stock_log WHERE rowid>(SELECT coalesce(max(rowid),0)-? FROM support_stock_log))",(result['success'],))
            record(c,now,user,'维护库存')
            return result
        if op=='history':
            require(admin,'历史管理仅限管理员')
            res=support.history(c,b,user)
            if b['op'] not in ('preview','list'):record(c,now,user,'历史'+b['op'])
            return res
        if op=='scenario':
            require(admin,'请以管理员创建模拟场景')
            return create_scenario(c,now,b['scenario'])
        if op=='incoming' and not cid:
            require(admin,'请用管理员创建模拟客户')
            return ingest(c,now,lang=b.get('lang',''),text=b['text'],name=b.get('name',''),side=b.get('side','in'),kind=b.get('kind','text'))
        r=chat(c,cid)
        t=task(c,cid)
        require(access(r,t,user) and not r['batch'],'该会话无权操作或仅供历史查看')
        if op=='incoming':
            return ingest(c,now,cid=cid,channel=r['channel'],text=b['text'],side=b.get('side','in'),kind=b.get('kind','text'))
        if op=='retry':
            mid=b.get('mid')
            require(one(c,"SELECT id FROM messages WHERE id=? AND cid=? AND status IN ('翻译失败','待人工核实')",mid,cid),'此消息无需重试')
            c.execute("UPDATE analysis SET next=?,attempt=0,state='pending' WHERE mid=?",(now,mid))
            record(c,now,user,'重试翻译',cid)
            return
        require(ROLES[user]=='sales','请切换到负责该会话的模拟销售身份')
        if r['owner']=='待分配' and op in ('claim','mode','draft','approve'):
            c.execute('UPDATE conversations SET owner=? WHERE id=?',(user,cid))
            record(c,now,user,'认领未分配会话',cid)
        if op in ('claim','progress','resolve'):
            require(t and t['status']!='已解决','当前没有待办')
            require(not t['assignee'] or t['assignee']==user,'已有同事认领')
            require(STEPS.get(t['status'])==op,'请按认领、处理、解决的顺序操作')
            if op=='claim':require(t['status']=='未认领','已被认领')
            else:require(t['assignee']==user,'请先认领')
            status={'claim':'已认领','progress':'处理中','resolve':'已解决'}[op]
            c.execute('UPDATE tasks SET assignee=?,status=?,updated=? WHERE cid=?',(user,status,now,cid))
            if op=='claim':
                invalidate(c,cid,True)
                c.execute("UPDATE conversations SET version=version+1,mode='manual' WHERE id=?",(cid,))
            record(c,now,user,status,cid)
            return
        require(not t or t['status']=='已解决' or not t['assignee'] or t['assignee']==user,'已由其他同事接手')
        if op=='priority':
            require(t and t['status']!='已解决','无开放任务')
            level=b.get('priority')
            why=clip(b.get('reason',''),160)
            require(level in PRIORITIES and why,'选择新优先级并填写理由')
            require(t['priority']>level,'仅可调高当前风险等级')
            require(b.get('version')==r['version'],'对话有更新，请重新核对')
            c.execute('UPDATE tasks SET priority=?,reason=?,due=min(due,?),updated=?,shared=max(shared,?) WHERE cid=?',
                      (level,why+' · '+t['reason'],target(now,level),now,int(level=='P0'),cid))
            invalidate(c,cid,True)
            c.execute("UPDATE conversations SET mode='manual',version=version+1 WHERE id=?",(cid,))
            record(c,now,user,'人工调高优先级',cid,t['priority']+'→'+level)
            return
        if op=='mode':
            mode=b['mode']
            require(mode in MODES and (not r['optout'] or mode in ('manual','translate')),'退订会话禁止恢复')
            require(not t or t['status']=='已解决' or mode in ('manual','translate'),'请先处理待办')
            invalidate(c,cid,True)
            c.execute('UPDATE conversations SET version=version+1,mode=? WHERE id=?',(mode,cid))
            record(c,now,user,'切换模式',cid,mode)
        elif op=='draft':
            authorize(c,r,user,now)
            return prepare(c,r,user,now,b)
        elif op in ('send','approve'):return decision(c,r,user,now,b)
        else:raise ValueError('不支持该操作')

    def state(self,user):
        require(user in ROLES,'请选择模拟身份')
        now=self.clock()
        alerts=[]
        today=datetime.fromtimestamp(now,NZ).replace(hour=0,minute=0,second=0,microsecond=0)
        with self.db() as c:
            c.execute('BEGIN')
            last=c.execute('SELECT coalesce(max(seq),0) FROM audit').fetchone()[0]
            chats=[]
            for r in allrows(c,'SELECT * FROM conversations ORDER BY updated DESC,rowid DESC'):
                k=r['id']
                t=task(c,k)
                if not access(r,t,user):continue
                messages=allrows(c,'SELECT * FROM messages WHERE cid=? ORDER BY at,rowid',k)
                if r['batch'] and not support.history_qualified(messages):continue
                r.update(messages=messages,task=t,needs=json.loads(r['needs'] or '{}'),draft=None,quotes=[])
                changes=allrows(c,'SELECT * FROM changes WHERE cid=? ORDER BY at,rowid',k)
                demands={}
                for v in changes:demands.setdefault(v['vehicle'],{})[v['k']]=v['v']
                r.update(demands=list(demands.values()),changes=changes)
                evidence=next((m for m in reversed(messages) if m['side']=='in'),None)
                if evidence:r['intent_evidence']=(evidence['zh'] or evidence['original'])[:100]
                for i,d in enumerate(allrows(c,"SELECT * FROM drafts WHERE cid=? ORDER BY at,rowid",k)):
                    d['chat_version']=d['version']
                    d['version']=i+1
                    if d['quote']:r['quotes'].insert(0,d)
                    if d['status'] in ('待审批','待发送'):r['draft']=d
                r['processing']=bool(one(c,'SELECT 1 FROM work WHERE cid=?',k))
                chats.append(r)
            if self.fault:alerts.append('后台处理暂时中断，原文已保存。请核对未完成事项。')
            br=one(c,"SELECT v FROM options WHERE k='breaker'")
            if br and float(br['v'])>now:alerts.append('本机翻译连续失败，已暂停一分钟。请先核对原文。')
            unknown=one(c,"SELECT count(*) n FROM outbox WHERE status='结果待核'")['n']
            if unknown:alerts.append('有模拟发件结果不明，须先核对，已禁止自动重试。')
            costs=dict(today=0,month=0,hits=0,input=0,output=0,price=None,budget=0)
            visible={r['id'] for r in chats}
            for row in c.execute('SELECT cid,at,hit FROM usage WHERE at>=?',(today.replace(day=1).timestamp(),)):
                if row['cid'] in visible:
                    costs['month']+=1
                    costs['hits']+=row['hit']
                    costs['today']+=int(row['at']>=today.timestamp())
            return dict(user=dict(name=user,role=ROLES[user],actor=ROLES[user]+'.'+str(list(ROLES).index(user))),now=now,cursor=last,
                        paused=paused(c),chats=chats,stock=support.inventory(c),alerts=alerts,costs=costs)
