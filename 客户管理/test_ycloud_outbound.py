"""本地虚构单测。禁用真实 HTTPS，不读取任何凭据、用户文件或原收件库。"""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from hashlib import sha256
import hmac
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

import ycloud_outbound as out


NOW=1800000000
SECRET=b'synthetic-only'
WABA,LINE='123456','654321'
OTHER='+12025550101'
PHOTO=b'\xff\xd8\xff'+b'fake-jpeg'+b'\xff\xd9'
VIDEO=b'\0\0\0\x18ftypisom'+b'synthetic'


def date(stamp):
    return datetime.fromtimestamp(stamp,timezone.utc).isoformat()


def packet(mid=None,peer=out.TEST,at=NOW,status='delivered',now=NOW,kind='text',**fields):
    source={'id':'provider-'+(mid or 'in'),'wamid':'wamid.'+(mid or 'in'),'type':kind,'text':{'body':'test'},
            'wabaId':WABA,'phoneNumberId':LINE,'from':out.OWN if mid else peer,'to':peer if mid else out.OWN,
            'sendTime':date(at)}
    if mid:
        source.update(status=status,deliverTime=date(now),readTime=date(now))
    source.update(fields)
    event={'id':'fake-event','type':out.yc.UPDATE if mid else out.yc.INBOUND,'apiVersion':'v2',
           'createTime':date(now),'whatsappMessage' if mid else 'whatsappInboundMessage':source}
    body=json.dumps(event).encode()
    sig=hmac.digest(SECRET,str(now).encode()+b'.'+body,'sha256').hex()
    return body,{'Content-Type':'application/json','YCloud-Signature':f't={now},s={sig}'}


def accepted(mid='a',kind='text',**extra):
    data={'id':'provider-'+mid,'wamid':'wamid.'+mid,'wabaId':WABA,'phoneNumberId':LINE,
          'from':out.OWN,'to':out.TEST,'type':kind,'status':'accepted'}
    data.update(extra)
    return data


def media(data=PHOTO):
    return dict(kind='image' if data==PHOTO else 'video',media=data,mime='image/jpeg' if data==PHOTO else 'video/mp4',
                reviewed_sha256=sha256(data).hexdigest())


