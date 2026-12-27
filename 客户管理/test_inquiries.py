"""用合成会话和临时库验证等级、日期及兼容性。"""
import unittest
import json
import crm
import mobile_actions
import test_crm
from inquiries import _grade, _inquiry


class Inquiries(unittest.TestCase):
    def test_timezone_and_earliest(self):
        row = dict(key='93-1234', latest='2026-12-25T16:40')
        def line(when, **kw):
            return dict(dict(at=when,side='in',original='How much?',zh='多少钱？',kind='对照译文'),**kw)
        lines = [line('2026-12-22T12:00Z'), line('2026-12-20T11:17:13+00:00'),
                 line('2026-12-19T02:00',side='note'), line('2026-12-19T12:00',kind='自动问候'),
                 line('2026-12-25T23:59',side='out',state='已读'),line('bad time')]
        self.assertEqual(_inquiry(row,lines,'2026-12-25')[0],'2026-12-21')
        # 已见更早的活动，次日复联不能算新增。
        self.assertEqual(_inquiry(row,lines,'2026-12-25','2026-12-19')[2],'unknown')
        self.assertEqual(_inquiry(row,lines+[line('2026-12-18',side='out',state='已送达')],'2026-12-25')[0],'')
        self.assertEqual(_inquiry(row,lines+[line('2026-12-18',side='out',state='待发')],'2026-12-25')[0],'2026-12-21')

    def test_only_business(self):
        row=dict(key='93-1234',latest='2026-12-25',history='12/24 18:20 已读。12/25 再询。')
        for text in ('好的','您好！','网页提示在手机查看','系统通知','谢谢'):
            self.assertEqual(_inquiry(row,[dict(side='in',zh=text,at='2026-12-25')],'2026-12-25',legacy=True)[2],'unknown')
        self.assertEqual(_inquiry(dict(row,guard='求职'),[],'2026-12-25')[2],'excluded')
        self.assertEqual(_inquiry(dict(row,history='12/21 10:09 询价格。12/25 复联'),[],
                                   '2026-12-25',legacy=True)[0],'2026-12-21')
        self.assertEqual(_inquiry(dict(row,history='2027-02-29 首询'),[],'2027-03-01')[0],'')
        self.assertEqual(_inquiry(dict(row,history='12/23 00:03 广告问候'),[],'2026-12-25',legacy=True)[0],'')
        self.assertEqual(_inquiry(dict(row,history='12/21 询价格'),[],'2027-12-22')[0],'')

    def test_four_grades_no_release(self):
        row=dict(key='93-1234',category='hold',guard='暂停',firstInquiryStatus='dated')
        for text,grade in [('找长期供应商','A'),('柴油四驱 10 座','B'),('想了解车辆','C')]:
            self.assertEqual(_grade(row,{},[text])[0],grade)
        self.assertEqual(_grade(dict(row,category='stop'),{},['柴油四驱 10 座'])[0],'D')
        self.assertEqual(row['guard'],'暂停')


class CRMFields(unittest.TestCase):
    setUp=test_crm.CRMTest.setUp
    row=test_crm.CRMTest.row

    def test_desktop_mobile_and_overrides(self):
        crm.save(dict(self.new,priority='D'))
        crm.save(dict(self.new,key='992-1234B',phone='',priority='B'))
        self.index['992-1234']=dict(crm.plan.row('992-1234'),block='暂停',latest='2026-12-25T01:00')
        crm.transcript(dict(key='992-1234',original='Dealer',zh='车行批量采购',kind='对照译文',side='in',at='2026-12-21T10:00'))
        for rows in [crm.snapshot()['rows'],crm.full_snapshot()['rows'],mobile_actions._rows(crm.snapshot())]:
            one,two=rows
            self.assertEqual((one['firstInquiry'],one['priority'],one['guard']),('2026-12-21','D','暂停'))
            self.assertEqual((two['firstInquiry'],two['priority']),('','B'))
        crm.save(dict(self.row(),priority='A'))
        self.assertEqual(self.row()['priority'],'A')
        with self.assertRaises(ValueError):
            crm.save(dict(self.row(),priority='E'))

    def test_auto_grade_stays_dynamic(self):
        self.index['992-1234']=crm.plan.row('992-1234')
        crm.save(dict(self.row(),need='先看详情',note='仅补充说明'))
        self.assertFalse(self.row()['edits'][0]['manualPriority'])
        folder=self.root/'资料'
        folder.mkdir()
        (folder/'逐句对照.json').write_text(json.dumps({'992-1234':[dict(at='2026-12-25T02:00',side='in',
             kind='对照译文',original='Dealer',zh='批量采购')]}))
        self.assertEqual(self.row()['priority'],'A')

class MixedMessages(unittest.TestCase):
    def test_thanks_with_real_question(self):
        def day(t):
            return _inquiry(dict(key='976-1234'),[dict(side='in',zh=t,at='2026-12-26T12:00')],'2026-12-26')[0]
        self.assertEqual(day('谢谢您。'),'')
        self.assertEqual(day('谢谢，另外想问一下四驱车多少钱？'),'2026-12-26')
        self.assertEqual(day('不需要了。'),'')
        self.assertEqual(day('不需要皮卡，请问有四驱越野车吗？'),'2026-12-26')

    def test_negated_high_priority_facts(self):
        r=dict(key='976-1234',firstInquiryStatus='dated',category='waiting')
        for t in ('我不是经销商。','不考虑批量采购，只买一辆。','尚未付款。','不打算批发'):
            self.assertNotEqual(_grade(r,{},[t])[0],'A')
        self.assertEqual(_grade(r,{},['不是车行，但打算批量采购。'])[0],'A')
