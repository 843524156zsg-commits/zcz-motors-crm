"""本地签名样例。无 HTTP 请求，无外部账号，不读取实际业务数据。"""
import hmac
import json
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from http.client import HTTPMessage
from pathlib import Path
import tempfile
import unittest

from desk import Desk
from scenarios import SAMPLES
import ycloud_in as yc
from ycloud_demo import receive


NOW = 1735689600
SECRET = b'synthetic-demo-local-tests-only-1234'
OWN, PEER = '+12025550110', '+12025550111'


def ts(at):
    return datetime.fromtimestamp(at, timezone.utc).isoformat()


def fixture(typ=yc.INBOUND, mid='synthetic-01==', text='Hola, busco un Toyota RAV4 usado.', at=NOW, **fields):
    inbound = typ == yc.INBOUND
    src = {'id': 'service-id', 'wabaId': '10001', 'phoneNumberId': '20002',
           'wamid': 'wamid.' + mid, 'from': PEER if inbound else OWN, 'to': OWN if inbound else PEER,
           'type': 'text', 'text': {'body': text}, 'sendTime': ts(at)}
    src.update(fields)
    return {'id': 'evt-id', 'type': typ, 'apiVersion': 'v2', 'createTime': ts(at),
            'whatsappInboundMessage' if inbound else 'whatsappMessage': src}


def signed(event, now=NOW):
    raw = json.dumps(event, ensure_ascii=False).encode()
    sig = hmac.digest(SECRET, str(now).encode() + b'.' + raw, 'sha256').hex()
    headers = HTTPMessage()
    headers.add_header('Content-Type', 'application/json; charset=utf-8')
    headers.add_header('YCloud-Signature', f't={now},s={sig}')
    return raw, headers


class DemoReceiverTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.now = NOW
        self.path = Path(tmp.name) / 'test.db'
        self.desk = Desk(self.path, clock=lambda: self.now)

    def post(self, event):
        return receive(self.desk, *signed(event, self.now), SECRET)

    def chats(self):
        return self.desk.state('管理员')['chats']

    def advance(self, seconds):
        self.now += seconds
        self.desk.tick()

    def test_signature_scope_and_duplicate_headers_checked_before_writes(self):
        raw, hdr = signed(fixture())
        for candidate in ((raw + b' ', hdr), signed(fixture(), NOW-301), signed(fixture(), NOW+301)):
            with self.assertRaises(PermissionError):
                receive(self.desk, *candidate, SECRET)
        hdr.add_header('YCloud-Signature', hdr['YCloud-Signature'])
        with self.assertRaises(PermissionError):
            receive(self.desk, raw, hdr, SECRET)
        for event in [fixture(wabaId='20002'), fixture(phoneNumberId='10001'),
                      fixture(to=PEER), fixture(**{'from': '+12025550112'}),
                      fixture(yc.ECHO, to='+12025550112'), fixture(yc.UPDATE, status='read', to='+12025550112')]:
            with self.assertRaises(PermissionError):
                self.post(event)
        self.assertEqual([], self.chats())
        self.assertEqual(self.desk.cursor(), 0)

    def test_consecutive_messages_one_customer_and_one_processing_round(self):
        events = [fixture(text=text, mid=str(i)) for i, text in enumerate(SAMPLES['spanish'][3])]
        ids = [self.post(e)['cid'] for e in events]
        self.assertEqual(len(set(ids)), 1)
        self.assertEqual(self.chats()[0]['messages'][0]['zh'], '')
        self.advance(5)
        [chat] = self.chats()
        self.assertEqual([m['original'] for m in chat['messages']], SAMPLES['spanish'][3])
        self.assertTrue(all(m['zh'] for m in chat['messages']))
        self.assertEqual(chat['needs']['budget'], '18000')
        self.assertEqual(chat['needs']['quantity'], '2')
        self.assertIsNotNone(chat['draft'])
        with self.desk.db() as c:
            self.assertEqual(c.execute('SELECT count(*) FROM drafts').fetchone()[0], 1)
            self.assertEqual(c.execute('SELECT count(*) FROM outbox').fetchone()[0], 0)

    def test_replay_after_restart_and_simultaneous_retries(self):
        with ThreadPoolExecutor(max_workers=3) as pool:
            results = list(pool.map(self.post, [fixture()] * 3))
        self.assertEqual(sum(not x['duplicate'] for x in results), 1)
        self.assertEqual(len({x['cid'] for x in results}), 1)
        self.desk = Desk(self.path, clock=lambda: self.now)
        cursor = self.desk.cursor()
        repeat = self.post(dict(fixture(), id='other-delivery'))
        self.assertTrue(repeat['duplicate'])
        self.assertEqual(self.desk.cursor(), cursor)
        with self.assertRaises(ValueError):
            self.post(fixture(text='The same ID with different content.'))
        self.assertEqual(len(self.chats()[0]['messages']), 1)
        next_msg = self.post(fixture(mid='second', text='Del año 2021.'))
        self.assertEqual(next_msg['cid'], repeat['cid'])

    def test_phone_echo_locks_and_invalidates_drafts(self):
        first = self.post(fixture())
        self.advance(5)
        old = self.chats()[0]['draft']
        self.assertIsNotNone(old)
        echo = fixture(yc.ECHO, 'echo', '¿De qué año necesita el vehículo?', self.now)
        self.assertEqual(self.post(echo)['cid'], first['cid'])
        self.assertTrue(self.post(echo)['duplicate'])
        self.advance(10)
        [chat] = self.chats()
        self.assertEqual(chat['mode'], 'manual')
        self.assertEqual([m['source'] for m in chat['messages']], ['live','phone'])
        self.assertEqual(chat['last_in'], NOW)
        self.assertIsNone(chat['draft'])
        with self.assertRaises(ValueError):
            self.desk.act('Frank', dict(action='approve', cid=first['cid'], draft_id=old['id']))

    def test_phone_during_wait_and_payment_risk(self):
        self.post(fixture())
        self.post(fixture(yc.ECHO, 'phone-one', 'Hola'))
        self.advance(6)
        self.assertIsNone(self.chats()[0]['draft'])
        self.post(fixture(mid='risk', text=SAMPLES['payment'][3][0], at=self.now))
        self.assertEqual(self.chats()[0]['task']['priority'], 'P0')

    def test_receipt_requires_exact_outbox_message_and_correct_customer(self):
        self.post(fixture())
        self.advance(5)
        [chat] = self.chats()
        args = dict(cid=chat['id'], draft_id=chat['draft']['id'])
        self.desk.act('管理员', dict(action='pause', paused=False))
        self.desk.act('Frank', dict(action='approve', **args))
        mid = self.desk.act('Frank', dict(action='send', **args))['mid']

        def update(status, token=mid, at=self.now):
            return self.post(fixture(yc.UPDATE, mid=token, status=status, at=at))

        self.assertEqual(update('delivered', 'f'*32)['kind'], 'ignored')
        self.assertEqual(update('delivered', at=NOW)['kind'], 'ignored')
        self.assertEqual(update('failed')['kind'], 'ignored')
        self.assertTrue(update('delivered')['updated'])
        self.assertFalse(update('delivered')['updated'])
        self.assertTrue(update('read')['updated'])
        self.assertFalse(update('delivered')['updated'])
        self.assertEqual(self.chats()[0]['messages'][-1]['status'], '模拟已读')
        with self.desk.db() as c:
            self.assertEqual(c.execute('SELECT status FROM outbox').fetchone()[0], '模拟已读')
        # Another locally generated customer's outbox may never be updated via this binding.
        other = self.desk.act('管理员', dict(action='scenario', scenario='spanish'))['cid']
        self.advance(5)
        draft = next(ch['draft'] for ch in self.chats() if ch['id']==other)
        other_args = dict(cid=other, draft_id=draft['id'])
        self.desk.act('Frank', dict(action='approve', **other_args))
        other_mid = self.desk.act('Frank', dict(action='send', **other_args))['mid']
        self.assertEqual(update('read', other_mid, self.now)['kind'], 'ignored')
        other_chat = next(ch for ch in self.chats() if ch['id']==other)
        self.assertEqual(other_chat['messages'][-1]['status'], '模拟已发')

    def test_history_progress_receipt_unknown_and_media_do_not_create_conversations(self):
        history = dict(fixture(), type=yc.HISTORY, phase=1, progress=62)
        progress = {k:v for k,v in history.items() if k != 'whatsappInboundMessage'}
        for event in [history, progress, fixture(yc.UPDATE, status='accepted'),
                      fixture(yc.UPDATE, status='read'), fixture(type='image', image={'caption':'test'}),
                      fixture(type='unknown'), fixture(at=NOW-301), fixture(at=NOW+301)]:
            self.assertEqual(self.post(event)['kind'], 'ignored')
        with self.assertRaises(ValueError):
            self.post(fixture('unknown'))
        self.assertEqual(self.chats(), [])
        self.assertEqual(self.desk.cursor(), 0)


if __name__ == '__main__':
    unittest.main()
