"""One browser session of the fictional sales trial. No database, send transport or credentials."""
from collections import deque
from copy import deepcopy
import re
import secrets
import threading
import time

import trial_terms

_LANGS = ('en', 'es', 'ar', 'mn', 'ru', 'tg', 'fa', 'ps')
_FIELDS = {'receive': {'text','eventId'}, 'retry': {'id'}, 'switch': {'to'},
           'settings': {'enabled','mode'}, 'language': {'target'}, 'verify': set(), 'retest':set(),
           'preview': {'zh'}, 'check': {'id','zh','foreign'}, 'confirm': {'id','zh','foreign'}}
_STALE = '会话、语言或设置已变更，请刷新并重新预览。'
_UNAVAILABLE = '当前翻译暂不可用，请保留原稿并核对翻译设置。'


def _need(ok, reason=_STALE):
    if not ok:
        raise ValueError(reason)


def _text(x, limit=800):
    _need(type(x) is str and x.strip() and len(x) <= limit and
          not re.search(r'[\x00-\x08\x0b-\x1f\ud800-\udfff]', x.replace('\r','')),
          '请核对文字长度和内容。')
    return x


def _uid():
    return secrets.token_hex(16)


def _issues(zh, foreign, target, original, review):
    issues = list(trial_terms.check(zh, foreign, target))
    if review:
        issues.append('译文尚需人工核对，请修改中文后重新预览。')
    # A field check cannot establish equivalent meaning. Permit only layout edits.
    if ' '.join(foreign.split()) != ' '.join(original.split()):
        issues.append('正文实质修改未获核实，请恢复译文或改中文后重新预览。')
    return issues


