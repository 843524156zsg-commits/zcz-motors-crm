import unittest
import datetime as dt
from 同步快查 import detect, brief, start_window
class WindowTests(unittest.TestCase):
 def test_minute_never_waits_or_advances_the_clock(self):
    base=dt.datetime.fromisoformat('2026-12-25T23:55:00+13:00')
    for second in (0,59,60,121,181,222,282,299,300):
        now=base+dt.timedelta(seconds=second,microseconds=999999)
        minute=now.replace(second=0,microsecond=0)
        for done in (False,True):
            actual,slot,recorded=start_window(lambda:now,self.fail,lambda key:done and key==minute)
            self.assertEqual((actual,slot,recorded),(now,minute,done))
 def test_last_minute_does_not_hide_a_new_check(self):
    t=dt.datetime.fromisoformat('2026-12-25T21:24:42+13:00')
    actual,slot,recorded=start_window(lambda:t,self.fail,lambda key:key.minute==20)
    self.assertFalse(recorded)
    self.assertEqual(slot,t.replace(second=0))
class DiffTests(unittest.TestCase):
 def test_brief_only_one_verified_key(self):
    first=dict(key='93-4321',phone='+00065434321',dialog=['private'],priority='A')
    other=dict(first,key='93-4321B',priority='B',model='车型 +000 6543 4321',lastAt='2026-12-25T20:30')
    rows=[first,other]
    info=brief(rows,other['key'])
    self.assertEqual(info,dict(key='93-4321B',priority='B',model='车型 [号码]',lastAt='2026-12-25T20:30'))
    for key in ('4321','93-4321A','+00065434321'):
        with self.assertRaises(ValueError):brief(rows,key)
    with self.assertRaises(ValueError):brief([first,first],first['key'])
 def test_reconcile(self):
    t='2026-12-25T20:30'
    item=['+00012341234',t,'已发送','Hi!']
    row=dict(waLinked=True,key='test',phone=item[0],dialog=[dict(at=t,side='out',state=item[2],original=item[3],zh='你好',kind='对照译文')])
    def check(rows,items):return detect(rows,items,t)['需处理']
    self.assertFalse(check([row],[item]))
    self.assertTrue(check([row,row],[item]))
    for i,v in enumerate(['1234','2026-12-26T20:30','已送达','Hi?']):
        changed=item[:];changed[i]=v
        self.assertTrue(check([row],[changed]))
    self.assertTrue(check([row],[item[:2]+['in','Hi!']]))
