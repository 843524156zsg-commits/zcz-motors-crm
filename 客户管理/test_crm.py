"""Run with python3 -B -m unittest test_crm. All writes use a temporary directory."""
import datetime as dt
import io
import runpy
import json
import sqlite3
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

import crm
import archive


class CRMTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        pin = patch.object(crm, "PIN", "976-0009")
        pin.start()
        self.addCleanup(pin.stop)
        self.clock = dt.datetime(2026, 12, 25, 17, tzinfo=crm.NZ)
        self.index = {}
        self.seed, self.video = {}, {}
        self.tracker = self.root / '跟进表.md'
        self.tracker.write_text('')
        self.baseline = self.root / '核查基线.json'
        self.baseline.write_text('{}')
        for ctx in (patch.multiple(crm, DB=self.root/'test.sqlite3', SRC=self.root,
                                   RUN=self.root, DATA=self.root, SEED=self.seed,
                                   VIDEO=self.video, now=lambda: self.clock),
                    patch.multiple(crm.plan, MARKS=self.root/'records.jsonl',
                                   load=lambda: self.index)):
            ctx.start()
            self.addCleanup(ctx.stop)
        self.new = dict(key='992-1234', create=True, category='progress', priority='B',
                        owner='采购', model='车型', need='需求', next='核实', note='第一条',
                        phone='+992 (12) 345-1234', alias='客户一', company='公司',
                        due='2026-12-26', dueTime='15:10', language='中文', budget='未定',
                        channel='展厅', qty='2', tags='车行,采购', dealStage='找车',
                        callAt='2026-12-27T13:15', call='已约', value='15000.00')

    def row(self, key='992-1234'):
        return next(i for i in crm.snapshot()['rows'] if i['key']==key)

    def log(self, slot, when, state, sent=False, incoming=False, detail='', client='1234'):
        directory = self.root/'日志'/'20261225'
        directory.mkdir(parents=True, exist_ok=True)
        item = dict(market='塔吉克斯坦', id=client, state=state, sent=sent,
                    incoming=incoming, detail=detail)
        if when:
            item.update(confirmed_at='2026-12-25T'+when)
        log = dict(checked='2026-12-25T14:'+slot, events=[item])
        (directory/f'20261225T01{slot}Z.json').write_text(json.dumps(log))

    def test_delayed_receipt_does_not_duplicate_outgoing(self):
        self.log('07','14:07+13:00','已送达',True,False,'收到回执')
        p=self.root/'日志'/'20261225'/'20261225T0107Z.json'
        log=json.loads(p.read_text())
        log['events'][0]['dialog']=[dict(key='992-1234',at='2026-12-25T14:06+13:00',side='out',
                                         original='Карасу',zh='卡拉苏',state='已送达')]
        p.write_text(json.dumps(log))
        acts=crm.events()['992-1234']
        self.assertEqual(acts[0]['when'],'2026-12-25T14:06')
        dialog=archive.merge(acts[0]['dialog'],archive.summaries(dict(acts=acts)))
        self.assertEqual([(m['at'],m['side']) for m in dialog],[('2026-12-25T14:06','out')])

    def test_live_translation_handoff(self):
        self.log('07','14:06+13:00','已送达',True,True,'已解释交车地')
        p=self.root/'日志'/'20261225'/'20261225T0107Z.json'
        log=json.loads(p.read_text())
        item=dict(key='992-1234',at='2026-12-25T14:06+13:00',side='in',original='Где?',zh='在哪里？')
        answer=dict(item,side='out',original='Карасу',zh='卡拉苏',state='已送达')
        log['events'][0]['dialog']=[item,answer,dict(item,key='93-1234',original='wrong'),
                                   dict(answer,state='已定时',original='draft'),item]
        p.write_text(json.dumps(log))
        with patch.object(archive.history_sources,'collect',return_value={}):
            r=crm.full_snapshot()['rows'][0]
        self.assertEqual([a['original'] for a in r['dialog'] if a['original']],['Где?','Карасу'])
        self.assertEqual(r['dialog'][0]['at'],'2026-12-25T14:06')

    def test_new_profile_history_and_legacy_payload(self):
        self.assertEqual(crm.snapshot()['version'], '2.0')
        self.assertFalse(crm.DB.exists())
        crm.save(self.new)
        row = self.row()
        self.assertFalse(row['stale'])
        self.assertEqual(row['phone'], '+992123451234')
        crm.save(dict(key=row['key'], stamp=row['stamp'], ver=row['ver'], note='补记'))
        edited = self.row()
        self.assertEqual([i['note'] for i in edited['edits']], ['补记','第一条'])
        for name in crm.PROFILE:
            self.assertEqual(row[name], edited[name])
        self.assertEqual(row['sourceDue'], '')
        self.assertEqual(row['dueTime'], '15:10')
        self.assertFalse(row.get('review'))

    def test_legacy_database_backup_is_before_first_write_only(self):
        with closing(sqlite3.connect(crm.DB)) as conn, conn:
            conn.execute('CREATE TABLE actions(id INTEGER PRIMARY KEY, client TEXT NOT NULL, '
                         'saved TEXT NOT NULL, stamp TEXT NOT NULL, body TEXT NOT NULL)')
            conn.execute('INSERT INTO actions(client,saved,stamp,body) VALUES(?,?,?,?)',
                         ('992-1234', '2026-12-24', crm.signature([['']*10,'',[]]),
                          json.dumps(dict(category='waiting', owner='采购', priority='A',
                                          model='旧车型', need='旧需求', next='复查', note='旧手记'))))
        self.assertEqual(self.row()['phone'], '')
        crm.save(dict(self.row(), note='一'))
        crm.save(dict(self.row(), note='二'))
        self.clock += dt.timedelta(days=1)
        crm.save(dict(self.row(), note='三'))
        backups = sorted((self.root/'备份').glob('*'))
        self.assertEqual(len(backups), 2)
        for path, count in zip(backups, [1,3]):
            self.assertEqual(path.stat().st_mode & 0o077, 0)
            with closing(sqlite3.connect(path)) as conn:
                self.assertEqual(conn.execute('SELECT count(*) FROM actions').fetchone()[0],count)
                self.assertEqual(conn.execute('PRAGMA quick_check').fetchone()[0],'ok')

    def test_backup_failure_rolls_back(self):
        folder = self.root/'备份'
        folder.symlink_to(self.root, target_is_directory=True)
        with self.assertRaises(ValueError):
            crm.save(self.new)
        self.assertEqual(crm.personal(), {})

    def test_schema_and_duplicate_identity(self):
        for bad in [dict(key='992-1234a'), dict(key='992-12'), dict(phone='1234'),
                    dict(phone='+976 12341234'), dict(phone='+992 12341235'),
                    dict(due='', dueTime='10:00'), dict(due='2027-02-29'),
                    dict(dueTime='24:00'), dict(callAt='2026-09-27T02:15'),
                    dict(callAt='2026-02-30T20:10'), dict(callAt='2026-01-01'),
                    dict(value='-1'), dict(value='nan'), dict(value='1e100'),
                    dict(call='已接听'), dict(company=['非字符串']), dict(model='')]:
            with self.subTest(bad=bad),self.assertRaises(ValueError):
                crm.save(dict(self.new, **bad))
        crm.save(dict(self.new, key='992-1234A', value='0'))
        for bad in [self.new,dict(self.new, key='992-1234B'),dict(self.new, key='992-1234A')]:
            with self.assertRaises(ValueError):
                crm.save(bad)
        crm.save(dict(self.new, key='992-1234B',phone=''))
        self.assertEqual(len(crm.snapshot()['rows']), 2)

    def test_concurrent_save_and_guard_changes(self):
        crm.save(self.new)
        row = self.row()
        def update(n):
            try:
                crm.save(dict(row, note=str(n)))
                return True
            except ValueError:
                return False
        with ThreadPoolExecutor(max_workers=2) as pool:
            self.assertEqual(sum(pool.map(update, [1,2])), 1)
        self.assertEqual(len(self.row()['edits']), 2)
        row = self.row()
        self.index[row['key']] = dict(crm.plan.row(row['key']),block='暂停')
        self.assertEqual(self.row()['stamp'], row['stamp'])
        with self.assertRaises(ValueError):
            crm.save(row)
        self.assertFalse(self.row().get('review'))

    def test_guard_and_false_calls(self):
        for key,guard,cat in [('992-8881','人工','manual'), ('992-8882','停联','stop'),
                              (crm.PIN,'暂停','hold')]:
            self.index[key] = dict(crm.plan.row(key), block=guard)
            self.video[key] = dict(status='未接' if cat=='stop' else '只要素材')
            row = self.row(key)
            self.assertEqual(row['category'],cat)
            self.assertTrue(row['locked'])
            self.assertEqual(row['call'],'')
            self.assertFalse(row.get('review'))
            with self.assertRaises(ValueError):
                crm.save(dict(row,category='waiting'))
            crm.save(dict(row,note='内部备注'))
            self.assertEqual(self.row(key)['edits'][0]['note'],'内部备注')

    def test_source_refresh_preserves_profile_and_manual_hold(self):
        crm.save(dict(self.new,category='hold'))
        old = self.row()
        self.index[old['key']] = crm.plan.row(old['key'],'2026-12-25T12:00','d')
        self.tracker.write_text('| 1234 | 塔吉克 · 源车型 | 已答 | 已答 | 等客户 | 2026-12-30 | - | - | 有变动 | 等待 |')
        after = self.row()
        self.assertTrue(after['stale'])
        self.assertEqual(after['category'],'hold')
        self.assertEqual(after['sourceDue'],'2026-12-30')
        self.assertEqual(after['due'],'2026-12-26')
        self.assertEqual(after['edits'][0]['note'],'第一条')
        for field in crm.PROFILE+('call','model'):
            self.assertEqual(after[field],old[field])
        with self.assertRaises(ValueError):
            crm.save(old)

    def test_seed_baseline_and_hand_entered_fields(self):
        key='992-1234'
        self.index[key]=crm.plan.row(key,'2026-12-25T10:00','d')
        self.baseline.write_text(json.dumps({key:self.row()['stamp']}))
        self.seed[key]=dict(model='样车', tags='商用',qty='3', language='俄语',
                            dealStage='核价', budget='10万',category='progress',
                            kind='复核', need='确认需求',next='查价格')
        before=self.row()
        for field in crm.SEED_FIELDS:
            self.assertEqual(before[field],self.seed[key][field])
        crm.save(dict(before,language='中文', qty=''))
        self.assertEqual(self.row()['qty'],'')
        self.index[key].update(latest='2026-12-25T11:00',state='i')
        after=self.row()
        self.assertEqual(after['language'],'中文')
        self.assertEqual(after['budget'],'')
        self.assertEqual(after['category'],'hold')

    def test_timeline_and_receipts(self):
        self.log('00','12:10','已发送',sent=True)
        self.log('01','11:10','已读',sent=True)
        self.log('02','11:30','客户已答',incoming=True)
        for n in range(3,7):
            self.log(f'{n:02d}',f'11:{n+30}','待核')
        self.assertTrue(self.row()['pendingReceipt'])
        self.log('07','12:20','已送达')
        self.log('08','12:30','已读')
        self.log('09','12:50','已送达')
        row=self.row()
        self.assertEqual(len(row['acts']),10)
        self.assertEqual(row['acts'][0]['at'],'2026-12-25T12:50')
        self.assertEqual(row['lastOut'],'2026-12-25T12:10')
        self.assertEqual(row['lastIn'],'2026-12-25T11:30')
        self.assertEqual(row['receipt'],'已读')
        self.assertFalse(row['pendingReceipt'])
        self.log('10','','已发送',sent=True,incoming=True)
        row=self.row()
        self.assertEqual((row['lastOut'],row['lastIn']),('',''))
        self.assertTrue(row['pendingReceipt'])

    def test_duplicate_suffix_never_inferred(self):
        self.index['992-1234A']=crm.plan.row('992-1234A')
        self.index['992-1234B']=crm.plan.row('992-1234B')
        self.log('00','10:30','已读',sent=True)
        self.log('01','10:40','已送达',sent=True,client='1234B')
        self.assertEqual(len(crm.snapshot()['rows']),2)
        self.assertEqual(self.row('992-1234A')['receipt'],'')
        self.assertEqual(self.row('992-1234B')['receipt'],'已送达')


    def setup_archive(self):
        src = patch.object(archive.history_sources, 'collect', return_value={})
        src.start()
        self.addCleanup(src.stop)
        crm.save(self.new)
        crm.save(dict(self.new, key='992-1234B', phone='', company='另一家'))
        return dict(key='992-1234', side='in', at='2026-12-25T17:20',
                    original='Hello', zh='你好', kind='对照译文')

    def test_incremental_per_client_archives_and_backup(self):
        body = self.setup_archive()
        crm.full_snapshot()
        path = self.root/'客户档案'/'992-1234.sqlite3'
        other = self.root/'客户档案'/'992-1234B.sqlite3'
        self.assertEqual(len(list(path.parent.glob('*.sqlite3'))), 2)
        self.assertEqual(path.stat().st_mode & 0o077, 0)
        versions = [f.stat().st_mtime_ns for f in (path,other)]
        crm.full_snapshot()
        self.assertEqual([f.stat().st_mtime_ns for f in (path,other)],versions)
        self.assertFalse(crm.transcript(body)['duplicate'])
        self.assertTrue(crm.transcript(body)['duplicate'])
        crm.save(dict(self.row(), company='更新后的档案', note='跟进二'))
        data = crm.full_snapshot()
        bykey = {r['key']:r for r in data['rows']}
        self.assertEqual(sum(m['original']=='Hello' for m in bykey['992-1234']['dialog']), 1)
        self.assertFalse(any(m['original']=='Hello' for m in bykey['992-1234B']['dialog']))
        self.assertEqual(versions[1],other.stat().st_mtime_ns)
        with closing(sqlite3.connect(path)) as db:
            self.assertEqual(db.execute('SELECT count(*) FROM profiles').fetchone()[0], 2)
            self.assertEqual(db.execute('SELECT count(*) FROM dialog').fetchone()[0],
                             len(bykey['992-1234']['dialog']))
            body = json.loads(db.execute('SELECT body FROM current_profile').fetchone()[0])
            self.assertEqual(body['company'],'更新后的档案')
        backups = list((self.root/'备份'/'客户档案').glob('*/992-1234.sqlite3'))
        self.assertEqual(len(backups),1)
        with closing(sqlite3.connect(backups[0])) as db:
            self.assertEqual(db.execute('PRAGMA quick_check').fetchone()[0],'ok')
            self.assertEqual(db.execute('SELECT count(*) FROM messages WHERE manual=1').fetchone()[0],0)

    def test_excerpt_translation_is_scoped_and_preserves_source(self):
        body = self.setup_archive()
        ref = dict(body, kind='原文与摘要', zh='您好。')
        raw = dict(ref, zh='初次问候', source='早期记录')
        folder = self.root/'资料'
        folder.mkdir()
        (folder/'摘录译文.json').write_text(json.dumps([ref]))
        (folder/'往期补充.json').write_text(json.dumps({
            '992-1234':[raw, dict(raw, at='2026-12-25T17:21')],
            '992-1234B':[dict(raw, key='992-1234B')]
        }))
        def current():
            return {r['key']:[m for m in r['dialog'] if m['original']=='Hello']
                    for r in crm.full_snapshot()['rows']}
        logs = current()
        self.assertEqual([m['zh'] for m in logs['992-1234']],['您好。','初次问候'])
        self.assertEqual(logs['992-1234'][0]['kind'],'摘录译文')
        self.assertIn('初次问候',logs['992-1234'][0]['source'])
        self.assertEqual(logs['992-1234B'][0]['zh'],'初次问候')
        self.assertEqual(current(),logs)
        (folder/'逐句对照.json').write_text(json.dumps({'992-1234':[body]}))
        self.assertEqual(current()['992-1234'][0]['kind'],'对照译文')

    def test_archive_mismatched_file_fails_closed(self):
        self.setup_archive()
        crm.full_snapshot()
        path = self.root/'客户档案'/'992-1234.sqlite3'
        other = self.root/'客户档案'/'992-1234B.sqlite3'
        path.replace(other)
        with self.assertRaisesRegex(ValueError,'编号与文件不符'):
            crm.full_snapshot()

    def test_verified_lines_and_manual_corrections_have_priority(self):
        body = self.setup_archive()
        checked = self.root/'资料'/'逐句对照.json'
        checked.parent.mkdir()
        checked.write_text(json.dumps({'992-1234':[dict(body,zh='您好',source='人工核对')]}))
        crm.full_snapshot()
        crm.transcript(body)
        crm.transcript(dict(body,at='2026-12-25T17:22'))
        for bad in (dict(side='team'), dict(kind='未知'), dict(original=''),
                    dict(at='2026-02-31T10:00'), dict(key='../1234')):
            with self.assertRaises(ValueError):
                crm.transcript(dict(body,**bad))
        conv = next(r for r in crm.full_snapshot()['rows'] if r['key']==body['key'])['dialog']
        self.assertEqual([m['zh'] for m in conv if m['original']=='Hello'],['你好','你好'])
        self.assertEqual([m['at'] for m in conv], sorted(m['at'] for m in conv))
        path = self.root/'客户档案'/'992-1234.sqlite3'
        with closing(sqlite3.connect(path)) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM dialog WHERE original='Hello'").fetchone()[0],2)
            self.assertEqual(db.execute("SELECT count(*) FROM messages WHERE original='Hello'").fetchone()[0],3)

    def test_transcript_api_and_offline_bundle(self):
        body = self.setup_archive()
        handler = object.__new__(crm.Handler)
        raw = json.dumps(dict(body, zh='你好</script>')).encode()
        handler.path = '/transcript'
        handler.headers = {'Host':crm.ADDR,'Origin':crm.BASE,'Content-Type':'application/json',
                           'Content-Length':str(len(raw))}
        handler.reply = lambda data, status=200: (data,status)
        handler.rfile = io.BytesIO(raw)
        self.assertEqual(handler.do_POST(),({'ok':True,'duplicate':False},200))
        handler.headers['Origin'] = 'https://invalid.example'
        self.assertEqual(handler.do_POST()[1],403)
        handler.path = '/list'
        self.assertEqual(handler.do_GET()[0]['rows'],[])
        from test_handoff import seed_dialog
        seed_dialog(self.root,body['key'])
        self.assertTrue(handler.do_GET()[0]['rows'][0]['dialog'])
        with patch.object(crm,'ROOT',self.root),patch('builtins.print'):
            (self.root/'看板.html').write_text('/*SNAPSHOT*/null')
            runpy.run_path(str(Path(__file__).with_name('snapshot.py')))
        bundle = (self.root/'客户跟进清单.html').read_text()
        self.assertNotIn('</script>',bundle)
        conv = json.loads(bundle)['rows'][0]['dialog']
        self.assertTrue(any(m['zh']=='你好</script>' for m in conv))


if __name__=='__main__':
    unittest.main()
