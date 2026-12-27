"""合成资料验证，不向真实队列提交，也不更改在用档案。"""
import json
import unittest
from unittest.mock import patch

import archive
import assistant_queue as aq
import crm
import first_ad
import test_crm


class FirstContactTest(unittest.TestCase):
    def setUp(self):
        test_crm.CRMTest.setUp(self)
        for patcher in [patch.dict(first_ad.VERIFIED,{'976-6110':'极氪 9X Ultra 55 kWh','93-6146':'豪沃 HOWO 6×4','93-0832':'豪沃 HOWO 6×4','992-6114':'中兴1949'}),patch.dict(first_ad.EVIDENCE,{'93-6146':'演示广告，喀布尔'})]:
            patcher.start()
            self.addCleanup(patcher.stop)
    log = test_crm.CRMTest.log
    row = test_crm.CRMTest.row

    def test_combined_log_uses_individual_times_even_without_index(self):
        self.log('07','19:41+13:00','已送达',True,True,'客户有问题，已经解答')
        path=self.root/'日志'/'20261225'/'20261225T0107Z.json'
        entry=json.loads(path.read_text())
        msg=dict(key='992-1234',at='2026-12-25T06:37Z',side='in',original='Where?',zh='哪里？')
        entry['events'][0]['dialog']=[
            dict(msg,at='2026-12-25T19:41+13:00',side='out',state='已发送',original='Here',zh='这里'),
            msg,dict(msg,at='2026-12-25T19:30'),
            dict(msg,key='93-1234',at='2026-12-25T19:49'),
            dict(msg,at='2026-12-25T19:48',side='out',state='待发')]
        path.write_text(json.dumps(entry))
        row=self.row()
        self.assertEqual((row['lastIn'],row['lastOut'],row['receipt']),
                         ('2026-12-25T19:37','2026-12-25T19:41','已送达'))

    def test_known_incoming_not_erased_when_later_confirmed_summary_lacks_time(self):
        self.log('07','19:37','客户来信',incoming=True)
        self.log('08','19:41','已发送',sent=True,incoming=True)
        self.assertEqual(self.row()['lastIn'],'2026-12-25T19:37')

    def test_ad_is_independent_of_interest_and_exact_key_required(self):
        self.assertEqual(first_ad.fields('976-6110')['firstAdModel'],'极氪 9X Ultra 55 kWh')
        self.assertEqual(first_ad.fields('93-6146')['firstAdModel'],'豪沃 HOWO 6×4')
        self.assertIn('喀布尔', first_ad.fields('93-6146')['firstAdSource'])
        self.assertTrue(all(first_ad.fields(k)['firstAdVerified'] for k in first_ad.VERIFIED))
        for k in ('992-0832','992-0832B','93-0832A','976-6143','992-6114A'):
            self.assertEqual(first_ad.fields(k)['firstAdModel'],'待核')
            self.assertFalse(first_ad.fields(k)['firstAdVerified'])
        self.assertEqual(first_ad.fields('93-0832')['firstAdModel'],'豪沃 HOWO 6×4')
        crm.save(dict(self.new,model='江淮 JAC T9'))
        with patch.object(archive.history_sources,'collect',return_value={}):
            r=crm.full_snapshot()['rows'][0]
            self.assertEqual(r['firstAdModel'],'待核')
            with patch.dict(first_ad.VERIFIED,{'992-1234':'中兴1986'}):
                updated=crm.full_snapshot()['rows'][0]
                self.assertEqual(updated['firstAdModel'],'中兴1986')
                self.assertEqual(updated['model'],'江淮 JAC T9')
                self.assertEqual(updated['revision'],r['revision'])
                job=aq.submit(dict(key=r['key'],mode='ask',nonce='test',text='请核实',
                                   revision=r['revision'],ver=r['ver']))['item']
                self.assertEqual(job['model'],'中兴1986')
                self.assertEqual(aq.pending()['items'][0]['firstAdModel'],'中兴1986')
        self.assertEqual(aq.pending()['items'][0]['model'],'待核')

    def test_complaint_one_time_review_matches_first_ad_and_asked_city(self):
        key='93-6146'
        self.index[key]=dict(crm.plan.row(key),block='暂停',state='i',source='核实',
                             latest='2026-12-24T06:26+13:00')
        crm.bind_phone(dict(key=key,phone='+93000006146',previous=''))
        crm.save(dict(self.row(key),model='豪沃',category='reply',owner='Frank',
                      need='演示订单核对一台货车运抵喀布尔的总金额',next='模拟投诉，待销售核对'))
        row=self.row(key)
        self.assertEqual(row['lastIn'],'2026-12-24T06:26')
        req=dict(key=key,mode='reply',text='豪沃 HOWO 演示报价含车价，到喀布尔每台 25,000–27,000 美元，清关另付。',
                 nonce='complaint',ver=row['ver'],revision=row['revision'])
        with self.assertRaisesRegex(ValueError,'不能代回'):
            aq.submit(req)
        with self.assertRaisesRegex(ValueError,'目的地'):
            aq.submit(dict(req,reviewOnce=True,text='到赫拉特 2.5w送到门口'))
        item=aq.submit(dict(req,reviewOnce=True))['item']
        self.assertEqual(item['model'],'豪沃 HOWO 6×4')
        self.assertTrue(aq.claim(item['id'])['ok'])
        held=aq.check(item['id'],reviewed=True,preview=dict(foreign='25,000–27,000 USD',attachment='none'))
        self.assertFalse(held['ok'])
        # 原文有豪沃、目的地及费用范围，不能只译一个金额。补齐译文即可，不退回审批。
        self.assertEqual(held['item']['state'],'claimed')
        self.assertNotIn('Frank',held['error'])
        reviewed=aq.check(item['id'],reviewed=True,preview=dict(
            foreign='قیمت هر عراده هوو HOWO با تحویل در کابل 25,000–27,000 دالر امریکایی است و هزینه ترخیص گمرکی جداگانه پرداخت می‌شود.',attachment='none'))
        self.assertTrue(reviewed['ok'], reviewed.get('error'))
        self.assertEqual(self.row(key),row)

    def test_old_job_does_not_promote_later_interest(self):
        item=aq._item([json.dumps(dict(key='992-6114',model='Korando Sports')),
                       'queued','','',''])
        self.assertEqual(item['model'],'中兴1949')
        self.assertTrue(item['firstAdVerified'])
