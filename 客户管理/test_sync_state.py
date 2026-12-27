"""只读差异校验，合成值班日志和档案均在临时目录中。"""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import crm
import sync_state


class SyncStateTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        isolated = patch.object(crm, 'DB', self.root/'test.db')
        isolated.start()
        self.addCleanup(isolated.stop)
        ctx = patch.object(crm, 'RUN', self.root)
        ctx.start()
        self.addCleanup(ctx.stop)
        self.who = '992-1234'
        self.line = dict(key=self.who, side='in', at='2026-12-25T06:12:52Z',
                         original='Question?', zh='问题？')
        self.sent = dict(self.line, side='out', at='2026-12-25T19:13+13:00',
                         original='Answer', zh='答复', state='已送达')
        self.event = dict(market='塔吉克斯坦', id='1234', incoming=True, sent=True,
                          state='已送达', dialog=[self.line, self.sent])
        self.row = dict(key=self.who, dialog=[dict(self.line, at='2026-12-25T19:12'),
                                             dict(self.sent, at='2026-12-25T19:13')])

    def log(self, *events, slot='20261225T0610Z', checked='2026-12-25T19:14:01+13:00',
            result='ok'):
        dest = self.root/'日志'/slot[:8]/(slot+'.json')
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(json.dumps(dict(slot=slot, checked=checked, events=events, result=result)))
        return dest

    def test_no_check_and_empty_history(self):
        empty = sync_state.describe([])
        self.assertEqual((empty['checked'],empty['slot'],empty['partial']), ('','',True))
        self.log(result='blocked')
        failed=sync_state.describe([])
        self.assertEqual(failed.pop('failedAt'),'2026-12-25T19:14:01+13:00')
        self.assertEqual(failed,empty)
        self.log()
        summary = sync_state.describe([])
        self.assertFalse(summary['partial'])
        self.assertEqual(summary['changes'], 0)

    def test_latest_by_actual_time_and_blocked_does_not_erase(self):
        self.log(self.event, checked='2026-12-25T06:22:00Z')
        self.log(slot='20261225T0615Z', checked='2026-12-25T19:18:00+13:00')
        name = self.log(slot='20261225T0620Z', checked='2026-12-25T19:23:00+13:00', result='blocked')
        (name.parent/('report-'+name.name)).write_text('{}')
        summary = sync_state.describe([self.row])
        self.assertEqual(summary['slot'], '20261225T0610Z')
        self.assertEqual(summary['checked'], '2026-12-25T19:22:00+13:00')
        self.assertEqual(summary['failedAt'], '2026-12-25T19:23:00+13:00')
        self.assertTrue(summary['partial'])
        self.assertEqual(summary['matched'], 2)

    def test_deduplicate_and_ignore_receipt_only_events(self):
        self.log(self.event, self.event, dict(market='蒙古', id='1234', incoming=False, state='复核回执'))
        self.assertEqual(sync_state.describe([self.row]), dict(
            checked='2026-12-25T19:14:01+13:00', slot='20261225T0610Z', partial=False,
            changes=1, expected=2, matched=2, missing=0, unresolved=0, unmatchedKeys=[]))

    def test_sales_reply_mode_is_only_from_this_workspace(self):
        import sales_gate
        self.log(self.event)
        self.assertNotIn('salesReply', sync_state.describe([self.row]))
        for mode in ('draft', 'on', 'draft'):
            sales_gate.write(self.root, mode, 'c'*32)
            view = sync_state.describe([self.row])
            self.assertEqual(view['salesReply'], mode)
            self.assertNotIn('c'*32, str(view))
        marker = self.root/'.正式回复状态'
        for data in ('{}', 'invalid', json.dumps(dict(mode='on', epoch='f'*32,beat=0))):
            marker.write_text(data)
            self.assertEqual(sync_state.describe([self.row])['salesReply'], 'offline')

    def test_match_requires_same_client_direction_minute_and_original(self):
        self.log(self.event, result='partial')
        wrong = [dict(self.line,side='out'), dict(self.line,at='2026-12-25T19:11'),
                 dict(self.line,original='Other'), dict(self.line,original='',zh='问题？')]
        summary = sync_state.describe([dict(self.row,key='992-1234B'),dict(self.row,key='976-1234'),
                                       dict(self.row,dialog=wrong+[self.sent])])
        self.assertEqual((summary['expected'],summary['matched'],summary['missing']), (2,1,1))
        self.assertEqual(summary['unmatchedKeys'], [self.who])
        self.assertTrue(summary['partial'])

    @patch.object(sync_state, '_UNASSIGNED', {'992-6161'})
    def test_unconfirmed_and_identity_gaps_are_not_counted_as_missing_lines(self):
        self.log(dict(self.event,dialog=[dict(self.sent,state='草稿')]),
                 dict(self.event, id='4567', sent=False, dialog=[dict(self.line,key='976-4567')]),
                 dict(self.event,id='6161',sent=False,dialog=[dict(self.line,key='992-6161')]),
                 dict(market='待核', id='5555', incoming=True, state='待核'),
                 dict(market='蒙古', id='3333', incoming=False, state='待复听'))
        summary = sync_state.describe([self.row])
        self.assertEqual(summary['expected'], 0)
        self.assertEqual(summary['missing'], 0)
        self.assertEqual(summary['unresolved'], 6)
        self.assertEqual(summary['unmatchedKeys'], ['976-3333',self.who,'992-4567'])

    def test_missing_contact_and_unresolved_one_side(self):
        self.log(dict(self.event,dialog=[self.line]))
        summary = sync_state.describe([])
        self.assertEqual(summary['expected'], 1)
        self.assertEqual(summary['missing'], 1)
        self.assertEqual(summary['unresolved'], 1)
        self.assertEqual(summary['unmatchedKeys'], [self.who])

    def test_malformed_pair_and_damaged_log_are_not_false_success(self):
        self.log(dict(self.event, sent=False,dialog=[None]))
        self.log(slot='20261225T0615Z').write_text('{')
        summary = sync_state.describe([self.row])
        self.assertTrue(summary['partial'])
        self.assertEqual(summary['unresolved'], 1)
        self.assertEqual(summary['expected'], 0)

    def test_archival_masking_and_legacy_log(self):
        original = 'https://example.org [测试](https://example.org)'
        self.log(dict(self.event, sent=False, dialog=[dict(self.line,original=original)]),
                 dict(market='蒙古', id='9999', incoming=True, detail='仅留摘要'))
        summary = sync_state.describe([dict(self.row,dialog=[dict(self.line,original=crm.slim(original))])])
        self.assertEqual(summary['changes'], 2)
        self.assertEqual((summary['matched'],summary['unresolved']), (1,1))


if __name__ == '__main__':
    unittest.main()
