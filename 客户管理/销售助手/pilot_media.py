"""Inbound pilot previews. Create a fresh vault for each verified Pilot session.

Only pass the exact verified callback body and its own Pilot.receive result to
note(). Do not expose note() as a separate endpoint. No fetch on registration.
https://docs.ycloud.com/en/api-reference/webhook-reference/whatsapp-inbound-message-received
https://docs.ycloud.com/en/api-reference/guides/examples/webhook-examples/whatsapp-inbound-message-webhook-examples
"""
import base64
from hashlib import sha256
import hmac
import http.client
import json
import re
import ssl
import threading
import time

import pilot_channel as pc
import ycloud_in as yc

_HOST = 'api.ycloud.com'
_LINK = re.compile(r'https://api[.]ycloud[.]com(/v2/whatsapp/media/download/([0-9]{1,32})'
                   r'[?](?:[A-Za-z0-9._~+&=,:/-]|%[0-9A-Fa-f]{2})+)')
_LIMIT = {('image','image/jpeg'):5000000, ('image','image/png'):5000000,
          ('video','video/mp4'):16000000}


def _checksum(value):
    if re.fullmatch('[0-9a-fA-F]{64}',value):
        return bytes.fromhex(value)
    digest = base64.b64decode(value,validate=True)
    if len(digest)!=32 or base64.b64encode(digest).decode('ascii')!=value:
        raise ValueError
    return digest


def _signed_media(raw,result):
    if (type(raw) is not bytes or len(raw)>1024*1024 or result.get('ok') is not True
            or result.get('kind')!='message' or result.get('duplicate') is not False):
        return None
    event=json.loads(raw.decode('utf-8'),object_pairs_hook=yc._pairs,parse_constant=yc._invalid)
    if (event['type']!=yc.INBOUND or event['apiVersion']!='v2' or 'whatsappMessage' in event):
        return None
    msg=event['whatsappInboundMessage']
    if (msg['from']!=pc.TEST_PHONE or yc._phone(msg['to'])==pc.TEST_PHONE
            or not re.fullmatch(r'wamid[.][!-~]{1,1018}',msg['wamid'])
            or any(key in obj for obj in (event,msg) for key in
                   ('whatsappGroup','groupId','history','history_context','historyContext'))):
        return None
    mid=sha256(msg['wamid'].encode()).hexdigest()
    kind=msg['type']
    if mid!=result['mid'] or kind not in ('image','video'):
        return None
    media=msg[kind]
    mime=media['mime_type']
    limit=_LIMIT[kind,mime]
    link=media['link']
    match=_LINK.fullmatch(link) if len(link)<=8192 else None
    if not match or match[2]!=media['id'] or re.search(r'%0[ad]|%00',link,re.I):
        return None
    return mid,(match[1],mime,limit,_checksum(media['sha256']))


def _header_matches(data,mime):
    if mime=='image/jpeg':
        return data.startswith(b'\xff\xd8\xff') and data.endswith(b'\xff\xd9')
    if mime=='image/png':
        return data.startswith(b'\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR')
    if mime=='video/mp4':
        size=int.from_bytes(data[:4],'big')
        return (16<=size<=len(data) and data[4:8]==b'ftyp' and
                data[8:12] in (b'isom',b'iso2',b'iso3',b'iso4',b'iso5',b'iso6',
                               b'mp41',b'mp42',b'avc1',b'M4V ',b'dash'))
    return False


class MediaVault:
    """One pilot session, volatile metadata only. Bytes exist during manual preview."""
    def __init__(self,api_key):
        self._key=api_key
        self._items={}
        self._lock=threading.Lock()

    def note(self,raw,result):
        try:
            record=_signed_media(raw,result)
        except (ValueError,KeyError,TypeError,AttributeError,RecursionError,OverflowError):
            return False
        if not record:
            return False
        mid,entry=record
        with self._lock:
            if mid in self._items:
                return False
            if len(self._items)>=200:
                self._items.pop(next(iter(self._items)))
            self._items[mid]=(time.monotonic(),entry)
        return True

    def _entry(self,mid):
        if not isinstance(mid,str) or not re.fullmatch('[0-9a-f]{64}',mid):
            return None
        with self._lock:
            item=self._items.get(mid)
            if item and 0<=time.monotonic()-item[0]<86400:
                return item[1]
            self._items.pop(mid,None)
            return None

    def available(self,mid):
        return self._entry(mid) is not None

    def fetch(self,mid):
        entry=self._entry(mid)
        if not entry:
            raise pc.PilotError('本轮未登记可核验的附件，或预览时间已过。')
        if not isinstance(self._key,str) or not re.fullmatch('[!-~]{1,8192}',self._key):
            raise pc.PilotError('本轮尚未配置有效的访问凭据。')
        path,mime,limit,digest=entry
        conn=None
        try:
            context=ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
            context.load_default_certs()
            conn=http.client.HTTPSConnection(_HOST,443,context=context,timeout=12)
            conn.set_debuglevel(0)
            conn.request('GET',path,body=None,headers={'X-API-Key':self._key,'Accept':mime,
                         'Accept-Encoding':'identity','Connection':'close'})
            reply=conn.getresponse()
            if (reply.status!=200 or reply.getheader('Content-Encoding','identity').lower()!='identity'
                    or reply.getheader('Content-Type','').split(';')[0].strip().lower()!=mime):
                raise ValueError
            length=reply.getheader('Content-Length')
            transfer=reply.getheader('Transfer-Encoding')
            if transfer is not None and (length is not None or transfer.lower()!='chunked'):
                raise ValueError
            if length is not None and (not re.fullmatch('[0-9]{1,10}',length)
                                       or not 12<=int(length)<=limit):
                raise ValueError
            data=reply.read(limit+1)
            if (not 12<=len(data)<=limit or (length is not None and len(data)!=int(length))
                    or not _header_matches(data,mime)
                    or not hmac.compare_digest(sha256(data).digest(),digest)
                    or self._entry(mid) is not entry):
                raise ValueError
            return data,mime
        except Exception:
            pass
        finally:
            if conn is not None:
                try:conn.close()
                except Exception:pass
        raise pc.PilotError('附件下载失败或内容与原始记录不符，已停止预览。')
