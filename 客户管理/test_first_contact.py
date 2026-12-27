"""首接防重和历史只读流程。所有写操作均用临时文件及虚拟客户。"""
from concurrent.futures import ThreadPoolExecutor
from contextlib import redirect_stderr, redirect_stdout
import datetime as dt
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import 首接 as fc
import crm
import sales


def sample():
    return dict(key='992-0001B', phone='+992'+'000000001', waLinked=True,category='reply',
                firstInquiry='2026-12-27',lastSide='in',lastCheck='reply',lastAt=fc.START,
                model='五菱', salesOwner='Henry',dialog=[dict(side='in',at=fc.START,
                kind='对照译文',original='Wuling?',zh='想了解五菱。')])


class FirstContact(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name)/'test.db'
        self.row = sample()
        for target,attr,value in ((fc,'DB',self.path),
                                  (crm,'now',lambda:dt.datetime(2026,12,27,16,15,tzinfo=crm.NZ)),
                                  (fc,'_has_reply_job',lambda key:False),
                                  (crm,'full_snapshot',lambda include_phone:dict(rows=[self.row]))):
            obj = patch.object(target,attr,value)
            obj.start()
            self.addCleanup(obj.stop)

    def reserve(self, row=None, owner='Henry', verified=True):
        return fc.reserve(row or self.row,verified=verified,owner=owner)

    def test_in_memory_check_no_write(self):
        self.assertTrue(fc.eligible(self.row))
        self.assertEqual(sales.annotate(self.row)['salesStage'],'待首接')
        self.assertFalse(self.path.exists())

    def test_first_message_only(self):
        msg = self.row['dialog'][0]
        for change in (dict(lastOut=fc.START),dict(pendingReceipt=True),dict(lastSide='unknown'),
                       dict(lastCheck='verify'),dict(guard='停联'),dict(locked='人工接手'),
                       dict(guard='等条件'),dict(category='hold'),dict(category='stop'),
                       dict(lastProtected=True),dict(waLinked=False),dict(phone=''),
                       dict(firstInquiry='2026-12-26'),dict(receipt='已读'),
                       dict(acts=[dict(sent=True)]),dict(acts=[dict(state='待核发送')]),
                       dict(dialog=[msg,dict(side='out',kind='自动回复')]),dict(dialog=[msg,msg]),
                       dict(dialog=[dict(msg,zh='')]),dict(dialog=[dict(msg,original='')]),
                       dict(dialog=[dict(msg,kind='来信摘要')]),dict(dialog=[dict(msg,zh='不要再联系')]),
                       dict(dialog=[dict(msg,zh='请转人工客服')]),dict(dialog=[dict(msg,zh='不用了。')]),
                       dict(acts=[dict(inbound=True,confirmed=True,at='2026-12-27T16:10')])):
            with self.subTest(fields=list(change)):
                row=dict(self.row,**change)
                self.assertFalse(fc.eligible(row))
                with self.assertRaises(ValueError):
                    self.reserve(row)
        self.assertFalse(self.path.exists())

    def test_cutoff_and_timezone(self):
        for at,ok in [('2026-12-27T16:10',False),('2026-12-27T16:11',True),
                      ('2026-12-27T03:11:00Z',True),('2026-12-27T16:16',False),('2026-12-27',False)]:
            row=dict(self.row,dialog=[dict(self.row['dialog'][0],at=at)],lastAt=fc.last_turn._at(at))
            self.assertEqual(fc.eligible(row),ok)
        with patch.object(crm,'now',return_value=dt.datetime(2026,12,28,2,1,tzinfo=crm.NZ)):
            with self.assertRaisesRegex(ValueError,'营业时间'):
                self.reserve()

    def test_owner_live_recheck_and_human_priority(self):
        for kwargs in (dict(verified=False),dict(verified=1),dict(owner='运营'),dict(owner='待分配'),
                       dict(owner='Derek'),dict(row=dict(self.row,revision='stale'))):
            with self.assertRaises(ValueError):self.reserve(**kwargs)
        with patch.object(fc,'_has_reply_job',return_value=True):
            with self.assertRaisesRegex(ValueError,'人工交办'):self.reserve()
        with patch.object(crm,'full_snapshot',return_value={'rows':[dict(self.row,lastOut=fc.START)]}):
            with self.assertRaisesRegex(ValueError,'已变动'):self.reserve()
        self.assertFalse(self.path.exists())
        self.row.update(salesOwner='',model='未确认车型')
        self.assertTrue(self.reserve(owner='待分配'))

    def test_permanent_private_lock(self):
        self.assertTrue(self.reserve())
        self.assertFalse(fc.eligible(self.row))
        self.assertEqual(sales.annotate(self.row)['salesStage'],'待人工回复')
        with self.assertRaisesRegex(ValueError,'已占用'):self.reserve()
        for change in (dict(key='992-0001A'),dict(phone='+992'+'111110001')):
            self.assertFalse(fc.eligible(dict(self.row,**change)))
        other=dict(self.row,key='992-0001A',phone='+992'+'111110001')
        self.assertTrue(fc.eligible(other))
        data=self.path.read_bytes()
        for value in (self.row['phone'],self.row['key'],self.row['dialog'][0]['original']):
            self.assertNotIn(value.encode(),data)
        self.assertEqual(self.path.stat().st_mode & 0o077,0)

    def test_simultaneous_reservations(self):
        def reserve(_):
            try:return self.reserve()
            except ValueError:return False
        with ThreadPoolExecutor(max_workers=6) as pool:
            self.assertEqual(sum(pool.map(reserve,range(12))),1)

    def test_invalid_lock_fails_closed(self):
        self.path.write_bytes(b'This is not SQLite')
        self.assertFalse(fc.eligible(self.row))
        with self.assertRaises(ValueError):self.reserve()

    def test_cli(self):
        for argv,field in ((['check'],'candidate'),(['reserve','--owner','Henry','--verified','--lang','zh'],'reserved'),
                           (['check'],'candidate'),(['reserve','--owner','Henry','--verified','--lang','zh'],'reserved')):
            output=io.StringIO()
            expected=not self.path.exists()
            with patch('sys.argv',['首接.py',argv[0],self.row['key'],*argv[1:]]),patch('sys.stdin',io.StringIO('您想要哪款车，预算大概多少？')),redirect_stdout(output):
                fc.main()
            self.assertEqual(json.loads(output.getvalue())[field],expected)
            self.assertNotIn(self.row['phone'],output.getvalue())

    def test_retired_queue_and_refresh(self):
        plan=crm.plan
        with patch.object(plan,'MARKS',self.path),patch.object(plan,'load',return_value={self.row['key']:{}}), \
             redirect_stderr(io.StringIO()),redirect_stdout(io.StringIO()):
            with patch('sys.argv',['复联.py','--take','--limit','4']),self.assertRaises(SystemExit):
                plan.main()
            self.assertFalse(self.path.exists())
            with patch('sys.argv',['复联.py','mark',self.row['key'],'refresh','--at','2026-12-20T01:11','--state','d']):
                plan.main()
            self.assertEqual(json.loads(self.path.read_text())['action'],'refresh')
            self.assertEqual(plan.classify({'state':'d','block':''},None),'人工跟进')


if __name__=='__main__':
    unittest.main()
