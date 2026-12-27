"""No live requests, accounts, files, or customer data."""
import base64
from hashlib import sha256
import json
import ssl
import unittest
from unittest.mock import patch

import pilot_channel as pc
from pilot_media import MediaVault

PEER='+64000005701'
KEY='synthetic-only-secret'
LINK='https://api.ycloud.com/v2/whatsapp/media/download/123?sig=t%3D1%2Cs%3Dtest&payload=stub'
DATA={'image/png':b'\x89PNG\r\n\x1a\n\0\0\0\rIHDR'+bytes(32),
      'image/jpeg':b'\xff\xd8\xff\xe0'+bytes(20)+b'\xff\xd9',
      'video/mp4':b'\0\0\0\x18ftypmp42'+bytes(24)}


def fixture(mime='image/png',token='a',**kwargs):
    kind=mime.split('/')[0]
    media={'id':'123','mime_type':mime,'link':LINK,
           'sha256':base64.b64encode(sha256(DATA[mime]).digest()).decode()}
    media.update(kwargs)
    msg={'from':PEER,'to':'+6490000000','type':kind,'wamid':'wamid.'+token,kind:media}
    event={'apiVersion':'v2','type':'whatsapp.inbound_message.received','whatsappInboundMessage':msg}
    result=dict(ok=True,kind='message',duplicate=False,mid=sha256(msg['wamid'].encode()).hexdigest())
    return event,result


