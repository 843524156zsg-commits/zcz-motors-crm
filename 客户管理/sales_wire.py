"""ZCZ human replies only. No standalone entry point, persistent keys, templates or POST retries.

The authenticated worker reserves each job durably *before* calling send. Its check()
must revalidate the chosen peer, free window, consent and reviewed copies. For media
it runs before BOTH upload and dispatch. Uncertain permits only receipt lookup.
https://docs.ycloud.com/api-reference/whatsapp-messages/send-a-message-directly
https://docs.ycloud.com/api-reference/whatsapp-messages/retrieve-a-message
"""
import http.client
import json
import re
import secrets
import ssl
import time
from hashlib import sha256

if __package__:
    from . import ycloud_outbound as protocol
else:
    import ycloud_outbound as protocol

OWN = protocol.OWN
_MESSAGES = '/v2/whatsapp/messages/'
_SEND = _MESSAGES + 'sendDirectly'
_UPLOAD = '/v2/whatsapp/media/' + OWN + '/upload'
_LIMIT = 512 * 1024
_DONE = ('sent', 'delivered', 'read')
_KINDS = ('text', 'image', 'video')


class Blocked(ValueError):
    """No message POST attempted."""


class Uncertain(RuntimeError):
    """There might already be a message. Never submit it again."""
    def __init__(self, provider='', mid=''):
        self.provider = provider
        self.mid = mid
        super().__init__('发送结果待核，请核对原对话，不要重发。')


def _valid(pattern, value):
    return type(value) is str and bool(re.fullmatch(pattern, value))


def _provider(value):
    return _valid('[a-zA-Z0-9_-]{1,128}', value)


def _inputs(key, peer, waba_id, phone_number_id):
    if not (_valid('[!-~]{12,8192}', key) and _valid(r'\+[1-9][0-9]{6,14}', peer)
            and peer != OWN and all(x is None or protocol._id(x) for x in (waba_id, phone_number_id))):
        raise Blocked('收件人或企业账号尚未核实。')


def _request(key, path, *, check=None, body=None, mime='application/json'):
    sending = path == _SEND
    read = body is None
    attempted = False
    conn = None
    try:
        if read:
            if not path.startswith(_MESSAGES) or sending or not _provider(path[len(_MESSAGES):]):
                raise ValueError
        elif path not in (_SEND, _UPLOAD) or not callable(check):
            raise ValueError
        headers = {'X-API-Key': key, 'Accept': 'application/json',
                   'Accept-Encoding': 'identity', 'Connection': 'close'}
        if not read:
            headers['Content-Type'] = mime
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        ctx.load_default_certs()
        conn = http.client.HTTPSConnection('api.ycloud.example.invalid', 443, timeout=4 if read else 12, context=ctx)
        conn.set_debuglevel(0)
        if not read and check() is not True:
            raise ValueError
        attempted = sending
        conn.request('GET' if read else 'POST', path, body=body, headers=headers)
        response = conn.getresponse()
        if (response.status != 200 or
                response.getheader('Content-Type','').split(';')[0].strip().lower() != 'application/json'):
            raise ValueError
        length = response.getheader('Content-Length')
        raw = response.read(_LIMIT+1)
        if not 0 < len(raw) <= _LIMIT or length is not None and (
                not _valid('[0-9]{1,10}', length) or int(length) != len(raw)):
            raise ValueError
        obj = json.loads(raw.decode(), object_pairs_hook=protocol.yc._pairs, parse_constant=protocol.yc._invalid)
        if type(obj) is not dict or any(obj.get(k) for k in ('error','errors','errorCode','errorMessage')):
            raise ValueError
        return obj
    except Exception:
        if attempted or read:
            raise Uncertain() from None
        raise Blocked('授权、附件或收件人未通过核对，消息未发出。') from None
    finally:
        if conn is not None:
            try:
                conn.close()
            except Exception:
                pass


