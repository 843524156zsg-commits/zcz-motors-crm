"""Synthetic signed events, temporary directories, no calls to provider or CRM."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from hashlib import sha256
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import inbound_assets as assets
from test_ycloud_crm import NOW, OWN, OTHER, SECRET, ROW, TEST, fixture, signed, yc, crm_in, wa
from test_ycloud_media import inbound, JPEG, MP4, SIGNED


class TestInboundAssets(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        for attr, value in [('time.time', NOW), ('ycloud_media.download', JPEG)]:
            p = patch.object(getattr(assets, attr.split('.')[0]), attr.split('.')[1], return_value=value)
            setattr(self, attr.split('.')[1], p.start())
            self.addCleanup(p.stop)

    def post(self, event, secret=SECRET):
        return crm_in.receive(*signed(event), secret=secret, own=OWN, root=self.root, now=NOW,
                              waba_id='101',phone_number_id='202')

    def rows(self):
        with closing(wa._database(self.root)) as con:
            return con.execute('''SELECT a.mid,a.sha256,a.kind,a.mime,a.size,a.raw,a.status,a.link
                FROM inbound_assets a JOIN messages m ON m.mid=a.mid WHERE m.side='in' ORDER BY a.mid''').fetchall()

    def test_invalid_or_unrelated(self):
        for err, event in [(PermissionError,fixture(**inbound())), (PermissionError,fixture(wabaId='404',**inbound()))]:
            with self.assertRaises(err):
                self.post(event, b'wrong' if event['whatsappInboundMessage']['wabaId']=='101' else SECRET)
        for event in [fixture(peer=TEST,**inbound()), fixture(groupId='no',**inbound()), dict(type=yc.HISTORY)]:
            self.assertTrue(self.post(event)['ignored'])
        self.assertFalse(assets.process_one(self.root))
        self.assertEqual(assets.stats(self.root), {'ready':0,'pending':0,'expired':0})
        self.assertFalse(list(self.root.iterdir()))
        bad=fixture(mid='c', **inbound())
        bad['whatsappInboundMessage']['image'].pop('sha256')
        for event in [fixture(yc.ECHO,**inbound()), fixture(mid='b',**inbound(link='https://example.invalid')),
                      bad, fixture(mid='d',type='text'),
                      fixture(mid='e',**inbound(),group_id='no')]:
            self.post(event)
        self.assertEqual(assets.stats(self.root)['pending'],0)
        self.assertFalse(assets.process_one(self.root))
        self.download.assert_not_called()

    def test_pending_ready_replay_and_same_minute(self):
        a=fixture(**inbound())
        b=fixture(mid='b', **inbound(MP4,'video/mp4',caption=''))
        b['whatsappInboundMessage']['video'].pop('file_size')
        for event in (a,b):
            self.assertEqual(self.post(event)['messages'],1)
            self.assertEqual(self.post(event)['duplicates'],1)
        self.download.assert_not_called()
        self.assertNotIn(SIGNED,str(wa.grouped([ROW],self.root)))
        self.assertEqual(assets.stats(self.root)['pending'],2)
        self.download.side_effect=lambda loc,k: JPEG if loc['kind']=='image' else MP4
        self.assertTrue(assets.process_one(self.root))
        self.assertTrue(assets.process_one(self.root))
        self.assertFalse(assets.process_one(self.root))
        self.assertEqual(self.post(a)['duplicates'],1)
        self.assertEqual(self.download.call_count,2)
        self.assertEqual(assets.stats(self.root), {'ready':2,'pending':0,'expired':0})
        for mid,digest,kind,mime,size,raw,status,link in self.rows():
            image=mid==sha256(b'wamid.a').hexdigest()
            self.assertEqual(raw, JPEG if image else MP4)
            self.assertEqual((kind,mime),('image','image/jpeg') if image else ('video','video/mp4'))
            self.assertEqual((digest,size,status,link),(sha256(raw).hexdigest(),len(raw),'ready',None))
        with self.assertRaises(ValueError):
            self.post(fixture(**inbound(sha256='a'*64)))
        with self.assertRaises(ValueError):
            self.post(fixture(peer=OTHER,**inbound()))
        self.assertEqual(len(self.rows()),2)

    def test_download_never_holds_inbox_or_resends(self):
        a=fixture(**inbound())
        self.post(a)
        def during_download(info, key):
            self.assertEqual(self.post(a)['duplicates'],1)
            self.assertEqual(self.post(fixture(mid='text'))['messages'],1)
            self.assertFalse(assets.process_one(self.root))
            return JPEG
        self.download.side_effect=during_download
        with ThreadPoolExecutor(4) as pool:
            self.assertEqual(sum(pool.map(assets.process_one,[self.root]*6)),1)
        self.assertEqual(assets.stats(self.root)['ready'],1)
        self.assertEqual(self.download.call_count,1)

    def test_status_queries_during_parallel_download(self):
        for n in range(12):
            self.post(fixture(mid=str(n), **inbound()))
        def task(n):
            if n % 3 == 0:
                return assets.process_one(self.root)
            return sum(assets.stats(self.root).values())==12
        with ThreadPoolExecutor(5) as pool:
            self.assertTrue(all(pool.map(task,range(36))))
        self.assertEqual(assets.stats(self.root)['ready'],12)
        self.assertEqual(self.download.call_count,12)

    def test_retry_key_and_expiry(self):
        a=fixture(**inbound())
        self.post(a)
        self.download.side_effect=[OSError('temporary'),b'damaged',assets.ycloud_media.MediaError('credential'),JPEG]
        for t in (NOW,NOW+4,NOW+30):
            self.time.return_value=t
            self.assertTrue(assets.process_one(self.root))
            self.assertEqual(self.post(a)['duplicates'],1)
            self.assertFalse(assets.process_one(self.root))
            self.assertEqual(self.rows()[0][5],None)
        self.assertTrue(assets.process_one(self.root, 'not-a-credential'))
        self.assertEqual(self.rows()[0][5],JPEG)
        self.post(fixture(mid='b',**inbound()))
        self.time.return_value=NOW+7*86400
        self.assertTrue(assets.process_one(self.root))
        self.assertFalse(assets.process_one(self.root))
        self.assertEqual(assets.stats(self.root),{'ready':1,'pending':0,'expired':1})
        self.assertEqual(self.download.call_count,4)
        self.assertTrue(all(r[-1] is None for r in self.rows()))


if __name__ == '__main__':
    unittest.main()
