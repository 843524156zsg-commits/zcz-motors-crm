"""ZCZ CRM 只收件。核对企业与原号，仅管理本项目创建的三个实时事件。
https://docs.ycloud.com/api-reference/whatsapp-phone-numbers/retrieve-a-phone-number
https://docs.ycloud.com/api-reference/whatsapp-business-accounts/retrieve-a-waba
https://docs.ycloud.com/api-reference/webhook-endpoints/create-a-webhook-endpoint
https://docs.ycloud.com/api-reference/webhook-endpoints/update-a-webhook-endpoint
"""
from hashlib import sha256
import http.client
import json
import re
import ssl
from urllib.parse import quote

if __package__:
    from .销售助手 import ycloud_in as yc
    from .whatsapp_events import is_test_number
else:
    from 销售助手 import ycloud_in as yc
    from whatsapp_events import is_test_number

EVENTS = (yc.INBOUND, yc.ECHO, yc.UPDATE)
_PATH = '/v2/webhookEndpoints'
_LIMIT = 512 * 1024
_REMOVED = ('PARTNER_REMOVED', 'PARTNER_APP_UNINSTALLED', 'DISABLED_UPDATE',
            'ACCOUNT_OFFBOARDED', 'ACCOUNT_DISCONNECTED', 'ACCOUNT_RESTRICTION')


class AccountError(ValueError):
    """固定提示，不含请求、密钥、签名、平台响应或内部异常。"""


def _valid(pattern, value):
    return isinstance(value, str) and bool(re.fullmatch(pattern, value))


def _request(key, method, path, data=None):
    # Dedicated TLS client. No proxies, redirects, TLS key logs, retries or debug output.
    if not _valid('[!-~]{12,8192}', key):
        raise AccountError('请核对 YCloud 密钥格式。')
    conn = None
    issue = '未取得可信的平台响应，请先在 YCloud 核对记录，勿重复提交。'
    try:
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        context.load_default_certs()
        conn = http.client.HTTPSConnection('api.ycloud.example.invalid', 443, timeout=12, context=context)
        conn.set_debuglevel(0)
        headers = {'X-API-Key':key, 'Accept':'application/json',
                   'Accept-Encoding':'identity', 'Connection':'close'}
        body = None
        if data is not None:
            headers['Content-Type'] = 'application/json'
            body = json.dumps(data, separators=(',', ':')).encode()
        conn.request(method, path, headers=headers, body=body)
        r = conn.getresponse()
        if r.status not in ((200, 201) if method == 'POST' else (200,)):
            issue = {401:'YCloud 密钥无效。', 403:'YCloud 账号权限不足。',
                     404:'未找到对应的 YCloud 记录。', 429:'平台限流，请稍后核对。'}.get(r.status, issue)
        elif r.getheader('Content-Type', '').split(';')[0].strip().lower() == 'application/json':
            size = r.getheader('Content-Length')
            raw = r.read(_LIMIT + 1)
            if len(raw) > _LIMIT or size is not None and (
                    not _valid('[0-9]{1,10}', size) or int(size) != len(raw)):
                raise ValueError
            obj = json.loads(raw.decode('utf-8'), object_pairs_hook=yc._pairs, parse_constant=yc._invalid)
            if isinstance(obj, dict) and not {'error','errorCode','errors','errorMessage'}.intersection(obj):
                return obj
    except Exception:
        pass
    finally:
        if conn is not None:
            try:
                conn.close()
            except Exception:
                pass
    raise AccountError(issue)


def verify(key, expected_waba, own):
    """仅查询指定的 ZCZ 企业和新西兰业务号码，不列出其他账号。"""
    if (not _valid('[0-9]{1,32}', expected_waba)
            or not _valid(r'\+64[1-9][0-9]{6,10}', own) or is_test_number(own)):
        raise AccountError('请核对企业编号和新西兰原业务号码。')
    line = _request(key, 'GET', '/v2/whatsapp/phoneNumbers/'+expected_waba+'/'+quote(own, safe=''))
    if (line.get('wabaId') != expected_waba or line.get('phoneNumber') != own
            or not _valid('[0-9]{1,32}', line.get('id')) or line.get('status') != 'CONNECTED'):
        raise AccountError('原业务号、企业编号或连接状态未通过核验。')
    account = _request(key, 'GET', '/v2/whatsapp/businessAccounts/'+expected_waba)
    if (account.get('id') != expected_waba or account.get('accountReviewStatus') != 'APPROVED'
            or account.get('decision','APPROVED') != 'APPROVED'):
        raise AccountError('企业账号身份或审核状态未通过核验。')
    for obj in (line, account):
        if (obj.get('restrictions') or obj.get('updateEvent') in _REMOVED
                or obj.get('banState') in ('DISABLE','SCHEDULE_FOR_DISABLE')
                or any(obj.get(k) for k in ('removed','removedReason','removedTime','removedInitiatedBy'))):
            raise AccountError('企业账号或号码存在限制、停用或解绑提示。')
    return expected_waba, line['id']


def _description(url):
    # Only the CRM's own Sites route or an ephemeral integration tunnel.
    host = r'(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+(?:chatgpt\.site|trycloudflare\.com)'
    if (not _valid('https://' + host + '/hooks/ycloud/[a-f0-9]{64}', url)
            or len(url.split('/')[2]) > 253):
        raise AccountError('正式接收地址不符合本项目的 HTTPS 路径。')
    return 'ZCZ CRM inbound ' + sha256(url.encode()).hexdigest()[:20]


def _match(obj, url, endpoint_id, status):
    events = obj.get('enabledEvents')
    if not (_valid(r'[a-zA-Z0-9_-]{6,100}', endpoint_id)
            and obj.get('id') == endpoint_id and obj.get('url') == url
            and obj.get('description') == _description(url)
            and isinstance(events, list) and len(events) == len(EVENTS)
            and all(event in events for event in EVENTS)
            and obj.get('status') in ('active','disabled')
            and (status is None or obj.get('status') == status)):
        raise AccountError('通知归属、地址、类型或状态不符，请在 YCloud 核对本项目通知。')


def provision(key, url):
    """创建后仍停用。返回的签名密钥仅向接收端交付一次。"""
    data = dict(url=url, description=_description(url), enabledEvents=EVENTS, status='disabled')
    obj = _request(key, 'POST', _PATH, data)
    identifier = obj.get('id')
    _match(obj, url, identifier, 'disabled')
    secret = obj.get('secret')
    if not _valid('[!-~]{12,512}', secret) or secret == key:
        raise AccountError('通知签名密钥无效，未请求开启。请先核对平台记录。')
    return identifier, secret


def set_active(key, url, endpoint_id, enabled):
    """GET 核对归属后只改状态，改后 GET 复核。失败时禁止盲目重试。"""
    _description(url)
    if type(enabled) is not bool or not _valid(r'[a-zA-Z0-9_-]{6,100}', endpoint_id):
        raise AccountError('通知编号或操作无效。')
    path = _PATH + '/' + endpoint_id
    desired = 'active' if enabled else 'disabled'
    old = _request(key, 'GET', path)
    _match(old, url, endpoint_id, None)
    if old['status'] != desired:
        result = _request(key, 'PATCH', path, {'status':desired})
        _match(result, url, endpoint_id, desired)
        _match(_request(key, 'GET', path), url, endpoint_id, desired)
    return True
