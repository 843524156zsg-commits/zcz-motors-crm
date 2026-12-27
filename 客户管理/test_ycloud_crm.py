"""离线合成通知。所有收件库均为测试专用临时目录。"""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import hmac
from http.client import HTTPMessage
import json
from pathlib import Path
import tempfile
import unittest

import handoff
import whatsapp_events as wa
import ycloud_crm as crm_in
from 销售助手 import ycloud_in as yc


NOW = 1800000123
OWN, PEER, OTHER = '+12025550100', '+12025550101', '+13125550101'
TEST = '+64210005701'
KEY = '1-0101B'
SECRET = b'example-not-a-credential'
ROW = dict(key=KEY, phone=PEER, waLinked=True)


def stamp(t):
    return datetime.fromtimestamp(t, timezone.utc).isoformat().replace('+00:00', '.716Z')


def fixture(typ=yc.INBOUND, mid='a', peer=PEER, at=NOW, **fields):
    incoming = typ == yc.INBOUND
    source = {'id': 'fake-id', 'wamid': 'wamid.' + mid, 'wabaId': '101',
              'from': peer if incoming else OWN, 'to': OWN if incoming else peer,
              'type': 'text', 'text': {'body': 'Hello!'}, 'sendTime': stamp(at)}
    source.update(fields)
    return {'id': 'event-' + mid, 'apiVersion': 'v2', 'createTime': stamp(NOW), 'type': typ,
            'whatsappInboundMessage' if incoming else 'whatsappMessage': source}


def signed(event, when=NOW):
    body = event if isinstance(event, bytes) else json.dumps(event).encode()
    sig = hmac.digest(SECRET, str(when).encode() + b'.' + body, 'sha256').hex()
    hdr = HTTPMessage()
    hdr.add_header('content-type', 'application/json; charset=utf-8')
    hdr.add_header('YCloud-Signature', f't={when},s={sig}')
    return body, hdr


