"""模拟三人队列和首接，绝不发送、触碰正式锁或修改客户。"""
import unittest, datetime, json,io
from unittest.mock import patch
from contextlib import redirect_stdout
import crm, mobile_actions, sales, assistant_queue as aq, last_turn, 首接
from 首接话术 import TEMPLATES,compose
from test_first_contact import sample
import test_crm

class Sales(unittest.TestCase):
    def test_markets(self):
        for owner,models in {'Frank':['二手 JAC T9','丰田 bZ3','2020 RAV4','坦克 700','TANK 400','RX 450h','极氪 9X','找车服务','二手五菱'],
                'Derek':['2018 HOWO 6×4','二手豪沃','卡车','奔驰 Actros 牵引车头','Shacman','重卡'],
                'Henry':['中兴 1949 柴油四驱','五菱扬光 440 EV','ZX AUTO 1986','江铃 E-Fushun','新车 RAV4','福顺'],
                '':['未确认车型','系统通知']}.items():
            for model in models:
                for code in ('976','93','992'):
                    with self.subTest(model=model,code=code):
                        self.assertEqual(sales.route(dict(code=code,model=model)),owner)
        self.assertEqual(sales.route(dict(model='江淮 JAC T9',firstAdVerified=True,firstAdModel='中兴1986')),'Frank')
        self.assertEqual(sales.route(dict(model='未确认车型',dialog=[dict(side='in',zh='想买豪沃')])),'Derek')

    def test_single_turn_then_human(self):
        r=sample()
        with patch.object(首接,'DB',crm.DATA/'test-never-created.tmp'),patch.object(crm,'now',lambda:datetime.datetime(2026,12,27,16,23,tzinfo=crm.NZ)):
            def refresh():
                last_turn.annotate([r])
                return sales.annotate(r)['salesStage']
            self.assertEqual(refresh(),'待首接')
            r['dialog'].append(dict(at='2026-12-27T16:12',side='out',original='AI response',zh='回复',kind='对照译文',state='已送达'))
            self.assertEqual(refresh(),'等客户')
            r['dialog'].append(dict(at='2026-12-27T16:13',side='in',original='9',zh='9座',kind='对照译文'))
            self.assertEqual(refresh(),'待人工回复')
            self.assertTrue(r['handoff'])
            self.assertFalse(首接.eligible(r))
            r.update(guard='停联')
            self.assertEqual(refresh(),'已停联')
            self.assertFalse(r['handoff'])
            r.update(guard='',locked='明确暂停')
            self.assertEqual(refresh(),'暂停')
            self.assertFalse(r['handoff'])
            self.assertEqual(sales.missing(r['dialog']),0)
            r['dialog'][-1]['zh']=''
            self.assertEqual(sales.missing(r['dialog']),1)

    def test_translation(self):
        self.assertTrue(aq._translation_issue('需要14座吗？','Танд 18 суудал хэрэгтэй юу?'))
        self.assertTrue(aq._translation_issue('还有现车。','Still available. Interested?'))
        self.assertTrue(aq._translation_issue('我们有货','I am the AI assistant. We have it.'))
        self.assertFalse(aq._translation_issue('需要14座吗？','Танд 14 суудал хэрэгтэй юу?'))
        self.assertFalse(aq._translation_issue('需要14座吗？','۱۴ چوکی نیاز دارید؟'))

    def test_closing(self):
        for language,(opener,ending,ready) in TEMPLATES.items():
            text=compose(language,'Original?')
            self.assertTrue(text.startswith(opener) and text.endswith(ending) and text.count(ending)==1)
            self.assertTrue(compose(language,'Received.',True).endswith(ready))
            with self.assertRaises(ValueError):compose(language,'Original?',True)
            with self.assertRaises(ValueError):compose(language,'USD 12345')
        self.assertIn('销售同事',compose('zh','您看中的车型和预算是多少？').splitlines()[-1])
        with self.assertRaises(ValueError):compose('xx','hello')
        with patch.object(首接,'_live',return_value=sample()),patch.object(首接,'reserve') as lock,redirect_stdout(io.StringIO()) as output,patch('sys.argv',['首接.py','reserve','992-0001B','--verified','--owner','Henry']):
            self.assertEqual(首接.main(),1)
            lock.assert_not_called()
            self.assertFalse(json.loads(output.getvalue())['reserved'])

class Assignment(unittest.TestCase):
    def setUp(self):
        test_crm.CRMTest.setUp(self)
        crm.save(dict(self.new,model='二手 HOWO 6×4'))
    def test_ordinary_save_and_explicit_transfer(self):
        row=lambda:crm.full_snapshot(True)['rows'][0]
        r=row()
        self.assertEqual(r['salesOwner'],'Derek')
        crm.save(dict(r,note='已核'))
        self.assertEqual(row()['salesOwner'],'Derek')
        crm.save(dict(row(),owner='Henry',transferSales=True))
        self.assertEqual(row()['salesOwner'],'Henry')
        crm.save(dict(row(),note='第二条'))
        self.assertEqual(row()['salesOwner'],'Henry')
        self.assertEqual(mobile_actions._rows(crm.snapshot())[0]['salesOwner'],'Henry')
        with self.assertRaises(ValueError):crm.save(dict(row(),transferSales='true'))
        self.assertIn('transferSales',mobile_actions._SAVE)
