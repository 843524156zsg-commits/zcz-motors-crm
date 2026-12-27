"""合成数据回环测试，不查询互联网、不接触真实账号。"""
import base64, http.client, json, os, socket, tempfile, threading, time, unittest
from pathlib import Path
from desk import Desk
from server import Local
from test_ycloud_demo import fixture, signed, SECRET

class LocalTest(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.app=Desk(Path(tmp.name)/'sample.db')
        self.key=os.urandom(24).hex()
        self.server=Local(self.app,0,token=self.key,identity='管理员',test_key=SECRET)
        self.thread=threading.Thread(target=self.server.serve_forever,args=(.01,),daemon=True)
        self.thread.start()
        self.addCleanup(self.close)
        self.cookie=''
        self.actor='admin.0'
        self.getstate()

    def close(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(2)

    def call(self,route,data=None,headers=None,code=200):
        conn=http.client.HTTPConnection('127.0.0.1',self.server.server_port,timeout=4)
        base={'Cookie':self.cookie,'Content-Type':'application/json','Origin':self.server.origin,'X-Desk-Actor':self.actor}
        base.update(headers or {})
        try:
            conn.request('GET' if data is None else 'POST',route,
                         data if data is None or isinstance(data,bytes) else json.dumps(data).encode(),base)
            r=conn.getresponse()
            if r.getheader('Set-Cookie'):self.cookie=r.getheader('Set-Cookie').split(';')[0]
            body=r.read()
            self.assertEqual(r.status,code,body[:180])
            if 'json' in r.getheader('Content-Type','') and body:return json.loads(body)
            return body
        finally:conn.close()

    def getstate(self):
        state=self.call('/api/state')
        self.actor=state['user']['actor']
        return state

    def test_local_html_and_requests(self):
        self.assertIn('销售工作台'.encode(),self.call('/'))
        self.assertTrue(self.call('/health')['ok'])
        self.assertNotIn(b'http://',self.call('/static/index.html',code=404).get('error','').encode())
        for path in ['/static/app.js','/static/style.css','/%E5%BA%93%E5%AD%98%E6%A8%A1%E6%9D%BF.csv']:
            self.assertGreater(len(self.call(path)),100)
        self.call('/api/state',headers={'Host':'localhost.invalid'},code=403)
        act={'action':'scenario','scenario':'stock'}
        self.call('/api/action',act,{'Origin':'null'},403)
        self.call('/api/action',act,{'Cookie':''},403)
        self.call('/api/action',act,{'X-Desk-Actor':'sales.1'},409)
        self.call('/api/action',act)
        self.call('/api/action',dict(action='role',name='Derek'))
        self.call('/api/action',act,code=409)
        self.assertEqual(self.getstate()['chats'],[])
        self.call('/api/action',act,code=400)
        self.call('/api/action',dict(action='role',name='Henry'))
        self.assertEqual(len(self.getstate()['chats']),1)

    def test_readonly_api_and_default_off(self):
        req=dict(id=7,method='tools/list',jsonrpc='2.0')
        self.call('/mcp',req,code=403)
        headers={'Authorization':'Bearer '+self.key}
        tools=self.call('/mcp',req,headers)['result']['tools']
        self.assertEqual(len(tools),6)
        self.assertTrue(all(t['annotations']['readOnlyHint'] for t in tools))
        req.update(method='tools/call',params={'name':'send'})
        self.assertIn('error',self.call('/mcp',req,headers))
        self.server.token=b''
        self.call('/mcp',req,headers,403)
        self.server.test_key=b''
        self.call('/mock/ycloud',{},code=403)

    def test_signed_http_replay(self):
        t=int(time.time())
        body,headers=signed(fixture(at=t),t)
        headers=dict(headers)
        self.call('/mock/ycloud',body+b' ',headers,403)
        self.assertEqual(self.getstate()['chats'],[])
        for i in range(3):
            r=self.call('/mock/ycloud',body,headers)
            self.assertEqual(r['duplicate'],bool(i))
        chats=self.getstate()['chats']
        self.assertEqual(len(chats),1)
        self.assertEqual(len(chats[0]['messages']),1)

    def connect(self,cursor):
        sock=socket.create_connection(self.server.server_address,timeout=3)
        self.addCleanup(sock.close)
        key=base64.b64encode(os.urandom(16)).decode()
        sock.sendall(('\r\n'.join([f'GET /ws?cursor={cursor} HTTP/1.1','Host: '+self.server.addr,
             'Upgrade: websocket','Connection: Upgrade','Origin: '+self.server.origin,
             'Cookie: '+self.cookie,'Sec-WebSocket-Version: 13','Sec-WebSocket-Key: '+key,'',''])).encode())
        stream=sock.makefile('rb')
        self.addCleanup(stream.close)
        self.assertIn(b'101',stream.readline())
        while stream.readline() not in (b'',b'\r\n'):pass
        return stream

    def frame(self,stream):
        op,n=stream.read(2)
        self.assertEqual(op,129)
        return json.loads(stream.read(n))['cursor']

    def test_ws_snapshot_latency_reconnect(self):
        stream=self.connect(0)
        original,zh=[],[]
        for i in range(10):
            start=time.perf_counter()
            cid=self.call('/api/action',dict(action='incoming',name='demo-%d'%i,text='Hello',lang='en'))['cid']
            first=None
            while True:
                self.frame(stream)
                state=self.getstate()
                row=next((r for r in state['chats'] if r['id']==cid),None)
                if not row:continue
                m=row['messages'][0]
                self.assertEqual(m['original'],'Hello')
                if first is None:first=time.perf_counter()-start
                if m['zh']:break
            original.append(first)
            zh.append(time.perf_counter()-start)
        print('10 synthetic messages | max original %.3f s | max zh %.3f s | >1 s / >5 s %d / %d' %
              (max(original),max(zh),sum(t>1 for t in original),sum(t>5 for t in zh)))
        self.assertLess(max(original),1)
        self.assertLess(max(zh),5)
        stream.close()
        self.call('/api/action',dict(action='scenario',scenario='payment'))
        self.assertGreater(self.frame(self.connect(state['cursor'])),state['cursor'])
        self.assertEqual(len(self.getstate()['chats']),11)

    def test_customer_request_today_out_of_hours(self):
        from datetime import datetime
        from desk import NZ
        now=datetime(2026,12,27,20,0,tzinfo=NZ).timestamp()
        self.app.clock=lambda:now
        self.call('/api/action',dict(action='scenario',scenario='quote'))
        self.assertEqual(self.getstate()['chats'][0]['task']['due'],now+900)

    def test_expiry_is_internal_only(self):
        now=time.time()
        self.app.clock=lambda:now
        self.call('/api/action',dict(action='scenario',scenario='spanish'))
        now+=5
        self.app.tick()
        self.assertIsNotNone(self.getstate()['chats'][0]['draft'])
        now+=86400
        self.app.tick()
        item=self.getstate()['chats'][0]
        self.assertFalse(item['draft'])
        self.assertEqual(item['task']['priority'],'P3')
        self.assertTrue(all(m['side']=='in' for m in item['messages']))

    def test_shutdown_pauses_local_demo_only(self):
        self.call('/api/action',dict(action='pause',paused=False))
        self.call('/api/action',dict(action='stop_local'),code=400)
        self.assertFalse(self.getstate()['paused'])
        self.assertTrue(self.call('/api/action',dict(action='stop_local',confirm='stop-local-demo'))['ok'])
        self.thread.join(2)
        self.assertTrue(self.app.state('管理员')['paused'])
        self.assertFalse(self.thread.is_alive())

    def test_quote_exact_sales_guide(self):
        cid=self.call('/api/action',dict(action='scenario',scenario='quote'))['cid']
        self.call('/api/action',dict(action='pause',paused=False))
        self.call('/api/action',dict(action='role',name='Frank'))
        self.getstate()
        for action in ('claim','progress'):
            self.call('/api/action',dict(action=action,cid=cid))
        self.app.tick()
        self.call('/api/action',dict(action='stock',item={'sku':'EX-01','model':'RAV4','year':'2021','brand':'Toyota','status':'在售'}))
        for body in [dict(zh='您需要左舵还是右舵？'),
                     dict(zh='2 辆 2021 年 RAV4 合计 USD 36,000，CIF 蒙巴萨。',foreign='The total for 2 vehicles (2021 RAV4) is USD 36,000, CIF Mombasa.',
                          sku='EX-01',currency='USD',terms='CIF',scope='两辆合计，含车价、运费和保险至蒙巴萨港',valid=time.time()+600,quote=True)]:
            ver=self.getstate()['chats'][0]['version']
            d=self.call('/api/action',dict(action='draft',cid=cid,version=ver,**body))
            self.call('/api/action',dict(action='approve',cid=cid,draft_id=d['id']))
            self.call('/api/action',dict(action='send',cid=cid,draft_id=d['id']))
        r=self.getstate()['chats'][0]
        self.assertEqual(r['quotes'][0]['actual'],body['foreign'])
        self.assertEqual(len(r['messages']),4)

    def test_not_a_demo_database_cannot_be_opened(self):
        import sqlite3
        path=self.app.path.parent/'unrelated.db'
        db=sqlite3.connect(path)
        db.execute('CREATE TABLE untouched(id INTEGER)')
        db.commit()
        db.close()
        with self.assertRaises(ValueError):Desk(path,True)
        db=sqlite3.connect(path)
        self.assertEqual(db.execute("SELECT name FROM sqlite_master").fetchall(),[('untouched',)])
        db.close()

    def test_restarting_default_app_pauses_without_reseeding(self):
        d=Desk(self.app.path.parent/'another.db',True)
        d.act('管理员',dict(action='pause',paused=False))
        second=Desk(d.path,True).state('管理员')
        self.assertTrue(second['paused'])
        self.assertEqual(len(second['chats']),7)

    def test_team_visibility_after_resolution(self):
        cid=self.app.act('管理员',dict(action='scenario',scenario='payment'))['cid']
        self.app.tick()
        self.assertEqual(len(self.app.state('Henry')['chats']),1)
        for action in ('claim','progress','resolve'):
            self.app.act('Derek',dict(action=action,cid=cid))
        self.assertEqual(len(self.app.state('Henry')['chats']),0)
        self.assertEqual(len(self.app.state('Derek')['chats']),1)

    def test_first_assistant_disclosure_separate_from_human_text(self):
        import rules
        for lang in rules.LANGS:
            text='您需要左舵还是右舵？'
            self.assertNotIn('ZCZ Motors',rules.outgoing(text,lang))
            self.assertIn('ZCZ Motors',rules.reception(rules.outgoing(text,lang),lang))
            self.assertFalse(rules.guard(rules.reception(text,'zh'),rules.reception(rules.outgoing(text,lang),lang)))
        now=time.time()
        self.app.clock=lambda:now
        self.call('/api/action',dict(action='scenario',scenario='spanish'))
        now+=5
        self.app.tick()
        c=self.getstate()['chats'][0]
        self.assertTrue(c['draft']['zh'].endswith('销售同事直接跟您对接。'))
        self.assertIn('ZCZ Motors',c['draft']['foreign'])
        self.assertNotIn('ZCZ Motors',c['messages'][0]['original'])