class TestYCloudCRM(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.config = dict(root=self.root, secret=SECRET, own=OWN, waba_id='101',
                           phone_number_id='202', now=NOW)

    def post(self, event, **overrides):
        return crm_in.receive(*signed(event), **dict(self.config, **overrides))

    def lines(self):
        return wa.grouped([ROW], self.root).get(KEY, [])

    def test_identity_signature_time_and_duplicate_header_required(self):
        body, hdr = signed(fixture())
        for packet in [(body+b' ', hdr), signed(fixture(),NOW-301), signed(fixture(),NOW+301)]:
            with self.assertRaises(PermissionError):
                crm_in.receive(*packet, **self.config)
        hdr.add_header('YCloud-Signature', hdr['YCloud-Signature'])
        with self.assertRaises(PermissionError):
            crm_in.receive(body, hdr, **self.config)
        for event in (fixture(wabaId='202'),fixture(phoneNumberId='303'),fixture(to=OTHER),
                      fixture(yc.UPDATE, status='accepted', **{'from': OTHER}),
                      fixture(yc.ECHO, **{'from': PEER}),dict(fixture(), wabaId='100')):
            with self.assertRaises(PermissionError):
                self.post(event)
        self.assertFalse(list(self.root.iterdir()))

    def test_malformed_or_mixed_events_never_echo_customer_data(self):
        for event in (b'{"type":"test","type":"test"}', fixture(peer='0101'), fixture(wamid=None),
                      fixture(at=NOW+301),fixture(historyContext={}),fixture(status='delivered'),
                      dict(fixture(), apiVersion='other'),dict(fixture(), whatsappMessage={}),
                      fixture(yc.UPDATE, status='sent',errorMessage=PEER),
                      fixture(yc.UPDATE, status='read', wamid=None),fixture(yc.ECHO,status='accepted')):
            with self.assertRaises(ValueError) as error:
                self.post(event)
            self.assertNotIn(PEER,str(error.exception))
        self.assertFalse(list(self.root.iterdir()))

    def test_ignored_and_test_only_never_open_inbox(self):
        for event in (dict(type=yc.HISTORY),fixture(groupId='test'),fixture(recipientType='group'),
                      fixture(yc.UPDATE,status='accepted',wamid=None)):
            self.assertEqual(self.post(event),dict(messages=0,receipts=0,duplicates=0,
                                                   ignored=True,test=False,kind='ignored',stamp=0))
        for peer in (TEST, '+640210005701'):
            for typ, kind in [(yc.INBOUND,'in'),(yc.ECHO,'echo'),(yc.UPDATE,'receipt')]:
                params = dict(status='read',readTime=stamp(NOW)) if typ==yc.UPDATE else {}
                self.assertEqual(self.post(fixture(typ,peer=peer,**params)),
                                 dict(messages=0,receipts=0,duplicates=0,
                                      ignored=True,test=True,kind=kind,stamp=NOW))
        with self.assertRaises(PermissionError):
            self.post(fixture(to=TEST), own=TEST)
        self.assertFalse(list(self.root.iterdir()))
        self.assertEqual(self.post(fixture(peer='+12025555701'))['messages'],1)

    def test_unique_full_binding_and_only_after_real_return(self):
        result = self.post(fixture(at=NOW-2))
        self.assertEqual(result,dict(messages=1,receipts=0,duplicates=0,
                                     test=False,ignored=False,kind='in',stamp=NOW-2))
        self.post(fixture(mid='b',peer=OTHER))
        self.assertEqual(len(self.lines()),1)
        self.assertFalse(wa.grouped([ROW,dict(ROW,key='1-0101')],self.root))
        self.assertEqual(len(wa.candidates([ROW],self.root)),1)
        self.assertNotIn(OTHER,str(wa.candidates([ROW],self.root)))
        self.post(fixture(yc.ECHO,'c',at=NOW-1,status='sent'))
        self.assertFalse(handoff.qualified_at({},self.lines()))
        self.post(fixture(mid='d',text={'body':'Thanks!'}))
        self.assertTrue(handoff.qualified_at({},self.lines()))
        self.assertEqual([line['side'] for line in self.lines()],['in','out','in'])
        self.assertTrue(all(not a['sent'] and a['archiveOnly'] for a in wa.journal([ROW],self.root)[KEY]))

    def test_receipts_out_of_order_replay_and_wrong_direction(self):
        status=fixture(yc.UPDATE,status='read',readTime=stamp(NOW-2))
        self.assertEqual(self.post(status)['stamp'],NOW-2)
        self.assertEqual(self.post(status)['duplicates'],1)
        self.assertFalse(self.lines())
        for event in (fixture(),fixture(yc.ECHO,peer=OTHER)):
            with self.assertRaises(ValueError):
                self.post(event)
        self.post(fixture(yc.ECHO,at=NOW-3))
        self.post(fixture(yc.UPDATE,status='delivered',deliverTime=stamp(NOW-3)))
        self.assertEqual(self.lines()[0]['state'],'已读')
        self.post(fixture(mid='b'))
        with self.assertRaises(ValueError):
            self.post(fixture(yc.UPDATE,'b',status='sent'))
        with self.assertRaises(ValueError):
            self.post(fixture(yc.UPDATE,peer=OTHER,status='sent'))

    def test_payload_types_keep_original_or_placeholder_without_external_assets(self):
        self.post(fixture(type='image',image={'id':'fake','caption':'Vehicle?', 'link':'ignore.me'}))
        self.post(fixture(mid='b',at=NOW+1,type='video',video={'id':'fake'}))
        self.post(fixture(mid='c',at=NOW+2,type='interactive',
                          interactive={'type':'button_reply','button_reply':{'title':'Yes!'}}))
        self.post(fixture(mid='d',at=NOW+3,type='unknown'))
        lines=self.lines()
        self.assertEqual([line['original'] for line in lines],['Vehicle?','','Yes!',''])
        self.assertEqual(lines[1]['zh'],'视频待核')
        self.assertEqual(lines[-1]['side'],'note')
        self.assertNotIn('ignore.me',str(lines))

    def test_concurrent_duplicate_delivery_and_conflict(self):
        with ThreadPoolExecutor(4) as pool:
            results=list(pool.map(self.post,[fixture()]*8))
        self.assertEqual(sum(r['messages'] for r in results),1)
        self.assertEqual(sum(r['duplicates'] for r in results),7)
        with self.assertRaises(ValueError):
            self.post(fixture(text={'body':'changed'}))
        with self.assertRaises(PermissionError):
            self.post(fixture(mid='other',wabaId='303'),waba_id='303')
        self.assertEqual(len(self.lines()),1)

    def test_meta_ycloud_same_wamid_deduplicates(self):
        raw,hdr=signed(fixture())
        body=yc.normalize(raw,hdr,SECRET,'101','202',OWN,now=NOW)
        headers={'Content-Type':'application/json',
                 'X-Hub-Signature-256':'sha256='+hmac.digest(SECRET,body,'sha256').hex()}
        self.post(fixture())
        result=wa.receive(body,headers,app_secret=SECRET,waba_id='101',
                          phone_number_id='202',root=self.root)
        self.assertEqual(result['duplicates'],1)
        self.assertEqual(len(self.lines()),1)


if __name__ == '__main__':
    unittest.main()
