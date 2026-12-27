"""手机入口回归，只在临时目录使用合成资料，无网络和消息发送。"""
import io
import json
import sqlite3
import unittest
import uuid
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, redirect_stdout
from unittest.mock import patch

import archive
import assistant_queue as aq
import crm
import first_ad
import mobile_actions as mobile
import test_crm


class MobileTest(unittest.TestCase):
    row = test_crm.CRMTest.row
    log = test_crm.CRMTest.log

    def setUp(self):
        test_crm.CRMTest.setUp(self)
        self.key = self.new['key']
        for mock in (patch.dict(first_ad.VERIFIED, {self.key: '豪沃 HOWO 6×4'}, clear=True),
                     patch.object(archive.history_sources, 'collect', return_value={})):
            mock.start()
            self.addCleanup(mock.stop)

    def call(self, *items):
        return mobile.process(dict(items=list(items)))['results']

    def action(self, op, body):
        return dict(op=op, id=str(uuid.uuid4()), body=body)

    def version(self, **fields):
        row = next(r for r in mobile.export()['rows'] if r['key'] == self.key)
        return dict(key=self.key, ver=row['ver'], revision=row['revision'], **fields)

    def assistant(self, mode, **fields):
        body = dict(self.version(mode=mode, nonce=str(uuid.uuid4())), text='请核对该客户需求')
        return self.action('assistant', dict(body, **fields))

    def cli(self, args, payload=''):
        out = io.StringIO()
        with patch('sys.stdin', io.StringIO(payload)), redirect_stdout(out):
            status = mobile.main(args)
        return status, json.loads(out.getvalue())

    def test_lookup_archive_no_write(self):
        crm.save(self.new)
        with patch('handoff.lookup_enabled',return_value=True):
            for task in [self.assistant('reply'), self.assistant('ask'),self.assistant('draft'),
                         self.action('transcript',self.version(at='2026-12-25T13:10',side='in',original='OK',zh='好'))]:
                result=self.call(task)[0]
                self.assertFalse(result['ok'])
                self.assertIn('仅供查阅',result['error'])
    def test_readonly_export_and_cli(self):
        self.assertEqual(self.cli(['export']), (0, {'rows': [], 'items': []}))
        self.assertFalse(crm.DB.exists())
        a = self.action('save', self.new)
        code, ret = self.cli([], json.dumps({'items': [a, a]}))
        self.assertEqual(code, 0)
        self.assertEqual(ret['results'], [dict(id=a['id'], key=self.key, ok=True)]*2)
        self.assertEqual(len(self.row()['edits']), 1)
        before = {p: p.stat().st_mtime_ns for p in self.root.rglob('*')}
        code, snapshot = self.cli(['export'])
        self.assertEqual(code, 0)
        row = snapshot['rows'][0]
        self.assertEqual(set(row), {'key', 'ver', 'revision', 'waLinked', 'phone', 'replyAccess'})
        self.assertEqual(row['phone'], self.row()['phone'])
        self.assertTrue(row['waLinked'])
        self.assertEqual(row['replyAccess'], 'open')
        self.assertRegex(row['revision'], r'^[0-9a-f]{18}$')
        self.assertEqual(before, {p: p.stat().st_mtime_ns for p in self.root.rglob('*')})
        self.assertFalse((self.root/'客户档案').exists())
        self.assertEqual(self.cli([], '{')[0], 1)

    def test_followup_uses_stamp_and_rejects_conflicts(self):
        crm.save(self.new)
        full = dict(self.new, **self.version(), create=False, stamp=self.row()['stamp'], note='跟进')
        a = self.action('save', full)
        b = self.action('save', dict(full, note='另一个窗口'))
        result = self.call(a, b, a, dict(a, body=b['body']))
        self.assertEqual([x['ok'] for x in result], [True, False, True, False])
        self.assertEqual(self.row()['edits'][0]['note'], '跟进')
        self.assertEqual(len(self.row()['edits']), 2)
        for patch_ in ({'stamp': 'stale'}, {'revision': self.row()['revision']}, {'ver': True}):
            self.assertFalse(self.call(self.action('save', dict(self.version(), **patch_)))[0]['ok'])
        self.assertTrue(self.call(self.action('save', self.version(note='不带 stamp')))[0]['ok'])
        self.assertEqual(len(self.row()['edits']), 3)
        body = self.version(note='手机编辑')
        crm.save(dict(self.row(), note='先在电脑上编辑'))
        self.assertFalse(self.call(self.action('save', body))[0]['ok'])

    def test_concurrent_retries_and_storage(self):
        create = self.action('save', self.new)
        with ThreadPoolExecutor(max_workers=4) as pool:
            answers = list(pool.map(lambda _: self.call(create)[0]['ok'], range(6)))
        self.assertTrue(all(answers))
        self.assertEqual(len(self.row()['edits']), 1)
        receipt = (self.root/'手机操作回执.sqlite3').read_bytes()
        self.assertNotIn(self.new['phone'].encode(), receipt)
        self.assertNotIn(self.new['note'].encode(), receipt)

    def test_transcript_versions_and_dedup(self):
        crm.save(self.new)
        before = self.version()
        msg = dict(side='in', at='2026-12-25T17:20', original='Hello', zh='你好', kind='对照译文')
        action = self.action('transcript', dict(before, **msg))
        reply = self.assistant('reply')
        results = self.call(action, action, self.action('transcript', dict(action['body'], zh='另一条')),
                            self.action('save', dict(before, note='旧版')), reply)
        self.assertEqual([r['ok'] for r in results], [True, True, False, False, False])
        self.assertNotEqual(self.version()['revision'], before['revision'])
        self.assertTrue(self.call(self.action('transcript', self.version(**msg)))[0]['ok'])
        path = self.root/'客户档案'/(self.key+'.sqlite3')
        modified = path.stat().st_mtime_ns
        mobile.export()
        self.assertEqual(modified, path.stat().st_mtime_ns)
        with closing(sqlite3.connect(path)) as db:
            self.assertEqual(db.execute('SELECT COUNT(*) FROM messages WHERE manual=1').fetchone()[0], 1)
        self.assertFalse(self.call(self.action('transcript', dict(key=self.key, **msg)))[0]['ok'])

    def test_owner_rebind_after_verification(self):
        crm.save(self.new)
        old = self.row()['phone']
        body = self.version(previous=old, phone='+992765401234', verified=True)
        self.assertFalse(self.call(self.action('phone',dict(body, verified=False)))[0]['ok'])
        self.assertTrue(self.call(self.action('phone',body))[0]['ok'])
        self.assertFalse(self.call(self.action('phone',body))[0]['ok'])
        self.assertTrue(self.call(self.action('phone',self.version(previous=body['phone'], phone='',verified=True)))[0]['ok'])
        self.assertEqual(self.row()['phone'], '')

    def test_phone_cas_and_exact_customer(self):
        crm.save(dict(self.new, phone=''))
        crm.save(dict(self.new, key=self.key+'B', phone=''))
        reply = self.assistant('reply')
        body = dict(key=self.key, phone=self.new['phone'], previous='')
        for updates in ({'phone': '+97612341234'}, {'phone': '+992123451235'}, {'phone': ''},
                        {'previous': self.new['phone']}, {'verified': False}):
            self.assertFalse(self.call(self.action('phone', dict(body, **updates)))[0]['ok'])
        action = self.action('phone', body)
        result = self.call(action, action, reply,
                           self.action('phone', dict(body, key=self.key+'B')),
                           self.action('phone', dict(body, phone='+992123461234', verified=True)))
        self.assertEqual([r['ok'] for r in result], [True, True, False, False, False])
        self.assertNotIn(self.row()['phone'], json.dumps(result))
        self.assertTrue(self.row()['waLinked'])
        self.assertFalse(self.row(self.key+'B')['waLinked'])

    def test_deployed_offline_rejects_new_reply_without_queueing(self):
        import sales_gate
        crm.save(self.new)
        sales_gate.write(crm.DB.parent,'on','c'*32)
        marker = crm.DB.parent/'.正式回复状态'
        marker.write_text(json.dumps(dict(mode='on',epoch='c'*32,beat=0)))
        result = self.call(self.assistant('reply'))[0]
        self.assertFalse(result['ok'])
        self.assertIn('未受理', result['error'])
        self.assertFalse(aq.agenda()['items'])
        self.assertTrue(self.call(self.assistant('draft'))[0]['ok'])
        sales_gate.write(crm.DB.parent,'draft','d'*32)
        self.assertTrue(self.call(self.assistant('reply'))[0]['ok'])
        self.assertEqual(len(aq.agenda()['items']), 2)

    def test_ask_draft_reply_and_cancel(self):
        crm.save(self.new)
        before = self.row()
        ask = self.assistant('ask', text='核查 '+self.new['phone']+' token=secret-text')
        draft = self.assistant('draft')
        reply = self.assistant('reply')
        del reply['body']['nonce']
        result = self.call(ask, draft, reply, reply, self.assistant('reply'),
                           self.assistant('reply', text='再回一条'))
        self.assertEqual([r['ok'] for r in result], [True]*5+[False])
        self.assertEqual(len({r['item']['id'] for r in result if r['ok']}), 3)
        self.assertEqual(len(aq.agenda()['items']), 3)
        self.assertEqual(self.row(), before)
        self.assertTrue(all(i['state']=='queued' for i in mobile.export()['items']))
        job = result[0]['item']['id']
        self.assertTrue(aq.claim(job)['ok'])
        aq.finish(job, 'answered', '已核 '+before['phone'], 'Bearer top-secret')
        self.assertEqual(self.call(ask)[0]['item']['state'], 'answered')
        bundle = json.dumps([result, mobile.export()['items']], ensure_ascii=False)
        for token in ('_binding', 'nonce', 'firstAdSource', 'secret-text', 'top-secret',
                      self.new['phone'], before['phone'], before['phone'][1:], '"need"', '"next"'):
            self.assertNotIn(token, bundle)
        cancel = dict(op='cancel', key=self.key, id=result[2]['item']['id'])
        self.assertFalse(self.call(self.action('cancel', dict(cancel, key=self.key+'B')))[0]['ok'])
        self.assertFalse(self.call(self.action('assistant', cancel))[0]['ok'])
        self.assertTrue(self.call(self.action('cancel', cancel))[0]['ok'])
        self.assertEqual(self.call(reply)[0]['item']['state'], 'cancelled')

    def test_one_time_and_hard_guard(self):
        crm.save(dict(self.new, category='reply', owner='Frank', need='投诉待核，问喀布尔总价'))
        self.index[self.key] = dict(crm.plan.row(self.key), block='暂停',
                                    latest='2026-12-25T05:25+13:00', state='i')
        self.log('08', '05:25+13:00', '待决定', incoming=True, detail='问到喀布尔的价格')
        self.assertEqual(mobile.export()['rows'][0]['replyAccess'], 'once')
        before = self.row()
        action = self.assistant('reply', reviewOnce=True)
        result = self.call(self.assistant('reply'), self.assistant('draft', reviewOnce=True),
                           self.assistant('reply', reviewOnce=True, text='给他报价到赫拉特 29000 美元'),
                           action, action)
        self.assertEqual([r['ok'] for r in result], [False, False, False, True, True])
        self.assertTrue(result[3]['item']['reviewOnce'])
        self.assertEqual(self.row(), before)
        self.assertEqual(len(aq.agenda()['items']), 1)
        for guard in ('人工', '停联', '重号待核', '旧价'):
            self.index[self.key]['block'] = guard
            self.assertEqual(mobile.export()['rows'][0]['replyAccess'], 'blocked')
            self.assertFalse(self.call(self.assistant('reply', reviewOnce=True))[0]['ok'])
            self.assertTrue(self.call(self.assistant('ask'))[0]['ok'])

    def test_one_time_mobile_supplement_after_our_last_send(self):
        self.clock = self.clock.replace(hour=14, minute=10)
        crm.save(self.new)
        self.log('08', '14:08+13:00', '待决定', incoming=True, detail='请补充车辆资料')
        self.log('09', '14:09+13:00', '已发送', sent=True, detail='已答复客户')
        self.index[self.key] = dict(crm.plan.row(self.key), block='暂停',
                                    latest='2026-12-25T14:09+13:00', state='s')
        before = self.row()
        self.assertEqual(before['guard'], '暂停')
        self.assertEqual((before['lastIn'], before['lastOut'], before['receipt']),
                         ('2026-12-25T14:08', '2026-12-25T14:09', '已发送'))
        self.assertEqual(mobile.export()['rows'][0]['replyAccess'], 'once')
        text = '请再补充一条本款车的资料'
        self.assertFalse(self.call(self.assistant('reply', text=text))[0]['ok'])
        action = self.assistant('reply', text=text, reviewOnce=True)
        action['body']['nonce'] = action['id']
        accepted = self.call(action)[0]
        self.assertTrue(accepted['ok'], accepted.get('error'))
        queued = accepted['item']
        self.assertTrue(queued['reviewOnce'])
        self.assertEqual(queued['state'], 'queued')
        job = queued['id']
        self.assertTrue(aq.claim(job)['ok'])
        self.assertFalse(self.call(self.assistant('reply', text='再发一条', reviewOnce=True))[0]['ok'])
        with self.assertRaisesRegex(ValueError, 'reviewed'):
            aq.check(job)
        with self.assertRaisesRegex(ValueError, 'check'):
            aq.finish(job, 'sent', '已补充资料', 'Synthetic supplement')
        self.assertTrue(aq.check(job, reviewed=True,preview=dict(foreign='Synthetic supplement',attachment='none'))['ok'])
        self.assertTrue(aq.finish(job, 'sent', '已补充资料', 'Synthetic supplement')['ok'])
        with self.assertRaises(ValueError):
            aq.finish(job, 'sent', '再次提交', 'Synthetic supplement')
        with self.assertRaises(ValueError):
            aq.claim(job)
        # 手机重试只回读原任务，换操作编号提交相同指令也不能重发。
        for receipt in self.call(action, self.assistant('reply', text=text, reviewOnce=True)):
            self.assertEqual((receipt['item']['id'], receipt['item']['state']), (job, 'sent'))
        self.assertEqual([(i['id'], i['state']) for i in mobile.export()['items']], [(job, 'sent')])
        self.assertEqual(aq.pending(), {'items': [], 'blocked': []})
        self.assertEqual(self.row(), before)
        self.assertFalse(self.call(self.assistant('reply', text='继续跟进'))[0]['ok'])

    def test_scope_and_first_ad_change(self):
        crm.save(self.new)
        self.assertFalse(self.call(self.assistant('reply', text='给他报价 TANK 400'))[0]['ok'])
        self.assertFalse(self.call(self.assistant('reply', text='给其他客户群发'))[0]['ok'])
        old = self.assistant('reply')
        with patch.dict(first_ad.VERIFIED, {}, clear=True):
            self.assertFalse(self.call(old)[0]['ok'])
            queued = self.call(self.assistant('reply'))[0]['item']
            self.assertFalse(queued['firstAdVerified'])
            self.assertTrue(aq.claim(queued['id'])['ok'])
            self.assertFalse(aq.check(queued['id'], reviewed=True)['ok'])

    def test_quote_and_dates_are_not_hidden_as_phones(self):
        text = '992-1234 询价，2026-12-25 14:42，喀布尔 USD 29000-30000，报价 29 000–30 000 美元。'
        self.assertEqual(mobile._safe(text), text)
        for phone in (self.new['phone'], '+992123451234', '992123451234', '1234 5678'):
            self.assertNotIn(phone, mobile._safe('联系 '+phone+'。'))

    def test_latest_transcript_destination(self):
        crm.save(self.new)
        crm.transcript(dict(key=self.key, at='2026-12-25T17:20', side='in', original='کابل',
                            zh='运到喀布尔', kind='对照译文'))
        wrong = self.assistant('reply', text='给他报价到赫拉特 29000 美元')
        self.assertIn('喀布尔', self.call(wrong)[0]['error'])
        self.assertFalse(aq.agenda()['items'])
        self.assertTrue(self.call(self.assistant('reply', text='请问他是到赫拉特还是喀布尔？'))[0]['ok'])

    def test_conversation_changes_between_phone_validation_and_queue_commit(self):
        crm.save(self.new)
        action = self.assistant('reply')
        submit = aq.submit
        def intervening(body, **kwargs):
            crm.transcript(dict(key=self.key, at='2026-12-25T16:00', side='in',
                                original='Wait', zh='等一下', kind='对照译文'))
            return submit(body, **kwargs)
        with patch.object(aq, 'submit', side_effect=intervening):
            result = self.call(action)[0]
        self.assertFalse(result['ok'])
        self.assertIn('对话', result['error'])
        self.assertEqual(aq.agenda()['items'], [])

    def test_bad_envelopes_do_not_abort_next_operation(self):
        good = self.action('save', self.new)
        result = self.call(None, dict(good, id=self.new['phone']), dict(good, body=[]),
                           dict(good, op='send'), dict(good, op='phone', extra='unsafe'), good)
        self.assertEqual([r['ok'] for r in result], [False]*5+[True])
        self.assertNotIn(self.new['phone'], json.dumps(result))


if __name__ == '__main__':
    unittest.main()