def _receipt(obj, peer, waba_id, phone_number_id, *, kind=None, provider=None, mid=None):
    if not (obj.get('from') == OWN and obj.get('to') == peer
            and obj.get('recipientType','individual') == 'individual'
            and obj.get('type') in _KINDS and (kind is None or obj['type'] == kind)
            and protocol._id(obj.get('wabaId')) and (waba_id is None or obj['wabaId'] == waba_id)
            and ('phoneNumberId' not in obj or protocol._id(obj['phoneNumberId'])
                 and (phone_number_id is None or phone_number_id == obj['phoneNumberId']))
            and _provider(obj.get('id')) and (provider is None or provider == obj['id'])
            and obj.get('status') in ('accepted', *_DONE)
            and obj.get('metaMessageStatus','accepted') in ('accepted','held_for_quality_assessment')):
        raise Uncertain()
    actual = obj.get('wamid')
    if (actual is not None and not _valid(r'wamid\.[!-~]{1,1018}', actual)
            or mid and actual != mid or obj['status'] in _DONE and not actual):
        raise Uncertain()
    if obj.get('metaMessageStatus') == 'held_for_quality_assessment':
        raise Uncertain(obj['id'], actual or '')
    return dict(mid=actual or '', state=obj['status'], provider=obj['id'])


def lookup(api_key, provider, peer, *, waba_id=None, phone_number_id=None, mid=None, kind=None):
    """Read only the original provider ID. An accepted request is not proof of sending."""
    _inputs(api_key, peer, waba_id, phone_number_id)
    if not _provider(provider) or provider == 'sendDirectly':
        raise Blocked('平台消息编号无效。')
    obj = _request(api_key, _MESSAGES+provider)
    record = _receipt(obj, peer, waba_id, phone_number_id, kind=kind, provider=provider, mid=mid)
    if record['state'] not in _DONE:
        raise Uncertain(provider, record['mid'])
    return record


def _upload(key, check, ext, mime, data):
    boundary = 'zcz-' + secrets.token_hex(24)
    if boundary.encode() in data:
        raise ValueError
    body = (f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="vehicle.{ext}"'
            f'\r\nContent-Type: {mime}\r\n\r\n').encode() + data + f'\r\n--{boundary}--\r\n'.encode()
    result = _request(key, _UPLOAD, check=check, body=body, mime='multipart/form-data; boundary='+boundary)
    if not protocol._id(result.get('id')):
        raise ValueError
    return result['id']


def send(api_key, peer, text, *, check, mime='', data=None, waba_id=None, phone_number_id=None):
    """One free-form message for one human submission. Poll only GET after acceptance."""
    _inputs(api_key, peer, waba_id, phone_number_id)
    try:
        kind = 'text' if data is None else mime.split('/')[0]
        digest = '' if data is None else sha256(data).hexdigest()
        ext = protocol._review(kind, text, data, mime, digest)
        if kind == 'text':
            content = dict(body=text)
        else:
            content = dict(id=_upload(api_key, check, ext, mime, data))
            if text:
                content['caption'] = text
        body = json.dumps({'from':OWN, 'to':peer, 'type':kind, kind:content},
                          ensure_ascii=False, separators=(',',':')).encode()
    except Exception:
        raise Blocked('未发送，请核对内容或附件。') from None
    obj = _request(api_key, _SEND, check=check, body=body)
    record = _receipt(obj, peer, waba_id, phone_number_id, kind=kind)
    if record['state'] in _DONE:
        return record
    provider, mid = record['provider'], record['mid']
    # The initial POST normally returns accepted. Subsequent calls are GET only.
    for delay in (0.55, 1.0, 1.5):
        time.sleep(delay)
        try:
            result = lookup(api_key, provider, peer, waba_id=obj['wabaId'],
                            phone_number_id=phone_number_id or obj.get('phoneNumberId'), mid=mid, kind=kind)
        except Uncertain as exc:
            if exc.provider == provider:
                mid = mid or exc.mid
                continue
            raise Uncertain(provider, mid) from None
        except Exception:
            raise Uncertain(provider, mid) from None
        return result
    raise Uncertain(provider, mid)
