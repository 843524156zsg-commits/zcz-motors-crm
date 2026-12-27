"""A single Mac consumer for newly authorized human replies. No campaigns or historical replay."""
import datetime as dt
import fcntl, http.client, json, os, re, secrets, threading, time
from contextlib import closing
from pathlib import Path
import assistant_queue as aq, crm, handoff, mobile_actions as mobile, whatsapp_events as wa
import ycloud_account as account, ycloud_vault as vault, ycloud_live as live
import sales_panel, sales_language, sales_gate, sales_receipt, sales_wire as wire
import sales_reconcile

ROOT=Path(__file__).resolve().parent
ANS={'sent':'已发送，等待送达回执。','delivered':'已送达。','read':'已读。'}
def require(value):
    if not value: raise ValueError('无法确认本次交办。')

def new_id():return secrets.token_hex(16)
def month():return dt.datetime.now(dt.timezone.utc).strftime('%Y%m')
def route():
    try:
        c=http.client.HTTPConnection('127.0.0.1',28779,timeout=1.5)
        try:
            c.request('GET','/state')
            s=json.loads(c.getresponse().read(8192))
        finally:c.close()
        b=json.loads((ROOT/'.实时桥回执.json').read_bytes())
        return bool(s['configured'] and s['route'] and not s['error'] and b['ok']
                    and b['last']['ok'] and 0<=time.time()-b['beat']/1000<35)
    except Exception:return False

def verified(key):
    cfg=vault.load_config()
    expected=(ROOT/'销售助手/var/pilot/expected-waba').read_text().strip()
    identity=account.verify(key,expected,wire.OWN)
    require(identity==(cfg['waba_id'],cfg['phone_number_id']))
    url=live.SITE+'/hooks/ycloud/'+vault.load_route()['hook']
    eid=cfg['endpoint_id']
    account._match(account._request(key,'GET','/v2/webhookEndpoints/'+eid),url,eid,'active')
    return identity

def context(item):
    snap=crm.snapshot()
    links,_=wa._links(snap['rows'])
    row=aq._client(mobile._rows(snap,item['key']),item['key'])
    peer=row['phone']
    require(links.get(peer)==item['key'] and peer!=wire.OWN and not wa.is_test_number(peer)
            and handoff.qualified_at(row) and not row.get('lookupOnly') and row.get('firstInquiryStatus')!='excluded')
    aq._reply_guard(row,item.get('reviewOnce') is True)
    with closing(crm.readonly()) as db:
        saved=json.loads(db.execute('SELECT payload FROM aq_jobs WHERE id=?',(item['id'],)).fetchone()[0])
        require(saved.get('_binding')==aq._binding(row,item['id']) and saved.get('_dialog')==aq._dialog_revision(row))
    return row,peer,sales_language.detect(row)

def window(row,now):
    # Use the beginning of the recorded minute, with a safety margin for the POST.
    latest=max(m['at'] for m in row['dialog'] if m.get('side')=='in' and m.get('original') and m.get('at')
               and not any(k in m.get('kind','') for k in ('摘要','备注','待补录')))
    if latest!=row.get('lastIn'):return False
    at=dt.datetime.strptime(latest,'%Y-%m-%dT%H:%M').replace(tzinfo=crm.NZ)
    return 0<=now-at.timestamp()<86340

def fresh(item):
    t=dt.datetime.fromisoformat(item['created'])
    return t.tzinfo is not None and 0<=time.time()-t.timestamp()<60

def todo():
    if not crm.DB.exists(): return []
    with closing(crm.readonly()) as db:
        if not db.execute("select 1 from sqlite_master where name='aq_jobs'").fetchone():return []
        return [(aq._item(r),json.loads(r[0])['_direct']) for r in db.execute(
            aq.SELECT+"WHERE j.mode='reply' AND e.state='queued' ORDER BY j.rowid")
            if json.loads(r[0]).get('_direct')]

