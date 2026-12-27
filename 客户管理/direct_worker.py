"""代回队列的候选处理器。无入口、后台任务、默认联网或自动启用。

exclusive() 必须代表已与值班协调、仍然持有的独占租约。未移交时不读库。
verified_info(item) 只由可信后台核对原会话、个人授权及免费窗口，字段见 _inspect。
translate(zh, language) 只返回本次原话的已核实直译，有歧义须抛错。
dispatch(job,peer,session,latest_id,parts) 必须在写出前再次比对会话与授权，
按 parts 顺序用 nonce 单次提交，禁止重试。仅返回逐份核实的外发证据，见 _receipt。
notify_sync() 刷新档案、上传并回读后须返回 True 或 {"ok": True}。失败只重试同步，不能发消息。
"""
from contextlib import closing
from copy import deepcopy
from hashlib import sha256
import json
import re
import threading
import time


_OWN = '+642100006501'
_PEOPLE = ('Derek','Henry','Frank')
_STATES = ('sent','delivered','read')
_ANSWERS = {'sent':'已发送，送达待确认。','delivered':'已送达。','read':'已读。',
            'uncertain':'发送结果尚未核实，请逐项核对原会话，勿重发。',
            'needs_info':'尚未发送。原会话、译文或附件需核对，请转人工处理。'}
_LEASE = threading.Lock()


def _require(ok):
    if not ok:
        raise ValueError('需要人工核对')


def _parts(job,foreign,assets):
    if not assets:
        return (dict(nonce=job+'.1',kind='text',text=foreign,mime='',data=None),)
    return tuple(dict(nonce=job+'.'+str(i+1),kind=mime.split('/')[0],mime=mime,
                      data=data,text=foreign if i==0 else '')
                 for i,(mime,data) in enumerate(assets))


def _receipt(receipt,job,peer,session,nonces):
    _require(type(receipt) is dict and receipt.get('verified') is True and
             (receipt.get('job'),receipt.get('peer'),receipt.get('session'))==(job,peer,session))
    records=receipt.get('receipts')
    _require(isinstance(records,(list,tuple)) and len(records)==len(nonces))
    mids=set()
    states=[]
    for expected,item in zip(nonces,records):
        mid=item.get('mid')
        _require(item.get('nonce')==expected and item.get('state') in _STATES
                 and type(mid) is str and re.fullmatch(r'wamid\.[!-~]{1,1018}',mid) and mid not in mids)
        mids.add(mid)
        states.append(item['state'])
    return min(states,key=_STATES.index)


def _assets(item,saved,info):
    """检查人工确认过的最终副本与原交办的有序绑定。原件绝不交给发送端。"""
    ids=item.get('mediaIds',[])
    reviews=info.get('media',[])
    _require(type(reviews) is list and len(reviews)==len(ids))
    if not ids:
        return (),dict(attachment='none')
    import reply_media
    originals=reply_media.collect(item['key'],ids,saved['_channel'])
    _require(originals==saved['_attachments'] and len(originals)==len(ids))
    hashes={m['sha256'] for m in originals}
    result=[]
    attachment='unpriced'
    plate='absent'
    for uid,src,review in zip(ids,originals,reviews):
        _require(review['job']==item['id'] and review['id']==uid==src['id']
                 and review['sourceSha256']==src['sha256'] and review['reviewedBy'] in _PEOPLE
                 and review['plateCheck'] in ('masked','absent') and review['metadataRemoved'] is True
                 and review['attachment'] in ('quote','unpriced'))
        mime,data=review['mime'],review['data']
        _require(mime in ('image/jpeg','image/png','video/mp4') and type(data) is bytes
                 and mime.split('/')[0]==src['mime'].split('/')[0] and reply_media.valid_header(mime,data))
        video=mime=='video/mp4'
        _require(12<=len(data)<=(16_000_000 if video else 5_000_000))
        if video:
            _require(review['allFramesReviewed'] is True and review['coverReviewed'] is True)
        digest=sha256(data).hexdigest()
        _require(digest==review['sha256'] and digest not in hashes)
        hashes.add(digest)
        if review['attachment']=='quote':
            attachment='quote'
        if review['plateCheck']=='masked':
            plate='masked'
        result.append((mime,data))
    return tuple(result),dict(attachment=attachment,plateCheck=plate)


