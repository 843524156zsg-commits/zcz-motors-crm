"""Isolated YCloud receiver adapter. No I/O, account access or Meta signatures.
https://docs.ycloud.com/en/api-reference/guides/api-fundamentals/implement-a-webhook-receiver
https://docs.ycloud.com/en/api-reference/webhook-reference/whatsapp-inbound-message-received
https://docs.ycloud.com/en/api-reference/webhook-reference/whatsapp-smb-message-echoes
https://docs.ycloud.com/en/api-reference/webhook-reference/whatsapp-message-updated
https://docs.ycloud.com/en/api-reference/webhook-reference/whatsapp-smb-history
"""
from datetime import datetime
import hmac
import json
import re
import time

if __package__:
    from . import whatsapp_events as wa
else:
    import whatsapp_events as wa

INBOUND = 'whatsapp.inbound_message.received'
ECHO = 'whatsapp.smb.message.echoes'
UPDATE = 'whatsapp.message.updated'
HISTORY = 'whatsapp.smb.history'
_TIMES = {'sent':'sendTime', 'delivered':'deliverTime', 'read':'readTime', 'failed':'updateTime'}


def _header(headers, name):
    values = [v for k, v in headers.items() if str(k).lower() == name]
    return values[0] if len(values) == 1 and isinstance(values[0], str) else ''


def _verify(body, headers, secret, now):
    if not isinstance(body, bytes) or not 0 < len(body) <= wa.LIMIT:
        raise ValueError('需要限长的原始请求字节')
    if not hasattr(headers, 'items') or _header(headers, 'content-type').split(';')[0].strip().lower() != 'application/json':
        raise ValueError('仅接收 JSON')
    if isinstance(secret, str):
        secret = secret.encode('utf-8')
    if not isinstance(secret, bytes) or not secret.strip():
        raise ValueError('未配置端点签名密钥')
    header = _header(headers, 'ycloud-signature')
    if not header or len(header) > 4096 or not header.isascii():
        raise PermissionError('缺少唯一的 YCloud 签名头')
    fields = [field.strip().partition('=') for field in header.split(',')]
    stamps = [v for k, _, v in fields if k == 't']
    signatures = [v for k, _, v in fields if k == 's' and re.fullmatch('[a-fA-F0-9]{64}', v)]
    if len(stamps) != 1 or not re.fullmatch('[0-9]{1,12}', stamps[0]) or not signatures:
        raise PermissionError('签名格式无效')
    if now is None:
        now = int(time.time())
    if type(now) is not int or now <= 0:
        raise ValueError('需要当前 Unix 秒')
    if abs(now - int(stamps[0])) > 300:
        raise PermissionError('签名已过期或时间过早')
    expected = hmac.digest(secret, stamps[0].encode('ascii') + b'.' + body, 'sha256')
    if not any(hmac.compare_digest(expected, bytes.fromhex(s)) for s in signatures):
        raise PermissionError('YCloud 签名验证未通过')


