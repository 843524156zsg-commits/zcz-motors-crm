"""A temporary, offline CRM including mobile, human translation, receipt and replay."""
import unittest,uuid,datetime as dt,time
from unittest.mock import patch
import sales_service as s
import test_mobile_actions as tm
import first_ad,crm,mobile_actions as m,assistant_queue as aq
class Direct(unittest.TestCase):
    row=tm.MobileTest.row
    log=tm.MobileTest.log
    version=tm.MobileTest.version
    action=tm.MobileTest.action
    assistant=tm.MobileTest.assistant
    call=tm.MobileTest.call
    def setUp(self):
        tm.MobileTest.setUp(self)
        first_ad.VERIFIED.clear()
        self.clock=dt.datetime.now(crm.NZ)
        self.a=self.clock-dt.timedelta(minutes=12)
        self.entries=[dict(at=(self.a+dt.timedelta(minutes=i)).strftime('%Y-%m-%dT%H:%M'),side=side,
                           kind='对照译文',original=text,zh=zh,state=('已送达' if side=='out' else ''),source='测试')
                  for i,(side,text,zh) in enumerate([('in','Сайн байна уу?','您好？'),('out','Таны төсөв хэд вэ?','您的预算是多少？'),
                       ('in','Хямд байвал сайн 30сая','便宜一点就好，3000万。')])]
        for mok in (patch.object(s,'route',return_value=True), patch.object(s,'verified',return_value=('11','22')),
             patch.object(s.wire,'send',side_effect=self.send)):
            mok.start();self.addCleanup(mok.stop)
        self.count=0
        self.service=s.Service(self.root)
        self.service.beat()
        crm.save(dict(self.new,language='蒙古语'))
        events=[('message',(str(i)*64,'+992123451234',int(self.a.timestamp())+i*60,r['side'],r['original'],r['zh'],r['kind'])) for i,r in enumerate(self.entries)]
        s.wa._commit(events,'11','22',self.root)
    def activate(self):
        self.service.activate('x'*20,1)
        self.assertTrue(self.service.status()['enabled'])
    def send(self,key,peer,text,*,check,**kw):
        if not check():raise s.wire.Blocked()
        self.assertEqual(peer,'+992123451234')
        self.assertTrue(text and '预算' not in text)
        self.count+=1
        return dict(state='delivered',mid='wamid.fixture',provider='test')
    def submit(self,text='您的预算是多少？'):
        p=self.assistant('reply',text=text)
        p['body']['nonce']=p['id']
        if m.export()['rows'][0]['replyAccess']=='once':p['body']['reviewOnce']=True
        r=self.call(p)[0]
        self.assertTrue(r['ok'],r)
        self.assertEqual(len(s.todo()),1)
        return s.todo()[0]
    def test_budget_greeting_preserves_tentative_negative(self):
        zh='大哥你好 这个预算可能不太适合从中国进口卡车'
        expected='Сайн байна уу, ах аа! Ийм төсвөөр Хятадаас ачааны машин оруулж ирэх нь тийм ч тохиромжтой биш байж магадгүй.'
        r=self.execute(self.submit(zh+'\n'))
        self.assertEqual(r['state'],'needs_info')
        self.assertEqual(r['foreign'],expected)
        self.assertEqual(self.count,0)
        self.assertEqual(s.sales_language.translate(zh.replace('你好 ','你好，'),'mn'),expected)
        self.assertNotIn('магадгүй',s.sales_language.translate(zh.replace('可能',''),'mn'))
        self.assertIsNone(s.sales_language._fixed(zh.replace('不太',''),'mn'))
    def test_budget_greeting_live(self):
        self.activate()
        r=self.execute(self.submit('大哥你好 这个预算可能不太适合从中国进口卡车'))
        self.assertEqual(r['state'],'delivered',r['answer'])
        self.assertIn('биш байж магадгүй',r['foreign'])
        self.assertEqual(self.count,1)
    def execute(self,j):
        self.service.handle(*j)
        return aq.agenda()['items'][0]
    def test_live_new_only(self):
        self.activate()
        j=self.submit()
        r=self.execute(j)
        self.assertEqual(r['state'],'delivered',r['answer'])
        self.assertEqual(self.count,1)
        self.assertEqual(self.service.limit,0)
        self.assertEqual(s.todo(),[])
        self.assertEqual(s.sales_receipt.status('wamid.fixture','+992123451234',self.root),'delivered')
    def test_no_send_prior_to_activation(self):
        j=self.submit()
        self.activate()
        r=self.execute(j)
        self.assertEqual(r['state'],'needs_info')
        self.assertTrue(r['foreign'],r['answer'])
        self.assertEqual(self.count,0)
    def test_disabled(self):
        self.activate()
        j=self.submit()
        self.service.disable()
        self.assertTrue(self.execute(j)['foreign'])
        self.assertEqual(self.count,0)
    def test_changed_before_write(self):
        self.activate()
        j=self.submit()
        def stop_before(*a,**kw):
            self.service.disable()
            return self.send(*a,**kw)
        with patch.object(s.wire,'send',side_effect=stop_before):
            self.assertEqual(self.execute(j)['state'],'needs_info')
            self.assertEqual(self.count,0)
    def test_unknown_ack_never_replays(self):
        self.activate()
        with patch.object(s.wire,'send',side_effect=s.wire.Uncertain()):
            self.assertEqual(self.execute(self.submit())['state'],'uncertain')
        self.assertEqual(s.todo(),[])
    def test_past_window(self):
        self.activate()
        with patch.object(s,'window',return_value=False):
            self.assertTrue(self.execute(self.submit())['foreign'])
            self.assertEqual(self.count,0)
    def test_only_replies(self):
        for mode in ('ask','draft'):
            self.assertTrue(self.call(self.assistant(mode))[0]['ok'])
        self.assertEqual(s.todo(),[])
    def test_stale_device(self):
        item=self.assistant('reply',text='您好')
        self.activate()
        self.assertFalse(self.call(item)[0]['ok'])
        self.assertEqual(s.todo(),[])
