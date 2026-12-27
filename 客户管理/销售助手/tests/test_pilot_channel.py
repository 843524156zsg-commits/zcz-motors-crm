"""Synthetic YCloud pilot checks. Temporary folders, fake identities and in-memory HTTPS."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from http.client import HTTPMessage
from pathlib import Path
from unittest.mock import patch
import hmac
import json
import ssl
import tempfile
import unittest

import pilot_channel as pc
import ycloud_in as yc

OWN = '+6490000000'
PEER = '+64000005701'
OTHER = '+64100005701'
KEY = 'synthetic-api-credential'
SECRET = b'synthetic-hook-key-only'
NOW = 1760000000
PHONE = dict(id='203', wabaId='102', phoneNumber=OWN, status='CONNECTED', codeVerificationStatus='VERIFIED')
ACCOUNT = dict(id='102', accountReviewStatus='APPROVED')
PNG = b'\x89PNG\r\n\x1a\n' + b'SYNTHETIC'
VIDEO = b'\0\0\0\x18ftypmp42SYNTHETIC'


def stamp(epoch):
    return datetime.fromtimestamp(epoch, timezone.utc).isoformat()


def signed(event, now):
    now = int(now)
    raw = json.dumps(event, ensure_ascii=False).encode()
    sig = hmac.digest(SECRET, str(now).encode()+b'.'+raw, 'sha256').hex()
    headers = HTTPMessage()
    headers.add_header('Content-Type', 'application/json')
    headers.add_header('YCloud-Signature',f't={now},s={sig}')
    return raw, headers


def fixture(typ=yc.INBOUND, mid='msg', text='Салом', at=NOW, peer=PEER, **extra):
    inbound = typ == yc.INBOUND
    source = {'id':'yc-api-'+mid,'from':peer if inbound else OWN, 'to':OWN if inbound else peer,
              'wabaId':'102','phoneNumberId':'203','wamid':'wamid.'+mid,'sendTime':stamp(at),
              'type':'text','text':{'body':text},'updateTime':stamp(at)}
    if typ == yc.UPDATE and extra.get('status') in ('delivered','read'):
        source['deliverTime' if extra['status']=='delivered' else 'readTime'] = stamp(at)
    source.update(extra)
    eid = 'event-'+mid+'-'+typ+'-'+str(at)+'-'+source.get('status','')
    return {'type':typ, 'id':eid, 'createTime':stamp(at), 'apiVersion':'v2',
            'whatsappInboundMessage' if inbound else 'whatsappMessage':source}


def page(items, offset=0, total=None):
    return dict(items=items, limit=100, offset=offset, length=len(items),
                total=len(items) if total is None else total)


def accepted(mid='out', **extra):
    result = {'id':'yc-api-'+mid,'wamid':'wamid.'+mid,'from':OWN,'to':PEER,
              'type':'text','wabaId':'102','status':'accepted'}
    result.update(extra)
    return result


class Response:
    def __init__(self, data, status=200, mime='application/json'):
        self.raw = data if isinstance(data,bytes) else json.dumps(data).encode()
        self.status, self.mime = status, mime

    def getheader(self, key, default=None):
        return {'Content-Type': self.mime, 'Content-Length':str(len(self.raw))}.get(key,default)

    def read(self, n):
        return self.raw[:n]


class Transport:
    def __init__(self):
        self.calls, self.replies = [], []
        self.connections = self.closes = 0

    def __call__(self, host, port, *, context, timeout):
        assert (host,port)==('api.ycloud.com',443) and 0 < timeout <= 15
        assert context.check_hostname and context.verify_mode==ssl.CERT_REQUIRED
        self.connections += 1
        return self

    def set_debuglevel(self, level):
        assert level==0

    def request(self, method, path, headers, body):
        assert headers.pop('X-API-Key')==KEY and KEY not in path
        self.calls.append((method,path,headers,body))

    def getresponse(self):
        reply = self.replies.pop(0)
        if callable(reply):
            reply = reply()
        if isinstance(reply, Exception):
            raise reply
        return reply if isinstance(reply, Response) else Response(reply)

    def close(self):
        self.closes += 1


class PilotTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)/'pilot'
        self.now = NOW
        self.http = Transport()
        for p in (patch.object(pc,'TEST_PHONE',PEER),
                  patch('socket.create_connection',side_effect=AssertionError('no external connection'))):
            p.start()
            self.addCleanup(p.stop)
        self.app = self.create()
        self.addCleanup(lambda:self.assertEqual(self.http.connections,self.http.closes))

    def create(self, **kwargs):
        options = dict(own=OWN,api_key=KEY,secret=SECRET,enabled=True,
                       clock=lambda:self.now,connection_factory=self.http)
        options.update(kwargs)
        return pc.Pilot(self.root,**options)

    def verify(self):
        self.http.replies.extend([page([PHONE]),ACCOUNT])
        return self.app.verify()

    def post(self,event):
        return self.app.receive(*signed(event,self.now))

    def ready(self):
        self.verify()
        self.post(fixture())

    def test_off_by_default_and_verification_only(self):
        off = pc.Pilot(self.root,own=OWN,api_key=KEY,secret=SECRET,connection_factory=self.http)
        self.assertFalse(off.state()['verified'])
        with self.assertRaises(pc.PilotError):
            off.verify()
        with self.assertRaises(pc.PilotError):
            self.create(own='+12025550111').verify()
        with self.assertRaises(PermissionError):
            self.post(fixture())
        self.assertFalse(self.http.calls)
        self.assertFalse(self.root.exists())
        state = self.verify()
        self.assertTrue(state['verified'])
        self.assertFalse(state['canSend'])
        self.assertEqual([x[:2] for x in self.http.calls],[
            ('GET','/v2/whatsapp/phoneNumbers?page=1&limit=100&includeTotal=true'),
            ('GET','/v2/whatsapp/businessAccounts/102')])
        self.assertEqual((self.root/'pilot.sqlite3').stat().st_mode & 0o777,0o600)
        with self.assertRaises(pc.PilotError):
            self.app.send(nonce='one', text='no window')
        with self.assertRaises(pc.PilotError):
            self.app.upload('image',PNG,'image/png')
        self.assertEqual(len(self.http.calls),2)

    def test_pinned_account_exact_phone_get_distinct_from_otp(self):
        app=self.create(expected_waba='102')
        for otp in ('VERIFIED','NOT_VERIFIED','EXPIRED',None):
            self.http.replies.extend([dict(PHONE,codeVerificationStatus=otp),ACCOUNT])
            self.assertTrue(app.verify()['verified'])
            self.assertTrue(app.number_connected)
            self.assertFalse(app.state()['canSend'])
            self.assertEqual([x[:2] for x in self.http.calls[-2:]],[
                ('GET','/v2/whatsapp/phoneNumbers/102/%2B'+OWN[1:]),
                ('GET','/v2/whatsapp/businessAccounts/102')])
    def test_pinned_status_helps_without_including_platform_response(self):
        app=self.create(expected_waba='102')
        for status,hint in [(401,'验证'),(403,'无权'),(404,'查不到'),(429,'频率')]:
            self.http.replies.append(Response(dict(error=KEY),status))
            with self.assertRaisesRegex(pc.PilotError,hint) as err:app.verify()
            self.assertNotIn(KEY,str(err.exception))
            self.assertFalse(app.number_connected or app.state()['verified'] or self.root.exists())

    def test_pinned_mismatch_never_writes_or_sends(self):
        app=self.create(expected_waba='102')
        for edits in (dict(id=None),dict(phoneNumber=OTHER),dict(phoneNumber=PEER),dict(wabaId='999'),
                      dict(status='PENDING'),dict(status='DISCONNECTED'),dict(updateEvent='ACCOUNT_DISCONNECTED')):
            self.http.replies.append(dict(PHONE,**edits))
            with self.assertRaises(pc.PilotError):
                app.verify()
            self.assertFalse(app.number_connected or app.state()['verified'] or self.root.exists())
        self.assertTrue(all(x[0]=='GET' for x in self.http.calls))
    def test_limited_account_retains_only_status(self):
        app=self.create(expected_waba='102')
        for edits in (dict(id='1000'),dict(accountReviewStatus='PENDING'),dict(accountReviewStatus='REJECTED'),
                      dict(banState='DISABLE'),dict(banState='SCHEDULE_FOR_DISABLE'),dict(restrictions=['RESTRICTED'])):
            self.http.replies.extend([PHONE,dict(ACCOUNT,**edits)])
            with self.assertRaises(pc.PilotError):app.verify()
            self.assertTrue(app.number_connected)
            self.assertFalse(self.root.exists() or app.state()['canSend'] or app.state()['verified'])
            with self.assertRaises(PermissionError):app.receive(*signed(fixture(),self.now))
        self.assertTrue(all(x[0]=='GET' for x in self.http.calls))

    def test_pages_binding_and_revocation(self):
        self.http.replies.extend([page([dict(PHONE,phoneNumber=OTHER)]*100,total=101),
                                  page([PHONE],100,101),ACCOUNT])
        self.assertTrue(self.app.verify()['verified'])
        self.assertIn('page=2',self.http.calls[1][1])
        for replies in ([page([PHONE, PHONE])], [page([dict(PHONE,status='PENDING')])],
                        [page([PHONE]),dict(ACCOUNT,id='103')],[page([PHONE]),dict(ACCOUNT,accountReviewStatus='PENDING')],
                        [page([dict(PHONE,id='204')]),ACCOUNT], [dict(page([PHONE]),total=1001)]):
            self.http.replies.extend(replies)
            with self.assertRaises(pc.PilotError):
                self.app.verify()
            self.assertFalse(self.app.state()['verified'])
            with self.assertRaises(PermissionError):
                self.post(fixture())

    def test_redacted_transport_errors_and_no_database(self):
        for response in (TimeoutError(KEY),Response(dict(error=KEY),302),Response({},200,'text/html'),
                         Response(b'{"items": [], "items":[] }'),Response(b'X'*524289)):
            self.http.replies.append(response)
            with self.assertRaises(pc.PilotError) as err:
                self.app.verify()
            self.assertNotIn(KEY,str(err.exception))
            self.assertIsNone(err.exception.__context__)
        self.assertFalse(self.root.exists())

    def test_bad_signature_binding_peer_history_and_old_events(self):
        self.verify()
        raw,headers = signed(fixture(),self.now)
        for bad in [(raw+b' ',headers),signed(fixture(),self.now-301),
                    signed(fixture(wabaId='999'),self.now),signed(fixture(phoneNumberId='999'),self.now)]:
            with self.assertRaises(PermissionError):
                self.app.receive(*bad)
        headers.add_header('YCloud-Signature',headers['YCloud-Signature'])
        with self.assertRaises(PermissionError):
            self.app.receive(raw,headers)
        for event in (fixture(text='other-client-data',peer=OTHER),fixture(yc.ECHO,peer=OTHER),
                      fixture(yc.UPDATE,peer=OTHER,status='read'),fixture(yc.HISTORY,text='historical-content'),
                      fixture(at=NOW-301),fixture(at=NOW+61),fixture(yc.UPDATE,status='accepted'),
                      fixture(yc.UPDATE,status='read'),fixture(type='location')):
            self.assertEqual(self.post(event)['kind'],'ignored')
        self.assertFalse(self.app.state()['canSend'])
        self.assertEqual(self.app.state()['messages'],[])
        self.assertEqual(self.app.state()['receivedAt'],0)
        for token in [KEY.encode(),SECRET,OTHER.encode(),b'other-client-data',b'historical-content',OWN.encode()]:
            self.assertNotIn(token,(self.root/'pilot.sqlite3').read_bytes())

    def test_echo_signed_inbound_media_and_duplicates(self):
        self.verify()
        self.post(fixture(yc.ECHO,'app',type='image',image=dict(id='65',caption='图片')))
        self.assertFalse(self.app.state()['canSend'])
        self.post(fixture(yc.UPDATE,'app',status='delivered'))
        self.now += 4
        for kind in ('image','video'):
            event = fixture(mid=kind,type=kind,**{kind:dict(id='101',caption='第一个'+kind,link='https://ignored')})
            with ThreadPoolExecutor(max_workers=4) as pool:
                results = list(pool.map(self.post,[event]*4))
            self.assertEqual(1,sum(not x['duplicate'] for x in results))
        self.post(fixture(mid='no-caption',type='video',video=dict(id='301')))
        with self.assertRaises(pc.PilotError):
            self.post(fixture(mid='video',text='different'))
        state = self.app.state()
        self.assertEqual(state['counts'],dict(inbound=3,echo=1,receipt=1,attempts=0))
        self.assertEqual(state['receivedAt'],NOW+4)
        self.assertTrue(state['canSend'])
        a,b,c,d = state['messages']
        self.assertEqual((a['source'],a['state'],a['text']),('app','delivered','图片'))
        self.assertEqual((b['text'],c['text'],d['text']),('第一个image','第一个video',''))
        self.assertEqual(c['receivedAt']-c['at'],4)
        self.assertNotIn('https://ignored',json.dumps(state))
        self.assertNotIn('wamid.',json.dumps(state))
        self.assertEqual(state['windowUntil'],NOW+86400)
        self.now += 86400
        self.assertFalse(self.app.state()['canSend'])
        self.assertEqual(sum(self.app.state()['counts'].values()),0)

    def test_exact_recipient_accepted_then_signed_ack_and_no_regression(self):
        self.ready()
        self.http.replies.append(accepted())
        outgoing = self.app.send(nonce='one',text='Салом')
        self.assertEqual(outgoing['state'],'accepted')
        self.assertFalse(self.app.state()['canSend'])
        request = self.http.calls[-1]
        self.assertEqual(request[:2],('POST','/v2/whatsapp/messages/sendDirectly'))
        self.assertEqual(json.loads(request[3]),{'from':OWN,'to':PEER,'type':'text','text':{'body':'Салом'}})
        with self.assertRaises(TypeError):
            self.app.send(nonce='bad',text='No',to=OTHER)
        for state in ('sent','read','delivered','sent'):
            self.now += 1
            self.post(fixture(yc.UPDATE,'out',status=state,at=self.now))
        row = self.app.state()['messages'][-1]
        self.assertEqual((row['state'],row['at'],row['receiptAt']),('read',NOW,NOW+2))
        self.assertEqual(self.app.state()['counts']['receipt'],3)
        self.assertTrue(self.app.state()['canSend'])
        self.assertTrue(self.app.send(nonce='two',text='Салом')['duplicate'])
        for nonce in ('one','two'):
            with self.assertRaises(pc.PilotError):
                self.app.send(nonce=nonce,text='Hi')
        self.assertEqual(len(self.http.calls),3)

    def test_upload_media_gate_multipart_and_caption(self):
        self.ready()
        for args in [('video',PNG,'video/mp4'),('image',b'not an image','image/png'),
                     ('image',PNG,'image/png\r\nwrong')]:
            with self.assertRaises(pc.PilotError):
                self.app.upload(*args)
        for bad in ('https://ignored','123'):
            with self.assertRaises(pc.PilotError):
                self.app.send(nonce='bad',kind='image',media_id=bad)
        for typ,data,mime,mid in [('image',PNG,'image/png','201'),('video',VIDEO,'video/mp4','202')]:
            self.http.replies.extend([dict(id=mid),accepted(mid,type=typ)])
            self.assertEqual(self.app.upload(typ,data,mime)['mediaId'],mid)
            self.assertTrue(self.app.upload(typ,data,mime)['duplicate'])
            method,path,headers,raw = self.http.calls[-1]
            self.assertEqual((method,path),('POST','/v2/whatsapp/media/'+OWN+'/upload'))
            self.assertIn('multipart/form-data',headers['Content-Type'])
            self.assertIn(data,raw)
            self.assertIn(b'name="file"',raw)
            self.assertEqual(self.app.send(nonce=mid,kind=typ,text='配文',media_id=mid)['state'],'accepted')
            self.assertEqual(json.loads(self.http.calls[-1][3])[typ],{'id':mid,'caption':'配文'})
            self.post(fixture(yc.UPDATE,mid,status='sent'))
        db = (self.root/'pilot.sqlite3').read_bytes()
        self.assertNotIn(PNG,db)
        self.assertNotIn(SECRET,db)
        self.assertNotIn(KEY.encode(),db)

    def test_uncertain_blocks_on_restart_and_nonce_reuse(self):
        self.ready()
        self.http.replies.append(TimeoutError(KEY))
        first = self.app.send(nonce='abc',text='uncertain')
        self.assertEqual(first,dict(ok=False,state='uncertain',mid='',duplicate=False))
        self.app = self.create()
        self.verify()
        self.assertFalse(self.app.state()['canSend'])
        self.assertTrue(self.app.send(nonce='abc',text='uncertain')['duplicate'])
        self.assertTrue(self.app.send(nonce='abc2',text='uncertain')['duplicate'])
        with self.assertRaises(pc.PilotError):
            self.app.send(nonce='abc3',text='other')
        self.assertEqual(sum(c[0]=='POST' for c in self.http.calls),1)

    def test_wrong_recipient_response_never_counts_as_send(self):
        self.ready()
        self.http.replies.append(accepted(to=OTHER))
        self.assertEqual(self.app.send(nonce='a',text='bad ack')['state'],'uncertain')
        self.assertEqual(self.post(fixture(yc.UPDATE,'out',status='read'))['kind'],'ignored')
        self.assertNotIn(OTHER,json.dumps(self.app.state()))

    def test_unconfirmed_upload_cannot_be_retried_or_sent(self):
        self.ready()
        self.http.replies.append(TimeoutError(KEY))
        with self.assertRaises(pc.PilotError):
            self.app.upload('image',PNG,'image/png')
        self.app = self.create()
        self.verify()
        self.post(fixture(mid='new-inbound'))
        with self.assertRaises(pc.PilotError):
            self.app.upload('image',PNG,'image/png')
        with self.assertRaises(pc.PilotError):
            self.app.send(nonce='media',kind='image',media_id='201')
        self.assertEqual(sum(c[0]=='POST' for c in self.http.calls),1)

    def test_early_receipt_and_parallel_sends(self):
        self.ready()
        def early():
            self.post(fixture(yc.UPDATE,'out',status='delivered'))
            return accepted()
        self.http.replies.append(early)
        with ThreadPoolExecutor(max_workers=5) as pool:
            results = list(pool.map(lambda _:self.app.send(nonce='one',text='hello'), range(6)))
        self.assertEqual(sum(not r['duplicate'] for r in results),1)
        self.assertTrue(all(r['state']=='delivered' for r in results))
        self.assertEqual(len(self.http.calls),3)

    def test_ten_attempt_limit_and_no_reset_by_new_inbound(self):
        self.ready()
        for n in range(10):
            self.http.replies.append(accepted(str(n)))
            self.app.send(nonce=str(n), text='test '+str(n))
            self.post(fixture(yc.UPDATE,str(n),status='sent'))
        self.now += 2
        self.post(fixture(mid='next',at=self.now))
        self.assertFalse(self.app.state()['canSend'])
        self.assertEqual(self.app.state()['remaining'],0)
        with self.assertRaises(pc.PilotError):
            self.app.send(nonce='excess', text='excess')
        self.assertEqual(self.app.state()['counts']['attempts'],10)
        self.assertEqual(sum(x[0]=='POST' for x in self.http.calls),10)

    def test_window_expires_at_24h_and_refresh_cannot_bypass_it(self):
        self.ready()
        self.now += 86400
        self.http.replies.extend([page([PHONE]),ACCOUNT])
        with self.assertRaises(pc.PilotError):
            self.app.send(nonce='closed',text='Hi')
        self.assertFalse(self.app.state()['canSend'])
        self.assertFalse(any(x[0]=='POST' for x in self.http.calls))

    def test_session_reconnect_global_limit_and_old_receipts(self):
        self.ready()
        session = self.app.state()['session']
        self.http.replies.append(accepted())
        self.app.send(nonce='initial',text='original')
        self.now += 1
        self.app = self.create()
        fresh = self.verify()
        self.assertNotEqual(fresh['session'],session)
        self.assertEqual(fresh['sessionStartedAt'],self.now)
        self.assertFalse(fresh['canSend'])
        self.assertEqual(fresh['attempts24h'],1)
        self.assertEqual(fresh['remaining'],9)
        self.assertEqual(fresh['messages'],[])
        self.assertEqual(fresh['latencyMs'],None)
        self.assertEqual(self.post(fixture(mid='delayed-before-connect'))['kind'],'ignored')
        self.post(fixture(yc.UPDATE,'out',status='sent',at=self.now))
        self.assertEqual(sum(self.app.state()['counts'].values()),0)
        self.assertFalse(self.app.state()['canSend'])
        with self.assertRaises(pc.PilotError):
            self.app.send(nonce='no-inbound',text='test')
        self.post(fixture(mid='after',at=self.now))
        self.assertTrue(self.app.state()['canSend'])
        self.assertTrue(self.app.send(nonce='new',text='original')['duplicate'])
        self.assertEqual(self.app.state()['counts'],dict(inbound=1,echo=0,receipt=0,attempts=0))
        self.assertEqual(sum(c[0]=='POST' for c in self.http.calls),1)
        # A second launch within the same second cannot replay this same event.
        self.app = self.create()
        self.verify()
        self.assertTrue(self.post(fixture(mid='after',at=self.now))['duplicate'])
        self.assertFalse(self.app.state()['canSend'])

    def test_slight_clock_skew_is_retried_not_recorded_early(self):
        self.verify()
        event=fixture(mid='clock',at=self.now+0.001)
        with self.assertRaises(pc.ClockAhead):
            self.post(event)
        self.assertFalse(self.app.state()['canSend'])
        self.assertEqual(self.app.state()['counts']['inbound'],0)
        self.now+=10
        self.assertFalse(self.post(event)['duplicate'])
        self.assertTrue(self.post(event)['duplicate'])
        self.assertTrue(self.app.state()['canSend'])
        self.assertEqual(self.app.state()['counts']['inbound'],1)
        self.assertEqual(self.app.state()['latencyMs'],9999)

    def test_late_arrival_precision_and_refresh(self):
        session = self.verify()['session']
        self.now += 60.125
        self.post(fixture(mid='on-time',at=NOW+0.125))
        self.assertEqual(self.app.state()['latencyMs'],60000)
        self.assertEqual(self.app.state()['lateCount'],0)
        self.post(fixture(mid='late',at=NOW+0.124))
        self.assertEqual(self.app.state()['latencyMs'],60001)
        self.assertEqual(self.app.state()['lateCount'],1)
        self.now += 301
        self.post(fixture(mid='delayed',at=NOW+1))
        refreshed = self.verify()
        self.assertEqual(refreshed['session'],session)
        self.assertEqual(refreshed['counts']['inbound'],3)
        self.assertEqual(refreshed['lateCount'],2)
        self.assertEqual(refreshed['latencyMs'],360125)
        self.assertEqual(refreshed['messages'][-1]['latencyMs'],360125)
        self.assertTrue(refreshed['canSend'])

    def test_outer_event_guard_and_media_contract(self):
        self.verify()
        image = fixture(mid='file',type='image',image=dict(id='320',caption='测试'))
        for extra in (dict(id='bad'),dict(apiVersion='v3'),dict(createTime='unknown')):
            with self.assertRaises(ValueError):
                self.post(dict(image,**extra))
        self.assertFalse(self.app.state()['canSend'])
        import hashlib
        expected = hashlib.sha256(b'wamid.file').hexdigest()
        self.assertEqual(self.post(image),dict(ok=True,kind='message',mid=expected,duplicate=False))
        self.assertTrue(self.post(image)['duplicate'])
        self.assertTrue(self.post(dict(image,id='other-event'))['duplicate'])
        with self.assertRaises(pc.PilotError):
            self.post(dict(fixture(mid='different'),id=image['id']))
        [msg] = self.app.state()['messages']
        self.assertEqual(tuple(msg[k] for k in ('mid','side','source','kind','mediaId','text')),
                         (expected,'in','webhook','image','320','测试'))
        self.assertEqual(self.app.state()['counts']['inbound'],1)

    def test_removal_disablement_and_verification_conflicts(self):
        for extra in (dict(removedReason='ACCOUNT_DISCONNECTED'),dict(removedTime=stamp(NOW)),
                      dict(updateEvent='PARTNER_REMOVED'),dict(updateEvent='PARTNER_APP_UNINSTALLED'),
                      dict(updateEvent='DISABLED_UPDATE'),dict(decision='REJECTED')):
            self.http.replies.extend([page([PHONE]),dict(ACCOUNT,**extra)])
            with self.assertRaises(pc.PilotError):
                self.app.verify()
            self.assertFalse(self.app.state()['verified'])
        self.http.replies.append(page([dict(PHONE,updateEvent='ACCOUNT_OFFBOARDED')]))
        with self.assertRaises(pc.PilotError):
            self.app.verify()
        self.assertFalse(self.root.exists())

    def test_held_message_exact_provider_id_and_missing_receipt_time(self):
        self.ready()
        self.http.replies.append(accepted(metaMessageStatus='held_for_quality_assessment'))
        result = self.app.send(nonce='hold',text='one')
        self.assertEqual(result['state'],'held')
        self.assertFalse(self.app.state()['canSend'])
        self.now += 1
        self.assertEqual(self.post(fixture(yc.UPDATE,'out',id='another',status='read',at=self.now))['kind'],'ignored')
        self.assertEqual(self.post(fixture(yc.UPDATE,'other',id='yc-api-out',status='read',at=self.now))['kind'],'ignored')
        self.assertEqual(self.app.state()['counts']['receipt'],0)
        self.now += 1
        self.post(fixture(yc.UPDATE,'out',status='delivered',at=self.now,deliverTime=None,sendTime=None))
        msg = self.app.state()['messages'][-1]
        self.assertEqual(msg['state'],'delivered')
        self.assertEqual(msg['receiptAt'],0)
        self.assertEqual(msg['sentAt'],0)
        self.assertIsNone(msg['latencyMs'])
        self.assertEqual(msg['receiptReceivedAt'],self.now)
        self.assertEqual(msg['submittedAt'],NOW)
        self.now += 2
        self.post(fixture(yc.UPDATE,'out',status='read',at=self.now,sendTime=stamp(NOW+1)))
        msg = self.app.state()['messages'][-1]
        self.assertEqual(msg['sentAt'],NOW+1)
        self.assertEqual(msg['receiptAt'],self.now)
        self.assertTrue(self.app.state()['canSend'])

    def test_failed_status_only_with_matching_provider_no_wamid(self):
        self.ready()
        self.http.replies.append(accepted())
        self.app.send(nonce='ack',text='one')
        wrong = fixture(yc.UPDATE,'other',status='failed',wamid=None)
        self.assertEqual(self.post(wrong)['kind'],'ignored')
        self.assertFalse(self.app.state()['canSend'])
        with self.assertRaises(pc.PilotError):
            self.post(fixture(yc.UPDATE,'out',status='delivered',wamid=None))
        self.post(fixture(yc.UPDATE,'out',status='failed',wamid=None,sendTime=None))
        self.assertEqual(self.app.state()['messages'][-1]['state'],'failed')
        self.assertEqual(self.app.state()['messages'][-1]['receiptAt'],0)
        self.assertFalse(self.app.send(nonce='different',text='one')['ok'])
        self.assertEqual(sum(c[0]=='POST' for c in self.http.calls),1)

    def test_network_calls_do_not_hold_webhook_lock(self):
        self.ready()
        with ThreadPoolExecutor(max_workers=3) as pool:
            def refresh_page():
                event = fixture(mid='during-refresh')
                result = pool.submit(self.post,event).result(timeout=1)
                self.assertEqual(result['kind'],'message')
                return page([PHONE])
            def upload_response():
                event = fixture(mid='during-upload')
                result = pool.submit(self.post,event).result(timeout=1)
                self.assertEqual(result['kind'],'message')
                return dict(id='202')
            def direct_response():
                event = fixture(yc.UPDATE,'async',status='delivered')
                result = pool.submit(self.post,event).result(timeout=1)
                self.assertEqual(result['kind'],'pending')
                self.assertEqual(self.app.state()['counts']['receipt'],0)
                return accepted('async')
            self.http.replies.extend([refresh_page,ACCOUNT,upload_response,direct_response])
            self.app.verify()
            self.app.upload('image',PNG,'image/png')
            result = self.app.send(nonce='once',text='hello')
            self.assertEqual(result['state'],'delivered')
            self.assertEqual(self.app.state()['counts'],dict(inbound=3,echo=0,attempts=1,receipt=1))

    def test_unmatched_early_receipt_does_not_claim_success(self):
        self.ready()
        def early():
            self.post(fixture(yc.UPDATE,'other',status='read'))
            return accepted()
        self.http.replies.append(early)
        self.assertEqual(self.app.send(nonce='request',text='hi')['state'],'accepted')
        self.assertEqual(self.app.state()['counts']['receipt'],0)
        self.assertFalse(self.app.state()['canSend'])

    def test_provider_only_response_needs_independent_matching_receipt(self):
        self.ready()
        partial = accepted()
        del partial['wamid']
        self.http.replies.append(partial)
        result = self.app.send(nonce='request',text='hello')
        self.assertFalse(result['ok'])
        self.assertEqual(result['state'],'uncertain')
        self.assertFalse(self.app.state()['canSend'])
        self.assertEqual(self.post(fixture(yc.UPDATE,'out',id='wrong',status='sent'))['kind'],'ignored')
        self.assertFalse(self.app.state()['canSend'])
        self.post(fixture(yc.UPDATE,'out',status='sent'))
        self.assertEqual(self.app.state()['messages'][-1]['state'],'sent')
        self.assertTrue(self.app.state()['canSend'])
        self.assertTrue(self.app.send(nonce='repeat',text='hello')['duplicate'])
        self.assertEqual(sum(c[0]=='POST' for c in self.http.calls),1)

    def test_provider_only_failure_never_fabricates_whatsapp_id(self):
        self.ready()
        partial = accepted()
        del partial['wamid']
        self.http.replies.append(partial)
        self.app.send(nonce='request',text='hello')
        result = self.post(fixture(yc.UPDATE,'out',status='failed',wamid=None,sendTime=None))
        self.assertEqual(result['mid'],'')
        msg = self.app.state()['messages'][-1]
        self.assertEqual((msg['mid'],msg['state'],msg['receiptAt']),('','failed',0))
        self.assertEqual(self.app.state()['counts']['receipt'],1)
        self.assertEqual(self.post(fixture(yc.UPDATE,'out',status='delivered'))['kind'],'ignored')

    def test_pre_session_schema_migration_keeps_limits_and_unknown_holds(self):
        import sqlite3
        from contextlib import closing
        self.root.mkdir()
        path = self.root/'pilot.sqlite3'
        path.touch(mode=0o600)
        with closing(sqlite3.connect(path)) as db, db:
            for sql in pc._SCHEMA:
                db.execute(sql)
            db.execute('INSERT INTO binding VALUES (?)',(pc._hash('/'.join(('102','203',OWN,PEER))),))
            for side,source,state in [('in','webhook','received'),('out','api','uncertain')]:
                db.execute("""INSERT INTO messages (at,receivedAt,side,source,kind,text,mediaId,state)
                              VALUES (?,?,?,?,'text','old','',?)""",(NOW,NOW,side,source,state))
        state = self.verify()
        self.assertEqual(state['messages'],[])
        self.assertEqual(state['attempts24h'],1)
        self.assertEqual(state['remaining'],9)
        self.post(fixture(mid='current'))
        self.assertFalse(self.app.state()['canSend'])
