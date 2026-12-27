"""只用隔离临时库和合成事件，验证正式客户与测试对端互不混用。"""
from contextlib import closing
from unittest.mock import patch
import unittest

import archive
import crm
import handoff
import test_crm
import test_whatsapp_events as fixtures
import whatsapp_events as wa
from 同步快查 import brief, detect

TEST = '+64210005701'
OTHER = '+64219995701'
VARIANTS = [TEST, TEST[1:], '021 000 5701', '0064-21-000-5701', '+64 (0)21 000 5701',
            '\u200e+64 21 000 5701\u200f', '０２１０００５７０１']


class OfficialTest(unittest.TestCase):
    def setUp(self):
        test_crm.CRMTest.setUp(self)
        history=patch.object(archive.history_sources,'collect',return_value={})
        history.start()
        self.addCleanup(history.stop)
        for k in ('64-5701','64-5701A'):
            self.index[k]=crm.plan.row(k)

    def test_only_exact_number_is_rejected_for_creation_and_binding(self):
        for number in VARIANTS:
            self.assertTrue(wa.is_test_number(number))
            with self.assertRaisesRegex(ValueError,'测试号码'):
                crm.normalize_phone('64-5701',number)
            with self.assertRaisesRegex(ValueError,'测试号码'):
                crm.bind_phone(dict(key='64-5701',phone=number,previous=''))
        for value in ('5701','64-5701','64-5701A',OTHER,'+992111115701',TEST+'0','note '+TEST):
            self.assertFalse(wa.is_test_number(value))
        self.assertEqual(crm.normalize_phone('64-5701A',OTHER),OTHER)
        with self.assertRaisesRegex(ValueError,'测试号码'):
            crm.save(dict(self.new,key='64-5701B',phone=TEST))

    def test_legacy_binding_stays_in_storage_but_not_totals_lookup_or_jobs(self):
        with closing(crm.connect()) as con,con:
            crm.put_phone(con,'64-5701A',OTHER)
            con.execute('INSERT INTO wa_numbers VALUES (?,?)',('64-5701',TEST))
        model=crm.snapshot()
        self.assertEqual(model['index'],1)
        self.assertEqual([r['key'] for r in model['rows']],['64-5701A'])
        visible=handoff.workspace(model,lookup=True)
        self.assertEqual([r['key'] for r in visible['directRows']],['64-5701A'])
        self.assertFalse(visible['rows'])
        self.assertEqual(crm.local_contacts()[1]['64-5701'],TEST)
        with self.assertRaises(ValueError):crm.ensure_visible('64-5701')

    def test_quick_check_skips_test_before_unknown_number_and_preserves_indexes(self):
        now='2026-12-28T09:00'
        rows=[dict(key='64-5701',waLinked=True,phone=TEST)]
        items=[[s,now,'in','synthetic'] for s in VARIANTS+[OTHER]]
        self.assertEqual(detect(rows,items,now),{'核对数':1,'需处理':[[len(VARIANTS),'核实新号或重号']]})
        with self.assertRaises(ValueError):brief(rows,'64-5701')


class HookTest(unittest.TestCase):
    setUp=fixtures.EventTests.setUp
    submit=fixtures.EventTests.submit

    def test_verified_test_only_batches_do_not_open_store(self):
        for peer in VARIANTS:
            result=self.submit(fixtures.change([fixtures.message('a',peer=peer)]),
                               fixtures.change(echoes=[fixtures.message('b',out=True,peer=peer)]),
                               fixtures.change(statuses=[fixtures.receipt('b','read',peer=peer)]))
            self.assertEqual(result,dict(accepted=True,messages=0,receipts=0,duplicates=0))
        self.assertFalse(list(self.root.iterdir()))

    def test_other_customer_same_suffix_is_processed_once(self):
        body=fixtures.change([fixtures.message('test',peer=TEST),fixtures.message('keep',peer=OTHER)])
        self.assertEqual(self.submit(body)['messages'],1)
        self.assertEqual(self.submit(body)['duplicates'],1)
        self.assertEqual(len(wa.candidates([],self.root)),1)
        rows=[dict(key='64-5701A',waLinked=True,phone=OTHER),dict(key='64-5701',waLinked=True,phone=TEST)]
        self.assertEqual(list(wa.grouped(rows,self.root)),['64-5701A'])
        old=[(TEST,fixtures.BASE,'in','synthetic','','text',None)]
        with patch.object(wa,'_records',return_value=old):
            self.assertFalse(wa.candidates([],self.root))
            self.assertFalse(wa.grouped(rows,self.root))

    def test_business_line_cannot_be_test_line_even_if_metadata_is_missing(self):
        for number in VARIANTS:
            event=fixtures.change([fixtures.message('a',peer=OTHER)])
            event['value']['metadata']['display_phone_number']=number
            with self.assertRaises(PermissionError):self.submit(event)
            del event['value']['metadata']['display_phone_number']
            event['value']['messages'][0]['to']=number
            with self.assertRaises(PermissionError):self.submit(event)
        self.assertFalse(list(self.root.iterdir()))


if __name__=='__main__':
    unittest.main()
