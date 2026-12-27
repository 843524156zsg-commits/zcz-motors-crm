"""真实队列与附件逻辑，临时 SQLite、虚构快照、签收模拟。导入前替换业务数据模块。"""
from datetime import datetime, timezone
from hashlib import sha256
import importlib
import json
from pathlib import Path
import sqlite3
import sys
import tempfile
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from direct_worker import Worker

NOW=1800000000
KEY='1-0101B'
PEER='+12025550101'
VERSION='a'*18
ZH='车价是 12000 美元。'
EN='The price is USD 12000.'


def digest(data):
    return sha256(data).hexdigest()


class WorkerTests(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        db=Path(temp.name)/'sandbox.sqlite3'
        self.row=dict(key=KEY,waLinked=True,phone=PEER,category='reply',language='英语',ver=1,revision=VERSION,
                      dialog=[],acts=[],mobileRevision='fixture',guard='',locked='',lastIn='2026-01-01T07:00')
        fake=SimpleNamespace(DB=db,KEY_RE=r'[1-9][0-9]{0,3}-[0-9]{4}[A-Z]?',
                             now=lambda:datetime.fromtimestamp(NOW,timezone.utc),
                             signature=lambda x:digest(json.dumps(x,sort_keys=True).encode())[:18],
                             connect=lambda:sqlite3.connect(db),
                             readonly=lambda:sqlite3.connect(db.as_uri()+'?mode=ro',uri=True),
                             snapshot=lambda **kw:dict(rows=[self.row]),
                             normalize_phone=lambda key,phone:phone,daily_backup=lambda day:None)
        ad=lambda _:dict(firstAdModel='HOWO',firstAdVerified=True,firstAdSource='mock')
        p=patch.dict(sys.modules,{'crm':fake,'first_ad':SimpleNamespace(fields=ad,assistant_scope=ad)})
        p.start()
        self.addCleanup(p.stop)
        for m in ('assistant_queue','reply_media'):
            sys.modules.pop(m,None)
        self.aq=importlib.import_module('assistant_queue')
        self.media=importlib.import_module('reply_media')
        self.reviews=[]
        self.info=dict(key=KEY,peer=PEER,own='+642100006501',operator='Henry',authorized=True,
                       firstAdModel='HOWO',firstAdVerified=True,identityVerified=True,boundariesVerified=True,
                       conversationVerified=True,language='en',session='test',latestId='live-1',
                       checkedAt=NOW,lastInboundAt=NOW-3,revision=VERSION,free=True,protected=False)
        self.verify=Mock(side_effect=lambda item:dict(self.info,job=item['id'],media=self.reviews))
        self.translate=Mock(return_value=EN)
        self.dispatch=Mock(side_effect=self.receipt)
        self.sync=Mock(return_value=True)
        self.lease=Mock(return_value=True)
        self.worker=Worker(self.verify,self.translate,self.dispatch,self.sync,exclusive=self.lease,clock=lambda:NOW)

    def submit(self,mode='reply',text=ZH,attachments=()):
        req=dict(key=KEY,mode=mode,text=text,ver=1,revision=VERSION,nonce=mode)
        for i,kind in enumerate(attachments):
            uid='aaaaaaaa-aaaa-aaaa-aaaa-%012d'%i
            mime,head=('image/jpeg',b'\xff\xd8\xff') if kind=='image' else ('video/mp4',b'\0\0\0\x18ftyp')
            src=head+b'original-fixture'+bytes([i])
            final=head+b'reviewed-fixture'+bytes([i])
            self.media.put(dict(key=KEY,uploadId=uid,kind=kind,mime=mime,size=len(src),part=0,total=1),src,'team')
            req.setdefault('mediaIds',[]).append(uid)
            self.reviews.append(dict(id=uid,mime=mime,data=final,sha256=digest(final),sourceSha256=digest(src),
                                     reviewedBy='Derek',plateCheck='masked',metadataRemoved=True,attachment='unpriced',
                                     allFramesReviewed=True,coverReviewed=True))
        item=self.aq.submit(req,mobile_revision='fixture')['item']
        for review in self.reviews:
            review['job']=item['id']
        return item

    def receipt(self,job,peer,session,latest_id,parts):
        return dict(job=job,peer=peer,session=session,verified=True,receipts=[
            dict(nonce=p['nonce'],mid='wamid.fixture'+str(i),state='delivered' if i==0 else 'sent')
            for i,p in enumerate(parts)])

    def state(self):
        return self.aq.agenda()['items'][-1]['state']

    def test_default_off_exclusive_and_no_ask_draft(self):
        self.submit('ask')
        self.submit('draft')
        self.assertEqual(Worker(self.verify,self.translate,self.dispatch,self.sync).tick(),'disabled')
        self.assertEqual(self.worker.tick(),'idle')
        self.verify.assert_not_called()
        self.dispatch.assert_not_called()

    def test_literal_price_authorized_by_salesperson_and_sync_only_retry(self):
        self.submit()
        self.sync.side_effect=[RuntimeError(),True]
        self.assertEqual(self.worker.tick(),'delivered')
        self.assertTrue(self.worker.sync_due)
        self.assertEqual(self.worker.tick(),'idle')
        self.assertFalse(self.worker.sync_due)
        self.translate.assert_called_once_with(ZH,'en')
        self.assertEqual(self.dispatch.call_count,1)
        self.assertEqual(self.dispatch.call_args.kwargs['parts'][0]['text'],EN)
        self.assertEqual(self.aq.agenda()['items'][0]['foreign'],EN)
        self.assertEqual(self.sync.call_count,2)

    def test_only_confirmed_sync_releases_the_next_cycle(self):
        self.submit()
        self.sync.side_effect=[None,{'ok':False},0,{'ok':True}]
        self.assertEqual(self.worker.tick(),'delivered')
        self.assertTrue(self.worker.sync_due)
        self.assertEqual(self.worker.tick(),'sync_pending')
        self.assertEqual(self.worker.tick(),'sync_pending')
        self.assertEqual(self.worker.tick(),'idle')
        self.assertFalse(self.worker.sync_due)
        self.dispatch.assert_called_once()
        self.assertEqual(self.sync.call_count,4)

    def test_bad_registration_result_freezes_job_without_reposting(self):
        self.submit()
        with patch.object(self.aq,'finish',return_value={'ok':False}):
            self.assertEqual(self.worker.tick(),'frozen')
        self.assertEqual(self.state(),'claimed')
        self.assertEqual(self.worker.tick(),'idle')
        self.dispatch.assert_called_once()
        self.sync.assert_called_once()

    def test_no_claim_for_invalid_or_changed_evidence(self):
        self.submit()
        for diff in [dict(own=PEER),dict(peer='+13125550101'),dict(firstAdVerified=False),dict(protected=True),
                     dict(free=False),dict(authorized=False),dict(operator='Other'),dict(lastInboundAt=NOW-86400),
                     dict(checkedAt=NOW-16),dict(session=''),dict(language='und'),dict(boundariesVerified=False)]:
            with patch.dict(self.info,diff):
                self.assertEqual(self.worker.tick(),'manual')
                self.assertEqual(self.state(),'queued')
        self.translate.return_value='The price is USD 9900.'
        self.assertEqual(self.worker.tick(),'manual')
        self.translate.side_effect=ValueError('unavailable')
        self.assertEqual(self.worker.tick(),'manual')
        self.dispatch.assert_not_called()
        self.assertEqual(self.state(),'queued')

    def test_another_handler_claim_wins(self):
        task=self.submit()
        def race(*args):
            self.aq.claim(task['id'])
            return EN
        self.translate.side_effect=race
        self.assertEqual(self.worker.tick(),'busy')
        self.assertEqual(self.state(),'claimed')
        self.assertEqual(self.worker.tick(),'idle')
        self.dispatch.assert_not_called()
        self.sync.assert_not_called()

    def test_changed_peer_session_after_claim_returns_safely(self):
        self.submit()
        self.verify.side_effect=lambda item:dict(self.info,job=item['id'],session=item['state'])
        self.assertEqual(self.worker.tick(),'needs_info')
        self.assertEqual(self.state(),'needs_info')
        self.dispatch.assert_not_called()

    def test_unknown_receipt_or_exception_freezes_without_second_dispatch(self):
        self.submit()
        self.dispatch.side_effect=TimeoutError()
        self.assertEqual(self.worker.tick(),'uncertain')
        self.assertEqual(self.worker.tick(),'idle')
        self.assertEqual(self.state(),'uncertain')
        self.assertEqual(self.dispatch.call_count,1)

    def test_acceptance_is_not_proof(self):
        self.submit()
        def accepted(**kw):
            evidence=self.receipt(**kw)
            evidence['receipts'][0]['state']='accepted'
            return evidence
        self.dispatch.side_effect=accepted
        self.assertEqual(self.worker.tick(),'uncertain')
        self.assertEqual(self.state(),'uncertain')

    def test_media_no_original_no_missing_mask_single_caption(self):
        self.submit(attachments=['image','image'])
        last=self.reviews[-1]
        for change in [dict(plateCheck='partial'),dict(metadataRemoved=False),dict(sha256='wrong'),
                       dict(data=b'\xff\xd8\xfforiginal-fixture\x01',sha256=last['sourceSha256'])]:
            with patch.dict(last,change):
                self.assertEqual(self.worker.tick(),'manual')
                self.assertEqual(self.state(),'queued')
        self.assertEqual(self.worker.tick(),'sent')
        self.assertEqual(self.state(),'sent')
        parts=self.dispatch.call_args.kwargs['parts']
        self.assertEqual([p['text'] for p in parts],[EN,''])
        self.assertTrue(all(b'original' not in p['data'] for p in parts))

    def test_video_review_required_no_caption_added(self):
        self.submit(text='',attachments=['video'])
        with patch.dict(self.reviews[0],allFramesReviewed=False):
            self.assertEqual(self.worker.tick(),'manual')
        self.assertEqual(self.worker.tick(),'delivered')
        self.translate.assert_not_called()
        self.assertEqual(self.dispatch.call_args.kwargs['parts'][0]['text'],'')

    def test_partial_delivery_is_not_retried(self):
        self.submit(text='',attachments=['image','image'])
        def partial(**kw):
            result=self.receipt(**kw)
            result['receipts'].pop()
            return result
        self.dispatch.side_effect=partial
        self.assertEqual(self.worker.tick(),'uncertain')
        self.assertEqual(self.worker.tick(),'idle')
        self.assertEqual(self.dispatch.call_count,1)

    def test_poll_or_wake_cycle(self):
        self.submit()
        stop=threading.Event()
        wake=Mock()
        wake.wait.side_effect=lambda _:stop.set()
        self.worker.run(stop,wake)
        wake.wait.assert_called_once_with(2)
        self.assertEqual(self.state(),'delivered')
