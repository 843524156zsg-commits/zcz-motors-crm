"""末轮推断不访问客户数据库，也不接触 WhatsApp。"""
from copy import deepcopy
import io
import json
import tempfile
from pathlib import Path
from unittest import TestCase, main
from unittest.mock import patch

import archive
import crm
from last_turn import annotate

DAY = '2026-12-25'
A, B, C = (DAY + 'T' + t for t in ('09:30', '09:31', '09:32'))


def line(at, side, text='有报价吗？', source='同一份逐句记录', kind='对照译文', state=''):
    return dict(at=at, side=side, zh=text, original=text, kind=kind, source=source, state=state)


def act(at, state, sent=False, inbound=False, confirmed=True, what=''):
    return dict(at=at, state=state, sent=sent, inbound=inbound, confirmed=confirmed, what=what)


def audit(**kwargs):
    return annotate([kwargs])[0]


class LastTurnTests(TestCase):
    def test_read_receipt_does_not_respond_to_later_customer(self):
        row = audit(lastIn=B, lastOut=A, latest=B, receipt='已读', category='waiting',
                    acts=[act(C, '复核回执', what='上一条现已读')])
        self.assertEqual((row['lastSide'], row['lastAt'], row['lastCheck']), ('in', B, 'reply'))
        self.assertTrue(row['lastReadBeforeIn'])

    def test_check_time_cannot_move_a_later_message(self):
        row = audit(lastIn=B, latest=C, lastOut=A, receipt='已读',
                    acts=[act(C, '复核回执', what='已读')])
        self.assertEqual((row['lastSide'], row['lastAt'], row['lastCheck']), ('in', B, 'reply'))

    def test_transcript_read_status_precedes_index(self):
        row = audit(lastIn=B, lastOut=A, receipt='已发送',
                    dialog=[line(A, 'out', '还在核运费', state='已读'), line(B, 'in', '多少钱？')])
        self.assertTrue(row['lastReadBeforeIn'])
        self.assertEqual(row['lastExcerpt'], '多少钱？')
        self.assertEqual(row['receipt'], '已发送')

    def test_read_status_must_refer_to_immediately_previous_send(self):
        row = audit(dialog=[line(A, 'out', state='已读'), line(B, 'out', state='已发送'), line(C, 'in')])
        self.assertFalse(row['lastReadBeforeIn'])

    def test_notes_drafts_and_greetings_do_not_count_as_reply(self):
        for kind in ('内部手记', '草稿', '自动问候译文', '回执核查', '沟通摘要', '预先拟回复'):
            with self.subTest(kind=kind):
                row = audit(dialog=[line(A, 'in'), line(B, 'out', '供核对', kind=kind),
                                    line(C, 'note', '已读', kind='核查记录')])
                self.assertEqual((row['lastSide'], row['lastCheck']), ('in', 'reply'))

    def test_later_unverified_send_is_not_a_reply(self):
        row = audit(dialog=[line(A, 'in'), line(B, 'out', kind='沟通摘要', state='已读')])
        self.assertEqual(row['lastCheck'], 'verify')
        self.assertNotEqual(row['lastSide'], 'out')

    def test_same_minute_requires_ordering_evidence(self):
        self.assertEqual(audit(lastIn=B, lastOut=B, receipt='已读')['lastCheck'], 'verify')
        self.assertEqual(audit(dialog=[line(B, 'in', source='一'), line(B, 'out', source='二')])['lastCheck'], 'verify')
        self.assertEqual(audit(dialog=[line(B, 'out', source=''), line(B, 'in', source='')])['lastSide'], 'unknown')

    def test_same_source_same_minute(self):
        for first, last, check in (('in', 'out', 'out'), ('out', 'in', 'reply')):
            row = audit(lastOut=B, lastIn=B, dialog=[line(B, first), line(B, last)])
            self.assertEqual((row['lastSide'], row['lastCheck']), (last, check))

    def test_same_minute_answer_to_question(self):
        row = audit(lastIn=A, lastOut=A, receipt='已读', dialog=[
            line(A, 'out', '必须是 V8 吗？', kind='沟通摘要', state='已读'),
            line(A, 'in', '是的，必须 V8。')])
        self.assertEqual(row['lastCheck'], 'reply')
        self.assertTrue(row['lastReadBeforeIn'])

    def test_confirmation_is_distinct_from_a_question(self):
        row = audit(dialog=[line(A, 'out', '报价'), line(B, 'in', '谢谢，我们考虑一下。')])
        self.assertEqual((row['lastSide'], row['lastCheck']), ('in', 'verify'))

    def test_protection_preserves_last_speaker(self):
        for flags in (dict(locked='人工接手'), dict(guard='停联'), dict(category='manual'),
                      dict(category='stop'), dict(guard='表内暂停'), dict(stage='待发'),
                      dict(acts=[act(B, '待核发送')]), dict(acts=[act(C, '暂停')]),
                      dict(need='我方同分钟有待处理消息。'), dict(dialog=[line(B, 'out', state='已定时')])):
            with self.subTest(flags=flags):
                row = audit(lastIn=A, **flags)
                self.assertEqual((row['lastProtected'], row['lastCheck'], row['lastSide']),
                                 (True, 'protected', 'in'))

    def test_real_later_send_resolves_draft(self):
        row = audit(lastIn=A, lastOut=C, acts=[act(B, '待发'), act(C, '已发送', sent=True)])
        self.assertEqual(row['lastCheck'], 'out')
        self.assertFalse(row['lastProtected'])

    def test_unknown_timing_and_placeholder(self):
        self.assertEqual(audit(latest=C, lastOut=B)['lastCheck'], 'verify')
        self.assertEqual(audit(lastIn='2026-02-30T12:00')['lastSide'], 'unknown')
        self.assertEqual(audit(lastIn=A, need='手机占位，原文不明')['lastCheck'], 'verify')
        self.assertEqual(audit(dialog=[line(DAY, 'in'), line(A, 'out')])['lastCheck'], 'verify')
        self.assertEqual(audit(receipt='已读')['lastSide'], 'unknown')

    def test_registration_time_is_not_send_time(self):
        row = audit(latest=C, acts=[act(C, '已送达', sent=True, confirmed=False, what='昨晚回复了')])
        self.assertEqual((row['lastAt'], row['lastCheck']), (DAY, 'out'))
        row = audit(acts=[act(C, '已读', sent=True, inbound=True, what='同一分钟有收发')])
        self.assertEqual(row['lastCheck'], 'verify')

    def test_chronological_comparison_and_timezone(self):
        row = audit(dialog=[line(B, 'in'), line(A, 'out')])
        self.assertEqual(row['lastSide'], 'in')
        self.assertEqual(audit(lastIn='2026-12-24T20:30:15Z')['lastAt'], A)

    def test_annotation_is_additive_and_idempotent(self):
        data = [dict(key='992-0832B', dialog=[line(A, 'in', '哈' * 200)]),
                dict(key='93-0832', category='manual', lastOut=A), {}]
        original = deepcopy(data)
        self.assertIs(annotate(data), data)
        self.assertEqual([r['lastCheck'] for r in data], ['reply', 'protected', 'verify'])
        self.assertLessEqual(len(data[0]['lastExcerpt']), 100)
        for before, after in zip(original, data):
            self.assertEqual(before, {k: after[k] for k in before})
        saved = deepcopy(data)
        self.assertEqual(annotate(data), saved)


