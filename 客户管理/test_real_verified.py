"""合成签名和手机凭证。临时库，使用正式队列检查，不读取正式数据、不联网。"""
from contextlib import closing
from datetime import datetime, timezone
from hashlib import sha256
import hmac
import json
import sqlite3
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import direct_worker
import real_verified as rv
import test_direct_worker as fixture
import whatsapp_events as wa
import ycloud_crm as inbound
from 销售助手 import ycloud_in as yc

NOW=fixture.NOW
PEER,KEY=fixture.PEER,fixture.KEY
UID='11111111-bbbb-cccc-dddd-000000000001'
SECRET=b'synthetic-only'
WABA,LINE='101','202'
OWN='+12025550100'


def digest(value):
    return sha256(json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(',',':')).encode()).hexdigest()


def signed(root,mid,text,at,outgoing=False):
    ts=datetime.fromtimestamp(at,timezone.utc).isoformat()
    source={'id':'synthetic','wamid':'wamid.'+mid,'type':'text','text':{'body':text},'sendTime':ts,
            'from':OWN if outgoing else PEER,'to':PEER if outgoing else OWN,'wabaId':WABA,'phoneNumberId':LINE}
    event={'id':'event-'+mid,'apiVersion':'v2','type':yc.ECHO if outgoing else yc.INBOUND,'createTime':ts,
           'whatsappMessage' if outgoing else 'whatsappInboundMessage':source}
    raw=json.dumps(event).encode()
    proof=hmac.digest(SECRET,str(NOW).encode()+b'.'+raw,'sha256').hex()
    headers={'Content-Type':'application/json','YCloud-Signature':f't={NOW},s={proof}'}
    inbound.receive(raw,headers,secret=SECRET,waba_id=WABA,phone_number_id=LINE,own=OWN,root=root,now=NOW)


