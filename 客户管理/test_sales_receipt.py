"""Temporary stores and synthetic provider events only."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
import tempfile
import unittest

import sales_receipt as receipts
from test_ycloud_crm import (fixture, signed, stamp, yc, crm_in, wa, OWN, PEER, OTHER,
                            NOW, TEST, ROW, KEY, SECRET)


class SalesReceipt(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.job = dict(key=KEY, text='您好！', mode='reply')
        self.result = dict(mid='wamid.a',provider='fake-id',state='sent')

    def put(self, **kw):
        args = dict(job=self.job, peer=PEER, text='Hello!', result=self.result, waba_id='101',
                    phone_number_id='202', stamp=NOW, root=self.root)
        args.update(kw)
        return receipts.archive_sent(**args)

    def post(self, typ, **kw):
        return crm_in.receive(*signed(fixture(typ,**kw)), root=self.root, secret=SECRET, own=OWN,
                              waba_id='101', phone_number_id='202', now=NOW)

    def lines(self):
        return wa.grouped([ROW],self.root).get(KEY,[])

    def test_never_publish_test_number_drafts_or_unverified_states(self):
        for kw in [dict(peer=TEST),dict(peer=receipts.OWN),dict(peer='0101'),dict(peer='+12025550102'),
                   dict(job=dict(self.job,mode='draft')),dict(job=dict(self.job,mediaIds=['photo'])),
                   dict(text=''),dict(stamp=True),dict(result=dict(self.result,mid='provider-1')),
                   dict(result=dict(self.result,state='accepted')), dict(result=dict(self.result,state='failed'))]:
            with self.assertRaises(ValueError):
                self.put(**kw)
        self.assertEqual(receipts.status('wamid.a',PEER,self.root),'')
        self.assertFalse(list(self.root.iterdir()))

    def test_echo_after_reply_strict_content_and_private_id(self):
        self.assertEqual(self.put(),'sent')
        self.assertEqual(self.post(yc.ECHO,at=NOW+2)['duplicates'],1)
        self.assertEqual(len(self.lines()),1)
        line,=self.lines()
        self.assertEqual((line['zh'],line['original'],line['state']),('您好！','Hello!','已发送'))
        with closing(wa._database(self.root)) as con:
            raw = con.execute('SELECT mid FROM messages').fetchone()[0]
        self.assertNotIn('wamid.',raw)
        for kw in [dict(at=NOW-61),dict(peer=OTHER),dict(text={'body':'changed'}),
                   dict(type='image',image={'caption':'Hello!'})]:
            with self.assertRaises(ValueError):
                self.post(yc.ECHO, **kw)
        with self.assertRaises(ValueError):
            self.post(yc.INBOUND)
        self.assertEqual(self.lines(),[line])

    def test_early_echo_and_receipt(self):
        self.post(yc.UPDATE,status='read',readTime=stamp(NOW))
        self.post(yc.ECHO,at=NOW-20)
        self.assertEqual(self.put(),'read')
        self.assertEqual(self.put(),'read')
        line,=self.lines()
        self.assertEqual((line['zh'],line['state'],line['at']),('您好！','已读',wa._at(NOW-20)))
        self.assertEqual(receipts.status('wamid.a',PEER,self.root),'read')
        self.assertEqual(receipts.status('wamid.a',OTHER,self.root),'')
        self.assertEqual(receipts.status('wamid.b',PEER,self.root),'')

    def test_out_of_order_status(self):
        self.put()
        for state,expected in [('failed','failed'),('sent','failed'),('delivered','delivered'),
                               ('read','read'),('sent','read')]:
            self.post(yc.UPDATE,status=state)
            self.assertEqual(receipts.status('wamid.a',PEER,self.root),expected)

    def test_cross_peer_scope_and_content_cannot_overwrite(self):
        self.put()
        with self.assertRaises(PermissionError):
            self.put(waba_id='333')
        for change in [dict(peer=OTHER),dict(text='Other'),dict(job=dict(self.job,text='不同的原文'))]:
            with self.assertRaises(ValueError):
                self.put(**change)
        self.assertEqual(len(self.lines()),1)
        self.assertEqual(self.lines()[0]['zh'],'您好！')

    def test_wrong_early_receipt_and_inbound_collision(self):
        self.post(yc.UPDATE,peer=OTHER,status='sent')
        with self.assertRaises(ValueError):
            self.put()
        self.post(yc.INBOUND,mid='b')
        with self.assertRaises(ValueError):
            self.put(result=dict(self.result,mid='wamid.b'))
        self.assertEqual([r['side'] for r in self.lines()],['in'])

    def test_concurrent_echo_and_registration(self):
        with ThreadPoolExecutor(max_workers=3) as pool:
            futures = [pool.submit(fn) for fn in (self.put, self.put, lambda:self.post(yc.ECHO))]
            for f in futures:
                f.result()
        self.assertEqual(len(self.lines()),1)
        with closing(wa._database(self.root)) as con:
            self.assertEqual(con.execute('SELECT COUNT(*) FROM receipts').fetchone(),(1,))


if __name__=='__main__':
    unittest.main()
