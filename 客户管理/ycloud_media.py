"""Private inbound WhatsApp media, only after webhook and account verification.

The locator contains a temporary signed URL. Keep it out of logs, client
snapshots and public queues. No caller-supplied host, proxies or redirects.
https://docs.ycloud.com/en/api-reference/webhook-reference/whatsapp-inbound-message-received
https://docs.ycloud.com/en/api-reference/guides/examples/webhook-examples/whatsapp-inbound-message-webhook-examples
"""
import base64
import hashlib
import http.client
import re
import socket
import ssl
import threading
import time
from urllib.parse import unquote

_HOST = 'api.ycloud.example.invalid'
_ORIGIN = 'https://' + _HOST
_PATH = re.compile(r'/v2/whatsapp/media/download/([0-9]{1,32})')
_TYPES = {'image/jpeg': 'image', 'image/png': 'image', 'video/mp4': 'video'}
_LIMIT = {'image': 5 * 1024**2, 'video': 16 * 1024**2}
_TIMEOUT = 20
# A conservative local cutoff. YCloud does not guarantee unauthenticated access.
_PUBLIC_SECONDS = 180


class MediaError(RuntimeError):
    """Fixed code only. No provider response, credentials or URL."""


def _link(url):
    if not (type(url) is str and len(url) <= 8192 and url.startswith(_ORIGIN)):
        return None
    path, sep, query = url[len(_ORIGIN):].partition('?')
    match = _PATH.fullmatch(path)
    if not match:
        return None
    if not sep:
        return match[1], None
    # Match the documented signed download query. Keep the exact byte spelling
    # for GET. Never decode or resolve the path, or guess an alternative URL.
    parts = query.split('&')
    if len(parts) != 2 or not re.fullmatch(r'[A-Za-z0-9_=+%/,&-]+', query):
        return None
    fields = {}
    for item in parts:
        key, _, value = item.partition('=')
        if key not in ('sig', 'payload') or key in fields:
            return None
        fields[key] = unquote(value)
    stamp = re.fullmatch(r't=([0-9]{10,11}),s=[a-fA-F0-9]{64}', fields['sig'])
    if not stamp or not re.fullmatch(r'[A-Za-z0-9_/+-]+={0,2}', fields['payload']):
        return None
    return match[1], int(stamp[1])


def _digest(value):
    if type(value) is not str:
        return None
    if re.fullmatch(r'[0-9a-fA-F]{64}', value):
        return value.lower()
    if re.fullmatch(r'[A-Za-z0-9+/]{43}=?', value):
        raw = base64.b64decode(value.rstrip('=') + '=', validate=True)
        if base64.b64encode(raw).decode().rstrip('=') == value.rstrip('='):
            return raw.hex()
    return None


def locator(source):
    """Return a private, JSON-safe locator or None; never fetch during intake."""
    if (type(source) is not dict or source.get('type') not in ('image', 'video')
            or source.get('status') not in (None, 'received')
            or source.get('recipientType') not in (None, 'individual')
            or any(k in source for k in ('groupId', 'whatsappGroup', 'group_id', 'group'))):
        return None
    kind = source['type']
    media = source.get(kind)
    if type(media) is not dict:
        return None
    url = media.get('link')
    parts = _link(url)
    if not parts or ('id' in media and media['id'] != parts[0]):
        return None
    mime = media.get('mime_type', media.get('mimeType'))
    if type(mime) is not str or _TYPES.get(mime) != kind or media.get('mimeType', mime) != mime:
        return None
    digest = _digest(media.get('sha256'))
    if not digest:
        return None
    size = None
    for name in ('file_size', 'fileSize', 'size'):
        if name not in media:
            continue
        n = media[name]
        if type(n) is str and re.fullmatch('[1-9][0-9]{0,7}', n):
            n = int(n)
        if type(n) is not int or not 1 <= n <= _LIMIT[kind] or size not in (None, n):
            return None
        size = n
    return dict(link=url, mime=mime, sha256=digest, kind=kind, size=size)


