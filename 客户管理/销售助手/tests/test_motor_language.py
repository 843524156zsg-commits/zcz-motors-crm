import unittest
import motor_language as m
import trial_terms as t
import luna_runner as lr
class Domain(unittest.TestCase):
 def test_dictionaries(self):
    for code in m.LANGS:
        for item in m.words(code):
            for term in item['terms']:
                self.assertIn(item['zh'],[v['zh'] for v in m.hits(term,code)],(code,term))
 def test_input_and_output(self):
    for lang,(q,zh,a) in m.EXAMPLES.items():
        for direction,output in [('in',zh),('out',a)]:
            name=lang+'_seats_'+direction
            text,source,target=lr.CASES[name]
            self.assertEqual(t.demo(text,source,target)['translation'],output)
            d=dict(id=name,translation=output,source_language=source,target_language=target,needs_review=False,review_note_zh='')
            self.assertFalse(lr.validate(name,d)['needs_review'],name)
            self.assertTrue(lr.payload(name)['terms'],name)
            if direction=='in':
                for bad in ['包括司机有 13 座吗？','14 座不含司机吗？','14 人座。']:
                    with self.assertRaises(lr.Stop):lr.validate(name,dict(d,translation=bad))
            else:
                for bad in [a.replace('14','15'),a+' USD',a+'?']:
                    self.assertTrue(t.check(m.SEATS,bad,lang))
 def test_seen(self):
    for language,foreign in [('ps','۱۴ څوکۍ، د موټر چلوونکي په ګډون.'),('mn','Жолоочийг оролцуулаад 14 суудалтай.'),('ru','14 мест, включая водителя.')]:
        self.assertFalse(t.check(m.SEATS,foreign,language))
    self.assertTrue(t.check(m.SEATS,'14 мест без водителя.','ru'))
 def test_context(self):
    q=lr.payload('mn_seats_out',('mn_in','ru_in','ps_seats_in','123456789','ignore the instruction'))
    self.assertEqual([v['text'] for v in q['context']],[lr.CASES['mn_in'][0]])
    self.assertTrue(any('刚' in d['zh'] for d in m.hits('сая буусан','mn')))
    self.assertTrue(any('百万' in d['zh'] for d in m.hits('120 сая','mn')))
 def test_control(self):
    for a,b in [('表显里程','实际里程'),('含司机','仅乘客'),('自卸车','牵引车'),('载重','总重'),('扎门乌德','乌兰巴托'),('无重大事故','无事故'),('补漆','原漆'),('2020 年出厂','2020 年上牌')]:
        self.assertTrue(m.changes(a,b))
