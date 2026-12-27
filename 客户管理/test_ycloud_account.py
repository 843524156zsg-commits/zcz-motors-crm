"""No actual connections. Synthetic HTTPS responses never leave this process."""
import json
import ssl
import unittest
from unittest.mock import patch

if __package__:
    from . import ycloud_account as acct
else:
    import ycloud_account as acct


KEY = 'synthetic-example-only'
SECRET = 'synthetic-endpoint-only'
WABA, OWN, PHONE_ID = '102', '+6490000000', '203'
LINE = dict(wabaId=WABA, phoneNumber=OWN, id=PHONE_ID, status='CONNECTED')
ACCOUNT = dict(id=WABA, accountReviewStatus='APPROVED')
URL = 'https://demo-1.chatgpt.site/hooks/ycloud/'+'a'*64
EID = 'endpoint-77'
PATH = '/v2/webhookEndpoints'


class Response:
    def __init__(self, obj, status=200, mime='application/json; charset=utf-8', size=None):
        self.data = obj if isinstance(obj,bytes) else json.dumps(obj).encode()
        self.status = status
        self.headers = {'Content-Length':size or str(len(self.data)), 'Content-Type':mime}

    def read(self, n):
        return self.data[:n]

    def getheader(self, k, default=None):
        return self.headers.get(k, default)


def endpoint(state='disabled', url=URL, **custom):
    obj = dict(id=EID, url=url, status=state, description=acct._description(url),
               enabledEvents=list(reversed(acct.EVENTS)))
    return dict(obj, **custom)


