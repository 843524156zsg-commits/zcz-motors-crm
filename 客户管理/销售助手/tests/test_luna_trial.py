"""Offline only. No account, application DB or live message access."""
import time
import unittest
from threading import Event,Thread
from concurrent.futures import ThreadPoolExecutor
from luna_trial import Trial
import trial_terms

ASK='Boss, any touch-up? 3 units, best FOB price?'
REPLY='每辆 23,500 美元，预计 7 天内发货，不含运费。'

class Fake:
    def __init__(self,valid=False):
        self.valid=valid
        self.calls=[]
        self.start,self.release=Event(),Event()
        self.release.set()
        self.fail=False
    def info(self):
        return dict(model='GPT-6 Luna',modelId='gpt-6-luna',verified=self.valid,detail='假执行器',usage='未知')
    def translate(self,text,source,target,context=()):
        self.calls.append((text,context))
        self.start.set()
        self.release.wait(2)
        if self.fail:raise TimeoutError('synthetic private text')
        return trial_terms.demo(text,source,target,context)


def current(s):
    return next(c for c in s['chats'] if c['id']==s['cid'])


class TestTrial(unittest.TestCase):
    def setUp(self):
        self.e=Fake()
        self.t=Trial(self.e)
        self.addCleanup(self.e.release.set)
    def post(self,action,**p):
        c=current(self.t.state())
        return self.t.act(dict(action=action,cid=c['id'],rev=c['rev'],**p))
    def settled(self,n):
        deadline=time.monotonic()+2
        while time.monotonic()<deadline:
            m=current(self.t.state())['messages']
            if len(m)==n and all(x['state']!='翻译中' for x in m):
                return m
            time.sleep(.005)
        self.fail('worker did not complete')
    def test_sequence_replay_and_confirmation(self):
        payload=dict(cid='a',rev=0,action='receive',eventId='e1',text=ASK)
        first=self.t.act(payload)
        self.assertEqual(current(first)['messages'][0]['state'],'翻译中')
        self.t.act(payload);self.t.act(payload)
        self.assertIn('补漆',self.settled(1)[0]['zh'])
        with self.assertRaises(ValueError):self.t.act(dict(payload,text=ASK+'x'))
        t=self.post('preview',zh=REPLY)['preview']
        self.assertEqual(self.t.state()['sent'],0)
        args=dict(id=t['id'],zh=REPLY,foreign=t['foreign'])
        with self.assertRaises(ValueError):self.post('confirm',**dict(args,zh=REPLY.replace('500','800')))
        for body in (t['foreign'].replace('500','800'),t['foreign'].replace('not ',''),t['foreign']+' We will pay you.'):
            self.assertTrue(self.post('check',**dict(args,foreign=body))['preview']['issues'])
            with self.assertRaises(ValueError):self.post('confirm',**dict(args,foreign=body))
        t=self.post('preview',zh=REPLY.replace('500','800'))['preview']
        self.assertNotIn('23,500',t['foreign'])
        with self.assertRaises(ValueError):self.post('confirm',**args)
        args=dict(id=t['id'],zh=t['zh'],foreign=t['foreign']+' ')
        with self.assertRaises(ValueError):self.post('confirm',**args)
        self.assertFalse(self.post('check',**args)['preview']['issues'])
        def send(_):
            try:return self.post('confirm',**args)['sent']
            except ValueError:return 0
        with ThreadPoolExecutor(max_workers=2) as pool:
            self.assertEqual(sorted(pool.map(send,[0,1])),[0,1])
        out=current(self.t.state())['messages'][-1]
        self.assertEqual((out['side'],out['text'],out['note']),('out',args['foreign'],''))
        self.assertFalse(self.e.calls)
    def test_pause_and_new_scope(self):
        args=dict(action='preview',zh=REPLY)
        p=self.post(**args)['preview']
        self.post('settings',enabled=False,mode='demo')
        self.post('receive',text=ASK,eventId='paused')
        self.post('settings',enabled=True,mode='demo')
        m=self.settled(1)[0]
        self.assertEqual(m['state'],'保留原文')
        self.assertIsNone(self.t.state()['preview'])
        self.post('retry',id=m['id'])
        self.assertIn('补漆',self.settled(1)[0]['zh'])
        self.post('switch',to='b')
        self.assertFalse(current(self.t.state())['messages'])
        with self.assertRaises(ValueError):self.post('confirm',id=p['id'],zh=REPLY,foreign=p['foreign'])
        self.post('language',target='es')
        self.post('receive',text='¿Son 18.500 USD por unidad o por las dos?',eventId='es')
        self.assertEqual(self.settled(1)[0]['state'],'需确认')
        with self.assertRaises(ValueError):self.post('receive',eventId='es2',text='ABC',user='Henry')
    def test_no_fallback_or_retries(self):
        self.post('settings',mode='luna',enabled=True)
        with self.assertRaises(ValueError):self.post('preview',zh=REPLY)
        self.assertFalse(self.e.calls)
        self.e.valid=True
        self.e.fail=True
        self.post('receive',eventId='first',text=ASK)
        self.assertEqual(self.settled(1)[0]['state'],'暂不可用')
        with self.assertRaises(ValueError):self.post('preview',zh=REPLY)
        self.assertEqual(len(self.e.calls),2)
        self.assertNotIn('synthetic private',repr(self.t.state()))
        self.assertIsNone(self.t.state()['preview'])
    def test_late_results_dropped(self):
        self.e.valid=True
        self.t=Trial(self.e)
        self.e.release.clear()
        self.post('receive',text=ASK,eventId='a')
        self.assertTrue(self.e.start.wait(1))
        self.post('switch',to='b')
        self.e.release.set()
        self.post('receive',text=ASK,eventId='b')
        self.assertIn('补漆',self.settled(1)[0]['zh'])
        self.assertEqual(self.e.calls[-1][1],())
        self.assertFalse(self.t.state()['chats'][0]['messages'][0]['zh'])
        self.e.release.clear()
        self.e.start.clear()
        with ThreadPoolExecutor(max_workers=1) as pool:
            task=pool.submit(self.post,'preview',zh=REPLY)
            self.assertTrue(self.e.start.wait(1))
            self.post('language',target='ar')
            self.e.release.set()
            with self.assertRaises(ValueError):task.result(timeout=2)
        self.assertIsNone(self.t.state()['preview'])
    def test_non_text_no_external_work_or_mutation(self):
        self.e.valid=True
        self.t=Trial(self.e)
        for i,text in enumerate(('🚛','8888','unrecognized confidential sample')):
            self.post('receive',text=text,eventId=str(i))
        records=self.settled(3)
        self.assertEqual([m['state'] for m in records],['保留原文','保留原文','暂不可用'])
        self.assertFalse(self.e.calls)
        records.clear()
        self.assertEqual(len(current(self.t.state())['messages']),3)
        self.t.close()
        self.assertFalse(self.t.state()['enabled'])
