import json,unittest,http.client,threading,hmac,time
import pilot_gateway as g

class TestIsolation(unittest.TestCase):
    def setUp(self):
        self.b=g.Bridge()
        self.a=self.open(g.Admin)
        self.w=self.open(g.Webhook)
    def open(self,cls):
        s=g.SafeHTTP(0,cls,self.b)
        self.addCleanup(s.server_close)
        self.addCleanup(s.shutdown)
        threading.Thread(target=s.serve_forever,kwargs={'poll_interval':.02},daemon=True).start()
        return s.server_port
    def call(self,port,path,method='GET',data=None,headers=None):
        h=http.client.HTTPConnection('127.0.0.1',port,timeout=2)
        h.request(method,path,data,headers or {})
        r=h.getresponse()
        out=r.status,r.read()
        h.close()
        return out
    def test_public_isolation(self):
        for path in ('/','/status','/api/state','/connect','/recheck','/pilot.js','/test','/disconnect'):
            for m in ['GET','POST']:self.assertEqual(self.call(self.w,path,m),(404,b''))
        headers={'Content-Type':'application/json'}
        self.assertEqual(self.call(self.w,self.b.route,'POST',self.b.challenge,headers),(403,b''))
        t=str(int(time.time()))
        s=hmac.digest(self.b.probe_secret,t.encode()+b'.'+self.b.challenge,'sha256').hex()
        headers['YCloud-Signature']='t='+t+',s='+s
        self.assertEqual(self.call(self.w,self.b.route,'POST',self.b.challenge,headers)[0],200)
        self.assertFalse(sum(g.status(self.b)['diagnostics'].values()))
        self.assertEqual(self.call(self.w,self.b.route,'POST',b'{}',headers),(403,b''))
        self.assertEqual(g.status(self.b)['diagnostics']['auth'],1)
        self.assertFalse(g.status(self.b)['verified'])
    def test_public_navigation_only_allows_admin_landing_on_loopback(self):
        header={'Sec-Fetch-Site':'cross-site','Sec-Fetch-Dest':'document','Sec-Fetch-Mode':'navigate'}
        self.assertEqual(self.call(self.a,'/',headers=header)[0],200)
        self.assertEqual(self.call(self.a,'/status',headers=header)[0],403)
        self.assertEqual(self.call(self.a,'/',headers=dict(header,Host='evil.example'))[0],403)
        self.assertEqual(self.call(self.a,'/test','POST',b'{}',header)[0],403)
        self.assertEqual(self.call(self.a,'/test','POST',b'{}')[0],403)
        self.assertEqual(self.call(self.a,'/status')[0],200)
        header={'Origin':'http://127.0.0.1:'+str(self.a),'X-ZCZ-Pilot':'1','Content-Type':'application/json'}
        self.assertEqual(self.call(self.a,'/test','POST',b'{}',header)[0],400)
        self.assertFalse(g.status(self.b)['canSend'])
    def test_restricted_assets(self):
        for kind in ('image','video'):self.assertGreater(len(g.test_asset(kind)[0]),1024)
        with self.assertRaises(KeyError):g.test_asset('../secret')
    def test_local_full_round(self):
        # Fake responses only. A separate ephemeral localhost admin and callback socket.
        import tempfile
        from unittest.mock import patch
        import test_pilot_channel as demo
        import pilot_channel as pc
        from pathlib import Path
        from hashlib import sha256
        from contextlib import ExitStack
        import base64
        now=demo.NOW
        http=demo.Transport()
        args={'Origin':'http://127.0.0.1:'+str(self.a),'Content-Type':'application/json','X-ZCZ-Pilot':'1'}
        def request(path,**pay):
            code,body=self.call(self.a,path,'POST',json.dumps(pay).encode(),args)
            return code,json.loads(body)
        def hook(msg):
            raw,h=demo.signed(msg,now)
            self.assertEqual(200,self.call(self.w,self.b.route,'POST',raw,dict(h.items()))[0])
        def fake(root,**kw):
            return pc.Pilot(folder,own=demo.OWN,expected_waba=kw.get('expected_waba'),api_key=kw.get('api_key'),secret=kw.get('secret'),
                            enabled=kw.get('enabled'),clock=lambda:now,connection_factory=http)
        with ExitStack() as stack:
            folder=Path(stack.enter_context(tempfile.TemporaryDirectory()))/'pilot'
            stack.enter_context(patch.object(pc,'TEST_PHONE',demo.PEER))
            stack.enter_context(patch.object(g,'Pilot',side_effect=fake))
            stack.enter_context(patch.object(g,'pinned_account',return_value='102'))
            stack.enter_context(patch.object(self.b,'online',return_value=True))
            http.replies.extend([demo.PHONE,demo.ACCOUNT])
            self.assertEqual(request('/connect',key=demo.KEY,secret=demo.SECRET.decode())[0],200)
            run=g.status(self.b)['run']
            self.assertFalse(g.status(self.b)['textConfirmed'])
            pay=dict(run=run,free=True,kind='text')
            self.assertEqual(request('/test',**pay)[0],400)
            hook(demo.fixture(peer=demo.OTHER))
            self.assertFalse(g.status(self.b)['canSend'])
            self.assertEqual(g.status(self.b)['diagnostics']['filtered'],1)
            self.assertNotIn(demo.OTHER,str(g.status(self.b)))
            self.assertEqual(request('/recheck',run='wrong')[0],400)
            self.assertEqual(request('/recheck',run=run,key='never')[0],400)
            self.assertEqual(len(http.calls),2)
            http.replies.extend([demo.PHONE,demo.ACCOUNT])
            now+=1
            self.assertEqual(request('/recheck',run=run)[0],200)
            self.assertEqual(len(http.calls),4)
            self.assertTrue(all(q[0]=='GET' for q in http.calls))
            self.assertEqual(g.status(self.b)['verifiedAt'],now)
            self.assertEqual(g.status(self.b)['run'],run)
            self.assertFalse(g.status(self.b)['canSend'])
            raw,h=demo.signed(demo.fixture(at=now+0.5),now)
            self.assertEqual(self.call(self.w,self.b.route,'POST',raw,dict(h.items()))[0],503)
            self.assertEqual(g.status(self.b)['diagnostics']['clock'],1)
            self.assertFalse(g.status(self.b)['canSend'])
            now+=361
            hook(demo.fixture(at=now-360))
            state=g.status(self.b)
            self.assertEqual((state['canSend'],state['late'],state['latencyMs']),(True,1,360000))
            for f in (dict(free=False),dict(run='wrong'),dict(to=demo.OTHER)):
                self.assertEqual(request('/test',**dict(pay,**f))[0],400)
            http.replies.extend([demo.PHONE,demo.ACCOUNT])  # 5 minute revalidation
            for kind in ['text','image','video']:
                pay['kind']=kind
                if kind!='text':
                    media='101' if kind=='image' else '102'
                    http.replies.append(dict(id=media))
                http.replies.append(demo.accepted(kind,type=kind))
                code,attempt=request('/test',**pay)
                self.assertEqual((code,attempt.get('state')),(200,'accepted'),attempt)
                self.assertNotIn(kind,g.status(self.b)['delivered'])
                now+=1
                hook(demo.fixture(demo.yc.UPDATE,kind,status='sent',at=now))
                self.assertNotIn(kind,g.status(self.b)['delivered'])
                now+=2
                hook(demo.fixture(demo.yc.UPDATE,kind,status='delivered',at=now))
                self.assertTrue(g.status(self.b)['textConfirmed'])
                self.assertIn(kind,g.status(self.b)['delivered'])
                before=len(http.calls)
                self.assertTrue(request('/test',**pay)[1]['duplicate'])
                self.assertEqual(before,len(http.calls))
                if kind!='text':
                    raw,mime=g.test_asset(kind)
                    asset=dict(id=media,caption='caption',mime_type=mime,sha256=base64.b64encode(sha256(raw).digest()).decode(),
                        link='https://api.ycloud.com/v2/whatsapp/media/download/'+media+'?sig=synthetic&payload=example')
                    hook(demo.fixture(mid=kind+'-reply',at=now,type=kind,**{kind:asset}))
                    state=g.status(self.b)
                    preview=next(r for r in state['events'] if r.get('caption')=='caption' and r['kind']==kind)
                    self.assertNotIn('sig=synthetic',str(state))
                    self.assertNotIn(demo.KEY,str(state))
                    self.assertIn('preview',preview)
                    with patch.object(self.b.vault,'fetch',return_value=(raw,mime)):
                        body=json.dumps(dict(run=run,id=preview['preview'])).encode()
                        self.assertEqual(self.call(self.a,'/preview','POST',body,args),(200,raw))
                        self.assertEqual(self.call(self.w,'/preview','POST',body,args)[0],404)
            self.assertEqual(g.status(self.b)['delivered'],['image','text','video'])
            self.assertEqual(g.status(self.b)['late'],1)
            self.assertEqual(request('/disconnect')[0],200)
            self.assertFalse(sum(g.status(self.b)['diagnostics'].values()))
            self.assertEqual(g.status(self.b)['delivered'],[])
            self.assertIsNone(self.b.vault)
    def test_key_only_does_not_subscribe(self):
        import tempfile
        from unittest.mock import patch
        import test_pilot_channel as demo
        import pilot_channel as pc
        from pathlib import Path
        from contextlib import ExitStack
        import pilot_subscription as sub
        http=demo.Transport()
        self.b.origin='https://synthetic-only.trycloudflare.com'
        args={'Origin':'http://127.0.0.1:'+str(self.a),'Content-Type':'application/json','X-ZCZ-Pilot':'1'}
        def request(path,**pay):
            code,body=self.call(self.a,path,'POST',json.dumps(pay).encode(),args)
            self.assertNotIn(demo.KEY.encode(),body)
            return code,json.loads(body)
        def fake(root,**kw):
            return pc.Pilot(folder,own=demo.OWN,expected_waba=kw.get('expected_waba'),api_key=kw.get('api_key'),secret=kw.get('secret'),
                            enabled=kw.get('enabled'),clock=lambda:demo.NOW,connection_factory=http)
        with ExitStack() as stack:
            folder=Path(stack.enter_context(tempfile.TemporaryDirectory()))/'pilot'
            stack.enter_context(patch.object(pc,'TEST_PHONE',demo.PEER))
            stack.enter_context(patch.object(g,'Pilot',side_effect=fake))
            stack.enter_context(patch.object(g,'pinned_account',return_value='102'))
            stack.enter_context(patch.object(self.b,'online',return_value=True))
            http.replies.extend([demo.PHONE,dict(demo.ACCOUNT,accountReviewStatus='PENDING')])
            self.assertEqual(request('/connect',key=demo.KEY)[0],400)
            denied=g.status(self.b)
            self.assertTrue(denied['numberConnected'])
            self.assertIn('审核中',denied['identityIssue'])
            self.assertNotIn(demo.KEY,str(denied))
            self.assertFalse(denied['verified'] or denied['canSend'] or self.b.client)
            self.assertTrue(all(call[0]=='GET' for call in http.calls))
            http.calls.clear()
            http.replies.extend([demo.PHONE,demo.ACCOUNT])
            self.assertEqual(request('/connect',key=demo.KEY)[0],200)
            self.assertEqual(g.status(self.b)['identityIssue'],'')
            self.assertEqual(g.status(self.b)['subscription'],'off')
            run=g.status(self.b)['run']
            self.assertTrue(g.status(self.b)['verified'])
            self.assertEqual(request('/subscribe',run=run)[0],400)
            self.assertTrue(all(call[0]=='GET' for call in http.calls))
            self.assertEqual(self.call(self.w,self.b.route,'POST',b'{}',{'Content-Type':'application/json'})[0],403)
            opts=dict(run=run,confirm='temporary_whatsapp_all_events_5701_only')
            old=dict(id='wh_demo123',url=self.b.origin+self.b.route,description='ZCZ pilot 5701 '+self.b.route[-8:],
                     enabledEvents=list(sub.EVENTS),secret=demo.SECRET.decode(),status='disabled')
            active=dict(old,status='active')
            http.replies.extend([old,active,active])
            self.assertEqual(request('/subscribe',**opts)[0],200)
            self.assertEqual(g.status(self.b)['subscription'],'active')
            self.assertNotIn(demo.SECRET.decode(),str(g.status(self.b)))
            self.assertEqual(request('/subscribe',**opts)[0],400)
            self.assertEqual(json.loads(http.calls[2][3])['status'],'disabled')
            self.assertEqual(json.loads(http.calls[2][3])['enabledEvents'],list(sub.EVENTS))
            self.assertEqual(http.calls[3][0:2],('PATCH',sub.PATH+'/wh_demo123'))
            http.replies.extend([active,old,old])
            self.assertEqual(request('/disconnect')[0],200)
            self.assertEqual(json.loads(http.calls[-2][3]),{'status':'disabled'})
            self.assertEqual(g.status(self.b)['subscription'],'off')
            self.assertFalse(g.status(self.b)['verified'])
            self.assertIsNone(self.b.sub)
    def test_temporary_endpoint_fails_closed(self):
        from unittest.mock import MagicMock
        import pilot_subscription as sub
        url='https://example.trycloudflare.com'+self.b.route
        for link in [url.replace('https:','http:'),url+'?a=a',url.replace('.com/','.com.invalid/')]:
            with self.assertRaises(g.PilotError):sub.Subscription(None,link)
        client=MagicMock()
        client._secret=b''
        client.state.return_value={'verified':True}
        s=sub.Subscription(client,url)
        old=dict(id='wh_demo123',url=url,description=s.label,enabledEvents=list(sub.EVENTS),secret='fake-signing-only',status='disabled')
        client._request.side_effect=[old,TimeoutError(),dict(old,url='https://other.invalid/')]
        with self.assertRaises(g.PilotError):s.enable()
        self.assertEqual(s.status,'unknown')
        self.assertFalse(client._secret)
        self.assertEqual(client._request.call_count,3)
        with self.assertRaises(g.PilotError):s.enable()
        self.assertEqual(client._request.call_count,3)
