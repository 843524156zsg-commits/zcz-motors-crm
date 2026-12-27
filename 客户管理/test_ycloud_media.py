"""No network, no files and no customer data."""
import base64
import hashlib
import http.client
import io
import ssl
import unittest
from unittest.mock import patch

if __package__:
    from . import ycloud_media as ym
else:
    import ycloud_media as ym


JPEG = b'\xff\xd8\xff\xe0fictional\xff\xd9'
PNG = base64.b64decode('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+k0c8AAAAASUVORK5CYII=')
MP4 = b'\x00\x00\x00\x14ftypisom\x00\x00\x00\x00mp42'
NOW = 1900000000
SECRET = 'fake-only-no-real-api-key'
URL = 'https://api.ycloud.example.invalid/v2/whatsapp/media/download/123'
SIGNED = URL + '?sig=t%3D1900000000%2Cs%3D' + 'a' * 64 + '&payload=YWJj'


def inbound(data=JPEG, mime='image/jpeg', **changes):
    kind = mime.split('/')[0]
    content = dict(id='123', link=SIGNED, mime_type=mime, sha256=base64.b64encode(hashlib.sha256(data).digest()).decode(),
                   caption='private', filename='private', file_size=str(len(data)))
    content.update(changes)
    return {'type': kind, kind: content}


class Response(io.BytesIO):
    def __init__(self, raw=JPEG, mime='image/jpeg', status=200, **headers):
        super().__init__(raw)
        self.status = status
        self.headers = {'Content-Type': mime, 'Content-Length':str(len(raw)), **headers}

    def getheader(self, name, default=None):
        return self.headers.get(name, default)