class RestrictedTests(unittest.TestCase):
    def setUp(self):
        guard=patch.object(out.http.client,'HTTPSConnection',side_effect=AssertionError('禁止联网'))
        self.https=guard.start()
        self.addCleanup(guard.stop)
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        self.now=NOW
        self.config=dict(waba_id=WABA,phone_number_id=LINE,secret=SECRET,clock=lambda:self.now)
        self.sender=out.Sender(self.root,**self.config)
        self.verify=Mock(return_value=(WABA,LINE))
        self.post=Mock(return_value=accepted())
        self.args=dict(nonce='job-a',to=out.TEST,text='Delivery to Zamyn-Uud only.',free=True,approved=True,
                       verify=self.verify,request=self.post)

    def send(self,**kw):
        return self.sender.send(**dict(self.args,**kw))

    def incoming(self):
        self.assertEqual(self.sender.observe(*packet()),'in')

    def test_strict_binding_authority_cost_and_signatures(self):
        self.assertEqual((out.OWN,out.TEST),('+642100006501','+64210005701'))
        body,headers=packet()
        for data in [(body+b' ',headers),packet(peer=OTHER),packet(peer=out.OWN),packet(wabaId='1'),
                     packet(at=NOW+1),packet(at=NOW-86400),packet(status='failed',errorCode='err')]:
            with self.assertRaises(out.Blocked):self.sender.observe(*data)
        with self.assertRaises(out.Blocked):self.send()
        self.incoming()
        for kw in ({'to':OTHER},{'to':'5701'},{'to':'0210005701'},{'to':out.OWN},{'approved':1},
                   {'free':False},{'free':None},{'text':' '},{'kind':'template'},{'text':'a'*4097}):
            with self.assertRaises(out.Blocked):self.send(**kw)
        self.verify.assert_not_called()
        self.verify.return_value=(WABA,'9999')
        with self.assertRaises(out.Blocked):self.send()
        self.post.assert_not_called()
        self.https.assert_not_called()

    def test_exact_trusted_session_restore_and_window_expiry(self):
        cfg=dict(own=out.OWN,peer=out.TEST,waba_id=WABA,phone_number_id=LINE,stamp=NOW-1)
        for bad in [dict(own=OTHER),dict(peer=OTHER),dict(waba_id='1'),dict(phone_number_id='1'),
                    dict(stamp=NOW+1),dict(stamp=NOW-86400),dict(stamp=str(NOW))]:
            with self.assertRaises(out.Blocked):self.sender.restore_verified_window(**dict(cfg,**bad))
        self.assertEqual(self.sender.restore_verified_window(**cfg),NOW-1+86400)
        self.now=NOW-1+86400
        with self.assertRaises(out.Blocked):self.send()
        self.post.assert_not_called()

    def test_send_once_concurrently_and_after_restart(self):
        self.incoming()
        with ThreadPoolExecutor(max_workers=4) as pool:
            replies=list(pool.map(lambda _:self.send(),range(6)))
        self.assertEqual(sum(not r['duplicate'] for r in replies),1)
        self.post.assert_called_once()
        self.verify.assert_called_once_with(WABA,out.OWN)
        method,path,raw,_=self.post.call_args.args
        self.assertEqual((method,path),('POST','/v2/whatsapp/messages/sendDirectly'))
        self.assertEqual(json.loads(raw),{'from':out.OWN,'to':out.TEST,'type':'text','text':{'body':self.args['text']}})
        self.sender=out.Sender(self.root,**self.config)
        self.assertEqual(self.send(),dict(state='accepted',duplicate=True))
        self.assertTrue(self.send(nonce='copy')['duplicate'])
        with self.assertRaises(out.Blocked):self.send(nonce='copy',text='new')
        with self.assertRaises(out.Blocked):out.Sender(self.root,**dict(self.config,waba_id='77'))
        self.assertFalse(any(self.args['text'].encode() in p.read_bytes() for p in self.root.rglob('*.sqlite3')))

    def test_matching_receipts_only_no_fake_success(self):
        self.incoming()
        self.assertEqual(self.send()['state'],'accepted')
        with self.assertRaises(out.Blocked):self.send(nonce='b',text='next')
        for data in [packet('a',peer=OTHER),packet('a',wamid='wamid.wrong'),
                     packet('a',id='provider-wrong'),packet('a',at=NOW-1),packet('a',kind='video')]:
            with self.assertRaises(out.Blocked):self.sender.observe(*data)
        self.assertEqual(self.sender.status('job-a'),'accepted')
        for state,expected in [('sent','sent'),('delivered','delivered'),('read','read'),('sent','read')]:
            self.sender.observe(*packet('a',status=state))
            self.assertEqual(self.sender.status('job-a'),expected)
        self.assertEqual(self.sender.status('missing'),'unknown')

    def test_failure_with_provider_only_keeps_whatsapp_identity(self):
        self.incoming()
        self.send()
        self.sender.observe(*packet('a',status='failed',wamid=None))
        self.assertEqual(self.sender.status('job-a'),'failed')
        with self.assertRaises(out.Blocked):self.sender.observe(*packet('a',wamid='wamid.wrong'))
        with self.assertRaises(out.Blocked):self.send(nonce='b',text='new')
        self.sender.observe(*packet('a',status='delivered'))
        self.assertEqual(self.sender.status('job-a'),'delivered')
        self.sender.observe(*packet('a',status='failed',wamid=None))
        self.assertEqual(self.sender.status('job-a'),'delivered')
        self.post.assert_called_once()

    def test_provider_only_failure_may_precede_acknowledgement(self):
        self.incoming()
        def reply(*_):
            self.assertEqual(self.sender.observe(*packet('a',status='failed',wamid=None)),'pending')
            return accepted()
        self.post.side_effect=reply
        self.assertEqual(self.send()['state'],'failed')
        self.assertEqual(self.send(),dict(state='failed',duplicate=True))
        self.post.assert_called_once()

    def test_first_verified_whatsapp_id_binds_even_if_update_is_older(self):
        self.incoming()
        self.post.return_value=accepted(wamid=None)
        self.assertEqual(self.send()['state'],'uncertain')
        self.sender.observe(*packet('a',status='failed',wamid=None))
        self.sender.observe(*packet('a',status='sent'))
        self.assertEqual(self.sender.status('job-a'),'failed')
        with self.assertRaises(out.Blocked):self.sender.observe(*packet('a',wamid='wamid.wrong'))
        self.sender.observe(*packet('a',status='delivered'))
        self.assertEqual(self.sender.status('job-a'),'delivered')
        self.post.assert_called_once()

    def test_error_ack_not_accepted(self):
        self.incoming()
        self.post.return_value=accepted(errorMessage='synthetic failure')
        self.assertEqual(self.send()['state'],'uncertain')
        self.assertEqual(self.send(),dict(state='uncertain',duplicate=True))
        self.post.assert_called_once()

    def test_non_individual_ack_not_accepted(self):
        self.incoming()
        self.post.return_value=accepted(recipientType='group')
        self.assertEqual(self.send()['state'],'uncertain')
        self.assertEqual(self.send(),dict(state='uncertain',duplicate=True))
        self.post.assert_called_once()

    def test_receipt_can_overtake_request_but_cannot_replace_its_identity(self):
        self.incoming()
        def reply(*_):
            for mid in ['unknown','a']:
                self.assertEqual(self.sender.observe(*packet(mid)),'pending')
            return accepted()
        self.post.side_effect=reply
        self.assertEqual(self.send()['state'],'delivered')

    def test_provider_only_acceptance_requires_verified_whatsapp_id(self):
        self.incoming()
        self.post.return_value=accepted(wamid=None)
        self.assertEqual(self.send()['state'],'uncertain')
        with self.assertRaises(out.Blocked):self.sender.observe(*packet('other'))
        self.sender.observe(*packet('a'))
        self.assertEqual(self.sender.status('job-a'),'delivered')

    def test_timeout_and_wrong_response_do_not_retry(self):
        self.incoming()
        self.post.side_effect=TimeoutError('synthetic error')
        self.assertEqual(self.send()['state'],'uncertain')
        self.assertTrue(self.send()['duplicate'])
        with self.assertRaises(out.Blocked):self.send(nonce='b',text='another')
        self.post.assert_called_once()
        other=self.root/'second'
        other.mkdir()
        self.sender=out.Sender(other,**self.config)
        self.incoming()
        self.post.side_effect=None
        self.post.return_value=accepted(to=OTHER)
        self.assertEqual(self.send()['state'],'uncertain')
        with self.assertRaises(out.Blocked):self.sender.observe(*packet('a'))
        self.assertTrue(self.send()['duplicate'])
        self.assertEqual(self.post.call_count,2)

    def test_final_image_video_single_caption_and_no_unreviewed_assets(self):
        self.incoming()
        for kw in [dict(media(),reviewed_sha256=''),dict(media(),media=VIDEO),dict(media(),text='a'*1025)]:
            with self.assertRaises(out.Blocked):self.send(**kw)
        self.post.assert_not_called()
        for mid,blob,text in [('a',PHOTO,'Fixture only'),('b',VIDEO,'')]:
            kw=media(blob)
            kind=kw['kind']
            self.post.side_effect=[{'id':'1234'},accepted(mid,kind)]
            result=self.send(nonce=mid,text=text,**kw)
            self.assertEqual(result['state'],'accepted')
            upload,send=self.post.call_args_list[-2:]
            for call in (upload,send):out._wire(*call.args[1:])
            self.assertEqual(upload.args[1],'/v2/whatsapp/media/'+out.OWN+'/upload')
            self.assertIn(blob,upload.args[2])
            expected={'id':'1234'}
            if text:expected['caption']=text
            self.assertEqual(json.loads(send.args[2])[kind],expected)
            self.sender.observe(*packet(mid,kind=kind))
        self.assertEqual(self.post.call_count,4)

    def test_window_closing_during_upload_never_posts_a_message(self):
        self.incoming()
        def upload(*_):
            self.now+=86400
            return {'id':'98765'}
        self.post.side_effect=upload
        self.assertEqual(self.send(**media())['state'],'uncertain')
        self.post.assert_called_once()
        self.assertTrue(self.send(**media())['duplicate'])

    def test_limit_is_persistent(self):
        self.incoming()
        for i in range(10):
            mid=str(i)
            self.post.return_value=accepted(mid)
            self.assertEqual(self.send(nonce=mid,text='fixture '+mid)['state'],'accepted')
            self.sender.observe(*packet(mid))
        self.sender=out.Sender(self.root,**self.config)
        self.incoming()
        with self.assertRaises(out.Blocked):self.send()
        self.assertEqual(self.post.call_count,10)

    def test_transport_is_fixed_https_and_never_retries(self):
        caller=out.transport('fixture-only')
        path='/v2/whatsapp/messages/sendDirectly'
        data={'from':out.OWN,'to':out.TEST,'type':'text','text':{'body':'test'}}
        for route,body in [(path,dict(data,to=OTHER)),(path,dict(data,template='invalid')),
                           (path,dict(data,text={'link':'invalid'})),(path+'?extra',data)]:
            with self.assertRaises(out.Blocked):caller('POST',route,json.dumps(body).encode(),'application/json')
        self.https.assert_not_called()
        self.https.side_effect=None
        conn=self.https.return_value
        res=conn.getresponse.return_value
        res.getheader.side_effect=lambda name,*_: 'application/json' if name=='Content-Type' else None
        res.status=302
        raw=json.dumps(data).encode()
        with self.assertRaises(out.Blocked):caller('POST',path,raw,'application/json')
        conn.request.assert_called_once()
        self.assertEqual(self.https.call_args.args,('api.ycloud.example.invalid',443))
        res.status=200
        res.read.return_value=json.dumps(accepted()).encode()
        self.assertEqual(caller('POST',path,raw,'application/json'),accepted())
        self.assertEqual(conn.request.call_count,2)


if __name__=='__main__':
    unittest.main()