class LastTurnApiTests(TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        env = patch.multiple(crm, DB=self.root/'test.db', RUN=self.root)
        env.start()
        self.addCleanup(env.stop)
        self.handler = object.__new__(crm.Handler)
        self.handler.headers = {'Host': crm.ADDR, 'Origin': crm.BASE, 'Content-Type': 'application/json'}
        self.handler.reply = lambda data, status=200: (data, status)

    def test_list_observes_completed_dialog_and_optional_summary(self):
        def merge(snapshot, root):
            row = snapshot['rows'][0]
            self.assertNotIn('lastCheck', row)
            self.assertEqual(row['phone'], '')
            row['dialog'] = [line(DAY+'T09:28','in'),line(A,'out','你好',state='已读'),line(B, 'in')]
            return snapshot

        def snapshot():
            return dict(rows=[dict(key='992-1234', phone='test', waLinked=True, lastOut=A)])

        self.handler.path = '/list'
        with patch.object(crm, 'snapshot', snapshot), patch.object(archive, 'enrich', merge):
            with patch('sync_state.describe', side_effect=lambda rows,**kwargs: {'proof': rows[0]['lastCheck']}):
                data, status = self.handler.do_GET()
                self.assertEqual((status, data['syncState']['proof']), (200, 'reply'))
                self.assertEqual(data['rows'][0]['phone'], 'test')
                self.assertEqual(crm.full_snapshot()['rows'][0]['phone'], '')
            with patch.object(crm, 'ROOT', self.root):
                data, status = self.handler.do_GET()
                self.assertNotIn('syncState', data)
                self.assertEqual(status, 200)

    def test_queue_routes_validate_origin(self):
        self.handler.path = '/assistant'
        body = {'key':'992-1234','mode': 'ask', 'text': '核对客户问题'}
        raw = json.dumps(body).encode()
        self.handler.rfile = io.BytesIO(raw)
        self.handler.headers['Content-Length'] = str(len(raw))
        with patch('assistant_queue.submit', return_value={'ok': True}) as submit, patch.object(crm,'snapshot',return_value={'rows':[dict(key='992-1234',salesVisible=True)]}):
            self.handler.headers['Origin'] = 'https://example.invalid'
            self.assertEqual(self.handler.do_POST()[1], 403)
            submit.assert_not_called()
            self.handler.headers['Origin'] = crm.BASE
            self.assertEqual(self.handler.do_POST(), ({'ok': True}, 200))
            submit.assert_called_once_with(body)
        self.assertEqual(self.handler.do_GET(), ({'items': []}, 200))
        self.handler.headers['Sec-Fetch-Site'] = 'cross-site'
        self.assertEqual(self.handler.do_GET()[1], 403)
        self.assertFalse(crm.DB.exists())


if __name__ == '__main__':
    main()