def _pairs(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError('重复的 JSON 字段')
    return result


def _invalid(_):
    raise ValueError('无效 JSON 常量')


def _stamp(value):
    if not isinstance(value, str) or not re.fullmatch(
            r'[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:[.][0-9]+)?(?:Z|[+-][0-9]{2}:[0-9]{2})', value):
        raise ValueError('需要明确时区的消息时间')
    try:
        whole = re.sub(r'[.][0-9]+', '', value)
        return str(int(datetime.fromisoformat(whole.replace('Z', '+00:00')).timestamp()))
    except (ValueError, OverflowError, OSError):
        raise ValueError('无效的消息时间') from None


def _phone(number):
    if not isinstance(number, str) or not re.fullmatch(r'[+][1-9][0-9]{6,14}', number):
        raise ValueError('只接收完整 E.164 号码')
    return number


def _pick(obj, keys):
    return {k:obj[k] for k in keys if k in obj}


def _message(source, mid, sender, recipient, *, historical=False):
    kind = source.get('type')
    if not isinstance(kind, str) or not kind or (kind == 'media_placeholder' and not historical):
        raise ValueError('无效消息类型')
    result = {'id':mid, 'from':sender, 'to':recipient, 'timestamp':_stamp(source.get('sendTime')), 'type':kind}
    if kind in wa.FILES:
        media = wa._object(source.get(kind, {}))
        result[kind] = _pick(media, ('id', 'mime_type', 'sha256', 'caption'))
    elif kind in ('text', 'button'):
        result[kind] = _pick(wa._object(source.get(kind)), ('body' if kind == 'text' else 'text',))
    elif kind == 'interactive':
        action = wa._object(source.get(kind))
        subtype = action.get('type')
        result[kind] = {'type':subtype}
        if subtype in ('list_reply', 'button_reply'):
            result[kind][subtype] = _pick(wa._object(action.get(subtype)), ('title',))
    return result


def _history_metadata(event):
    info = _pick(event, ('phase', 'progress'))
    for key, upper in (('phase', 2), ('progress', 100)):
        if key in info and (type(info[key]) is not int or not 0 <= info[key] <= upper):
            raise ValueError('历史同步进度不合法')
    if 'whatsappInboundMessage' not in event and 'whatsappMessage' not in event:
        # No WABA/phone on the documented progress-only variant. Never
        # classify an unrecognized or partially bound payload as progress.
        if set(event) != {'id', 'type', 'apiVersion', 'createTime', 'phase', 'progress'}:
            raise ValueError('历史事件缺少消息或完整进度')
        if (not isinstance(event['id'], str) or not 6 <= len(event['id'].strip()) <= 128
                or not isinstance(event['apiVersion'], str) or not event['apiVersion'].strip()):
            raise ValueError('进度通知标识不完整')
        _stamp(event['createTime'])
        return None
    return info


def _encode(waba, business, changes):
    payload = {'object':'whatsapp_business_account', 'entry':[{'id':waba, 'changes':changes}]}
    tuple(wa._events(payload, waba, business))  # Confirm parser compatibility before returning.
    return json.dumps(payload, ensure_ascii=False, separators=(',', ':')).encode('utf-8')


def _signed_event(body, headers, secret, now):
    _verify(body, headers, secret, now)
    try:
        event = wa._object(json.loads(body.decode('utf-8'), object_pairs_hook=_pairs, parse_constant=_invalid))
    except (ValueError, RecursionError):
        raise ValueError('无效的 YCloud 事件 JSON') from None
    return event


def _bound_event(event, waba, business, own):
    """Shared binding check, including when a failed status has only a provider ID."""
    if not all(isinstance(s, str) and re.fullmatch('[0-9]{1,32}', s) for s in (waba, business)):
        raise ValueError('本地绑定 ID 缺失')
    _phone(own)
    typ = event.get('type')
    if typ not in (INBOUND, ECHO, UPDATE, HISTORY):
        raise ValueError('不支持该事件')
    if typ == HISTORY:
        info = _history_metadata(event)
        if info is None:
            return None
    elif 'phase' in event or 'progress' in event:
        raise ValueError('同步进度不能作为实时消息')
    inbound = typ == INBOUND or (typ == HISTORY and 'whatsappInboundMessage' in event)
    key = 'whatsappInboundMessage' if inbound else 'whatsappMessage'
    source = wa._object(event.get(key))
    other = 'whatsappMessage' if inbound else 'whatsappInboundMessage'
    if other in event or any(k in obj for obj in (event, source) for k in
                              ('whatsappGroup', 'groupId', 'history', 'history_context', 'historyContext')):
        raise ValueError('混合、群聊和历史事件不作实时消息')
    if typ == HISTORY and any(k in obj for obj in (event, source)
                              for k in ('error', 'errors', 'errorCode', 'errorMessage')):
        raise ValueError('历史同步存在错误')
    if (source.get('wabaId') != waba or source.get('phoneNumberId', business) != business
            or event.get('wabaId', waba) != waba or event.get('phoneNumberId', business) != business):
        raise PermissionError('业务账户或号码 ID 不匹配')
    sender, recipient = _phone(source.get('from')), _phone(source.get('to'))
    if sender == recipient or (recipient if inbound else sender) != own:
        raise PermissionError('业务号码或方向不匹配')
    return typ, source, sender, recipient, info if typ == HISTORY else None


def normalize(body, headers, secret, waba, business, own, *, now=None):
    """Verify raw YCloud POST and return bytes for wa._events(json.loads(result), waba, business).

    business is the locally bound phone-number ID. YCloud identifies the line
    by its E.164 number (own) and WABA. Never take configuration from a POST.
    A signed accepted status or pure history progress produces zero events.
    Check for an empty list of parsed events before opening a database.
    """
    event = _signed_event(body, headers, secret, now)
    return _encode_event(event, waba, business, own)


def _encode_event(event, waba, business, own):
    bound = _bound_event(event, waba, business, own)
    if bound is None:
        return _encode(waba, business, [])
    typ, source, sender, recipient, info = bound
    inbound = typ == INBOUND or (typ == HISTORY and 'whatsappInboundMessage' in event)
    mid = source.get('wamid')
    value = {'messaging_product':'whatsapp', 'metadata':{'phone_number_id':business, 'display_phone_number':own}}
    field = 'smb_message_echoes' if typ == ECHO else 'messages'
    status = source.get('status')
    if typ == UPDATE and status == 'accepted':
        value['statuses'] = []
    elif not isinstance(mid, str) or not re.fullmatch(r'wamid[.][!-~]{1,1018}', mid):
        raise ValueError('缺少可核实的 WhatsApp 消息 ID')
    elif typ == HISTORY:
        field = 'history'
        message = _message(source, mid, sender, recipient, historical=True)
        if status is not None:
            if inbound or status not in ('accepted', 'sent', 'delivered', 'read', 'failed'):
                raise ValueError('历史状态与方向冲突')
            message['history_context'] = {'status':'pending' if status == 'accepted' else status}
        thread = {'id':sender if inbound else recipient, 'messages':[message]}
        value['history'] = [{'metadata':info, 'threads':[thread]}]
    elif typ == UPDATE:
        if not isinstance(status, str) or status not in _TIMES:
            raise ValueError('无法识别的回执状态')
        at = source.get(_TIMES[status]) or source.get('updateTime') or event.get('createTime')
        value['statuses'] = [{'id':mid, 'timestamp':_stamp(at), 'status':status, 'recipient_id':recipient}]
    else:
        if typ == ECHO and status not in (None, 'sent', 'delivered', 'read'):
            raise ValueError('未确认 App 真实外发')
        value['message_echoes' if typ == ECHO else 'messages'] = [_message(source, mid, sender, recipient)]
    change = {'field':field, 'value':value}
    return _encode(waba, business, [change])
