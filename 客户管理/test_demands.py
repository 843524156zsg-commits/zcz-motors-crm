"""需求归类和跨端一致性。只用虚构消息与临时库。"""
import unittest
import crm
import demands
import mobile_actions
import test_crm


def msg(text, minute=1, **kw):
    value = dict(zh=text, side='in', at=f'2026-12-25T12:{minute:02d}', kind='对照译文')
    return dict(value, **kw)


def kinds(row, lines):
    return {d['kind'] for d in demands._signals(row,lines)}


class Classification(unittest.TestCase):
    def test_generic_and_outgoing(self):
        lines = [msg('您好！我想从中国找车，想看看符合预算的车型。'),msg('一台豪沃含运到喀布尔多少钱？'),
                 msg('我想买一辆',side='out'),msg('订购十辆',side='note'),msg('我想买一辆',kind='预填问句译文'),
                 msg('自动回复，想找皮卡'),msg('谢谢。'),msg('不需要行李空间。'),
                 msg('您好！坦克400 到乌兰巴托一共多少钱？'),msg('暂不采购'),msg('只是问问')]
        self.assertEqual(kinds(dict(next='我买一辆',history='客户需要三台',dealStage='已报价'),lines),set())

    def test_split_specs_and_additional_vehicle(self):
        lines = [msg('想找2.0排量的RAV4。'),msg('有2020年的吗？',2),msg('四驱。',3),
                 msg('四驱。',4),msg('另外还想看一辆坦途，必须带天窗。',5), msg('收到。',6)]
        items = demands._signals({},lines)
        self.assertEqual(kinds({},lines),{'source','extra'})
        self.assertEqual(items[0]['at'],'2026-12-25T12:05')
        self.assertEqual(sum(x['text']=='四驱。' for x in items),1)
        self.assertTrue(any('2.0' in d['text'] for d in items))
        self.assertTrue(any('2020' in d['text'] for d in items))
        self.assertTrue(any('天窗' in d['text'] and d['kind']=='extra' for d in items))

    def test_no_deal_creation_or_permission_change(self):
        row = dict(key='992-1234B',category='manual',guard='人工',revision='r',priority='A',dealStage='已报价')
        lines=[msg('先要一辆。如果车好用再订10辆。'),msg('希望有后排通道和行李箱。',2)]
        other=dict(row,key='992-1234')
        before=row.copy()
        demands.annotate([row,other],{row['key']:lines})
        self.assertEqual(other['demands'],[])
        evidence=row.pop('demands')
        self.assertEqual(row,before)
        self.assertEqual({d['kind'] for d in evidence},{'order','extra'})
        self.assertIn('如果',evidence[-1]['text'])
        self.assertEqual(kinds(dict(row,category='stop'),lines),set())
        self.assertEqual(kinds(dict(row,category='done'),lines),set())

    def test_timestamp_and_tag_lifetime(self):
        t='车行，订单需求 额外需求、找车需求'
        row=dict(tags=t,need='手工需求',edits=[dict(saved='2026-12-24T23:00:05Z',tags=t)])
        initial=demands._signals(row,[])
        self.assertEqual({d['kind'] for d in initial},{'order','extra','source'})
        self.assertEqual(initial[0]['at'],'2026-12-25T12:00')
        row['tags']+=',需求已处理'
        for stamp in ('12:10','12:30'):
            row['edits'].insert(0,dict(saved='2026-12-25T'+stamp,tags=row['tags']))
        old = [msg('想找四驱车'),msg('我想买两辆',2,at=''),msg('加装天窗',10),msg('谢谢',14)]
        self.assertEqual(kinds(row,old),set())
        self.assertEqual(kinds(row,old+[msg('需要拖车钩',18)]),{'extra'})

    def test_hold_and_withdrawal(self):
        r=dict(category='hold',guard='暂停')
        lines=[msg('如果我们买两辆，每辆要多少钱？'),msg('我现在不买了。',5)]
        self.assertEqual(kinds(r,lines[:1]),{'order'})
        self.assertEqual(kinds(r,lines),set())
        self.assertEqual(kinds(r,lines+[msg('想找一辆车，柴油四驱',8)]),{'source'})

    def test_language_and_unknown_time(self):
        self.assertEqual(kinds({},[msg('',original='I want to buy two vehicles')]),{'order'})
        self.assertEqual(demands._signals({},[msg('需要配件',at='2026-12-25')])[0]['at'],'')
        self.assertEqual(kinds({},[msg('三万元人民币，四驱。')]),{'source'})
        self.assertEqual(kinds({},[msg('有七座三菱欧蓝德插混吗？')]),{'source'})


