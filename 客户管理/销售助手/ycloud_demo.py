"""仅供本机签名演练。只接收 coexist-lab/test_ycloud_in.py 的一组虚构身份。

不调用原适配器的存储入口，不读取环境变量，不进行网络请求。签名密钥只由
本机测试服务传入。回执的测试 ID 为 wamid.<本机模拟发件返回的 mid>。
"""
import json
import re

from desk import ingest, one, receipt, require
import whatsapp_events as wa
import ycloud_in as yc

WABA, LINE = '10001', '20002'
OWN, PEER = '+12025550110', '+12025550111'
# 固定身份只有一个映射。不可由来信指定工作台客户、业务账号或负责人。
_BINDING = 'mock.ycloud.fixture.1.cid'
_RECEIPTS = {'sent': '模拟已发', 'delivered': '模拟送达', 'read': '模拟已读'}


def _ignored(reason):
    return {'ok': True, 'kind': 'ignored', 'reason': reason}


def _accept_receipt(c, now, cid, event, value):
    _, _, status, stamp = event
    raw_id = value['statuses'][0]['id']
    match = re.fullmatch(r'wamid[.]([0-9a-f]{32})', raw_id)
    if not cid or status not in _RECEIPTS or not match:
        return _ignored('无对应模拟回执')
    mid = match.group(1)
    sent = one(c, """SELECT o.at FROM outbox o JOIN messages m
                      ON m.id=o.mid AND m.cid=o.cid
                      WHERE o.cid=? AND o.mid=? AND m.source='desk' AND m.side='out'""", cid, mid)
    if not sent or stamp < int(sent['at']) or stamp > int(now) + 300:
        return _ignored('无对应模拟发件或时间不符')
    changed = receipt(c, stamp, mid, _RECEIPTS[status])
    return dict(ok=True, kind='receipt', updated=changed, cid=cid, mid=mid)


def _accept_text(c, now, cid, event, value):
    digest, _, stamp, side, text, _, _, _ = event
    message = value['messages' if side == 'in' else 'message_echoes'][0]
    if message.get('type') != 'text':
        return _ignored('本机适配仅支持文字')
    # 不把重新签名的陈旧来信当作新询盘，避免重开回复窗口。
    if abs(int(now) - stamp) > 300:
        return _ignored('非本次实时消息')
    if cid:
        row = one(c, 'SELECT channel,batch,updated FROM conversations WHERE id=?', cid)
        require(row and row['channel'] == 'WhatsApp' and not row['batch'], '模拟会话绑定无效')
        if stamp < int(row['updated']):
            # 已入库的重投仍走 ingest 去重，其余乱序消息不改写最新会话。
            if not one(c, "SELECT 1 FROM seen WHERE channel='WhatsApp' AND account='demo' AND mid=? AND kind=?",
                       'yc:' + digest, side):
                return _ignored('事件乱序，未改动会话')
    result = ingest(c, stamp, cid=cid, text=text, side=side, mid='yc:' + digest,
                    name='YCloud · 虚构客户', channel='WhatsApp', account='demo')
    if result.get('duplicate'):
        prior = one(c, 'SELECT cid,original FROM messages WHERE id=?', result['mid'])
        require(prior and prior['cid'] == cid and prior['original'] == text.strip(), '重复消息内容冲突')
    elif not cid:
        cid = result['cid']
        c.execute('INSERT INTO options(k,v) VALUES(?,?)', (_BINDING, cid))
    return dict(ok=True, kind='message', duplicate=bool(result.get('duplicate')), cid=cid, mid=result['mid'])


def receive(desk, raw, headers, secret):
    """验证签名与固定测试绑定。在同一事务内查重、关联会话及写入工作台。"""
    if not isinstance(secret, bytes) or not secret.strip():
        raise PermissionError('请配置本机测试密钥')
    now = desk.clock()
    # 保留原始字节与 HTTPMessage 的重复头，验签前不解析请求体。
    normalized = yc.normalize(raw, headers, secret, WABA, LINE, OWN, now=int(now))
    payload = json.loads(normalized)
    events = list(wa._events(payload, WABA, LINE))
    if not events:
        return _ignored('进度通知或尚未发出的消息')
    require(len(events) == 1, '本机模拟仅接收单个事件')
    kind, event = events[0]
    if kind not in ('message', 'receipt'):
        return _ignored('历史或未支持的事件')
    if event[1] != PEER:
        raise PermissionError('仅接收指定虚构客户的事件')
    value = payload['entry'][0]['changes'][0]['value']
    with desk.db(True) as c:
        binding = one(c, 'SELECT v FROM options WHERE k=?', _BINDING)
        cid = binding['v'] if binding else ''
        if kind == 'message':
            result = _accept_text(c, now, cid, event, value)
        else:
            result = _accept_receipt(c, now, cid, event, value)
    if result.get('updated') or result.get('duplicate') is False:
        desk.notify()
    return result
