"""正式 CRM 的 YCloud 收件边界。只接收，不监听网络，不发送，不导入历史。"""
from collections import Counter
import json
import sqlite3
import time

if __package__:
    from . import whatsapp_events as wa
    from .销售助手 import ycloud_in as yc
else:
    import whatsapp_events as wa
    from 销售助手 import ycloud_in as yc


_KINDS = {yc.INBOUND: 'in', yc.ECHO: 'echo', yc.UPDATE: 'receipt'}


def _ignored(*, test=False, kind='ignored', stamp=0):
    return dict(messages=0, receipts=0, duplicates=0, test=test,
                ignored=True, kind=kind, stamp=stamp)


def _receive(body, headers, secret, waba, business, own, root, now):
    # 保留 HTTP 原始字节和所有同名请求头，先验签，再判断是否属于订阅范围。
    event = yc._signed_event(body, headers, secret, now)
    if wa.is_test_number(own):
        raise PermissionError('测试号码不能作为业务号码')
    typ = event.get('type')
    if typ == yc.HISTORY:
        return _ignored()
    if typ not in _KINDS:
        raise ValueError('未知通知类型')
    source = wa._object(event.get('whatsappInboundMessage' if typ == yc.INBOUND else 'whatsappMessage'))
    if any('whatsappGroup' in obj or 'groupId' in obj or obj.get('recipientType') == 'group'
           for obj in (event, source)):
        return _ignored()
    # 接受/排队不算已发。包括忽略的状态也先核实双方号码及方向。
    _, _, sender, recipient, _ = yc._bound_event(event, waba, business, own)
    peer = sender if typ == yc.INBOUND else recipient
    if typ == yc.UPDATE and source.get('status') == 'accepted':
        return _ignored()
    if (event.get('apiVersion') != 'v2' or not isinstance(event.get('id'), str)
            or not 6 <= len(event['id'].strip()) <= 128
            or int(yc._stamp(event.get('createTime'))) > now + 300):
        raise ValueError('事件标识、版本或时间无效')
    if (typ == yc.INBOUND and source.get('status') not in (None, 'received')
            or (typ != yc.UPDATE or source.get('status') != 'failed') and
            any(source.get(k) for k in ('errorCode', 'errorMessage', 'error', 'errors'))):
        raise ValueError('事件方向或状态冲突')

    # 只借用纯解析器，不接通销售助手的试用库。由正式解析器再核消息方向和测试号。
    payload = json.loads(yc._encode_event(event, waba, business, own))
    value = payload['entry'][0]['changes'][0]['value']
    field = {yc.INBOUND: 'messages', yc.ECHO: 'message_echoes', yc.UPDATE: 'statuses'}[typ]
    stamp = int(value[field][0]['timestamp'])
    if not 0 < stamp <= now + 300:
        raise ValueError('事件时间无效')
    ignored = Counter()
    events = list(wa._events(payload, waba, business, ignored=ignored))
    kind = _KINDS[typ]
    if wa.is_test_number(peer) and not events and ignored['test'] == 1:
        return _ignored(test=True, kind=kind, stamp=stamp)
    if len(events) != 1 or ignored or events[0][1][1] != peer:
        raise ValueError('收件人不唯一')
    # 仅在正式单聊来信通过全部核验后，关联原始通知中的下载信息。
    # 消息和领取登记一起提交，下载绝不阻塞通知回执。
    attach = None
    if (typ == yc.INBOUND and source.get('type') in ('image','video')
            and event.get('recipientType') in (None,'individual')
            and not any(k in event for k in ('group','group_id'))):
        if __package__:
            from . import inbound_assets, ycloud_media
        else:
            import inbound_assets, ycloud_media
        info = ycloud_media.locator(source)
        if info:
            def attach(con, mid):
                inbound_assets.enqueue(con, mid, info, now)
    result = wa._commit(events, waba, business, root, attach=attach)
    return dict(messages=result['messages'], receipts=result['receipts'],
                duplicates=result['duplicates'], test=False, ignored=False, kind=kind, stamp=stamp)


def receive(body, headers, *, secret, waba_id, phone_number_id, own, root, now=None):
    """返回已提交的计数和事件时间。own 为预先验证的 E.164 业务全号，root 为 CRM 数据目录。"""
    if now is None:
        now = int(time.time())
    try:
        return _receive(body, headers, secret, waba_id, phone_number_id, own, root, now)
    except PermissionError:
        raise PermissionError('通知签名或业务身份未通过核验') from None
    except (sqlite3.Error, OSError):
        raise OSError('本机收件未能提交') from None
    except (ValueError, TypeError, KeyError, IndexError, OverflowError, RecursionError):
        raise ValueError('通知格式、方向、归属或内容冲突') from None