class AccountTests(unittest.TestCase):
    def setUp(self):
        # Even a regression accidentally creating an unmocked socket must fail closed.
        for obj in (patch('socket.create_connection',side_effect=AssertionError('network disabled')),
                    patch.object(acct.http.client,'HTTPSConnection', side_effect=self.connection)):
            obj.start()
            self.addCleanup(obj.stop)
        self.calls = []
        self.replies = []
        self.closes = 0

    def connection(self, host, port, *, timeout, context):
        self.assertEqual((host,port), ('api.ycloud.example.invalid',443))
        self.assertTrue(0<timeout<=15 and context.check_hostname and context.verify_mode==ssl.CERT_REQUIRED)
        return self

    def set_debuglevel(self, n):
        self.assertEqual(n,0)

    def request(self, method, path, headers, body):
        self.assertEqual(headers['X-API-Key'], KEY)
        self.assertNotIn(KEY,path)
        self.assertNotIn(KEY,str(body))
        self.calls.append((method,path,json.loads(body) if body else None))

    def getresponse(self):
        reply = self.replies.pop(0)
        if isinstance(reply,Exception):
            raise reply
        return reply if isinstance(reply,Response) else Response(reply)

    def close(self):
        self.closes += 1

    def tearDown(self):
        self.assertEqual(len(self.calls), self.closes)
        self.assertEqual(len(self.replies),0)

    def reject(self, fn, *args):
        with self.assertRaises(acct.AccountError) as raised:
            fn(*args)
        for value in (KEY, SECRET, URL, EID):
            self.assertNotIn(value, str(raised.exception))

    def test_verify_pinned_identity(self):
        self.replies += [LINE,ACCOUNT]
        self.assertEqual(acct.verify(KEY,WABA,OWN), (WABA,PHONE_ID))
        self.assertEqual(self.calls, [
            ('GET','/v2/whatsapp/phoneNumbers/102/%2B6490000000',None),
            ('GET','/v2/whatsapp/businessAccounts/102',None)])

    def test_bad_input_no_requests(self):
        for params in ((KEY,'../',OWN), (KEY,WABA,'+64210005701'),
                       (KEY,WABA,'0210005701'), (KEY+'\r\nX: header',WABA,OWN)):
            self.reject(acct.verify,*params)
        for url in (URL.replace('https','http'),URL+'?forward=1',URL+'#',URL+'/',
                    URL.replace('demo-1','user:pass@demo-1'),URL.replace('.site','.site.invalid'),
                    URL.replace('demo-1.',''), URL.replace('demo-1','-invalid'),
                    URL.replace('demo-1','..'),URL.replace('site','site:8000'),
                    URL.replace('ycloud','ycloud/..'), URL[:-1], URL+'\n',URL.upper(),None):
            self.reject(acct.provision,KEY,url)
            self.reject(acct.set_active,KEY,url,EID,True)
        self.reject(acct.set_active,KEY,URL,'../other',True)
        self.reject(acct.set_active,KEY,URL,EID,1)
        self.assertFalse(self.calls)

    def test_account_mismatch_or_restrictions(self):
        for changed in (dict(wabaId='103'),dict(phoneNumber='+6490000001'),dict(id=None),
                        dict(status='PENDING'),dict(status='DISCONNECTED'),dict(status='connected')):
            self.replies.append(dict(LINE,**changed))
            self.reject(acct.verify,KEY,WABA,OWN)
        for changed in (dict(accountReviewStatus='PENDING'),dict(accountReviewStatus='REJECTED'),
                        dict(id='103'),dict(decision='REJECTED'),dict(restrictions=['test']),
                        dict(banState='DISABLE'),dict(updateEvent='ACCOUNT_DISCONNECTED'),dict(removed=True)):
            self.replies += [LINE,dict(ACCOUNT,**changed)]
            self.reject(acct.verify,KEY,WABA,OWN)
        self.assertTrue(all(row[0]=='GET' for row in self.calls))

    def test_no_redirect_retries_or_disclosure(self):
        for response in (Response({},302),Response({},401),Response({},403),Response({},404),Response({},429),
                         Response({},500), RuntimeError(KEY+URL+SECRET), Response(LINE,mime='text/html'),
                         Response(LINE,size='42'), Response(b'{"id":"203","id":"203"}'),
                         Response(b'{"unexpected":NaN}'), Response(dict(LINE,error=KEY+SECRET)),
                         Response(b' '*524289)):
            self.replies.append(response)
            n=len(self.calls)
            self.reject(acct.verify,KEY,WABA,OWN)
            self.assertEqual(len(self.calls),n+1)

    def test_create_disabled(self):
        for url in (URL,URL.replace('chatgpt.site','trycloudflare.com')):
            self.replies.append(endpoint(url=url,secret=SECRET))
            self.assertEqual(acct.provision(KEY,url),(EID,SECRET))
            method,path,data = self.calls[-1]
            self.assertEqual((method,path),('POST',PATH))
            self.assertEqual(set(data),{'description','url','enabledEvents','status'})
            self.assertEqual(data['url'],url)
            self.assertEqual(data['status'],'disabled')
            self.assertEqual(set(data['enabledEvents']), {'whatsapp.inbound_message.received',
                              'whatsapp.smb.message.echoes','whatsapp.message.updated'})
            self.assertNotIn(url.split('/')[-1],data['description'])
        self.assertNotEqual(self.calls[0][2]['description'],self.calls[1][2]['description'])

    def test_untrusted_created_endpoint(self):
        for response in (endpoint(),endpoint('active',secret=SECRET),endpoint(secret=KEY),
                         endpoint(secret=SECRET,id='other/123'),endpoint(secret=SECRET,enabledEvents=['*'])):
            self.replies.append(response)
            self.reject(acct.provision,KEY,URL)
        self.assertTrue(all(row[0]=='POST' for row in self.calls))

    def test_foreign_or_changed_endpoint_never_patched(self):
        for obj in (endpoint(id='other-id'),endpoint(description='ZCZ pilot 5701'),
                    endpoint(url=URL[:-1]+'b'),endpoint(enabledEvents=[acct.EVENTS[0]]*3),
                    endpoint(enabledEvents=list(acct.EVENTS)+['extra']),endpoint('unknown')):
            for desired in (False,True):
                self.replies.append(obj)
                self.reject(acct.set_active,KEY,URL,EID,desired)
        self.assertTrue(all(row==('GET',PATH+'/'+EID,None) for row in self.calls))

    def test_transition_and_idempotence(self):
        for on,old,new in ((True,'disabled','active'),(False,'active','disabled')):
            self.replies += [endpoint(old),endpoint(new),endpoint(new),endpoint(new)]
            self.assertTrue(acct.set_active(KEY,URL,EID,on))
            self.assertTrue(acct.set_active(KEY,URL,EID,on))
            path=PATH+'/'+EID
            self.assertEqual(self.calls[-4:],[('GET',path,None),('PATCH',path,dict(status=new)),
                                             ('GET',path,None),('GET',path,None)])

    def test_not_confirmed(self):
        self.replies += [endpoint(),endpoint('active'),endpoint()]
        self.reject(acct.set_active,KEY,URL,EID,True)
        self.replies += [endpoint(),TimeoutError(KEY+SECRET)]
        self.reject(acct.set_active,KEY,URL,EID,True)
        self.assertEqual([r[0] for r in self.calls],['GET','PATCH','GET','GET','PATCH'])