class Service:
    def __init__(self,root=ROOT):
        self.root=root
        self.guard=threading.RLock()
        self.epoch=new_id()
        self.limit=0
        self.token=None
        self.period=''
        self.identity=None
        self.last=''
        self.waiting=sales_reconcile.restore()
        self.notice='尚未授权。新提交的文字只生成译文，不会自动发出。'
    def status(self):
        with self.guard:
            if self.token and month()!=self.period: self.disable()
            return dict(ready=route(),enabled=bool(self.token and self.limit),remaining=self.limit,notice=self.notice)
    def beat(self):
        with self.guard:
            if self.token and (month()!=self.period or self.limit<=0):
                self.disable()
                self.notice='额度用完或已跨月。请重新核对免费额度。'
            mode='on' if self.token and route() else 'draft'
            if mode!=self.last:self.last=mode;self.epoch=new_id()
            sales_gate.write(self.root,mode,self.epoch)
    def activate(self,key,limit):
        try:
            require(route() and type(limit)==int and 1<=limit<=1000)
            who=verified(key)
            with self.guard:
                require(not self.token and route())
                self.identity=who
                self.limit=limit
                self.period=month()
                self.epoch=new_id()
                self.token=key
                self.notice='已核实业务号。仅处理开启后重新同步并由团队新提交的文字或语音转文字。'
                self.beat()
        except Exception:
            self.disable()
            self.notice='业务号、通知或通道未核验通过。未启用直发。请检查密钥及收件状态。'
    def disable(self):
        with self.guard:
            self.token=None
            self.identity=None
            self.limit=0
            self.epoch=new_id()
            self.notice='直发已关闭。之后提交的文字只生成译文。'
            self.last='draft'
            sales_gate.write(self.root,'draft',self.epoch)
    def enabled(self,phase):
        return bool(self.token and self.period==month() and self.limit>0 and phase==['on',self.epoch]
            and sales_gate.read(self.root)==('on',self.epoch) and route())
    def handle(self,item,phase):
        job=item['id']
        if item.get('mode')!='reply' or item.get('state')!='queued':return
        # Claim is transactional. A second process, cancellation or changed binding cannot win again.
        taken=aq.claim(job)
        if not taken.get('ok') or taken['item']['state']!='claimed':return
        def held(why,words=''):
            aq.finish(job,'needs_info',answer=why,foreign=words)
        attempted=False
        words=''
        try:
            if not fresh(item):return held('交办超过一分钟，未补发。请核对最新消息。')
            if item.get('mediaIds'):return held('附件未发出。请检查视频和照片里的车牌，暂时用 WhatsApp Business 发送。')
            row,peer,lang=context(item)
            words=sales_language.translate(item['text'],lang)
            require(words and not aq._instruction_issue(item['text'],'none') and
                not aq._preview_issue(item,row,dict(foreign=words,attachment='none')))
            if not self.enabled(phase) or not window(row,time.time()):
                return held('译文已备好，未自动发送。请核对后复制到 WhatsApp Business。',words)
            epoch=phase[1]
            check=aq._acquire(job,check_only=True,reviewed=True,literal_epoch=epoch,
                              preview=dict(attachment='none',foreign=words))
            if not check.get('ok'):
                if check['item']['state']=='claimed':held('发信前核对未通过，未发送。')
                return
            def before():
                with self.guard:
                    if not self.enabled(phase) or not fresh(item):return False
                    cur,other,language=context(item)
                    if other!=peer or language!=lang or not window(cur,time.time()):return False
                    with closing(crm.readonly()) as db:
                        current=aq._read(db,job)
                        if current['state']!='claimed' or current['text']!=item['text']:return False
                        mark=db.execute('SELECT digest FROM aq_previews WHERE job=?',(job,)).fetchone()
                        if not mark or mark[0]!=crm.signature([item['key'],item['text'],words]):return False
                    if not self.enabled(phase) or not fresh(item):return False
                    self.limit-=1
                    return True
            with self.guard:
                require(self.enabled(phase))
                cred=self.token
                waba,line=self.identity
            stamp=int(time.time())
            attempted=True
            result=wire.send(cred,peer,words,check=before,waba_id=waba,phone_number_id=line)
            self.received(item,peer,words,result,waba,line,stamp)
        except wire.Blocked:
            held('发送条件发生变化，消息未发出。')
        except Exception as e:
            if attempted:
                aq.finish(job,'uncertain',answer='发送结果待核，请查看 WhatsApp，勿重复发送。',foreign=words)
                if isinstance(e,wire.Uncertain) and e.provider:
                    self.track(item,peer,words,e.provider,e.mid,waba,line,stamp)
            else:
                held('未发送。语言、直译或客户信息没核准，请核对原话。')
    def track(self,item,peer,words,provider,mid,waba,line,stamp):
        job=item['id']
        self.waiting[job]=(item,peer,words,provider,mid,waba,line,stamp)
        try:sales_reconcile.remember(job,peer,provider,mid,waba,line,stamp)
        except Exception:self.notice='回执跟踪仅本次有效，重启后请核对原对话，勿重复发送。'
    def received(self,item,peer,words,result,waba,line,stamp):
        state=sales_receipt.archive_sent(item,peer,words,result,waba,line,stamp,self.root)
        if state=='failed':
            aq.finish(item['id'],'uncertain',answer='平台通知发送失败，请核对 WhatsApp，禁止重复发送。',foreign=words)
            self.track(item,peer,words,result['provider'],result['mid'],waba,line,stamp)
            return
        require(state in ANS)
        aq.finish(item['id'],state,answer=ANS[state],foreign=words)
        if state!='read':
            self.track(item,peer,words,result['provider'],result['mid'],waba,line,stamp)
    def reconcile(self):
        for job,v in list(self.waiting.items()):
            item,peer,words,provider,mid,waba,line,stamp=v
            try:
                age=time.time()-stamp
                with closing(crm.readonly()) as db:state=aq._read(db,job)['state']
                if state not in ('uncertain','sent','delivered') or age>86400:
                    self.waiting.pop(job,None);continue
                step=sales_receipt.status(mid,peer,self.root) if mid else ''
                if step=='failed':
                    if state=='sent':sales_reconcile.failed(job,mid,peer,self.root)
                    continue
                if step not in ANS:
                    if not self.token or self.identity!=(waba,line) or state!='uncertain' or age>90:continue
                    actual=wire.lookup(self.token,provider,peer,waba_id=waba,phone_number_id=line,mid=mid or None,kind='text')
                    step=actual['state'];mid=actual['mid']
                if state=='uncertain' or aq.RECEIPTS.index(state)<aq.RECEIPTS.index(step):
                    self.received(item,peer,words,dict(mid=mid,state=step,provider=provider),waba,line,stamp)
            except Exception:pass    # Never retry a send.
    def run(self):
        last=0
        while True:
            try:
                for item,phase in todo():self.handle(item,phase)
                if time.monotonic()-last>=6:
                    self.reconcile()
                    last=time.monotonic()
            except Exception:
                self.notice='有交办需核对，请查看交办记录，勿重复提交。'
            time.sleep(.7)
    def refresh(self):
        while True:
            try:self.beat()
            except Exception:pass
            time.sleep(4)

if __name__=='__main__':
    os.umask(0o077)
    os.environ['ZCZ_LOCAL_MADLAD']='1'
    lock=(ROOT/'.直发进程锁').open('a')
    fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
    control=Service()
    with sales_panel.Panel(control) as server:
        control.beat()
        for func in (control.refresh,control.run):threading.Thread(target=func,daemon=True).start()
        server.serve_forever()
