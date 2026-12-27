import unittest, tempfile, threading
from unittest.mock import patch
from pathlib import Path
import desk, inbox_translation as inbox

class TestLocalGloss(unittest.TestCase):
    def setUp(self):
        d=tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.app=desk.Desk(Path(d.name)/'local.sqlite3',clock=lambda:1000000000)
        self.stop=threading.Event()
        self.raw='Which shade of white is that car?'
        with self.app.db(True) as c:
            self.msg=desk.ingest(c,self.app.clock()-20,text=self.raw,lang='en')
        self.app.tick()
    def row(self):
        with self.app.db() as c:return desk.one(c,'SELECT * FROM messages WHERE id=?',self.msg['mid'])
    def test_local_input(self):
        with patch.object(inbox.local_translate,'to_chinese',return_value={'status':'ready','text':'这辆车是哪种白色？'}) as f:
            self.assertTrue(inbox.translate_one(self.app,self.stop))
            f.assert_called_once_with(self.raw,'en')
        self.assertEqual('这辆车是哪种白色？',self.row()['zh'])
        with self.app.db() as c:
            self.assertEqual(0,c.execute('SELECT count(*) FROM outbox').fetchone()[0])
    def test_stale_language(self):
        def mutate(*_):
            with self.app.db(True) as c:c.execute("UPDATE conversations SET lang='ru'")
            return {'status':'ready','text':'这辆车是哪种白色？'}
        with patch.object(inbox.local_translate,'to_chinese',side_effect=mutate):
            self.assertFalse(inbox.translate_one(self.app,self.stop))
        self.assertEqual('',self.row()['zh'])
    def test_unsafe_does_not_retry_forever(self):
        with patch.object(inbox.local_translate,'to_chinese',return_value={'status':'ready','text':'这辆车8000美元？'}) as f:
            self.assertTrue(inbox.translate_one(self.app,self.stop))
            self.assertFalse(inbox.translate_one(self.app,self.stop))
            self.assertEqual(1,f.call_count)
        self.assertEqual('',self.row()['zh'])
