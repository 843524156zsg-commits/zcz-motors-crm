"""Synthetic regression for the exact eight regional translations witnessed during setup."""
import unittest
from luna_runner import CASES, MODEL, validate
from luna_server import Engine
from luna_trial import Trial
from trial_terms import REGIONAL, BUDGET, check, demo

class LanguageTest(unittest.TestCase):
    def test_directions_and_review(self):
        outputs={'mn':('这辆车卖掉了吗？','Таны төсөв хэд вэ?'),
                 'tg':('这辆车现在还在吗？','Буҷети шумо чанд аст?'),
                 'ru':('这辆车还在售吗？','Каков ваш бюджет?'),
                 'fa':('这辆车还在吗？','بودجهٔ شما چقدر است؟')}
        for lang, pair in outputs.items():
            for suffix, text in zip(('_in','_out'),pair):
                name=lang+suffix
                _,src,dst=CASES[name]
                d=dict(id=name,source_language=src,target_language=dst,translation=text,
                       needs_review=False,review_note_zh='')
                self.assertEqual(validate(name,d)['translation'],text)
                self.assertFalse(validate(name,d)['needs_review'])
                self.assertTrue(demo(*CASES[name]))
            self.assertTrue(check(BUDGET,pair[1]+' USD 500',lang))
            self.assertTrue(check(BUDGET,'What is your budget?',lang))
            self.assertTrue(validate(name,dict(d,translation='What is your budget?'))['needs_review'])

    def test_language_change_and_recheck_require_fresh_preview(self):
        calls=[]
        def fake(name):
            calls.append(name)
            return dict(selected=MODEL,resolved=MODEL,provider='openai',elapsedMs=6,result=demo(*CASES[name]))
        e=Engine(invoke=fake)
        self.assertTrue(e.start())
        t=Trial(e)
        for lang in REGIONAL:
            cur=t.state()['chats'][0]['rev']
            t.act(dict(action='language',cid='a',rev=cur,target=lang))
            p=t.act(dict(action='preview',cid='a',rev=cur+1,zh=BUDGET))['preview']
            self.assertFalse(p['issues'])
            self.assertEqual(calls[-1],lang+'_out')
            t.act(dict(action='retest',cid='a',rev=cur+1))
            with self.assertRaises(ValueError):
                t.act(dict(action='confirm',cid='a',rev=cur+2,id=p['id'],zh=BUDGET,foreign=p['foreign']))
            self.assertEqual(t.state()['sent'],0)
        t.close()