class PreviewTests(unittest.TestCase):
    def setUp(self):
        for p in [patch.object(pc,'TEST_PHONE',PEER),
                  patch('socket.create_connection',side_effect=AssertionError('no network'))]:
            p.start()
            self.addCleanup(p.stop)
        conn=patch('http.client.HTTPSConnection')
        self.factory=conn.start()
        self.addCleanup(conn.stop)
        self.conn=self.factory.return_value
        self.reply=self.conn.getresponse.return_value
        self.vault=MediaVault(KEY)

    def register(self,event,result):
        return self.vault.note(json.dumps(event).encode(),result)

    def respond(self,data,mime='image/png',status=200,**headers):
        self.reply.status=status
        self.reply.getheader.side_effect={'Content-Type':mime,'Content-Length':str(len(data)),**headers}.get
        self.reply.read.side_effect=lambda n:data[:n]

    def test_only_manual_preview_opens_one_exact_authenticated_get(self):
        for mime,body in DATA.items():
            event,result=fixture(mime,token=mime)
            self.factory.reset_mock()
            self.assertTrue(self.register(event,result))
            self.assertTrue(self.vault.available(result['mid']))
            self.factory.assert_not_called()
            self.respond(body,mime)
            self.assertEqual(self.vault.fetch(result['mid']),(body,mime))
            self.assertEqual(self.factory.call_args.args,('api.ycloud.com',443))
            context=self.factory.call_args.kwargs['context']
            self.assertTrue(context.check_hostname)
            self.assertEqual(context.verify_mode,ssl.CERT_REQUIRED)
            self.assertEqual(self.conn.request.call_args.args,('GET',LINK[len('https://api.ycloud.com'):]))
            self.assertEqual(self.conn.request.call_args.kwargs['headers']['X-API-Key'],KEY)
            self.conn.close.assert_called_once()
            self.assertFalse(MediaVault(KEY).available(result['mid']))

    def test_ignore_ineligible_duplicate_or_cross_peer(self):
        event,receipt=fixture()
        for invalid in [dict(duplicate=True),dict(ok=False),dict(kind='receipt'),dict(mid='0'*64)]:
            self.assertFalse(self.register(event,{**receipt,**invalid}))
        for change in [dict(type='text'),{'from':'+64100005701'},{'to':PEER},dict(groupId='fake')]:
            bad={**event,'whatsappInboundMessage':{**event['whatsappInboundMessage'],**change}}
            self.assertFalse(self.register(bad,receipt))
        self.assertFalse(self.register(dict(event,type='whatsapp.smb.history'),receipt))
        self.assertFalse(self.register(dict(event,whatsappMessage={}),receipt))
        self.assertFalse(self.vault.note(b'{"type":1,"type":2}',receipt))
        self.assertFalse(self.vault.available(receipt['mid']))
        self.assertTrue(self.register(event,receipt))
        self.assertFalse(self.register(event,receipt))
        self.factory.assert_not_called()

    def test_reject_unknown_or_unsafe_links_and_missing_digest(self):
        for link in [LINK.replace('https:','http:'),LINK.replace('.com/','.com.example/'),
                     LINK.replace('.com/','.com:443/'),LINK.replace('.com/','.com@host.invalid/'),
                     LINK.replace('123','1234'),LINK.replace('123','%31%32%33'),LINK.split('?')[0],
                     LINK+'#fragment',LINK+'%0aHost',LINK+'\r\n',LINK.replace('123','../123')]:
            self.assertFalse(self.register(*fixture(link=link)))
        for kwargs in [dict(sha256=''),dict(sha256=None),dict(sha256='AAAA'),
                       dict(id=123),dict(mime_type='video/mp4'),dict(mime_type='image/svg+xml')]:
            self.assertFalse(self.register(*fixture(**kwargs)))
        event,receipt=fixture()
        del event['whatsappInboundMessage']['image']['sha256']
        self.assertFalse(self.register(event,receipt))
        with self.assertRaises(pc.PilotError):
            self.vault.fetch(receipt['mid'])
        self.factory.assert_not_called()

    def test_refuse_redirect_oversize_type_length_or_bad_digest(self):
        event,result=fixture()
        self.register(event,result)
        body=DATA['image/png']
        for options in [dict(status=302,Location='https://example.invalid/'),dict(mime='text/html'),
                        {'Content-Length':'5000001'},{'Content-Length':'12'},
                        {'Content-Encoding':'gzip'},dict(status=403),{}]:
            self.factory.reset_mock()
            self.respond(body if options else body+b'x',**options)
            with self.assertRaises(pc.PilotError):
                self.vault.fetch(result['mid'])
            self.factory.assert_called_once()
            self.conn.request.assert_called_once()
            self.conn.close.assert_called_once()

    def test_wrong_magic_and_misleading_file_type(self):
        for mime in DATA:
            bad=b'<svg></svg>'+bytes(20)
            event,result=fixture(mime,token=mime,sha256=sha256(bad).hexdigest())
            self.register(event,result)
            self.respond(bad,mime)
            with self.assertRaises(pc.PilotError):
                self.vault.fetch(result['mid'])

    def test_chunked_download_bound_and_ambiguous_length(self):
        for mime,limit in [('image/png',5000000),('video/mp4',16000000)]:
            event,result=fixture(mime,token=mime)
            self.assertTrue(self.register(event,result))
            body=DATA[mime]
            self.respond(body,mime,**{'Transfer-Encoding':'chunked','Content-Length':None})
            self.assertEqual(self.vault.fetch(result['mid']),(body,mime))
            self.reply.read.assert_called_with(limit+1)
            self.respond(body,mime,**{'Transfer-Encoding':'chunked'})
            with self.assertRaises(pc.PilotError):
                self.vault.fetch(result['mid'])
            self.reply.read.reset_mock()
            self.respond(body,mime,**{'Content-Length':str(limit+1)})
            with self.assertRaises(pc.PilotError):
                self.vault.fetch(result['mid'])
            self.reply.read.assert_not_called()

    def test_network_exception_expiry_and_no_leak(self):
        event,result=fixture()
        with patch('pilot_media.time.monotonic',return_value=100):
            self.assertTrue(self.register(event,result))
            self.conn.getresponse.side_effect=OSError(KEY+LINK)
            with self.assertRaises(pc.PilotError) as error:
                self.vault.fetch(result['mid'])
            self.assertNotIn(KEY,str(error.exception))
            self.assertNotIn(LINK,str(error.exception))
            self.assertIsNone(error.exception.__context__)
        with patch('pilot_media.time.monotonic',return_value=86500):
            self.assertFalse(self.vault.available(result['mid']))
            with self.assertRaises(pc.PilotError):
                self.vault.fetch(result['mid'])
        self.factory.assert_called_once()


if __name__=='__main__':
    unittest.main()