class Worker:
    def __init__(self,verified_info,translate,dispatch,notify_sync,*,exclusive=None,clock=time.time):
        self.verified_info=verified_info
        self.translate=translate
        self.dispatch=dispatch
        self.notify_sync=notify_sync
        self.exclusive=exclusive or (lambda:False)
        self.clock=clock
        self.sync_due=False

    def _sync(self):
        self.sync_due=True
        try:
            result=self.notify_sync()
            if result is True or (isinstance(result,dict) and result.get('ok') is True):
                self.sync_due=False
        except Exception:
            pass

    def _inspect(self,aq,item):
        _require(item.get('mode')=='reply' and item.get('firstAdVerified') is True and
                 item.get('firstAdModel') and self.exclusive() is True)
        info=self.verified_info(deepcopy(item))
        _require(info['job']==item['id'] and info['key']==item['key'] and info['revision']==item['revision']
                 and info['firstAdModel']==item['firstAdModel'] and info['own']==_OWN
                 and info['operator'] in _PEOPLE and info['protected'] is False)
        _require(all(info.get(k) is True for k in ('authorized','identityVerified','conversationVerified',
                     'firstAdVerified','boundariesVerified','free')))
        peer,lang,session,latest=(info[k] for k in ('peer','language','session','latestId'))
        _require(type(peer) is str and re.fullmatch(r'\+[1-9][0-9]{6,14}',peer) and peer!=_OWN
                 and aq.crm.normalize_phone(item['key'],peer)==peer)
        _require(type(lang) is str and re.fullmatch('[a-z]{2,3}(?:-[a-zA-Z]{2,8})?',lang)
                 and lang not in ('und','mul','zxx'))
        _require(all(type(x) is str and x.strip() and len(x)<=1024 for x in (session,latest)))
        now=self.clock()
        stamp,inbound=info['checkedAt'],info['lastInboundAt']
        _require(type(stamp) in (int,float) and type(inbound) in (int,float)
                 and 0<=now-stamp<=15 and 0<=now-inbound<86400 and inbound<=stamp)
        with closing(aq.crm.readonly()) as conn:
            saved=json.loads(conn.execute('SELECT payload FROM aq_jobs WHERE id=?',(item['id'],)).fetchone()[0])
        _require(all(saved.get(k)==item.get(k) for k in ('id','key','mode','text','revision','ver','mediaIds')))
        # 只校验尾号无法防止同区号、同尾号串客。还须匹配交办当时的号码和广告绑定。
        row=dict(key=item['key'],phone=peer,waLinked=True)
        _require(aq._binding(row,item['id'])==saved['_binding'])
        assets,preview=_assets(item,saved,info)
        return (peer,lang,session,latest,info['operator'],inbound,assets,preview),stamp

    def _handle(self,aq,item):
        job=item['id']
        try:
            identity,_=self._inspect(aq,item)
            peer,lang,session,latest,operator,inbound,assets,preview=identity
            text=item['text']
            foreign=self.translate(text,lang) if text else ''
            _require(type(foreign) is str and foreign==foreign.strip() and bool(foreign)==bool(text)
                     and len(foreign)<=(1024 if assets else 4096) and '\0' not in foreign)
            if text:
                _require(not aq._translation_issue(text,foreign))
                if lang.split('-')[0]!='zh':
                    _require(not re.search(r'[\u3400-\u9fff]',foreign))
            if preview['attachment']!='quote':
                _require(not aq._instruction_issue(text,preview['attachment']))
            _require(self.exclusive() is True)
        except Exception:
            return 'manual'
        try:
            taken=aq.claim(job)
        except Exception:
            # 另一轮已认领或手机撤回。此轮没有所有权，不写任何结束事件。
            return 'busy'
        if not taken.get('ok') or taken.get('item',{}).get('state')!='claimed':
            self._sync()
            return 'manual'
        attempted=False
        try:
            claimed=taken['item']
            _require(claimed['id']==job and claimed['key']==item['key'] and claimed['text']==text)
            if assets:
                import reply_media
                reviewed=reply_media.originals(job)
                _require(reviewed['customer']==item['key'] and len(reviewed['originals'])==len(assets))
            current,checked=self._inspect(aq,claimed)
            _require(current==identity)
            passed=aq.check(job,reviewed=True,preview=dict(preview,foreign=foreign))
            if passed.get('item',{}).get('state')=='needs_info':
                self._sync()
                return 'needs_info'
            _require(passed.get('ok') is True and passed['item']['state']=='claimed')
            parts=_parts(job,foreign,assets)
            nonces=tuple(p['nonce'] for p in parts)
            now=self.clock()
            _require(self.exclusive() is True and 0<=now-checked<=15 and 0<=now-inbound<86400)
            attempted=True
            receipt=self.dispatch(job=job,peer=peer,session=session,latest_id=latest,parts=parts)
            state=_receipt(receipt,job,peer,session,nonces)
        except Exception:
            state='uncertain' if attempted else 'needs_info'
        try:
            result=aq.finish(job,state,answer=_ANSWERS[state],foreign=foreign if attempted else '')
            _require(result.get('ok') is True and result['item']['id']==job and
                     result['item']['key']==item['key'] and result['item']['state']==state)
        except Exception:
            # 已认领的任务维持冻结。登记、同步失败均不得重新提交客户消息。
            state='frozen'
        self._sync()
        return state

    def tick(self):
        """一次最多处理一个待办。没有独占交接时不打开 CRM。只返回无内容的状态。"""
        if not _LEASE.acquire(blocking=False):
            return 'busy'
        try:
            if self.exclusive() is not True:
                return 'disabled'
            if self.sync_due:
                self._sync()
                if self.sync_due:
                    return 'sync_pending'
            import assistant_queue as aq
            todo=aq.pending()
            blocked={j['key'] for j in todo['blocked'] if j['mode']=='reply'}
            status='idle'
            for item in todo['items']:
                if item['mode']!='reply' or item['state']!='queued' or item['key'] in blocked:
                    continue
                status=self._handle(aq,item)
                if status!='manual' or self.sync_due:
                    break
            return status
        except Exception:
            return 'manual'
        finally:
            _LEASE.release()

    def run(self,stop,wake=None):
        while not stop.is_set():
            if wake is not None:
                wake.clear()
            self.tick()
            (wake if wake is not None else stop).wait(2)