def _signature(mime, data):
    if mime == 'image/jpeg':
        return len(data) >= 12 and data.startswith(b'\xff\xd8\xff') and data.endswith(b'\xff\xd9')
    if mime == 'image/png':
        return (len(data) >= 45 and data.startswith(b'\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR')
                and data.endswith(b'\x00\x00\x00\x00IEND\xaeB\x60\x82'))
    return (mime == 'video/mp4' and 16 <= int.from_bytes(data[:4], 'big') <= len(data)
            and data[4:8] == b'ftyp' and re.fullmatch(b'isom|iso[2-9]|mp4[12]|avc1|M4V |MSNV|dash', data[8:12]))


def _read(reply, info, deadline):
    if reply.status != 200:
        raise MediaError('http')
    mime = reply.getheader('Content-Type', '').strip().lower()
    if (mime != info['mime'] or reply.getheader('Content-Encoding', 'identity').lower() != 'identity'
            or reply.getheader('Content-Range') is not None):
        raise MediaError('type')
    limit = _LIMIT[info['kind']]
    length = reply.getheader('Content-Length')
    encoding = reply.getheader('Transfer-Encoding')
    if encoding is not None and (encoding.lower() != 'chunked' or length is not None):
        raise MediaError('length')
    expected = info['size']
    if length is not None:
        if not re.fullmatch(r'[1-9][0-9]{0,7}', length) or int(length) > limit or expected not in (None, int(length)):
            raise MediaError('length')
        expected = int(length)
    data = bytearray()
    while time.monotonic() < deadline:
        chunk = reply.read1(min(65536, (expected or limit) + 1 - len(data)))
        if not chunk:
            break
        data.extend(chunk)
        if len(data) > (expected or limit):
            raise MediaError('length')
    if time.monotonic() >= deadline:
        raise MediaError('timeout')
    if not data or expected not in (None, len(data)):
        raise MediaError('length')
    if not _signature(mime, data) or hashlib.sha256(data).hexdigest() != info['sha256']:
        raise MediaError('integrity')
    return bytes(data)


def _stop(sock):
    try:
        sock.shutdown(socket.SHUT_RDWR)
    except OSError:
        pass


def download(locator, api_key=None):
    """Perform one bounded GET. Never retry an error with or without credentials."""
    info = locator
    if type(info) is not dict:
        raise MediaError('locator')
    parts = _link(info.get('link'))
    mime, size, digest = info.get('mime'), info.get('size'), _digest(info.get('sha256'))
    if (not parts or not digest or type(mime) is not str or mime not in _TYPES
            or info.get('kind') != _TYPES[mime]
            or (size is not None and (type(size) is not int or not 1 <= size <= _LIMIT[_TYPES[mime]]))):
        raise MediaError('locator')
    info = dict(link=info['link'], mime=mime, size=size, kind=_TYPES[mime], sha256=digest)
    headers = {'Accept': mime, 'Accept-Encoding': 'identity', 'Connection': 'close'}
    if api_key is not None and api_key != '':
        if type(api_key) is not str or not re.fullmatch('[!-~]{12,8192}', api_key):
            raise MediaError('credential')
        headers['X-API-Key'] = api_key
    elif parts[1] is None or not 0 <= time.time() - parts[1] <= _PUBLIC_SECONDS:
        raise MediaError('credential')
    if parts[1] is not None and not -60 <= time.time() - parts[1] < 7 * 86400:
        raise MediaError('expired')

    conn = timer = None
    reason = 'transport'
    try:
        deadline = time.monotonic() + _TIMEOUT
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        context.load_default_certs()
        conn = http.client.HTTPSConnection(_HOST, 443, timeout=6, context=context)
        conn.set_debuglevel(0)
        conn.connect()
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise MediaError('timeout')
        # A socket timeout alone cannot stop a slowly trickling response.
        timer = threading.Timer(remaining, _stop, (conn.sock,))
        timer.daemon = True
        timer.start()
        conn.request('GET', info['link'][len(_ORIGIN):], headers=headers)
        with conn.getresponse() as response:
            return _read(response, info, deadline)
    except MediaError as exc:
        if str(exc) in ('http', 'type', 'length', 'timeout', 'integrity'):
            reason = str(exc)
    except Exception:
        pass
    finally:
        if timer is not None:
            timer.cancel()
        if conn is not None:
            try:
                conn.close()
            except Exception:
                pass
    raise MediaError(reason) from None