class EvidenceTests(unittest.TestCase):
    receipt=fixture.WorkerTests.receipt

    def setUp(self):
        fixture.WorkerTests.setUp(self)
        self.root=self.aq.crm.DB.parent
        for mod in (rv,direct_worker):
            change=patch.object(mod,'_OWN',OWN)
            change.start()
            self.addCleanup(change.stop)
        signed(self.root,'a','Price?',NOW-190)
        signed(self.root,'b','Which vehicle?',NOW-119,True)
        signed(self.root,'c','How much for HOWO?',NOW-3)
        self.mobile=SimpleNamespace(verified_operator=Mock(return_value='Henry'),
                                    _rows=lambda model,only:model['rows'])
        sys.modules['mobile_actions']=self.mobile
        self.row.update(lastIn=wa._at(NOW-3),lastOut=wa._at(NOW-119),latest=wa._at(NOW-3),lastSide='in',
                        firstAdModel='HOWO',firstAdVerified=True,firstAdSource='mock',owner='Frank',
                        dialog=wa.grouped([self.row],self.root)[KEY])
        body=dict(mode='reply',nonce=UID,key=KEY,ver=1,revision='fixture',text=fixture.ZH)
        self.item=self.aq.submit(dict(body,revision=fixture.VERSION),mobile_revision='fixture')['item']
        self.path=self.root/'手机操作回执.sqlite3'
        fields=[self.item.get(k) for k in ('id','key','mode','revision','ver','text','mediaIds','reviewOnce')]
        original=digest(['assistant',body])
        proof=digest(['zcz-mobile-reply-v1',UID,'Henry',original,fields])
        with closing(sqlite3.connect(self.path)) as db,db:
            db.execute('CREATE TABLE receipts(uid TEXT,digest TEXT,job TEXT,operator TEXT,approval_digest TEXT)')
            db.execute('INSERT INTO receipts VALUES(?,?,?,?,?)',(UID,original,self.item['id'],'Henry',proof))
        latest=sha256(b'wamid.c').hexdigest()
        self.live=dict(job=self.item['id'],peer=PEER,own=OWN,waba_id=WABA,phone_number_id=LINE,
                       latestId=latest,lastInboundId=latest,languageSourceId=latest,session='fixture-session',
                       protected=False,boundariesVerified=True,caughtUp=True,language='en',
                       firstAdModel='HOWO',firstAdSource='mock',checkedAt=NOW-2)
        self.cost=dict(job=self.item['id'],peer=PEER,session='fixture-session',lastInboundId=latest,
                       checkedAt=NOW-1,free=True,expiresAt=NOW+1200)
        self.people={'Frank','Henry','Derek'}
        self.evidence=rv.VerifiedInfo(waba_id=WABA,phone_number_id=LINE,roster=lambda:self.people,
                                      conversation=Mock(return_value=self.live),clock=lambda:NOW,
                                      free_window=Mock(return_value=self.cost))

    def denied(self):
        with self.assertRaises(ValueError) as error:
            self.evidence(self.item)
        self.assertNotIn(PEER,str(error.exception))
        self.assertEqual(self.aq.agenda()['items'][0]['state'],'queued')

    def test_verified_context_is_readonly_and_operator_is_not_owner(self):
        def files():
            return {p:p.read_bytes() for p in self.root.rglob('*') if p.is_file()}
        before=files()
        result=self.evidence(self.item)
        self.assertEqual(result['operator'],'Henry')
        self.assertEqual(result['lastInboundAt'],NOW-3)
        self.assertEqual(result['checkedAt'],NOW-2)
        self.assertEqual(result['peer'],PEER)
        self.assertEqual(before,files())
        self.assertEqual(self.aq.pending()['items'][0]['id'],self.item['id'])

    def test_worker_integration_with_simulated_dispatch(self):
        self.worker.verified_info=self.evidence
        self.assertEqual(self.worker.tick(),'delivered')
        self.assertEqual(self.mobile.verified_operator.call_count,2)
        self.dispatch.assert_called_once()

    def test_no_identity_no_owner_substitution_or_stale_ticket(self):
        with patch.object(self.mobile,'verified_operator',return_value='Frank'):
            self.denied()
        self.people.remove('Henry')
        self.denied()
        self.people.add('Henry')
        with closing(sqlite3.connect(self.path)) as db,db:
            db.execute("UPDATE receipts SET approval_digest='stale'")
        self.denied()
        self.path.unlink()
        self.denied()
        self.assertFalse(self.path.exists())

    def test_boundaries_language_ad_and_fresh_original_required(self):
        for change in (dict(caughtUp=False),dict(protected=True),dict(language='mn'),dict(languageSourceId='old'),
                       dict(firstAdSource='other'),dict(firstAdModel='other'),dict(boundariesVerified=False),
                       dict(checkedAt=NOW-16),dict(own=PEER),dict(waba_id='303'),dict(peer='+13125550101'),
                       dict(lastInboundId='unknown'),dict(latestId='unknown')):
            with patch.dict(self.live,change):
                self.denied()

    def test_fee_must_correspond_to_same_verified_inbound(self):
        for change in (dict(free=False),dict(free=1),dict(peer=OWN),dict(session='old'),dict(job='other'),
                       dict(checkedAt=NOW-60),dict(expiresAt=NOW),dict(expiresAt=NOW+86400),
                       dict(lastInboundId='other')):
            with patch.dict(self.cost,change):
                self.denied()

    def test_same_tail_stale_local_revision_and_changed_conversation(self):
        for change in (dict(phone='+13125550101'),dict(waLinked=False),dict(locked='人工接手'),
                       dict(revision='b'*18),dict(lastSide='out')):
            with patch.dict(self.row,change):
                self.denied()
        signed(self.root,'d','Later inquiry',NOW-1)
        self.denied()

    def test_scope_and_same_second_ambiguity(self):
        with patch.object(self.evidence,'scope','unknown'):
            self.denied()
        signed(self.root,'duplicate-time','Same second',NOW-3)
        self.denied()