class InboundMedia(unittest.TestCase):
    def setUp(self):
        for name, value in [('time.time', NOW), ('http.client.HTTPSConnection', None)]:
            mock = patch(__name__ + '.ym.' + name)
            started = mock.start()
            self.addCleanup(mock.stop)
            if value is not None:
                started.return_value = value
            else:
                self.tls = started
        self.conn = self.tls.return_value
        self.info = ym.locator(inbound())

    def test_canonical(self):
        self.assertEqual(self.info, dict(mime='image/jpeg', link=SIGNED, kind='image',
                                        size=len(JPEG), sha256=hashlib.sha256(JPEG).hexdigest()))
        self.assertEqual(self.info, ym.locator(inbound(sha256=self.info['sha256'].upper())))
        self.assertEqual(self.info, ym.locator(inbound(sha256=inbound()['image']['sha256'].rstrip('='))))
        self.assertIsNone(ym.locator(dict(inbound(), groupId='123')))
        self.tls.assert_not_called()

    def test_metadata(self):
        for obj in (None, [], {'type': {}}, {'type':'document'}, dict(inbound(),status='sent'),
                    dict(inbound(),recipientType='group'), dict(inbound(),whatsappGroup={}),
                    inbound(id='321'), inbound(id=123), inbound(size=True), inbound(file_size=-1),
                    inbound(file_size=7_000_000), inbound(fileSize=10), inbound(mime_type='video/mp4'),
                    inbound(mime_type='text/plain'), inbound(mimeType='application/json'), inbound(sha256=None),
                    inbound(sha256='abc='), inbound(sha256='f'*63), inbound(sha256='!'*44)):
            with self.subTest(obj=obj):
                self.assertIsNone(ym.locator(obj))
        self.tls.assert_not_called()

    def test_recheck_before_connect(self):
        for link in (SIGNED.replace('https:', 'http:'), SIGNED.replace('api.', 'cdn.'),
                     URL.replace('.invalid', '.invalid@other.example'), URL.replace('.invalid', '.invalid.other.example'),
                     URL.replace('.invalid', '.invalid:443'), URL.replace('.invalid', '.invalid:9443'),
                     URL + '#fragment', URL + '/extra', URL + '?next=bad', URL + '%2f..', URL + '\n',
                     URL.replace('/123','/../123'), SIGNED + '&payload=abc', SIGNED + '&x=1',
                     SIGNED.replace('YWJj','%0D%0A'), SIGNED + '\r\nOther: key', None):
            self.assertIsNone(ym.locator(inbound(link=link)))
            with self.assertRaises(ym.MediaError):
                ym.download(dict(self.info,link=link), SECRET)
        for extra in [dict(mime=[]), dict(kind='video'), dict(size=True), dict(size=0), dict(sha256='x')]:
            with self.assertRaises(ym.MediaError):
                ym.download(dict(self.info,**extra), SECRET)
        self.tls.assert_not_called()

    def test_tls_request(self):
        self.conn.getresponse.return_value = Response()
        self.assertEqual(ym.download(self.info, SECRET), JPEG)
        self.assertEqual(self.tls.call_args.args, ('api.ycloud.example.invalid', 443))
        ctx = self.tls.call_args.kwargs['context']
        self.assertTrue(ctx.check_hostname)
        self.assertEqual(ctx.verify_mode, ssl.CERT_REQUIRED)
        self.conn.set_debuglevel.assert_called_once_with(0)
        self.conn.request.assert_called_once()
        self.assertEqual(self.conn.request.call_args.args, ('GET', SIGNED[len('https://api.ycloud.example.invalid'):]))
        self.assertEqual(self.conn.request.call_args.kwargs['headers']['X-API-Key'], SECRET)
        self.conn.close.assert_called_once()

    def test_signed_short_window(self):
        for raw,mime in [(JPEG,'image/jpeg'),(PNG,'image/png'),(MP4,'video/mp4')]:
            self.conn.getresponse.return_value = Response(raw, mime)
            self.assertEqual(ym.download(ym.locator(inbound(raw, mime))),raw)
            self.assertNotIn('X-API-Key',self.conn.request.call_args.kwargs['headers'])

    def test_no_credentials_no_unsigned_or_stale_request(self):
        for link in [URL, SIGNED.replace(str(NOW),str(NOW-181)), SIGNED.replace(str(NOW),str(NOW+1))]:
            with self.assertRaises(ym.MediaError):
                ym.download(dict(self.info,link=link))
        for key in ['invalid\r\nheader',True,b'bytes']:
            with self.assertRaises(ym.MediaError):
                ym.download(self.info,key)
        with self.assertRaises(ym.MediaError):
            ym.download(dict(self.info,link=SIGNED.replace(str(NOW),str(NOW-7*86400))), SECRET)
        self.tls.assert_not_called()

    def test_redirect_http_and_response_validation(self):
        for response in (Response(status=302,Location='https://untrusted.invalid/'+SECRET), Response(status=301,Location=URL),
                         Response(status=403), Response(status=206), Response(mime='image/png'), Response(mime='text/html'),
                         Response(**{'Content-Encoding':'gzip'}), Response(**{'Content-Range':'bytes 1-5/100'}),
                         Response(**{'Content-Length':'12,12'}), Response(**{'Content-Length':'6000000'}),
                         Response(**{'Content-Length':'1'}), Response(**{'Transfer-Encoding':'chunked'}),
                         Response(JPEG[:-1], **{'Content-Length':str(len(JPEG))}),
                         Response(JPEG.replace(b'f',b'x'))):
            self.conn.getresponse.return_value = response
            self.conn.request.reset_mock()
            with self.assertRaises(ym.MediaError) as err:
                ym.download(self.info,SECRET)
            self.assertNotIn(SECRET,repr(err.exception))
            self.conn.request.assert_called_once()

    def test_bad_header_with_matching_digest(self):
        for raw,mime in [(b'not really jpg','image/jpeg'),(MP4,'image/png'), (PNG,'video/mp4'),
                         (MP4.replace(b'isom',b'heic'), 'video/mp4')]:
            self.conn.getresponse.return_value = Response(raw,mime)
            with self.assertRaises(ym.MediaError):
                ym.download(ym.locator(inbound(raw,mime)),SECRET)

    def test_bounded_chunked(self):
        info = dict(self.info, size=None)
        for extra in (b'',b'x'):
            response = Response(JPEG+extra, **{'Transfer-Encoding':'chunked'})
            del response.headers['Content-Length']
            self.conn.getresponse.return_value = response
            with patch.dict(ym._LIMIT, image=len(JPEG)):
                if extra:
                    with self.assertRaisesRegex(ym.MediaError,'length'):
                        ym.download(info)
                else:
                    self.assertEqual(ym.download(info),JPEG)

    def test_actual_http_parser(self):
        for header, body in [
            (b'Content-Length: ' + str(len(JPEG)).encode(), JPEG),
            (b'Transfer-Encoding: chunked', f'{len(JPEG):x}'.encode()+b'\r\n'+JPEG+b'\r\n0\r\n\r\n'),
        ]:
            raw = b'HTTP/1.1 200 OK\r\nContent-Type: image/jpeg\r\n'+header+b'\r\n\r\n'+body
            self.conn.sock.makefile.return_value = io.BytesIO(raw)
            response = http.client.HTTPResponse(self.conn.sock)
            response.begin()
            self.conn.getresponse.return_value = response
            self.assertEqual(ym.download(self.info, SECRET), JPEG)

    def test_timeout_and_private_failures(self):
        self.conn.getresponse.return_value = Response()
        with patch.object(ym.time,'monotonic',side_effect=[0,1,25,25]):
            with self.assertRaisesRegex(ym.MediaError,'timeout'):
                ym.download(self.info,SECRET)
        self.conn.request.side_effect = OSError(SECRET + SIGNED)
        with self.assertRaises(ym.MediaError) as err:
            ym.download(self.info,SECRET)
        self.assertEqual(str(err.exception),'transport')
        self.assertIsNone(err.exception.__context__)
        self.assertIsNone(err.exception.__cause__)


if __name__ == '__main__':
    unittest.main()