class Trial:
    def __init__(self, engine):
        self.engine = engine
        self.lock = threading.RLock()
        self.serial = threading.Lock()
        self.chats = {i:dict(id=i,name='虚构买家 '+i.upper(),language='en',rev=0,messages=[])
                      for i in ('a','b')}
        self.cid = 'a'
        self.enabled = True
        self.mode = 'luna' if self._info()['verified'] else 'demo'
        self.sent = self.epoch = self.request = 0
        self.events, self.queue = {}, deque()
        self.active = False
        self.retesting = False
        self._clear()

    def _info(self):
        d = dict(model='GPT-6 Luna', modelId='gpt-6-luna', verified=False,
                 detail='模型状态暂不可用。', usage='用量与费用未知。')
        try:
            x = self.engine.info()
            if x.get('modelId') == d['modelId'] and x.get('model') == d['model']:
                d['verified'] = x.get('verified') is True
                for key in ('detail','usage'):
                    if isinstance(x.get(key),str):
                        d[key] = x[key]
        except Exception:
            pass
        return d

    def state(self):
        with self.lock:
            return deepcopy(dict(ok=True,user='Frank',enabled=self.enabled,mode=self.mode,
                                 cid=self.cid,chats=list(self.chats.values()),sent=self.sent,
                                 preview=self.preview,**self._info()))

    def _ready(self):
        return self.enabled and not self.retesting and (self.mode=='demo' or self._info()['verified'])

    def _clear(self):
        self.request += 1
        self.preview = None
        self.original = ''
        self.review = False

    def _cancel(self):
        self.epoch += 1
        self.queue.clear()
        for chat in self.chats.values():
            chat['rev'] += 1
            for m in chat['messages']:
                if m['state']=='翻译中':
                    m.update(state='保留原文',note='处理条件已变化，按需重试。')
        self._clear()

    def close(self):
        with self.lock:
            self.enabled = False
            self._cancel()

    def _context(self, chat, before=None):
        ctx = []
        for m in chat['messages']:
            if m is before:
                break
            raw = m['text'] if m['side']=='in' else m['zh']
            pair = (chat['language'],'zh-CN') if m['side']=='in' else ('zh-CN',chat['language'])
            if trial_terms.demo(raw,*pair):
                ctx.append(raw)
        return tuple(ctx[-6:])

    def _translate(self, epoch, text, source, target, context):
        try:
            with self.serial:
                with self.lock:
                    if self.epoch!=epoch or not self._ready():
                        return None
                    mode = self.mode
                if mode=='demo':
                    result = trial_terms.demo(text,source,target,context)
                else:
                    # The fixture list restricts model input. A failed call never substitutes its fixture.
                    if not trial_terms.demo(text,source,target):
                        return None
                    result = self.engine.translate(text,source,target,context=context)
                if (not isinstance(result,dict) or type(result.get('needs_review')) is not bool or
                    not isinstance(result.get('review_note_zh'),str)):
                    return None
                return (_text(result['translation'],2000),result['needs_review'],result['review_note_zh'][:300])
        except Exception:
            return None

    def _enqueue(self, chat, msg):
        if not self._ready():
            msg.update(state='保留原文',note='翻译关闭或模型尚未通过验证。')
            return
        if not any(ch.isalpha() for ch in msg['text']):
            msg.update(state='保留原文',note='仅数字、表情或符号，无需翻译。')
            return
        msg.update(state='翻译中',note='',zh='',elapsedMs=0)
        self.queue.append((self.epoch,msg,chat['language'],self._context(chat,msg),time.monotonic()))
        if not self.active:
            self.active = True
            threading.Thread(target=self._drain,daemon=True).start()

    def _drain(self):
        while True:
            with self.lock:
                if not self.queue:
                    self.active=False
                    return
                epoch,msg,lang,ctx,start = self.queue.popleft()
            result = self._translate(epoch,msg['text'],lang,'zh-CN',ctx)
            with self.lock:
                if epoch!=self.epoch or msg['state']!='翻译中':
                    continue
                msg['elapsedMs'] = round((time.monotonic()-start)*1000)
                if not result or not self._ready():
                    msg.update(state='暂不可用',note='未取得可靠译文，已保留原文。')
                else:
                    zh,review,note=result
                    msg.update(zh=zh,note=note,state='需确认' if review else '已翻译')

    def act(self, payload):
        _need(type(payload) is dict)
        p=payload.copy()
        op=p.get('action')
        _need(type(op) is str and op in _FIELDS and set(p)==_FIELDS[op]|{'cid','rev','action'},
              '操作内容不完整或包含未授权字段。')
        if op=='retest':
            with self.lock:
                _need(p['cid']==self.cid and type(p['rev']) is int and p['rev']==self.chats[self.cid]['rev'])
                _need(self.enabled and self.mode=='luna' and not self.retesting, '请先开启指定模型试用。')
                self._cancel()
                self.retesting=True
            try:
                self.engine.start()
            finally:
                with self.lock:
                    self.retesting=False
            return self.state()
        with self.lock:
            chat=self.chats[self.cid]
            _need(p['cid']==self.cid and type(p['rev']) is int)
            if op=='receive':
                eid=p['eventId']
                _need(type(eid) is str and re.fullmatch(r'[a-zA-Z0-9_.:-]{1,128}',eid),'请核对模拟事件编号。')
                raw=_text(p['text'])
                if eid in self.events:
                    _need(self.events[eid]==(self.cid,raw),'重复事件的会话或内容不符。')
                    return self.state()
            _need(p['rev']==chat['rev'])
            if op in ('settings','language','switch','verify'):
                if op=='switch':
                    _need(p['to'] in ('a','b'))
                    self.cid=p['to']
                if op=='settings':
                    _need(type(p['enabled']) is bool and p['mode'] in ('luna','demo'))
                    self.enabled,self.mode=p['enabled'],p['mode']
                if op=='language':
                    _need(p['target'] in _LANGS,'请选择支持的目标语言。')
                    chat['language']=p['target']
                self._cancel()
                return self.state()
            if op=='receive':
                _need(len(chat['messages'])<200,'本轮演练已满，请重新开启试用。')
                msg=dict(id=_uid(),side='in',text=raw,zh='',note='',state='保留原文',elapsedMs=0)
                self.events[eid]=(self.cid,raw)
                chat['messages'].append(msg)
                chat['rev']+=1
                self._clear()
                self._enqueue(chat,msg)
                return self.state()
            _need(self._ready(),_UNAVAILABLE)
            if op=='retry':
                msg=next((x for x in chat['messages'] if x['id']==p['id']),None)
                _need(msg and msg['side']=='in' and msg['state'] in ('保留原文','暂不可用','需确认'),
                      '该消息无需重试或已切换会话。')
                self._clear()
                self._enqueue(chat,msg)
                return self.state()
            zh=_text(p['zh'])
            lang=chat['language']
            if op in ('check','confirm'):
                t=self.preview
                _need(t and p['id']==t['id'] and zh==t['zh'])
                foreign=_text(p['foreign'],2000)
                issues=_issues(zh,foreign,lang,self.original,self.review)
                if op=='check':
                    t.update(foreign=foreign,issues=issues)
                    return self.state()
                _need(not issues and not t['issues'] and foreign==t['foreign'],'修改后需重新核对，请勿重复提交。')
                _need(len(chat['messages'])<200,'本轮演练已满，请重新开启试用。')
                chat['messages'].append(dict(id=_uid(),side='out',state='模拟已发',text=foreign,zh=zh,note='',elapsedMs=0))
                self.sent+=1
                chat['rev']+=1
                self._clear()
                return self.state()
            self._clear()
            seq,epoch,ctx = self.request,self.epoch,self._context(chat)
        result=self._translate(epoch,zh,'zh-CN',lang,ctx)
        with self.lock:
            _need(seq==self.request and epoch==self.epoch and chat['rev']==p['rev'])
            _need(result and self._ready(),'没有可用译文。演示只支持已收录的样例，请保留原稿。')
            self.original,self.review,note=result
            issues=_issues(zh,self.original,lang,self.original,self.review)
            self.preview=dict(id=_uid(),zh=zh,foreign=self.original,issues=issues,note=note)
            return self.state()