class DesktopAndTeam(unittest.TestCase):
    setUp = test_crm.CRMTest.setUp
    row = test_crm.CRMTest.row

    def test_shared_snapshot_and_no_order_side_effects(self):
        crm.save(dict(self.new,need='手填需求',tags='订单需求',qty=''))
        crm.save(dict(self.new,key='992-1234B',phone='',tags='',qty=''))
        crm.transcript(dict(key='992-1234',original='Need a sunroof',**msg('需要天窗。')))
        def verify(expected):
            views=[crm.snapshot()['rows'],crm.full_snapshot()['rows'],mobile_actions._rows(crm.snapshot())]
            for rows in views:
                self.assertEqual(rows[0]['demands'],views[0][0]['demands'])
                self.assertEqual({d['kind'] for d in rows[0]['demands']},expected)
                self.assertEqual(rows[1]['demands'],[])
                self.assertEqual(rows[0]['dealStage'],'找车')
        verify({'extra','order'})
        crm.save(dict(self.row(),tags='订单需求,需求已处理'))
        verify(set())
        crm.save(dict(self.row(),tags='订单需求'))
        verify({'extra','order'})

class WorkList(unittest.TestCase):
    def pick(self,lines,**kw):
        r=dict(key='976-0001',category='waiting',owner='值班',next='等客户',priority='B')
        r.update(kw)
        s={r['key']:lines}
        demands.annotate([r],s)
        demands.priorities([r],s)
        return r

    def test_fresh_request_overrides_waiting_label_only(self):
        r=self.pick([msg('我想买一辆'),msg('5个人，5个行李箱',2)])
        self.assertEqual((r['demandAction'],r['category'],r['next']),('待回客户','waiting','等客户'))
        self.assertNotEqual(r['demandNext'],r['next'])
        self.assertEqual(self.pick([msg('我想买一辆'),msg('谢谢。',2)])['demandAction'],'')
        self.assertEqual(self.pick([msg('我想买一辆'),msg('回复',2,side='out',original='Sent',state='已发送')])['demandAction'],'')

    def test_guards_have_precedence(self):
        lines=[msg('先要两台。')]
        for extra in (dict(guard='暂停'),dict(guard='表内暂停'),dict(locked='明确暂停'),
                      dict(pendingReceipt=True),dict(guard='重号待核'),dict(guard='停联'),
                      dict(category='done'),dict(category='stop'),dict(category='manual',owner='Frank',next='等反馈')):
            self.assertFalse(self.pick(lines,**extra)['demandAction'])
        r=self.pick(lines,category='manual',guard='人工',owner='Frank',next='备样车平面图')
        self.assertEqual((r['demandAction'], r['guard']),('Frank处理','人工'))

    def test_internal_tasks_and_real_protection(self):
        lines=[msg('我想买两台。'),msg('收到',2,side='out',state='已送达',original='ok')]
        for cat,expected in [('supply','待补资料'),('progress','待推进'),('reply','')]:
            self.assertEqual(self.pick(lines,category=cat,guard='待核')['demandAction'],expected)
        r=self.pick([msg('我想要小巴能承受2.5吨载荷。')],category='hold',kind='新来信待复判')
        self.assertEqual(r['demandAction'],'核对来信')

    def test_ack_not_new_request(self):
        lines=[msg('请用 Excel 提供产品目录、价格和起订量。'),msg('您好！已收到您的信息，我们团队会尽快回复。（蒙、英、中三语同义。）',2)]
        r=self.pick(lines,category='progress',owner='Frank',next='整理报价')
        self.assertEqual(r['demandAction'],'Frank处理')
        self.assertEqual(r['demands'][0]['kind'],'extra')
        self.assertFalse(self.pick(lines)['demandAction'])
        self.assertEqual(self.pick(lines+[msg('还需要技术参数',3)])['demandAction'],'待回客户')

    def test_evidence_and_negatives(self):
        self.assertEqual(kinds({},[msg('2024 至 2025 年，4,000 至 40,000 公里，多少钱？')]),{'source'})
        self.assertEqual(kinds({},[msg('最多890公斤。'),msg('货厢盖很重要。')]),{'extra'})
        self.assertEqual(kinds({},[msg('不用给我发技术参数。'),msg('不要天窗'),msg('我方提供技术参数')]),set())
        self.assertEqual(kinds({},[msg('豪沃单价多少钱？'),msg('收到。')]),set())
        self.assertEqual(kinds({},[msg('取消订单。',3),msg('我需要一辆车',1)]),set())
        self.assertEqual(kinds({},[msg('我需要一辆车',1),msg('目前不下单。',2)]),set())
        self.assertEqual(kinds({},[msg('我想买一辆',1),msg('取消订单',2),msg('帮我找越野车',3)]),{'source'})
