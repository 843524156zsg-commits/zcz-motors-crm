"""Synthetic loopback tests. The preview path must never save audio or send a message."""
import base64
import http.client
import json
import os
from pathlib import Path
import subprocess
import tempfile
import threading
import unittest
from unittest.mock import patch
import wave

from desk import Desk
import local_extra
import local_translate
import local_voice
from server import Local


class ComposerTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.app = Desk(self.root/'demo.sqlite3', seed=True)
        self.server = Local(self.app, 0)
        self.thread = threading.Thread(target=self.server.serve_forever, args=(.02,), daemon=True)
        self.thread.start()
        self.addCleanup(self.close)
        self.cookie = ''
        self.actor = 'admin.0'
        self.call('/api/state')
        self.switch('Frank')
        self.target = self.target_for('es')

    def close(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(2)

    def call(self, route, body=None, code=200, **headers):
        connection = http.client.HTTPConnection('127.0.0.1', self.server.server_port, timeout=60)
        try:
            base = {'X-Desk-Actor':self.actor, 'Cookie':self.cookie, 'Origin':self.server.origin,
                    'Content-Type':'application/json'}
            connection.request('POST' if body else 'GET', route,
                               json.dumps(body).encode() if body else None, {**base, **headers})
            response = connection.getresponse()
            if response.getheader('Set-Cookie'):
                self.cookie = response.getheader('Set-Cookie').split(';')[0]
            payload = response.read()
            self.assertEqual(response.status, code, payload[:160])
            return json.loads(payload) if 'json' in response.getheader('Content-Type') else payload
        finally:
            connection.close()

    def switch(self, name):
        self.call('/api/action', dict(action='role',name=name))
        self.actor = self.call('/api/state')['user']['actor']

    def target_for(self, lang):
        chats = self.call('/api/state')['chats']
        c = next(r for r in chats if r['lang']==lang and r['owner']=='Frank')
        if c['task'] and c['task']['status']=='未认领':
            self.call('/api/action', dict(action='claim', cid=c['id']))
            return self.target_for(lang)
        return dict(action='compose', cid=c['id'], lang=lang, version=c['version'])

    def test_exact_preview_read_only_and_worklet_is_local(self):
        self.assertIn(b'/static/voice.js',self.call('/'))
        self.assertIn(b'registerProcessor(',self.call('/static/voice.js'))
        before = self.call('/api/state')
        with patch.object(local_translate,'translate') as engine:
            row = self.call('/api/action',dict(self.target,zh='请问您的预算是多少？'))
            engine.assert_not_called()
        self.assertEqual(row['foreign'],'¿Cuál es su presupuesto?')
        self.assertEqual(row['engine'],'本机短语')
        after = self.call('/api/state')
        self.assertEqual(before['cursor'],after['cursor'])
        self.assertEqual(before['chats'],after['chats'])

    def test_auth_language_and_permissions_before_dictation(self):
        body = dict(self.target,zh='',audio='invalid')
        with patch.object(local_voice,'transcribe') as transcribe:
            for changes in [dict(version=1),dict(lang='en'),dict(zh='已有草稿'),dict(foreign='untrusted')]:
                self.call('/api/action', dict(body,**changes),400)
            self.call('/api/action',body,403,Cookie='')
            self.call('/api/action',body,403,Origin='null')
            self.call('/api/action',body,409,**{'X-Desk-Actor':'sales.3'})
            self.call('/api/action',body,409,**{'X-Desk-Epoch':'0'})
            self.switch('Henry')
            self.call('/api/action',body,400)
            self.switch('管理员')
            self.call('/api/action',body,400)
            self.switch('访客')
            self.call('/api/action',body,400)
            self.switch('Derek')
            frozen=next(r for r in self.call('/api/state')['chats'] if r['task'] and r['task']['priority']=='P0')
            self.call('/api/action',dict(body,cid=frozen['id'],version=frozen['version'],lang=frozen['lang']),400)
            transcribe.assert_not_called()

    def test_machine_translation_backs_off_on_mismatch_and_missing_model(self):
        body = dict(self.target_for('en'), zh='车身是蓝色，价格是 12345 美元。')
        with patch.object(local_translate,'translate',return_value={'status':'ready','engine':'fake',
                         'text':'This blue car costs USD 1345.'}):
            got = self.call('/api/action',body)
            self.assertEqual(got['foreign'],'')
            self.assertIn('数字',got['issue'])
            self.assertTrue(got['quote'])
        with patch.object(local_translate,'translate',return_value={'status':'missing','reason':'缺少本机资源'}):
            got = self.call('/api/action',body)
            self.assertEqual(got['foreign'],'')
            self.assertEqual(got['issue'],'缺少本机资源')
        with patch.object(local_translate,'translate') as machine:
            got = self.call('/api/action',dict(body,zh='这辆车的价格是12,345美元'))
            self.assertIn('USD 12,345',got['foreign'])
            machine.assert_not_called()

    def test_extension_optional_and_only_for_unmatched_phrases(self):
        mn = self.target_for('mn')
        with patch.object(local_extra,'enabled',return_value=True), patch.object(
            local_extra,'translate',return_value={'status':'ready','engine':'fake','text':'Сайн байна уу.'}) as model:
            phrase = self.call('/api/action',dict(mn,zh='您想找什么车型？'))
            self.assertEqual(phrase['engine'],'本机短语')
            got = self.call('/api/action',dict(mn,zh='您好。'))
            self.assertEqual(got['foreign'],'Сайн байна уу.')
            model.assert_called_once_with('您好。','mn')

    def test_arrival_during_decode_drops_result(self):
        def race(_):
            self.app.act('管理员',dict(action='incoming',cid=self.target['cid'],text='Hola'))
            return {'text':'请问您的预算是多少？','seconds':1,'warnings':[]}
        with patch.object(local_voice,'transcribe',side_effect=race):
            got=self.call('/api/action',dict(self.target,audio='synthetic'),400)
        self.assertIn('更新',got['error'])

    def test_role_changed_away_and_back_while_previewing(self):
        def switched(*args):
            self.switch('Derek')
            self.switch('Frank')
            return {'status':'ready','text':'Buenos días.','engine':'test'}
        with patch.object(local_translate,'translate',side_effect=switched):
            self.call('/api/action',dict(self.target,zh='早上好。'),409)

    def test_failure_and_warnings_do_not_save_or_send(self):
        body=dict(self.target,audio='invalid')
        before=self.call('/api/state')
        self.call('/api/action',body,400)
        with patch.object(local_voice,'transcribe',return_value={
             'text':'请问您的预算是多少？','warnings':['听写待核'],'seconds':1}):
            row=self.call('/api/action',body)
        self.assertEqual(row['warnings'],['听写待核'])
        self.assertNotIn('audio',row)
        self.assertEqual(before['chats'],self.call('/api/state')['chats'])
        with self.app.db() as db:
            self.assertEqual(db.execute('SELECT count(*) FROM outbox').fetchone()[0],0)

    @unittest.skipUnless(os.getenv('ZCZ_TEST_LOCAL_VOICE')=='1','Requires installed Mac speech assets')
    def test_generated_audio_to_local_preview_then_explicit_simulation(self):
        target=self.target_for('en')
        wav=self.root/'test.wav'
        subprocess.run(['/usr/bin/say','-v','Tingting','--data-format=LEI16@16000','-o',str(wav),
                        '请问您的预算是多少？'],check=True,timeout=15)
        with wave.open(str(wav)) as stream:
            audio=base64.b64encode(stream.readframes(stream.getnframes())).decode()
        wav.unlink()
        response=self.call('/api/action',dict(target,zh='',audio=audio))
        self.assertEqual(response['zh'],'请问您的预算是多少？')
        self.assertEqual(response['foreign'],'What is your budget?')
        self.assertNotIn('audio',response)
        with self.app.db() as db:
            self.assertEqual(db.execute('SELECT count(*) FROM outbox').fetchone()[0],0)
        self.switch('管理员')
        self.call('/api/action',dict(action='pause',paused=False))
        self.switch('Frank')
        draft=self.call('/api/action',dict(target,action='draft',zh=response['zh'],foreign=response['foreign']))
        for op in ('approve','send'):
            self.call('/api/action',dict(action=op,cid=target['cid'],draft_id=draft['id']))
        self.call('/api/action',dict(action='send',cid=target['cid'],draft_id=draft['id']),400)
        with self.app.db() as db:
            self.assertEqual(db.execute('SELECT count(*) FROM outbox').fetchone()[0],1)
            msg=db.execute("SELECT kind,original,zh,status FROM messages WHERE source='desk'").fetchone()
            self.assertEqual(tuple(msg),('text',response['foreign'],response['zh'],'模拟已发'))
        for file in self.root.iterdir():
            if file.is_file():
                self.assertNotIn(audio[:256].encode(),file.read_bytes())


if __name__=='__main__':
    unittest.main()
