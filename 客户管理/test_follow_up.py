"""单次回访的离线验收。仅用虚构客户、临时数据库和模拟时钟，不读取业务档案。"""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
import datetime as dt
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import assistant_queue
import crm
import sales
import 首接
import 回访 as follow

KEY = '992-0001B'
OUT = '2026-12-28T16:39'
IN = '2026-12-27T16:15'


def sample():
    incoming = dict(key=KEY,side='in',kind='对照译文',at=IN,state='',
                    original='Сколько мест в Wuling?',zh='五菱有几个座位？')
    outgoing = dict(key=KEY,side='out',kind='对照译文',at=OUT,state='已送达',
                    original='В этой версии Wuling шесть мест с водителем.',
                    zh='这个版本的五菱含司机共六座。')
    return dict(key=KEY,phone='+992'+'000000001',waLinked=True,market='塔吉克',code='992',
                owner='Henry',salesOwner='Henry',salesCategory='新车',model='五菱',
                firstAdModel='五菱',firstAdVerified=True,firstInquiry=IN[:10],firstInquiryStatus='dated',
                category='waiting',salesStage='等客户',lastSide='out',lastCheck='out',
                lastAt=OUT,lastOut=OUT,lastIn=IN,latest=OUT,lastExcerpt=outgoing['zh'],
                locked='',guard='',lastProtected=False,pendingReceipt=False,receipt='已送达',
                need='想了解五菱座位数。',next='等待客户答复。',stage='已回复',acts=[],edits=[],
                dialog=[incoming,outgoing])


