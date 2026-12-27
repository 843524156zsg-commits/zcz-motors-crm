"""Only mock TLS and account replies in a temporary test folder. Nothing is sent."""
from unittest.mock import patch
from pathlib import Path
import json,tempfile,time,unittest
import direct_acceptance as a

class Acceptance(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp=Path(tmp.name)
        self.cfg=dict(waba_id='12345',phone_number_id='54321',secret='fake-testing')
        self.r=a.Run(self.tmp,self.cfg)
        self.posts=[]
        self.results={}
        self.at=int(time.time())-9
        self.patches=[patch.object(a,'source',return_value=self.at),
                patch.object(a.account,'verify',return_value=('12345','54321')),
                patch.object(a.out,'transport',return_value=self.post),patch.object(a.time,'sleep',return_value=None),
                patch.object(a.account,'_request',side_effect=self.get)]
        for p in self.patches:
            p.start()
            self.addCleanup(p.stop)
    def get(self,key,method,path):
        assert method=='GET' and path.startswith('/v2/whatsapp/messages/')
        obj=self.results[path.rsplit('/',1)[-1]]
        return dict(obj,status='delivered')
    def post(self,method,path,body,ct):
        assert method=='POST'
        a.out._wire(path,body,ct)
        if path.endswith('upload'):return {'id':'9999'}
        msg=json.loads(body)
        self.posts.append(msg)
        n=str(len(self.posts))
        self.results[n]=dict(msg,status='accepted',id=n,wamid='wamid.'+n,wabaId='12345')
        return self.results[n]
    def run_fake(self):
        with patch.object(a.speech,'transcribe',return_value=a.CASES[-1][1]):
            self.assertTrue(self.r.voice(b'fake'))
        self.r.start=time.monotonic()
        self.r.run('mock-no-key')
    def test_delivery(self):
        self.run_fake()
        self.assertEqual(len(self.posts),4,self.r.notice)
        self.assertEqual([m['type'] for m in self.posts],['text','image','video','text'])
        self.assertTrue(all(row['status']=='已送达' and row['ms']!=None for row in self.r.rows))
        for i,m in enumerate(self.posts):
            self.assertEqual(m['to'],a.out.TEST)
            self.assertEqual(m[m['type']].get('caption',m[m['type']].get('body')),a.CASES[i][2])
        self.assertTrue(a.Run(self.tmp,self.cfg).locked)
        with self.assertRaises(ValueError):self.r.begin(dict(key='dummy-value-only',free=True))
        self.assertEqual(self.r.ids,{})
    def test_fail_closed(self):
        for obj in [dict(key='dummy-value-only',free=False),dict(key='dummy-value-only',free=True,to='other'),dict(key='dummy-value-only',free=True)]:
            with self.assertRaises(ValueError):self.r.begin(obj)
        with patch.object(a.speech,'transcribe',return_value='请问您不需要什么颜色？'):
            self.assertFalse(self.r.voice(b'fake'))
        self.assertEqual(self.posts,[])
    def test_other_receipt(self):
        with patch.object(a.account,'_request',side_effect=lambda *args:dict(self.get(*args),to='+12025550100')):
            self.run_fake()
        self.assertEqual(len(self.posts),1)
        self.assertTrue(self.r.locked)
        self.assertIsNone(self.r.rows[0]['ms'])
    def test_bad_mid(self):
        with patch.object(a.account,'_request',side_effect=lambda *args:dict(self.get(*args),wamid='wamid.wrong')):
            self.run_fake()
        self.assertEqual(len(self.posts),1)
        self.assertTrue(self.r.locked)
        self.assertEqual(self.r.rows[0]['status'],'平台已受理')
    def test_offline(self):
        with patch.object(a,'source',side_effect=OSError):self.run_fake()
        self.assertFalse(self.r.locked)
        self.assertFalse(self.posts)
    def test_changed(self):
        with patch.object(a.speech,'transcribe',return_value=a.CASES[-1][1]):
            self.assertTrue(self.r.voice(b'fake'))
        self.r.start=time.monotonic()
        with patch.object(a.lang,'translate',return_value='changed'):self.r.run('mock-no-key')
        self.assertFalse(self.posts)
    def test_basic_then_voice_no_replay(self):
        self.r.start=time.monotonic()
        self.r.run('mock-no-key','basic')
        self.assertEqual(len(self.posts),3)
        self.r=a.Run(self.tmp,self.cfg)
        self.assertEqual(self.r.state()['modes'],('voice',))
        with self.assertRaises(ValueError):self.r.begin(dict(key='dummy-value-only',free=True,mode='basic'))
        with patch.object(a.phone_voice,'normalize',return_value=b'pcm'),patch.object(a.speech,'transcribe',return_value='哈喽哈喽'):
            self.assertTrue(self.r.voice(b'fake',phone=True))
        with self.assertRaises(ValueError):self.r.begin(dict(key='dummy-value-only',free=True,mode='voice',spoken='请问您需要什么颜色？'))
        self.assertEqual(self.r.rows[3]['en'],'Hello, hello.')
        self.r.start=time.monotonic()
        self.r.run('mock-no-key','voice')
        self.assertEqual(len(self.posts),4)
        self.assertEqual(self.posts[-1]['text']['body'],'Hello, hello.')
        self.assertTrue(self.r.locked)
        self.assertTrue(all(p['to']==a.out.TEST for p in self.posts))
    def test_unconfirmed_audio(self):
        with patch.object(a.speech,'transcribe',return_value='哈喽哈喽还有别的内容'):
            self.assertFalse(self.r.voice(b'fake'))
        with self.assertRaises(ValueError):self.r.begin(dict(key='dummy-value-only',free=True,mode='all',spoken='哈喽哈喽'))
        self.assertFalse(self.r.voice(b'not a recording',phone=True))
        self.assertFalse(self.posts)
    def test_timeout(self):
        self.patches[2].stop()
        with patch.object(a.out,'transport',return_value=lambda *p: (_ for _ in ()).throw(TimeoutError())):
            self.run_fake()
        self.assertTrue(self.r.locked)
        self.assertTrue(a.Run(self.tmp,self.cfg).locked)
        self.assertEqual(self.r.sender.status(a.nonce(0)),'uncertain')
if __name__=='__main__':unittest.main()
