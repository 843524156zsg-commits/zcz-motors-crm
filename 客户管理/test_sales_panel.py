"""No credentials, account, CRM data or external network required."""
import http.client
import json
import re
import threading
import unittest
from unittest.mock import Mock

import sales_panel


class PanelTests(unittest.TestCase):
    def setUp(self):
        self.ctrl = Mock()
        self.state = dict(ready=False,enabled=False,remaining=0,notice='未开启',key='never-publish')
        self.ctrl.status.return_value=self.state
        self.panel=sales_panel.Panel(self.ctrl,port=0)
        worker=threading.Thread(target=self.panel.serve_forever,args=(.01,),daemon=True)
        worker.start()
        self.addCleanup(self.panel.server_close)
        self.addCleanup(self.panel.shutdown)
        self.headers={'X-ZCZ-CSRF':self.panel.csrf,'Origin':'http://'+self.panel.authority,
                      'Sec-Fetch-Site':'same-origin','Content-Type':'application/json'}
        self.command={'key':'local-fixture-only','limit':50,'confirmed':True}

    def request(self,path,body=None,headers=None):
        conn=http.client.HTTPConnection('127.0.0.1',self.panel.server_port,timeout=3)
        try:
            if body is not None and not isinstance(body,bytes):body=json.dumps(body).encode()
            conn.request('GET' if body is None else 'POST',path,body,headers if headers is not None else self.headers)
            response=conn.getresponse()
            raw=response.read()
            self.assertEqual(response.getheader('Cache-Control'),'no-store')
            self.assertNotIn(b'local-fixture-only',raw)
            self.assertNotIn(b'never-publish',raw)
            return response.status,raw,response.headers
        finally:
            conn.close()

    def test_shell_and_status(self):
        status,raw,headers=self.request('/',headers={})
        self.assertEqual(status,200)
        self.assertIn(self.panel.csrf.encode(),raw)
        self.assertIn('frame-ancestors',headers['Content-Security-Policy'])
        self.assertIn(re.search(br'nonce="([0-9a-f]+)"',raw)[1].decode(),headers['Content-Security-Policy'])
        self.assertNotIn(b'__NONCE__',raw)
        self.assertNotIn(b'localStorage',raw)
        self.assertIn(b'placeholder="1 ',raw)
        self.assertEqual(self.request('/state',headers={})[0],403)
        self.assertEqual(set(json.loads(self.request('/state')[1])),{'enabled','remaining','ready','notice'})
        self.ctrl.activate.assert_not_called()

    def test_origin_host_and_proof(self):
        for bad in ({'Host':'example.invalid'},{'X-ZCZ-CSRF':'invalid'},{'Origin':'null'},
                    {'Sec-Fetch-Site':'cross-site'},{'Origin':'http://localhost'}):
            for path,obj in (('/activate',self.command),('/disable',{})):
                self.assertEqual(self.request(path,obj,{**self.headers,**bad})[0],403)
        self.ctrl.activate.assert_not_called()
        self.ctrl.disable.assert_not_called()

    def test_limits_and_consent(self):
        for limit in (0,1001,True,2.5,'10',None):
            self.assertEqual(self.request('/activate',dict(self.command,limit=limit))[0],400)
        for bad in ({'confirmed':1},{'confirmed':False},{'key':''},{'key':'bad value'},{'additional':1}):
            self.assertEqual(self.request('/activate',{**self.command,**bad})[0],400)
        self.assertEqual(self.request('/activate',b'{"key":"a","limit":1,"limit":10,"confirmed":true}')[0],400)
        self.assertEqual(self.request('/disable',self.command)[0],400)
        self.ctrl.activate.assert_not_called()
        self.ctrl.disable.assert_not_called()

    def test_activation_stop_and_duplicates(self):
        self.ctrl.activate.side_effect=lambda key,limit:self.state.update(enabled=True,remaining=limit)
        self.ctrl.disable.side_effect=lambda:self.state.update(enabled=False)
        for limit in (1,1000):
            code,raw,_=self.request('/activate',dict(self.command,limit=limit))
            self.assertEqual(code,200)
            self.assertEqual(json.loads(raw)['remaining'],limit)
            self.assertEqual(self.request('/activate',self.command)[0],409)
            self.assertFalse(json.loads(self.request('/disable',{})[1])['enabled'])
        self.assertEqual(self.ctrl.activate.call_count,2)
        self.ctrl.activate.assert_called_with('local-fixture-only',1000)
        self.assertEqual(self.ctrl.disable.call_count,2)

    def test_no_error_leak_or_blind_retry(self):
        self.ctrl.activate.side_effect=RuntimeError('local-fixture-only')
        self.assertEqual(self.request('/activate',self.command)[0],503)
        self.ctrl.activate.assert_called_once()
        with self.panel.change:
            self.assertEqual(self.request('/activate',self.command)[0],409)
        self.ctrl.activate.assert_called_once()