class TestFollowUp(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.now = dt.datetime(2026,12,29,16,40,tzinfo=crm.NZ)  # 杜尚别 08:40
        self.row = sample()
        self.items = [dict(key=KEY,mode='reply',state='delivered',
                           foreign=self.row['dialog'][-1]['original'],
                           text=self.row['dialog'][-1]['zh'],
                           created='2026-12-28T16:38:00+13:00',updated='2026-12-28T16:39:00+13:00')]
        for mod, attr, value in (
            (follow,'DB',self.folder/'follow.sqlite3'),
            (首接,'DB',self.folder/'first.sqlite3'),
            (crm,'DB',self.folder/'test-crm.sqlite3'),
            (crm,'now',lambda:self.now),
            (crm,'full_snapshot',lambda include_phone:dict(rows=[deepcopy(self.row)])),
            (assistant_queue,'agenda',lambda:dict(items=deepcopy(self.items))),
        ):
            stub = patch.object(mod,attr,value)
            stub.start()
            self.addCleanup(stub.stop)

    def due(self):
        return follow.due()['due']

    def reserve(self):
        return follow.reserve(KEY,verified=True)

    def assert_blocked(self):
        self.assertEqual(self.due(),[])
        with self.assertRaises(ValueError):
            self.reserve()

    def test_strictly_more_than_24_hours(self):
        self.now -= dt.timedelta(minutes=2)
        self.assert_blocked()                        # 23:59
        self.now += dt.timedelta(minutes=1)
        self.assert_blocked()                        # 恰满 24 小时
        self.now += dt.timedelta(minutes=1)
        candidates = self.due()
        self.assertEqual([(r['key'],r['at'],r['owner']) for r in candidates],[(KEY,OUT,'Henry')])
        self.assertNotIn(self.row['phone'],str(candidates))
        self.assertIs(self.reserve(),True)

    def test_window_uses_customer_time_across_nz_midnight(self):
        for instant, ok in (('2026-12-30T15:59',False),('2026-12-30T16:00',True),
                            ('2026-12-31T02:00',True),('2026-12-31T02:01',False)):
            with self.subTest(instant=instant):
                self.now = dt.datetime.fromisoformat(instant).replace(tzinfo=crm.NZ)
                if ok:
                    self.assertEqual([c['key'] for c in self.due()],[KEY])
                else:
                    self.assert_blocked()

    def test_opening_hour_in_mongolia_and_afghanistan(self):
        for code, country, number, opening in (
            ('976','蒙古','00000001','2026-12-30T13:00'),
            ('93','阿富汗','000000001','2026-12-30T16:30'),
        ):
            with self.subTest(country=country):
                key = code+'-0001B'
                self.row.update(code=code,key=key,market=country,phone='+'+code+number)
                self.items[0]['key'] = key
                for m in self.row['dialog']:
                    m['key'] = key
                self.now = dt.datetime.fromisoformat(opening).replace(tzinfo=crm.NZ)
                self.now -= dt.timedelta(minutes=1)
                self.assertEqual(self.due(),[])
                self.now += dt.timedelta(minutes=1)
                self.assertEqual([c['key'] for c in self.due()],[key])

    def test_verified_required_and_no_daily_retry(self):
        with self.assertRaises(ValueError):
            follow.reserve(KEY,verified=False)
        self.assertIs(self.reserve(),True)
        self.assert_blocked()
        self.now += dt.timedelta(days=3)
        self.assert_blocked()

    def test_silence_is_not_reset_by_a_new_outbound_alone(self):
        self.assertIs(self.reserve(),True)
        self.now += dt.timedelta(days=2)
        newer = dict(self.row['dialog'][-1],at='2026-12-29T16:45',
                     original='Да, с водителем.',zh='是的，含司机。')
        self.row['dialog'].append(newer)
        self.row.update(lastOut=newer['at'],lastAt=newer['at'],latest=newer['at'],
                        lastExcerpt=newer['zh'])
        self.items.append(dict(self.items[0],created='2026-12-29T16:44:00+13:00',
                               updated='2026-12-29T16:45:00+13:00',
                               foreign=newer['original'],text=newer['zh']))
        self.assert_blocked()

    def test_atomic_reservation(self):
        def attempt(_):
            try:
                return self.reserve()
            except ValueError:
                return False
        with ThreadPoolExecutor(max_workers=5) as pool:
            self.assertEqual(sum(pool.map(attempt,range(10))),1)
        self.assert_blocked()

    def test_manual_proof_for_matching_historical_message_only(self):
        self.items.clear()
        self.assert_blocked()
        with self.assertRaises(ValueError):
            follow.human(KEY,OUT,verified=False)
        with self.assertRaises(ValueError):
            follow.human(KEY,'2026-12-28T16:38',verified=True)
        self.assertIs(follow.human(KEY,OUT,verified=True),True)
        self.assertEqual([c['key'] for c in self.due()],[KEY])
        self.assertIs(self.reserve(),True)
        self.now += dt.timedelta(days=2)
        self.assert_blocked()

    def test_no_human_evidence_from_unrelated_text_or_other_client(self):
        for delta in (dict(key='992-0001A'),dict(mode='draft'),dict(state='uncertain'),
                      dict(created='2026-12-28T16:41:00+13:00'),
                      dict(foreign='Другое сообщение.')):
            with self.subTest(delta=delta),patch.dict(self.items[0],delta):
                self.assert_blocked()

    def test_manual_proof_is_bound_to_the_actual_message(self):
        self.items.clear()
        self.assertIs(follow.human(KEY,OUT,verified=True),True)
        self.assertTrue(self.due())
        with patch.dict(self.row['dialog'][-1],original='Изменённый текст.'):
            self.assert_blocked()
        with patch.dict(self.row,phone='+992'+'111110001'):
            self.assert_blocked()

    def test_sync_source_is_only_a_lead_for_manual_review(self):
        self.items.clear()
        self.row['dialog'][-1]['source'] = '全天同步'
        status = follow.due()
        self.assertEqual(status['due'],[])
        self.assertEqual([c['key'] for c in status['verifyHuman']],[KEY])
        with self.assertRaises(ValueError):
            self.reserve()
        self.assertIs(follow.human(KEY,OUT,verified=True),True)
        self.assertEqual([c['key'] for c in self.due()],[KEY])

    def test_duplicate_binding_or_pending_human_job_stops_reservation(self):
        other = dict(self.row,key='992-0001A')
        with patch.object(crm,'full_snapshot',return_value={'rows':[self.row,other]}):
            with self.assertRaises(ValueError):
                self.reserve()
        self.items.append(dict(self.items[0],state='queued'))
        self.assert_blocked()

    def test_auto_greeting_and_ai_opening_cannot_start_timer(self):
        self.items.clear()
        for zh, original in (
            ('您好！我是 ZCZ Motors 的 AI 助手，您想了解哪一款车？',
             'Я ИИ-помощник ZCZ Motors. Какая модель вас интересует?'),
            ('自动问候，感谢您的消息。','Спасибо за ваше сообщение.'),
        ):
            with self.subTest(zh=zh),patch.dict(self.row['dialog'][-1],zh=zh,original=original), \
                 patch.dict(self.row,lastExcerpt=zh):
                self.assert_blocked()
                with self.assertRaises(ValueError):
                    follow.human(KEY,OUT,verified=True)

    def test_protection_and_unfinished_work(self):
        for delta in (dict(category='supply'),dict(category='stop',guard='停联'),
                      dict(category='hold',guard='暂停'),dict(category='manual',locked='人工接手'),
                      dict(next='我方还欠同版的实拍。'),dict(guard='待核'),dict(need='客户已拒绝。'),
                      dict(next='明天给客户发实拍。'),dict(salesOwner=''),
                      dict(lastProtected=True),dict(lastSide='unknown',lastCheck='verify'),
                      dict(waLinked=False),dict(receipt='已发送',pendingReceipt=True)):
            with self.subTest(delta=delta),patch.dict(self.row,delta):
                self.assert_blocked()
        self.assertIs(self.reserve(),True)

    def reply(self,at,original,zh,check):
        self.row['dialog'].append(dict(key=KEY,at=at,side='in',kind='对照译文',
                                       original=original,zh=zh,state=''))
        self.row.update(lastIn=at,lastAt=at,latest=at,lastSide='in',lastCheck=check,lastExcerpt=zh)

    def test_only_a_real_answer_opens_the_next_round(self):
        self.reserve()
        self.now+=dt.timedelta(days=2)
        self.row['lastAt']=self.row['lastOut']='2026-12-29T16:42'
        self.row['dialog'][-1]['at']=self.row['lastOut']
        self.assert_blocked()
        self.reply('2026-12-29T16:45','Сколько мест?','几座？','reply')
        self.row['dialog'].append(dict(self.row['dialog'][1],at='2026-12-29T16:48',original='Шесть.',zh='六座。'))
        self.row.update(lastSide='out',lastCheck='out',lastAt='2026-12-29T16:48',lastOut='2026-12-29T16:48')
        self.items.append(dict(self.items[0],foreign='Шесть.',created='2026-12-29T16:47'))
        self.assertTrue(self.due())
        self.assertIs(self.reserve(),True)
        self.assert_blocked()

    def test_short_incoming_after_first_opener(self):
        from 首接话术 import TEMPLATES
        self.row['dialog'][-1].update(original=TEMPLATES['ru'][0],zh='我是 AI 助手。')
        self.reply('2026-12-29T16:40','Спасибо.','谢谢。','verify')
        sales.annotate_all([self.row])
        self.assertTrue(self.row['handoff'])
        self.assertFalse(self.row['returnReminder'])

    def test_new_inbound_cancels_previously_due_candidate(self):
        self.assertTrue(self.due())
        self.reply('2026-12-29T16:40','Спасибо.','谢谢。','verify')
        self.assert_blocked()

    def test_unresolved_same_minute_and_stale_summary(self):
        for when in (OUT,'2026-12-28T16:40'):
            message = dict(self.row['dialog'][0],at=when)
            with self.subTest(at=when),patch.dict(self.row,dialog=[*self.row['dialog'],message]):
                self.assert_blocked()

    def test_any_reply_after_followup_goes_to_original_owner(self):
        self.assertIs(self.reserve(),True)
        self.row['dialog'].append(dict(key=KEY,at='2026-12-29T16:40',side='out',
                                       kind='对照译文',state='已送达',
                                       original='Вам ещё интересен Wuling?',zh='您还在考虑五菱吗？'))
        self.row.update(lastOut='2026-12-29T16:40',lastAt='2026-12-29T16:40',
                        latest='2026-12-29T16:40',lastExcerpt='您还在考虑五菱吗？')
        self.now += dt.timedelta(days=2)
        self.assert_blocked()                        # 回访本身不启动下一次
        before = deepcopy(self.row)
        for original,zh,check in (('Спасибо.','谢谢。','verify'),
                                  ('👍','👍','verify'),
                                  ('Сколько стоит?','多少钱？','reply')):
            with self.subTest(zh=zh):
                self.row = deepcopy(before)
                self.reply('2026-12-29T16:41',original,zh,check)
                # 后续标签变化不能把回访后的消息送给其他人。
                self.row['model'] = '二手轿车'
                self.assert_blocked()
                sales.annotate_all([self.row])
                self.assertIs(self.row['handoff'],True)
                self.assertEqual(self.row['salesOwner'],'Henry')
                self.assertEqual(self.row['firstInquiry'],IN[:10])


if __name__ == '__main__':
    unittest.main()
