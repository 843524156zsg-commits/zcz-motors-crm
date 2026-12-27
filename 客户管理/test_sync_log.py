"""隔离的全天归档演练，不读取或写入线上日志。"""
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
import io,json
from pathlib import Path
from unittest.mock import patch
from datetime import timedelta
import crm, shift, sync_state

class DayArchive(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root=Path(temp.name)
        for obj,attr,value in ((crm,'RUN',self.root),(shift,'DATA',self.root/'日志'),
                               (shift,'pending',lambda t:[]),(shift,'needs_post_check',lambda t:[])):
            token=patch.object(obj,attr,value)
            token.start()
            self.addCleanup(token.stop)
        self.slot='20261226T1800Z'
        self.t=shift.parse(self.slot)+timedelta(minutes=3)
        self.k='966-1234'
        self.line=dict(key=self.k,side='in',at='2026-12-26T17:55Z',original='Hi',zh='您好')
        self.sent=dict(self.line,side='out',at='2026-12-26T17:56Z',state='已送达',original='Hello')
        self.event=dict(key=self.k,detail='核过原话',dialog=[self.line,self.sent])
        self.body=dict(result='ok',events=[self.event])

    def test_closed_and_duplicates(self):
        before=shift.status(self.t)
        self.assertEqual(before['可检查'],[])
        self.assertFalse(before['同步已登记'])
        with self.assertRaises(ValueError):shift.write_record(self.slot,self.body,self.t)
        shift.write_sync(before['同步时点'],self.body,self.t)
        with self.assertRaises(FileExistsError):shift.write_sync(before['同步时点'],self.body,self.t)
        self.assertEqual(shift.status(self.t),dict(before,同步已登记=True))
        self.assertEqual(shift.rows(self.t.date()),[])
        t=self.t+timedelta(minutes=5)
        self.sent['state']='已读'
        shift.write_sync(shift.stamp(shift.sync_ticket(t)),self.body,t)
        acts=crm.events()[self.k]
        self.assertEqual(len(acts),2)
        self.assertTrue(all(not a['sent'] and a['archiveOnly'] for a in acts))
        data=crm.contact_details({},acts,[])
        self.assertEqual((data['lastIn'],data['lastOut'],data['receipt']),('2026-12-27T06:55','2026-12-27T06:56','已读'))
        state=sync_state.describe([dict(key=self.k,dialog=[m for a in acts for m in a['dialog']])])
        self.assertTrue(state['archiveOnly'])
        self.assertEqual(state['checked'],t.astimezone(shift.NZ).isoformat())
        self.assertEqual((state['changes'],state['expected'],state['matched']),(1,2,2))

    def test_each_minute_and_legacy_slot_are_distinct_from_duty(self):
        t=shift.parse('20261227T0500Z')
        legacy=shift.stamp(t)
        shift.write_sync(legacy,self.body,t+timedelta(seconds=32))
        old=shift.syncfile(t).read_bytes()
        for n in range(1,5):
            now=t+timedelta(minutes=n,seconds=5)
            info=shift.status(now)
            self.assertEqual(info['slot'],legacy)
            self.assertEqual(info['同步时点'],shift.stamp(now))
            self.assertFalse(info['同步已登记'])
            shift.write_sync(info['同步时点'],dict(result='ok'),now)
            self.assertTrue(shift.status(now)['同步已登记'])
            self.assertEqual(sync_state.describe([])['slot'],info['同步时点'])
            with self.assertRaises(ValueError):shift.write_record(info['同步时点'],dict(result='ok'),now)
        self.assertEqual(shift.syncfile(t).read_bytes(),old)
        self.assertFalse(shift.rows(t.date()))
        self.assertEqual(len(crm.events()[self.k]),2)

    def test_append_preserves_each_check_and_retries_do_not_advance_time(self):
        key=shift.stamp(self.t)
        first=dict(result='partial',note='先核新来信',events=[dict(self.event,dialog=[self.line])])
        second=dict(result='ok',events=[dict(self.event,dialog=[self.sent])])
        shift.write_sync(key,first,self.t,append=True)
        path=shift.syncfile(self.t)
        original=shift.read(path)
        t2=self.t+timedelta(seconds=8)
        self.assertEqual(shift.write_sync(key,second,t2,append=True)['批次'],2)
        merged=shift.read(path)
        self.assertEqual(merged['batches'][0],original)
        self.assertEqual(merged['checked'],t2.astimezone(shift.NZ).isoformat())
        acts=crm.events()[self.k]
        pairs=[m for a in acts for m in a['dialog']]
        self.assertEqual([m['side'] for m in pairs],['in','out'])
        self.assertEqual(sync_state.describe([dict(key=self.k,dialog=pairs)])['matched'],2)
        saved=path.read_bytes()
        for body in (first,second):
            reply=shift.write_sync(key,body,t2+timedelta(seconds=5),append=True)
            self.assertEqual(reply['归档条数'],0)
            self.assertEqual(path.read_bytes(),saved)

    def test_same_minute_blocked_does_not_count_as_a_successful_check(self):
        key=shift.stamp(self.t)
        shift.write_sync(key,self.body,self.t)
        success=sync_state.describe([])['checked']
        shift.write_sync(key,dict(result='blocked',note='连接中断'),self.t+timedelta(seconds=17),append=True)
        summary=sync_state.describe([])
        self.assertEqual(summary['checked'],success)
        self.assertTrue(summary['partial'])
        self.assertEqual(summary['expected'],2)
        self.assertEqual(shift.read(shift.syncfile(self.t))['batches'][-1]['result'],'blocked')

    def test_order_across_checks_with_same_message_minute(self):
        sent=dict(self.sent,at=self.line['at'])
        for n,msg in enumerate([self.line,sent,dict(sent,state='已读'),dict(self.line, original='Thank you',zh='谢谢')]):
            now=self.t+timedelta(minutes=n)
            shift.write_sync(shift.stamp(now),dict(result='ok',events=[dict(self.event,dialog=[msg])]),now)
        acts=crm.events()[self.k]
        self.assertEqual(len(acts),1)
        self.assertEqual([m['side'] for m in acts[0]['dialog']],['in','out','in'])
        self.assertEqual(acts[0]['dialog'][1]['state'],'已读')
        self.assertTrue(acts[0]['inbound'] and acts[0]['observedOut'] and not acts[0]['sent'])

    def test_same_batch_order_and_pending_receipts_survive_append(self):
        key=shift.stamp(self.t)
        sent=dict(self.sent,at=self.line['at'])
        split=[dict(self.event,dialog=[m]) for m in [self.line,sent]]
        shift.write_sync(key,dict(result='ok',events=split),self.t)
        upgraded=dict(self.event,state='待复听',detail='语音未核',dialog=[dict(sent,state='已读')])
        shift.write_sync(key,dict(result='partial',note='语音未核',events=[upgraded]),
                         self.t+timedelta(seconds=3),append=True)
        acts=crm.events()[self.k]
        self.assertEqual(len(acts),1)
        pairs=acts[0]['dialog']
        self.assertEqual([(m['side'],m['state']) for m in pairs],[('in',''),('out','已读')])
        result=sync_state.describe([dict(key=self.k,dialog=pairs)])
        self.assertTrue(result['partial'])
        self.assertEqual((result['unresolved'],result['matched']),(1,2))

    def test_existing_legacy_file_and_more_than_one_writer(self):
        key=self.slot
        shift.write_sync(key,dict(result='ok'),self.t)
        def add(i):
            t=self.t+timedelta(seconds=i)
            body=dict(result='ok',events=[dict(self.event,dialog=[dict(self.line,original='Hi '+str(i))])])
            return shift.write_sync(key,body,t,append=True)
        with ThreadPoolExecutor(max_workers=4) as pool:
            list(pool.map(add,[3,1,2,4,1]))
        merged=shift.read(shift.syncfile(shift.parse(key)))
        self.assertEqual(len(merged['batches']),5)
        self.assertEqual([m['original'] for e in merged['events'] for m in e['dialog']],['Hi 1','Hi 2','Hi 3','Hi 4'])
        self.assertEqual(merged['checked'],(self.t+timedelta(seconds=4)).astimezone(shift.NZ).isoformat())
        self.assertEqual(sync_state.describe([])['expected'],4)

    def test_cli_mode_and_invalid_original(self):
        key=shift.stamp(self.t)
        with patch.object(shift,'datetime',wraps=shift.datetime) as clock:
            clock.now.return_value=self.t
            with patch('sys.stdin',io.StringIO(json.dumps(self.body))):
                self.assertEqual(shift.main(['sync-log',key,'--append'])['批次'],1)
            with self.assertRaises(ValueError):shift.main(['sync-log',key,'--force'])
        path=shift.syncfile(self.t)
        path.write_text('{"slot":"broken"}')
        with self.assertRaises(ValueError):shift.write_sync(key,self.body,self.t,append=True)
        self.assertEqual(path.read_text(),'{"slot":"broken"}')

    def test_invalid_slots_and_caller_supplied_checked_time(self):
        for minutes in (1,-61):
            with self.assertRaises(ValueError):
                shift.write_sync(shift.stamp(self.t+timedelta(minutes=minutes)),self.body,self.t,append=True)
        with self.assertRaises(ValueError):
            shift.write_sync(self.slot,dict(self.body,checked=self.line['at']),self.t,append=True)

    def test_open_separate(self):
        t=shift.parse('20261226T0500Z')
        key=shift.stamp(t)
        shift.write_sync(key,dict(result='ok'),t)
        self.assertFalse(shift.status(t)['已登记'])
        shift.write_record(key,dict(result='ok'),t+timedelta(seconds=5))
        self.assertTrue(shift.status(t)['已登记'])
        self.assertEqual(len(shift.rows(t.date())),1)
        self.assertNotIn('archiveOnly',sync_state.describe([]))

    def test_full_temporary_snapshot_preserves_order(self):
        self.sent['at']=self.line['at']
        shift.write_sync(self.slot,dict(result='ok',events=[dict(self.event,dialog=[self.line])]),self.t)
        shift.write_sync(self.slot,dict(result='ok',events=[dict(self.event,dialog=[self.sent])]),
                         self.t+timedelta(seconds=2),append=True)
        (self.root/'跟进表.md').write_text('')
        (self.root/'核查基线.json').write_text('{}')
        with patch.multiple(crm,DB=self.root/'test.sqlite3',SRC=self.root,DATA=self.root,SEED={},VIDEO={}), \
             patch.multiple(crm.plan,MARKS=self.root/'no-marks',load=lambda:{}), \
             patch('archive.history_sources.collect',return_value={}), \
             patch('first_ad.reviewed_ads',return_value={}):
            rows=crm.full_snapshot()['rows']
        self.assertEqual([r['key'] for r in rows],[self.k])
        self.assertEqual([m['side'] for m in rows[0]['dialog']],['in','out'])
        self.assertEqual(rows[0]['lastSide'],'out')
        self.assertEqual(rows[0]['latest'],'2026-12-27T06:55')
        self.assertEqual(sync_state.describe(rows)['matched'],2)

    def test_protection(self):
        for ev in (dict(self.event,sent=True),dict(self.event,key='992-0833'),dict(self.event,key='93-1234'),
                   dict(self.event,dialog=[dict(self.line,at='2026-12-26T17:56')]),
                   dict(self.event,dialog=[dict(self.sent,state='待发')])):
            with self.assertRaises(ValueError):shift.write_sync(self.slot,dict(result='ok',events=[ev]),self.t)
        shift.write_sync(self.slot,dict(result='partial',note='缺正文',events=[dict(key=self.k,state='待核',detail='手机核查')]),self.t)
        self.assertFalse(crm.events())
        self.assertEqual(sync_state.describe([])['unresolved'],1)
