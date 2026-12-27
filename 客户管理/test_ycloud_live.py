"""独立临时收件库。用本机 Node 生成合成信封，禁用联网、隧道与系统钥匙串。"""
from datetime import datetime, timezone
import hmac
from http.client import HTTPMessage
import json
from pathlib import Path
import secrets
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import ycloud_live as live
from test_ycloud_media import inbound, JPEG
import whatsapp_events as wa
from 销售助手 import ycloud_in as yc

NOW = 1800000000
BUSINESS, PEER = '+12025550100', '+12025550101'
ORIGIN = 'https://synthetic.invalid'
TARGET = 'https://synthetic-only.trycloudflare.com'
KEY = b'\x1a' * 32
SECRET = 'not-a-real-webhook-secret'
ROUTE = dict(origin=ORIGIN, route_key=KEY.hex(), hook='0f'*32)
CFG = dict(waba_id='12345',phone_number_id='23456',endpoint_id='synthetic-only',secret=SECRET)
_SEAL = """
const {createHmac,createCipheriv} = require('node:crypto');
const data = JSON.parse(require('node:fs').readFileSync(0, 'utf8'));
const k = createHmac('sha256',Buffer.from(data.key,'hex')).update('delivery-v1').digest();
const cipher = createCipheriv('aes-256-gcm',k,Buffer.from(data.iv,'hex'));
cipher.setAAD(Buffer.from(data.aad));
process.stdout.write(Buffer.concat([cipher.update(Buffer.from(data.text)),cipher.final(),cipher.getAuthTag()]));
"""


def mac(key, data):
    return hmac.digest(key,data.encode(),'sha256').hex()


def packet(text, *, kind='event', now=NOW, proof=None):
    if proof is None:
        proof = 't='+str(now)+',s='+mac(SECRET.encode(),str(now)+'.'+text) if kind=='event' else ''
    iv = secrets.token_hex(12)
    headers = HTTPMessage()
    headers.add_header('x-kind',kind)
    headers.add_header('x-now',str(now*1000))
    headers.add_header('x-nonce',iv)
    headers.add_header('x-proof',proof or '-')
    aad = '\n'.join((kind,str(now*1000),iv,proof))
    src = json.dumps(dict(key=KEY.hex(),iv=iv,aad=aad,text=text)).encode()
    cipher = subprocess.run([str(live.NODE),'-e',_SEAL],input=src,stdout=subprocess.PIPE,
                            stderr=subprocess.DEVNULL,env={'PATH':'/usr/bin:/bin'},timeout=5,check=True).stdout
    return headers,cipher,mac(KEY,'ok\n'+aad)


def event(mid='alpha',typ=yc.INBOUND,peer=PEER,at=NOW-3,**extra):
    stamp = datetime.fromtimestamp(at,timezone.utc).isoformat()
    src = dict(id='fixture-'+mid,wamid='wamid.'+mid,wabaId=CFG['waba_id'],sendTime=stamp,
               phoneNumberId=CFG['phone_number_id'],type='text',text={'body':'Hello! Салом 你好'})
    incoming = typ==yc.INBOUND
    src.update({'from': peer if incoming else BUSINESS, 'to': BUSINESS if incoming else peer})
    src.update(extra)
    return json.dumps({'id':'event-'+mid,'apiVersion':'v2','createTime':stamp,'type':typ,
                       'whatsappInboundMessage' if incoming else 'whatsappMessage':src},ensure_ascii=False)


