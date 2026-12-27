"""Synthetic queue and private temp directory only."""
import json
import unittest
from unittest.mock import patch
import assistant_queue as aq
import crm
import sales_reconcile as sr
import test_crm
import test_ycloud_crm as sample

JOB='aq_'+'a'*20
MID='wamid.a'
PEER='+12025550101'
NOW=1800000000


class TestReconcile(unittest.TestCase):
    def setUp(self):
        test_crm.CRMTest.setUp(self)
        self.row=dict(key='1-0101',phone=PEER,waLinked=True)
        for p in (patch.object(crm,'snapshot',return_value=dict(rows=[self.row])),
                  patch.object(sr.time,'time',return_value=NOW)):
            p.start()
            self.addCleanup(p.stop)
        self.job=dict(id=JOB,mode='reply',key=self.row['key'],text='你好',_binding=aq._binding(self.row,JOB))
        with aq._writer() as db:
            db.execute('INSERT INTO aq_jobs VALUES(?,?,?,?)',(JOB,self.row['key'],'reply',json.dumps(self.job)))
            db.execute('INSERT INTO aq_previews VALUES(?,?)',(JOB,crm.signature([self.row['key'],'你好','hello'])))
            aq._event(db,self.job,'sent','已发送','hello')

    def put(self,mid=MID):
        sr.remember(JOB,PEER,'provider',mid,'101','202',NOW)

    def test_restore(self):
        self.assertFalse(sr.restore())
        self.put()
        self.put()
        self.assertEqual(sr.restore()[JOB][1:],(PEER,'hello','provider',MID,'101','202',NOW))
        with self.assertRaises(ValueError):self.put('wamid.b')
        with patch.object(sr.time,'time',return_value=NOW+86400):
            self.assertFalse(sr.restore())
        self.row['phone']='+12025560101'
        self.assertFalse(sr.restore())

    def test_uncertain(self):
        with aq._writer() as db:
            aq._event(db,self.job,'uncertain','待核','hello')
        self.put('')
        self.assertEqual(sr.restore()[JOB][4],'')
        self.put()
        self.assertEqual(sr.restore()[JOB][4],MID)

    def test_failed(self):
        self.put()
        args=(JOB,MID,PEER,self.root)
        self.assertFalse(sr.failed(*args))
        with patch.object(sr.sales_receipt,'status',return_value='failed'):
            self.assertFalse(sr.failed(JOB,'wamid.b',PEER,self.root))
            self.assertFalse(sr.failed(JOB,MID,'+12025560101',self.root))
            self.assertTrue(sr.failed(*args))
            self.assertFalse(sr.failed(*args))
            self.assertEqual(sr.restore()[JOB][0]['state'],'uncertain')
            aq.finish(JOB,'delivered','已送达')
            self.assertFalse(sr.failed(*args))
            self.assertEqual(sr.restore()[JOB][0]['state'],'delivered')
            aq.finish(JOB,'read')
            self.assertFalse(sr.failed(*args))
            self.assertFalse(sr.restore())

    def test_only_verified_failure_and_no_downgrade_after_signed_delivery(self):
        self.put()
        args=(JOB,MID,PEER,self.root)
        def post(state):
            event=sample.fixture(sample.yc.UPDATE,status=state)
            sample.crm_in.receive(*sample.signed(event),secret=sample.SECRET,waba_id='101',
                                  phone_number_id='202',own=sample.OWN,root=self.root,now=sample.NOW)
        post('sent')
        self.assertFalse(sr.failed(*args))
        post('failed')
        self.assertTrue(sr.failed(*args))
        post('delivered')
        aq.finish(JOB,'sent','待核')
        self.assertFalse(sr.failed(*args))
