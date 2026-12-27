"""Offline transport tests. No keys, customers or provider calls."""
import json
import unittest
from unittest.mock import Mock, patch

import sales_wire as wire

KEY = 'synthetic-test-key'
PEER = '+12025550101'
WABA, LINE = '123', '456'


def record(**fields):
    return dict({'from':wire.OWN,'to':PEER,'wabaId':WABA,'phoneNumberId':LINE,'status':'sent',
                 'type':'text','id':'provider-1','wamid':'wamid.1'}, **fields)


def response(obj, status=200):
    res = Mock(status=status)
    raw = obj if type(obj) is bytes else json.dumps(obj).encode()
    res.read.return_value = raw
    res.getheader.side_effect = {'Content-Type':'application/json', 'Content-Length':str(len(raw))}.get
    return res


class Wire(unittest.TestCase):
    def setUp(self):
        net = patch.object(wire.http.client, 'HTTPSConnection')
        self.net = net.start()
        self.addCleanup(net.stop)
        self.conn = self.net.return_value
        wait = patch.object(wire.time, 'sleep')
        wait.start()
        self.addCleanup(wait.stop)
        self.check = Mock(return_value=True)

    def send(self, **kw):
        args = dict(api_key=KEY,peer=PEER,text='Сайн байна уу?',check=self.check,waba_id=WABA,phone_number_id=LINE)
        args.update(kw)
        return wire.send(**args)

    def test_actual_status_and_exact_body(self):
        self.conn.getresponse.return_value = response(record())
        self.assertEqual(self.send(),{'provider':'provider-1','mid':'wamid.1','state':'sent'})
        self.check.assert_called_once_with()
        self.assertEqual(self.net.call_args.args, ('api.ycloud.example.invalid',443))
        self.assertEqual(self.conn.request.call_args.args, ('POST','/v2/whatsapp/messages/sendDirectly'))
        self.assertEqual(json.loads(self.conn.request.call_args.kwargs['body']),
                         {'from':wire.OWN,'to':PEER,'type':'text','text':{'body':'Сайн байна уу?'}})

    def test_accepted_is_not_sent(self):
        self.conn.getresponse.side_effect = [response(record(status='accepted')) for _ in range(4)]
        with self.assertRaises(wire.Uncertain) as err:
            self.send()
        self.assertEqual((err.exception.provider,err.exception.mid), ('provider-1','wamid.1'))
        self.assertEqual([x.args[0] for x in self.conn.request.call_args_list],['POST','GET','GET','GET'])

    def test_pending_then_delivered(self):
        self.conn.getresponse.side_effect = [response(record(status='accepted')),
                                             response(record(status='accepted')), response(record(status='delivered'))]
        self.assertEqual(self.send()['state'],'delivered')
        self.assertEqual(self.conn.request.call_args.args,('GET','/v2/whatsapp/messages/provider-1'))

    def test_preflight_rejects_unapproved(self):
        for kw in (dict(peer=wire.OWN),dict(peer='1234'),dict(peer='+01'),dict(api_key=KEY+'\n'),
                   dict(text=' '),dict(text='A'*4097),dict(check=lambda:1), dict(check=Mock(side_effect=OSError)),
                   dict(check=None), dict(text='\0'),dict(mime='image/jpeg',data=b'raw')):
            with self.subTest(kw=list(kw)), self.assertRaises(wire.Blocked):
                self.send(**kw)
        self.conn.request.assert_not_called()

    def test_untrusted_response(self):
        for extra in [{'from':PEER},{'to':wire.OWN},{'phoneNumberId':'4567'},{'wabaId':'321'},
                      {'type':'template'}, {'id':'../a'}, {'wamid':None},{'wamid':'other'},
                      {'recipientType':'group'}, {'status':'failed'}, {'errorCode':'TEST'},
                      {'status':'queued'}, {'metaMessageStatus':'held_for_quality_assessment'}]:
            self.conn.getresponse.return_value = response(record(**extra))
            with self.subTest(extra=extra),self.assertRaises(wire.Uncertain):
                self.send()
            self.assertEqual(self.conn.request.call_count,1)
            self.conn.reset_mock()

    def test_post_error_never_repeats_or_leaks(self):
        for bad in [response(b'{}',301),response(b'{}',429),response(b'{}',502),
                    response(b'{"id":1,"id":2}'), response(b'a'*524289), OSError(KEY)]:
            self.conn.getresponse.side_effect = [bad]
            with self.assertRaises(wire.Uncertain) as e:
                self.send()
            self.assertNotIn(KEY,str(e.exception))
            self.assertEqual(self.conn.request.call_count,1)
            self.conn.reset_mock()

    def test_lookup_is_bound_to_original(self):
        for wrong in [dict(wamid='wamid.2'), dict(id='provider-2'),dict(type='image'),dict(to=wire.OWN)]:
            self.conn.getresponse.side_effect = [response(record(status='accepted')),response(record(**wrong))]
            with self.assertRaises(wire.Uncertain) as e:
                self.send()
            self.assertEqual(e.exception.provider,'provider-1')
            self.assertEqual([x.args[0] for x in self.conn.request.call_args_list],['POST','GET'])
            self.conn.reset_mock()

    def test_only_get_valid_provider(self):
        with self.assertRaises(wire.Blocked):
            wire.lookup(KEY,'a?key=anything',PEER)
        self.conn.request.assert_not_called()
        self.conn.getresponse.return_value = response(record(status='read'))
        self.assertEqual(wire.lookup(KEY,'provider-1',PEER)['state'],'read')
        self.conn.request.assert_called_once()
        self.assertEqual(self.conn.request.call_args.args,('GET','/v2/whatsapp/messages/provider-1'))

    def test_media_checked_before_upload_and_again_before_send(self):
        self.check.side_effect = [True,False]
        self.conn.getresponse.return_value = response({'id':'456'})
        with self.assertRaises(wire.Blocked):
            self.send(mime='image/jpeg',data=b'\xff\xd8\xffsynthetic\xff\xd9')
        self.conn.request.assert_called_once()
        self.assertEqual(self.conn.request.call_args.args,('POST',wire._UPLOAD))
        self.assertEqual(self.check.call_count,2)

    def test_exact_caption_and_neutral_filename(self):
        for kind,mime,data,caption in [('image','image/jpeg',b'\xff\xd8\xffsynthetic\xff\xd9',''),
                                      ('video','video/mp4',b'\x00\x00\x00\x14ftypisomvideo','fixture')]:
            self.conn.getresponse.side_effect = [response({'id':'456'}),response(record(type=kind))]
            self.assertEqual(self.send(mime=mime,data=data,text=caption)['state'],'sent')
            self.assertEqual(self.check.call_count,2)
            self.assertIn(b'filename="vehicle.',self.conn.request.call_args_list[0].kwargs['body'])
            content = json.loads(self.conn.request.call_args.kwargs['body'])[kind]
            self.assertEqual(content,dict(id='456',caption=caption) if caption else dict(id='456'))
            self.check.reset_mock()
            self.conn.reset_mock()


if __name__ == '__main__':
    unittest.main()