class LiveTests(unittest.TestCase):
    def mock(self,obj,attr,**kwargs):
        p=patch.object(obj,attr,**kwargs)
        self.addCleanup(p.stop)
        return p.start()

    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        file=self.root/'销售助手/var/pilot/expected-waba'
        file.parent.mkdir(parents=True,mode=0o700)
        file.write_text(CFG['waba_id'])
        self.mock(live,'OWN',new=BUSINESS)
        self.mock(live,'SITE',new=ORIGIN)
        self.mock(live.time,'time',return_value=NOW)
        self.mock(live.http.client,'HTTPSConnection',side_effect=AssertionError('禁止联网'))
        self.mock(live.vault,'_Keychain',side_effect=AssertionError('禁止访问系统钥匙串'))
        self.mock(live.tunnel,'run',side_effect=AssertionError('禁止启动通道'))
        self.verify=self.mock(live.account,'verify',return_value=(CFG['waba_id'],CFG['phone_number_id']))
        self.create=self.mock(live.account,'provision',return_value=(CFG['endpoint_id'],SECRET))
        self.enable=self.mock(live.account,'set_active',return_value=True)
        self.save=self.mock(live.vault,'save_config')
        self.load=self.mock(live.vault,'load_config',return_value=CFG.copy())
        self.bridge=live.Bridge(ROUTE.copy(),CFG.copy(),root=self.root)

    def deliver(self,text,**kwargs):
        headers,cipher,ack=packet(text,**kwargs)
        self.assertEqual(self.bridge.accept(headers,cipher),ack)
        return headers,cipher

    def ready(self):
        self.bridge.target_changed(TARGET)
        self.bridge.last_check=NOW

    def test_signed_duplicate_and_new_same_peer_after_reconnect(self):
        self.ready()
        headers,cipher=self.deliver(event())
        with self.assertRaises(PermissionError):
            self.bridge.accept(headers,cipher)
        self.deliver(event())  # 平台重投，新的信封但同一消息。
        self.deliver(event('beta',yc.ECHO,at=NOW-2))
        self.deliver(event('beta',yc.UPDATE,status='read'))
        self.deliver(event('gamma',at=NOW-1))
        state=self.bridge.state()
        self.assertEqual((state['messages'],state['receipts'],state['duplicates']),(3,1,1))
        self.assertEqual(state['lastAt'],NOW)
        self.assertNotIn(PEER,str(state))
        self.assertNotIn(SECRET,str(state))
        self.assertNotIn('Hello!',str(state))
        self.bridge=live.Bridge(ROUTE,CFG,root=self.root)
        self.deliver(event())
        self.assertEqual(self.bridge.state()['duplicates'],1)
        lines=wa.grouped([dict(key='1-0101',phone=PEER,waLinked=True)],self.root)['1-0101']
        self.assertEqual([x['side'] for x in lines],['in','out','in'])
        self.assertEqual(lines[1]['state'],'已读')
        self.assertEqual(lines[0]['original'],'Hello! Салом 你好')

    def test_test_number_is_measured_without_persisting(self):
        self.deliver(event(peer='+64210005701'))
        self.deliver(event('older',peer='+64210005701',at=NOW-60))
        state=self.bridge.state()
        self.assertEqual((state['messages'],state['testAt'],state['testMs']),(0,NOW,3000))
        self.assertFalse((self.root/'私有推送').exists())

    def test_recover_only_after_each_failed_notice_is_verified_and_committed(self):
        self.ready()
        first,second=event(),event('beta')
        with patch.object(wa,'_commit',side_effect=OSError('storage unavailable')):
            for raw in (first,second,first):
                with self.assertRaises(OSError):
                    self.deliver(raw)
        self.assertTrue(self.bridge.state()['error'])
        self.assertEqual(self.bridge.state()['messages'],0)
        self.bridge.challenge='12'*16
        self.deliver(self.bridge.challenge,kind='check')
        self.deliver(event('other'))
        self.deliver(event(peer='+64210005701'))  # Same event ID, different payload.
        self.assertTrue(self.bridge.state()['error'])
        self.deliver(second)
        with self.assertRaises(PermissionError):
            self.deliver(first,proof='t='+str(NOW)+',s='+'0'*64)
        self.assertTrue(self.bridge.state()['error'])
        self.assertEqual(self.bridge.state()['messages'],2)
        self.deliver(first,now=NOW+1)
        state=self.bridge.state()
        self.assertEqual(state['messages'],3)
        self.assertEqual(state['error'],'')
        self.assertNotIn(PEER,str(state))

    def test_verified_duplicate_recovers_lost_ack_without_clearing_other_errors(self):
        raw=event()
        self.deliver(raw)
        with patch.object(wa,'_commit',side_effect=OSError('storage unavailable')):
            with self.assertRaises(OSError):
                self.deliver(raw)
        self.assertTrue(self.bridge.state()['error'])
        self.bridge.net_error='network'
        self.bridge.error='account'
        self.deliver(raw)
        self.assertEqual(self.bridge.state()['error'],'account')
        self.bridge.error=''
        self.assertEqual(self.bridge.state()['error'],'network')
        self.bridge.net_error=''
        state=self.bridge.state()
        self.assertEqual((state['messages'],state['duplicates'],state['error']),(1,1,''))

    def test_signed_inbound_wakes_local_queue_and_auth_download_never_changes_webhook(self):
        key='local-only-testing-key'
        att=live.inbound_assets
        get=self.mock(att.ycloud_media,'download',side_effect=att.ycloud_media.MediaError('credential'))
        self.deliver(event(peer='+64210005701',**inbound()))
        self.assertFalse(self.bridge.media_wake.is_set())
        self.deliver(event('picture',**inbound()))
        self.assertTrue(self.bridge.media_wake.is_set())
        get.assert_not_called()
        self.mock(self.bridge.media_wake,'wait',side_effect=lambda _:self.bridge.stop.set())
        self.bridge.process_media()
        self.assertEqual(self.bridge.state()['media'],dict(ready=0,pending=1,expired=0))
        self.assertEqual(get.call_args[0][1],None)
        self.bridge.stop.clear()
        self.bridge.media_auth(key)
        self.assertTrue(self.bridge.media_wake.is_set())
        self.assertTrue(self.bridge.state()['active'])
        self.assertEqual(self.bridge.state()['lastAt'],NOW)
        self.assertTrue(self.bridge.state()['mediaAuthorized'])
        self.assertNotIn(key,str(self.bridge.state()))
        get.side_effect=None
        get.return_value=JPEG
        self.bridge.process_media()
        self.assertEqual(get.call_args[0][1],key)
        self.assertEqual(self.bridge.state()['media'],dict(ready=1,pending=0,expired=0))
        self.bridge.media_auth()
        self.assertFalse(self.bridge.state()['mediaAuthorized'])
        self.assertIsNone(live.Bridge(ROUTE,CFG,root=self.root).media_key)
        self.verify.assert_called_once_with(key,CFG['waba_id'],BUSINESS)
        self.create.assert_not_called()
        self.enable.assert_not_called()
        self.save.assert_not_called()
        self.assertFalse(any(key.encode() in p.read_bytes() for p in self.root.rglob('*') if p.is_file()))

    def test_unconfirmed_media_auth_never_retains_key_or_leaks_details(self):
        key='local-only-testing-key'
        self.verify.return_value=(CFG['waba_id'],'999')
        self.bridge.media_auth(key)
        self.assertFalse(self.bridge.state()['mediaAuthorized'])
        self.assertTrue(self.bridge.state()['mediaError'])
        self.verify.side_effect=RuntimeError(key)
        self.bridge.media_auth(key)
        self.assertNotIn(key,str(self.bridge.state()))
        self.assertIsNone(self.bridge.media_key)
        self.assertFalse(self.bridge.state()['active'])
        self.assertFalse(self.bridge.media_wake.is_set())

    def test_media_handler_is_local_only_and_identical_origin(self):
        from types import SimpleNamespace
        endpoint=live.Dashboard.__new__(live.Dashboard)
        endpoint.server=SimpleNamespace(bridge=self.bridge)
        endpoint.client_address=('127.0.0.1',9999)
        endpoint.headers=HTTPMessage()
        for name,value in [('Host',live.ADMIN),('X-ZCZ-App','live'),('Origin','https://synthetic.invalid')]:
            endpoint.headers[name]=value
        endpoint.path='/media-auth'
        src=self.mock(endpoint,'body',return_value=b'{"key":"fake-only-testing-key"}')
        write=self.mock(endpoint,'write')
        endpoint.do_POST()
        write.assert_called_once_with(403)
        src.assert_not_called()
        endpoint.headers.replace_header('Origin','http://'+live.ADMIN)
        endpoint.do_POST()
        self.assertTrue(self.bridge.state()['mediaAuthorized'])
        self.assertNotIn('fake-only-testing-key',str(write.call_args))
        endpoint.path='/media-stop'
        src.return_value=b'{}'
        endpoint.do_POST()
        self.assertFalse(self.bridge.state()['mediaAuthorized'])
        self.enable.assert_not_called()

    def test_dashboard_assets_match_local_csp(self):
        import base64,hashlib,re
        html=(live.ROOT/'界面/接收.html').read_text()
        for kind in ('script','style'):
            raw=re.search('<'+kind+'>(.*?)</'+kind+'>',html,re.S).group(1).encode()
            digest=base64.b64encode(hashlib.sha256(raw).digest()).decode()
            self.assertIn(kind+"-src 'sha256-"+digest+"'",html)

    def test_bad_signature_envelope_time_headers_and_scope(self):
        headers,cipher,_=packet(event())
        with self.assertRaises(PermissionError):
            self.bridge.accept(headers,cipher[:-1]+bytes([cipher[-1]^1]))
        headers.add_header('X-Now',str(NOW*1000))
        with self.assertRaises(PermissionError):
            self.bridge.accept(headers,cipher)
        for data in (packet(event(),now=NOW-46),packet(event(),now=NOW+46),
                     packet(event(),proof='t='+str(NOW)+',s='+'0'*64),packet(event(wabaId='99999'))):
            with self.assertRaises(PermissionError):
                self.bridge.accept(*data[:2])
        self.assertEqual(self.bridge.state()['messages'],0)
        self.assertFalse((self.root/'私有推送').exists())

    def test_check_challenge_is_single_use_and_does_not_accept_messages_without_config(self):
        self.bridge=live.Bridge(ROUTE,None,root=self.root)
        token='bc'*16
        self.bridge.challenge=token
        with self.assertRaises(PermissionError):
            self.deliver('ff'*16,kind='check')
        self.deliver(token,kind='check')
        with self.assertRaises(PermissionError):
            self.deliver(token,kind='check')
        with self.assertRaises(OSError):
            self.deliver(event())
        self.assertFalse((self.root/'私有推送').exists())

    def test_provision_once_then_reuse_and_no_action_when_disconnected(self):
        self.bridge=live.Bridge(ROUTE,None,root=self.root)
        self.bridge.connect('demo-only')
        self.verify.assert_not_called()
        self.ready()
        for _ in range(2):
            self.bridge.connect('demo-only')
        self.save.assert_called_once_with(CFG)
        self.create.assert_called_once_with('demo-only',ORIGIN+'/hooks/ycloud/'+ROUTE['hook'])
        self.assertEqual(self.enable.call_count,2)
        self.assertFalse(self.bridge.pending.exists())
        self.assertTrue(self.bridge.state()['active'])
        self.bridge.target_changed(None)
        self.bridge.connect('demo-only')
        self.assertFalse(self.bridge.state()['route'])
        self.assertEqual(self.verify.call_count,2)

    def test_unconfirmed_save_blocks_activation_and_duplicate_registration(self):
        self.bridge=live.Bridge(ROUTE,None,root=self.root)
        self.ready()
        self.load.return_value=None
        self.bridge.connect('demo-only')
        self.assertTrue(self.bridge.pending.is_file())
        self.assertFalse(self.bridge.state()['active'])
        self.bridge=live.Bridge(ROUTE,None,root=self.root)
        self.ready()
        self.bridge.connect('demo-only')
        self.create.assert_called_once()
        self.enable.assert_not_called()

    def test_changed_line_or_route_during_verification_blocks_activation(self):
        self.ready()
        self.verify.return_value=(CFG['waba_id'],'999')
        self.bridge.connect('demo-only')
        self.assertFalse(self.bridge.state()['connected'])
        self.assertTrue(self.bridge.state()['error'])
        self.verify.side_effect=lambda *_:(self.bridge.target_changed(None) or (CFG['waba_id'],CFG['phone_number_id']))
        self.bridge.connect('demo-only')
        self.enable.assert_not_called()
        self.assertFalse(self.bridge.state()['route'])
        self.assertFalse(self.bridge.busy)

    def test_old_success_does_not_mask_failed_recheck_or_phone_sync(self):
        self.ready()
        self.bridge.connect('demo-only')
        self.assertTrue(self.bridge.state()['active'])
        self.verify.side_effect=live.account.AccountError('模拟核实失败')
        self.bridge.connect('demo-only')
        self.assertFalse(self.bridge.state()['connected'])
        self.assertFalse(self.bridge.state()['active'])
        self.enable.assert_called_once()
        receipt=self.root/'.同步回执.json'
        last={'ok':True,'published':datetime.fromtimestamp(NOW,timezone.utc).isoformat()}
        for ok in (True,False):
            receipt.write_text(json.dumps(dict(ok=ok,last=last)))
            self.assertEqual(self.bridge.state()['phoneSynced'],NOW if ok else 0)

    def test_registration_probe_disconnect_and_expiry(self):
        self.bridge.target_changed(TARGET)
        self.mock(self.bridge.changed,'wait',side_effect=lambda _:self.bridge.stop.set())
        calls=[]
        def send(origin,path,obj,key):
            calls.append(path)
            if path=='/probe':
                self.deliver(obj['challenge'],kind='check')
        remote=self.mock(live,'post',side_effect=send)
        self.bridge.pulse()
        self.assertEqual(calls,['/gate','/probe'])
        self.assertTrue(self.bridge.state()['route'])
        self.bridge.last_check=NOW-70
        self.assertFalse(self.bridge.state()['route'])
        self.bridge.stop.clear()
        remote.side_effect=ConnectionError('synthetic-only')
        self.bridge.pulse()
        self.assertFalse(self.bridge.state()['route'])
        self.assertNotIn('synthetic-only',self.bridge.state()['error'])


if __name__=='__main__':
    unittest.main()
