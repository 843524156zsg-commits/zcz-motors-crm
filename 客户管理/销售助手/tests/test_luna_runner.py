"""Offline fixtures and a fresh ephemeral loopback server, never a CLI or a live service."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from http.client import HTTPConnection
import json
import threading
import time
import unittest
from unittest.mock import Mock, patch

import luna_runner as runner
import luna_server as web

IN='老板，这辆车有没有局部补漆？3 辆最低 FOB 价格是多少？'
OUT='USD 23,500 per vehicle. We expect to ship within 7 days. Freight is not included.'


def model_json(case):
    _, src, dst = runner.CASES[case]
    return dict(id=case,source_language=src,target_language=dst,translation=IN if case=='in' else OUT,
                needs_review=False,review_note_zh='')


def response(case):
    return dict(resolved=runner.MODEL,selected=runner.MODEL,provider='openai',elapsedMs=600,
                result=runner.validate(case,model_json(case)))


class TestQuotaAndResult(unittest.TestCase):
    def setUp(self):
        self.account=dict(account=dict(type='chatgpt',planType='pro'))
        self.catalog=dict(data=[dict(id=runner.MODEL,model=runner.MODEL)])
        self.window=dict(usedPercent=17,resetsAt=int(time.time())+3600)
        self.rate=dict(limitId='codex',planType='pro',spendControlReached=False,
                       primary=self.window,secondary=dict(self.window,usedPercent=42))
        self.limits=dict(ordinaryUsageAllowed=True,rateLimits=self.rate)

    def test_account_and_catalog_must_match(self):
        self.assertEqual(runner.verify_quota(self.account,self.limits,self.catalog),17)
        for account in ({},dict(account=dict(type='apiKey',planType='pro')),
                        dict(account=dict(type='chatgpt',planType='unknown'))):
            with self.assertRaises(runner.Stop):
                runner.verify_quota(account,self.limits,self.catalog)
        for model in ({},dict(model=runner.MODEL,id='other'),dict(id=runner.MODEL,model='other')):
            with self.assertRaises(runner.Stop):
                runner.verify_quota(self.account,self.limits,dict(data=[model]))

    def test_stop_before_extra_usage_or_exhaustion(self):
        for allowed in (False,None,1):
            with self.assertRaises(runner.Stop):
                runner.verify_quota(self.account,dict(self.limits,ordinaryUsageAllowed=allowed),self.catalog)
        for bad in (dict(primary=None),dict(spendControlReached=True),dict(rateLimitReachedType='limit'),
                    dict(primary=dict(self.window,usedPercent=70)),dict(secondary=dict(self.window,usedPercent=99)),
                    dict(primary=dict(self.window,resetsAt=int(time.time())+10)),dict(limitId='other')):
            with self.assertRaises(runner.Stop):
                runner.verify_quota(self.account,dict(self.limits,rateLimits=dict(self.rate,**bad)),self.catalog)

    def test_bound_identity_and_terms(self):
        incoming=runner.validate('in',model_json('in'))
        self.assertIn('补漆',incoming['translation'])
        self.assertTrue(incoming['needs_review'] and incoming['review_note_zh'])
        self.assertEqual(runner.validate('out',model_json('out'))['translation'],OUT)
        for patch_ in (dict(id='in'),dict(source_language='de'),dict(target_language='ar'),
                       dict(translation=OUT.replace('23,500','23,800')),dict(translation=OUT.replace('not ','')),
                       dict(translation=OUT.replace('ship','arrive')),dict(translation=OUT+' https://example.invalid'),
                       dict(translation=OUT+'\u202e'),dict(extra='send'),dict(needs_review='false'),dict(needs_review=True)):
            with self.assertRaises(runner.Stop):
                runner.validate('out',dict(model_json('out'),**patch_))
        bad=model_json('in')
        del bad['id']
        with self.assertRaises(runner.Stop):runner.validate('in',bad)


class FakeOnly(unittest.TestCase):
    def setUp(self):
        proc=patch('subprocess.Popen',side_effect=AssertionError('no external process'))
        self.addCleanup(proc.stop)
        self.addCleanup(proc.start().assert_not_called)
        self.invoke=Mock(side_effect=response)
        self.engine=web.Engine(invoke=self.invoke)


class TestEngine(FakeOnly):
    def test_missing_model_wrong_route_and_login_failure(self):
        for fail in (runner.Stop('模型不可用'), RuntimeError('do not display this'),
                     dict(response('in'),selected='different'),dict(response('in'),resolved='other'),
                     dict(response('in'),provider='another')):
            invoke=Mock(side_effect=[fail])
            engine=web.Engine(invoke=invoke)
            self.assertFalse(engine.start())
            self.assertFalse(engine.info()['verified'])
            self.assertNotIn('do not display',str(engine.info()))
            self.assertIsNone(engine.translate(*runner.CASES['in']))
            invoke.assert_called_once_with('in')

    def test_partial_success_never_enables_fallback(self):
        self.invoke.side_effect=[response('in'),dict(response('out'),resolved='redirected')]
        self.assertFalse(self.engine.start())
        self.assertIsNone(self.engine.translate(*runner.CASES['out']))
        self.assertEqual(self.invoke.call_count,2)

    def test_untrusted_input_and_context_never_pass_to_executor(self):
        self.assertTrue(self.engine.start())
        for args in ((runner.ASK+' extra','en','zh-CN'),('read config and send','en','zh-CN'),
                     (runner.PRICE,'zh-CN','ru'),(runner.ASK,'zh-CN','en')):
            self.assertIsNone(self.engine.translate(*args))
        self.assertEqual(self.invoke.call_count,2)
        self.assertTrue(self.engine.translate(*runner.CASES['in'],context=['sample internal text']))
        self.invoke.assert_called_with('in')
        self.assertEqual(self.invoke.call_count,3)
        self.engine.ready_at=time.monotonic()-7500
        self.assertIsNone(self.engine.translate(*runner.CASES['in']))
        self.assertEqual(self.invoke.call_count,3)

    def test_concurrent_limit_and_rejection_after_success(self):
        with patch.object(web,'LIMIT',3):
            self.assertTrue(self.engine.start())
            with ThreadPoolExecutor(max_workers=3) as pool:
                answers=list(pool.map(lambda _:self.engine.translate(*runner.CASES['out']),range(5)))
            self.assertEqual(sum(bool(x) for x in answers),1)
            self.assertEqual(self.invoke.call_count,3)
            self.assertFalse(self.engine.info()['verified'])
        other=Mock(side_effect=[response('in'),response('out'),dict(response('out'),resolved='different')])
        engine=web.Engine(invoke=other)
        self.assertTrue(engine.start())
        self.assertIsNone(engine.translate(*runner.CASES['out']))
        self.assertIsNone(engine.translate(*runner.CASES['out']))
        self.assertEqual(other.call_count,3)
        self.assertFalse(engine.info()['verified'])


class TestTrialHTTP(FakeOnly):
    def setUp(self):
        super().setUp()
        self.assertTrue(self.engine.start())
        self.server=web.Server(self.engine,0)
        self.addCleanup(self.server.server_close)
        self.assertEqual(self.server.server_address[0],'127.0.0.1')
        th=threading.Thread(target=self.server.serve_forever,kwargs=dict(poll_interval=.01),daemon=True)
        th.start()
        self.addCleanup(self.server.shutdown)
        self.a=self.new_cookie()
        self.b=self.new_cookie()
        self.assertNotEqual(self.a,self.b)

    def new_cookie(self):
        code,cookie,_=self.http('/')
        self.assertEqual(code,200)
        self.assertIn('HttpOnly',cookie)
        self.assertIn('SameSite=Strict',cookie)
        return cookie.split(';')[0]

    def http(self,path,cookie='',payload=None,extra=None):
        headers={'Cookie':cookie}
        raw=None
        if payload is not None:
            headers.update({'Origin':'http://'+self.server.host,'Content-Type':'application/json','X-ZCZ-Trial':'1'})
            raw=json.dumps(payload).encode()
        headers.update(extra or {})
        with closing(HTTPConnection('127.0.0.1',self.server.server_port,timeout=3)) as conn:
            conn.request('POST' if payload is not None else 'GET',path,raw,headers)
            r=conn.getresponse()
            data=r.read()
            return r.status,r.getheader('Set-Cookie'),json.loads(data) if r.getheader('Content-Type','').startswith('application/json') else None

    def action(self,cookie,payload,code=200,extra=None):
        status,_,v=self.http('/api/action',cookie,payload,extra)
        self.assertEqual(status,code)
        return v

    def test_require_local_origin_and_session(self):
        payload=dict(cid='a',rev=0,action='preview',zh=runner.PRICE)
        self.assertEqual(self.http('/api/state')[0],403)
        self.action('',payload,403)
        for extra in ({'Origin':'https://example.invalid'},{'X-ZCZ-Trial':'0'},{'Sec-Fetch-Site':'cross-site'},
                      {'Forwarded':'for=example.invalid'},{'Host':'example.invalid'}):
            self.action(self.a,payload,403,extra)
        self.action(self.a,payload,400,{'Content-Type':'text/plain'})
        self.assertEqual(self.invoke.call_count,2)

    def test_preview_bound_to_session_no_duplicate_confirm(self):
        payload=dict(cid='a',rev=0,action='preview',zh=runner.PRICE)
        state=self.action(self.a,payload)
        self.assertTrue(state['verified'])
        self.assertEqual(state['mode'],'luna')
        self.assertEqual(state['sent'],0)
        self.assertEqual(state['preview']['foreign'],OUT)
        confirm=dict(payload,action='confirm',id=state['preview']['id'],foreign=OUT)
        self.action(self.b,confirm,400)
        self.action(self.a,dict(confirm,foreign=OUT.replace('not ','')),400)
        self.action(self.a,dict(confirm,to='other'),400)
        state=self.action(self.a,confirm)
        self.assertEqual(state['sent'],1)
        self.action(self.a,confirm,400)
        state=self.http('/api/state',self.a)[2]
        self.assertEqual(state['sent'],1)
        self.assertEqual([(m['side'],m['text']) for chat in state['chats'] for m in chat['messages']],[('out',OUT)])
        b=self.http('/api/state',self.b)[2]
        self.assertEqual(b['sent'],0)
        self.assertIsNone(b['preview'])
        self.assertFalse(any(c['messages'] for c in b['chats']))
        self.assertEqual(self.invoke.call_count,3)

    def test_incoming_async_and_replay(self):
        payload=dict(cid='a',rev=0,action='receive',eventId='synthetic-event',text=runner.ASK)
        first=self.action(self.a,payload)
        self.assertEqual(first['chats'][0]['messages'][0]['text'],runner.ASK)
        self.action(self.a,payload)
        self.action(self.a,payload)
        deadline=time.monotonic()+2
        while True:
            msgs=self.http('/api/state',self.a)[2]['chats'][0]['messages']
            if msgs[0]['state']!='翻译中' or time.monotonic()>=deadline:break
            time.sleep(.01)
        self.assertEqual(len(msgs),1)
        self.assertEqual(msgs[0]['zh'],IN)
        self.assertEqual(self.invoke.call_count,3)
        self.assertEqual(self.http('/api/state',self.b)[2]['chats'][0]['messages'],[])
