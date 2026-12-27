"""只用合成回调与隔离收件库。不读取真实 CRM、广告或账号。"""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import datetime, timezone
import hashlib
import hmac
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

import archive
import handoff
import whatsapp_events as wa


PEER = '992000001234'
OTHER = '992111111234'
OWN = '15555550101'
ACCOUNT = '1001'
BUSINESS = '2001'
SECRET = b'fixture-not-a-real-credential'
BASE = int(datetime(2026,12,27,2,0,tzinfo=timezone.utc).timestamp())
KEY = '992-1234B'


def message(mid, text='Салом', at=0, out=False, peer=PEER, typ='text'):
    data = {'id':mid,'type':typ,'timestamp':str(BASE+at),'from':OWN if out else peer}
    if out:
        data['to']=peer
    data[typ] = {'body':text} if typ=='text' else {'id':'fake-media','caption':text}
    return data


def receipt(mid,state,peer=PEER,at=100):
    return dict(id=mid,recipient_id=peer,status=state,timestamp=str(BASE+at))


def change(messages=None,echoes=None,statuses=None,number=BUSINESS):
    value = dict(metadata=dict(phone_number_id=number,display_phone_number=OWN),messaging_product='whatsapp')
    if messages is not None:
        value['messages']=messages
    if echoes is not None:
        value['message_echoes']=echoes
    if statuses is not None:
        value['statuses']=statuses
    return dict(field='messages' if echoes is None else 'smb_message_echoes',value=value)


def pack(*changes, account=ACCOUNT):
    return json.dumps(dict(object='whatsapp_business_account',
                           entry=[dict(id=account,changes=changes)]),ensure_ascii=False).encode()


def signed(body):
    return {'Content-Type':'application/json; charset=utf-8',
            'X-Hub-Signature-256':'sha256='+hmac.new(SECRET,body,hashlib.sha256).hexdigest()}


class EventTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name)
        self.rows=[dict(phone='+'+PEER,waLinked=True,key=KEY)]
        self.config=dict(root=self.root,app_secret=SECRET,waba_id=ACCOUNT,phone_number_id=BUSINESS)

    def submit(self,*changes,account=ACCOUNT,**overrides):
        body=pack(*changes,account=account)
        return wa.receive(body,signed(body),**dict(self.config,**overrides))

    def dialog(self):
        return wa.grouped(self.rows,self.root).get(KEY,[])

    def test_no_setup_or_invalid_requests_never_persist(self):
        self.assertFalse(self.dialog())
        self.assertEqual(wa.candidates(self.rows,self.root),[])
        block=change([message('a')])
        body=pack(block)
        for raw,headers,exception in (
                (body+b' ',signed(body),PermissionError),(body,{},ValueError),
                (body,{'content-type':'application/json'},PermissionError),
                (body,dict(signed(body),**{'x-hub-signature-256':'invalid'}),PermissionError),
                (b'not json',signed(b'not json'),ValueError),
                (b'x'*(wa.LIMIT+1),signed(body),ValueError)):
            with self.assertRaises(exception):
                wa.receive(raw,headers,**self.config)
        for options in (dict(app_secret=b''),dict(waba_id=''),dict(phone_number_id='')):
            with self.assertRaises(ValueError):
                self.submit(block,**options)
        with self.assertRaises(PermissionError):
            self.submit(block,account='1002')
        with self.assertRaises(PermissionError):
            self.submit(block,change([message('b')],number='3001'))
        self.assertEqual(list(self.root.iterdir()),[])

    def test_signature_scope_and_private_storage(self):
        event=change([message('private-message-id')])
        self.assertTrue(self.submit(event)['accepted'])
        with self.assertRaises(PermissionError):
            self.submit(event,account='1002',waba_id='1002')
        path=next(self.root.rglob('*.sqlite3'))
        self.assertEqual(path.stat().st_mode & 0o777,0o600)
        self.assertEqual(path.parent.stat().st_mode & 0o777,0o700)
        data=path.read_bytes()
        for s in (SECRET,b'private-message-id',signed(pack(event))['X-Hub-Signature-256'].encode()):
            self.assertNotIn(s,data)
        self.assertNotIn(PEER,str(self.dialog()))

    def test_message_identity_retries_and_full_number_matching(self):
        block=change([message('a'),message('b'),message('c',peer=OTHER)])
        self.assertEqual(self.submit(block)['messages'],3)
        self.assertEqual(self.submit(block)['duplicates'],3)
        self.assertEqual(len(self.dialog()),2)
        self.assertEqual(wa.grouped([dict(key=KEY,waLinked=True)],self.root),{})
        new=wa.candidates(self.rows,self.root)
        self.assertEqual(len(new),1)
        self.assertEqual(new[0]['tail'],'1234')
        self.assertNotIn(OTHER,str(new))
        rows=self.rows+[dict(key='992-1234',phone='+'+OTHER,waLinked=True)]
        self.assertEqual(set(wa.grouped(rows,self.root)),{KEY,'992-1234'})
        self.assertFalse(wa.candidates(rows,self.root))
        bad=[dict(self.rows[0],waLinked=False)]
        self.assertFalse(wa.grouped(bad,self.root))
        self.assertFalse(wa.grouped(self.rows+bad,self.root))
        self.assertFalse(wa.grouped([dict(self.rows[0],key='93-1234')],self.root))
        self.assertFalse(wa.grouped([dict(self.rows[0],key='992-1235')],self.root))

    def test_rollback_on_conflicting_peer_and_changed_message(self):
        self.submit(change([message('a')]))
        with self.assertRaises(ValueError):
            self.submit(change([message('b'),message('a','changed')]))
        self.assertEqual(len(self.dialog()),1)
        self.submit(change(statuses=[receipt('out','sent')]))
        with self.assertRaises(ValueError):
            self.submit(change(echoes=[message('out',out=True,peer=OTHER)]))
        with self.assertRaises(ValueError):
            self.submit(change(statuses=[receipt('a','read')]))
        self.assertEqual(len(self.dialog()),1)

    def test_out_of_order_status_never_creates_a_message(self):
        self.submit(change(statuses=[receipt('2','read')]),change([message('3','Спасибо!',80)]))
        self.assertEqual([m['side'] for m in self.dialog()],['in'])
        self.submit(change([message('1','Цена?',0)]))
        self.assertFalse(handoff.qualified_at({},self.dialog()))
        self.submit(change(echoes=[message('2','Вот предложение.',60,True)]))
        self.submit(change(statuses=[receipt('2','delivered',at=91),receipt('2','sent',at=60)]))
        msgs=self.dialog()
        self.assertEqual([m['side'] for m in msgs],['in','out','in'])
        self.assertEqual([m['state'] for m in msgs],['','已读',''])
        self.assertEqual(msgs[0]['at'],'2026-12-27T15:00')
        self.assertEqual(msgs[1]['at'],'2026-12-27T15:01')
        self.assertEqual(handoff.qualified_at({},archive.merge(msgs)),'2026-12-27T15:01')
        self.assertEqual(msgs[1]['zh'],'')
        self.assertIn('待译',msgs[1]['kind'])
        self.assertIn('App',msgs[1]['kind'])

    def test_failed_echo_and_unknown_order_are_not_sales_evidence(self):
        self.submit(change([message('1'),message('3','Спасибо!',60)]),
                    change(echoes=[message('2','Да',60,True)]))
        self.assertFalse(handoff.qualified_at({},archive.merge(self.dialog())))
        self.submit(change([message('4','Фото?',120)]),change(statuses=[receipt('2','failed')]))
        self.assertIn('发送失败',[m['state'] for m in self.dialog()])
        self.assertFalse(handoff.qualified_at({},archive.merge(self.dialog())))

    def test_media_and_unknown_types_never_invent_original_translations(self):
        self.submit(change([message('a','Пикап?',0,typ='image'),message('b','',60,typ='audio'),
                            message('c','',120,typ='system')]))
        cap,voice,system=self.dialog()
        self.assertEqual(cap['original'],'Пикап?')
        self.assertEqual(cap['zh'],'')
        self.assertIn('配文',cap['kind'])
        self.assertEqual(voice['original'],'')
        self.assertEqual(voice['kind'],'媒体来信')
        self.assertEqual(voice['zh'],'语音待核')
        self.assertEqual(system['side'],'note')
        self.assertNotIn('fake-media',str(self.dialog()))

    def test_invalid_direction_or_timestamp_cannot_masquerade_as_customer(self):
        for bad in (change([message('a',out=True)]),
                    change(echoes=[{**message('b',out=True),'from':OTHER}]),
                    change([dict(message('c'),timestamp='bad')]),
                    change([dict(message('d'),timestamp=0)]),
                    change([message('e',peer='1234')])):
            with self.assertRaises(ValueError):
                self.submit(bad)
        self.assertFalse(self.dialog())

    def test_concurrent_retries_insert_once(self):
        block=change([message('a')])
        with ThreadPoolExecutor(max_workers=6) as pool:
            results=list(pool.map(lambda _:self.submit(block),range(12)))
        self.assertEqual(sum(x['messages'] for x in results),1)
        self.assertEqual(len(self.dialog()),1)

    def test_same_minute_utc_order_summer_winter_and_media_handoff(self):
        # 先收到第三条，再补齐前两条。业务时间必须优先于投递顺序。
        self.submit(change([message('c','Да!',8)]),
                    change(echoes=[message('b','Фото?',4,True)]),change([message('a')]))
        lines=archive.merge(self.dialog())
        self.assertEqual([m['side'] for m in lines],['in','out','in'])
        self.assertEqual(handoff.qualified_at({},lines),'2026-12-27T15:00')
        self.submit(change([message('e','',70,typ='video')]))
        self.assertEqual(handoff.qualified_at({},archive.merge(self.dialog()[:2]+self.dialog()[3:])),
                         '2026-12-27T15:01')
        winter=int(datetime(2026,6,1,12,34,tzinfo=timezone.utc).timestamp())
        self.submit(change([dict(message('d'),timestamp=winter)]))
        self.assertEqual(self.dialog()[0]['at'],'2026-06-02T00:34')

    def test_progressive_receipts_and_app_direction(self):
        self.submit(change(echoes=[message('o','您好',out=True)]))
        self.assertFalse(wa.candidates([],self.root))
        for state,expected in (('sent','已发送'),('delivered','已送达'),('read','已读'),
                               ('delivered','已读'),('sent','已读')):
            self.submit(change(statuses=[receipt('o',state)]))
            self.assertEqual(self.dialog()[0]['state'],expected)
            self.assertEqual(self.dialog()[0]['side'],'out')
            self.assertEqual(len(self.dialog()),1)
        self.assertFalse(handoff.qualified_at({},self.dialog()))

    def test_privacy_checks_reject_symlinks(self):
        external=self.root/'outside'
        external.mkdir(mode=0o700)
        (self.root/'私有推送').symlink_to(external,target_is_directory=True)
        with self.assertRaises(ValueError):
            self.submit(change([message('a')]))
        with self.assertRaises(ValueError):
            self.dialog()
        self.assertFalse(list(external.iterdir()))

    def test_journal_is_ordered_and_never_claims_team_authorship(self):
        self.submit(change([message('a','Нарх?',2),message('c','Да',70)]),
                    change(echoes=[message('b','Цена',5,True),message('d','Ошибка',140,True)]),
                    change(statuses=[receipt('d','failed',at=150)]))
        events=wa.journal(self.rows,self.root)[KEY]
        self.assertEqual([e['at'] for e in events],
                         ['2026-12-27T15:00','2026-12-27T15:01','2026-12-27T15:02'])
        self.assertEqual([(e['inbound'],e['observedOut']) for e in events],
                         [(True,True),(True,False),(False,False)])
        self.assertEqual([m for e in events for m in e['dialog']],self.dialog())
        self.assertTrue(all(e['archiveOnly'] and e['confirmed'] and not e['sent']
                            and e['state']=='仅归档' and e['what']=='' and e['at']==e['when']
                            for e in events))

    def test_merge_preserves_media_and_repeat_messages_while_deduplicating_replay(self):
        self.submit(change([message('a','Да?',1),message('b','',2,typ='image'),
                            message('c','',3,typ='image'),message('d','Да?',4),
                            message('e','Да!',5),message('f','',6,typ='video')]))
        raw=self.dialog()
        events=wa.journal(self.rows,self.root)[KEY]
        self.assertEqual(archive.merge(raw,raw),raw)
        row=dict(key=KEY,acts=events+events)
        with patch.object(archive.history_sources,'collect',return_value={}), \
                patch.object(wa,'grouped',side_effect=AssertionError('不能二次读库')):
            msgs=archive.sources({'rows':[row]},self.root)[KEY]
        self.assertEqual(msgs,raw)
        self.assertEqual([m['zh'] for m in msgs if not m['original']],['图片待核','图片待核','视频待核'])
        archive.sync(self.root,row,msgs)
        with closing(sqlite3.connect(self.root/'客户档案'/(KEY+'.sqlite3'))) as db:
            self.assertEqual(db.execute('SELECT count(*) FROM dialog').fetchone()[0],6)

    def test_later_receipts_do_not_destroy_manual_translation_or_history(self):
        self.submit(change(echoes=[message('a','Цена?',0,True)]))
        row=dict(key=KEY)
        item=archive.message('2026-12-27T15:00','out','价格？','本机手工补录','对照译文','Цена?')
        archive.sync(self.root,row,self.dialog(),new=item)
        self.assertEqual(row['dialog'][0]['state'],'已发送')
        self.submit(change(statuses=[receipt('a','read')]))
        archive.sync(self.root,row,self.dialog())
        self.assertEqual(len(row['dialog']),1)
        self.assertEqual((row['dialog'][0]['zh'],row['dialog'][0]['state']),('价格？','已读'))
        path=self.root/'客户档案'/(KEY+'.sqlite3')
        initial=path.stat().st_mtime_ns
        archive.sync(self.root,row,self.dialog())
        self.assertEqual(path.stat().st_mtime_ns,initial)
        with closing(sqlite3.connect(path)) as db:
            self.assertEqual(db.execute('SELECT zh,state FROM dialog').fetchall(),[('价格？','已读')])
            self.assertEqual(db.execute('SELECT zh,state FROM messages WHERE manual=1').fetchall(),[('价格？','')])
            self.assertEqual(db.execute('SELECT count(*) FROM profiles').fetchone()[0],2)

    def test_shift_uses_own_translation_and_platform_status_only_for_exact_original(self):
        self.submit(change(echoes=[message('a','Цена?',0,True),message('b','Цена!',15,True)]),
                    change(statuses=[receipt('a','read')]))
        line=archive.message('2026-12-27T15:00','out','价格？','人工核实','对照译文','Цена?','已发送')
        events=wa.journal(self.rows,self.root)[KEY]+[dict(dialog=[line])]
        row=dict(key=KEY,acts=events)
        with patch.object(archive.history_sources,'collect',return_value={}):
            msgs=archive.sources({'rows':[row]},self.root)[KEY]
        self.assertEqual([(m['zh'],m['state']) for m in msgs],[('价格？','已读'),('','已发送')])
        self.assertEqual(line['state'],'已发送')
        stronger=archive.merge([dict(line,state='已读')],[dict(self.dialog()[0],state='已发送')])
        self.assertEqual(stronger,[dict(line,state='已读')])


if __name__=='__main__':
    unittest.main()
