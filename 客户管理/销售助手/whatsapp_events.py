"""从 coexist-lab/whatsapp_events.py 复用事件解析部分。无旧收件库或文件读写入口。"""
import base64
import binascii
from hashlib import sha256
import re

LIMIT = 3 * 1024 * 1024
SOURCE = 'WhatsApp Business Platform'
MEDIA = {'image':'图片', 'video':'视频', 'document':'文件', 'audio':'语音',
         'voice':'语音', 'sticker':'贴纸', 'location':'位置', 'contacts':'名片'}
RECEIPTS = {'sent': '已发送', 'failed': '发送失败', 'delivered': '已送达', 'read': '已读'}
HISTORY_SOURCE = SOURCE + ' · 历史导入'
FILES = frozenset(('image','video','document','audio','voice','sticker'))
HISTORY_RANK = {'pending':0, 'sent':1, 'error':2, 'failed':2, 'delivered':3, 'read':4, 'played':5}

def _object(value):
    if not isinstance(value, dict):
        raise ValueError('推送项格式有误')
    return value


def _items(value):
    if not isinstance(value, list):
        raise ValueError('需要推送数组')
    return map(_object,value)


def _number(value):
    if not isinstance(value,str):
        return ''
    normalized = re.sub(r'[ ()-]', '', value)
    return '+' + normalized.lstrip('+') if re.fullmatch(r'\+?[1-9][0-9]{6,14}', normalized) else ''


def _identity(event):
    mid = event.get('id')
    at = event.get('timestamp')
    if (not isinstance(mid,str) or not mid.strip() or len(mid)>1024 or
            not re.fullmatch('[1-9][0-9]{0,9}', str(at))):
        raise ValueError('消息 ID 或原始秒数缺失')
    # 消息 ID 可能含号码，不将原 ID 带入档案。
    return sha256(mid.encode()).hexdigest(), int(at)


def _content(m, side):
    typ = m.get('type')
    if not isinstance(typ,str):
        raise ValueError('缺少消息类型')
    label = '平台来信' if side=='in' else '平台 App 外发'
    if typ=='text':
        text = _object(m.get('text')).get('body')
    elif typ=='button':
        text = _object(m.get('button')).get('text')
    elif typ=='interactive':
        reply = _object(m.get('interactive'))
        section = reply.get('type')
        if section not in ('list_reply','button_reply'):
            return '', '互动消息待核', '平台互动占位'
        text = _object(reply.get(section)).get('title')
    elif typ in MEDIA:
        media = m.get(typ)
        caption = media.get('caption') if isinstance(media,dict) else None
        if caption is None or (isinstance(caption,str) and not caption.strip()):
            return '', MEDIA[typ]+'待核', '媒体来信' if side=='in' else '平台 App 外发媒体'
        text = caption
        label += MEDIA[typ]+'配文'
    else:
        # 系统提示、编辑、撤回或未知事件只作占位，不假造客户来信或我方回复。
        return '', '其他平台事件待核', '平台事件占位'
    if not isinstance(text,str) or not text.strip() or '\x00' in text:
        raise ValueError('原文无效')
    return text, '', label+'原文待译'


def _asset(m,mid,peer,side,stamp):
    typ=m['type']
    if typ not in FILES:
        return None
    file=_object(m.get(typ,{}))
    ident=file.get('id','')
    checksum=file.get('sha256','')
    mime=file.get('mime_type','')
    caption=file.get('caption') or ''
    if (not isinstance(ident,str) or not re.fullmatch('[A-Za-z0-9._:-]{0,256}',ident)
            or not isinstance(mime,str) or len(mime)>160 or (mime and not mime.isprintable())
            or not isinstance(checksum,str) or not isinstance(caption,str)):
        raise ValueError('媒体标识或类型无效')
    if checksum:
        if re.fullmatch('[a-fA-F0-9]{64}',checksum):
            checksum=checksum.lower()
        else:
            try:
                raw=base64.b64decode(checksum,validate=True)
            except (binascii.Error,ValueError):
                raise ValueError('媒体摘要无效') from None
            if len(raw)!=32:
                raise ValueError('媒体摘要长度无效')
            checksum=raw.hex()
    return mid,peer,side,typ,ident,checksum,mime,caption,stamp


def _history_events(value,own):
    if not own or value.get('statuses'):
        raise ValueError('历史同步需要可验证的业务号码及独立历史字段')
    for chunk in _items(value.get('history',[])):
        if chunk.get('errors'):
            if chunk.get('threads'):
                raise ValueError('历史共享拒绝与记录冲突')
            for error in _items(chunk['errors']):
                if error.get('code')!=2593109:
                    raise ValueError('未知历史共享状态')
                yield 'notice',(2593109,)
            continue
        meta=_object(chunk.get('metadata',{}))
        phase,order,progress=(meta.get(k) for k in ('phase','chunk_order','progress'))
        for number,maximum in ((phase,2),(order,2**31-1),(progress,100)):
            if number is not None and (type(number) is not int or not 0<=number<=maximum):
                raise ValueError('历史分片编号无效')
        for thread in _items(chunk.get('threads')):
            peer=_number(thread.get('id'))
            if not peer or peer==own:
                raise ValueError('历史对话号码不明')
            for m in _items(thread.get('messages')):
                mid,stamp=_identity(m)
                sender=_number(m.get('from'))
                side='out' if sender==own else 'in'
                if sender not in (own,peer) or ('to' in m and _number(m['to'])!=(peer if side=='out' else own)):
                    raise ValueError('历史消息方向与对话冲突')
                status=_object(m.get('history_context',{})).get('status','pending')
                if not isinstance(status,str) or status not in HISTORY_RANK:
                    raise ValueError('未知历史回执状态')
                if m.get('type')=='media_placeholder':
                    text,zh,kind='','历史媒体原件待补','历史媒体待补'
                else:
                    text,zh,kind=_content(m,side)
                yield 'history',(mid,peer,stamp,side,text,zh,kind,status,phase,order,progress,
                                 _asset(m,mid,peer,side,stamp))
    # 官方示例的文件另走 field=history，时间戳可能与媒体占位不同。
    # 在收到可核实的同 ID 线程前，仅暂存文件标识，不凭文件通知假造一条收发。
    for field,side in (('messages','in'),('message_echoes','out')):
        for m in _items(value.get(field,[])):
            mid,stamp=_identity(m)
            peer=_number(m.get('from' if side=='in' else 'to'))
            source=m.get('to' if side=='in' else 'from')
            if (not peer or peer==own or (side=='out' or source is not None) and _number(source)!=own):
                raise ValueError('历史媒体的方向或号码不符')
            _content(m,side)
            asset=_asset(m,mid,peer,side,stamp)
            if not asset or not asset[4]:
                raise ValueError('缺少历史媒体 ID')
            yield 'asset',asset


def _events(payload,waba,business):
    if _object(payload).get('object')!='whatsapp_business_account' or not payload.get('entry'):
        raise ValueError('不是业务账户事件')
    for entry in _items(payload['entry']):
        if entry.get('id')!=waba:
            raise PermissionError('业务账户不匹配')
        for change in _items(entry.get('changes')):
            field = change.get('field')
            if field not in ('messages','smb_message_echoes','history'):
                continue
            value = _object(change.get('value'))
            meta = _object(value.get('metadata'))
            if value.get('messaging_product')!='whatsapp' or meta.get('phone_number_id')!=business:
                raise PermissionError('业务号码不匹配')
            own = _number(meta.get('display_phone_number'))
            if 'display_phone_number' in meta and not own:
                raise ValueError('业务号码格式无效')
            if field=='history':
                yield from _history_events(value,own)
                continue
            if 'history' in value:
                raise ValueError('历史内容不能作为实时通知')
            outgoing = field=='smb_message_echoes'
            if value.get('messages' if outgoing else 'message_echoes'):
                raise ValueError('消息方向与订阅字段冲突')
            for m in _items(value.get('message_echoes' if outgoing else 'messages',[])):
                mid,stamp = _identity(m)
                if 'history_context' in m or m.get('type')=='media_placeholder':
                    raise ValueError('历史内容不能冒充实时消息')
                side = 'out' if outgoing else 'in'
                peer = _number(m.get('to' if outgoing else 'from'))
                source = m.get('from' if outgoing else 'to')
                if (not peer or peer==own or (outgoing and not _number(source))
                        or (own and source is not None and _number(source)!=own)):
                    raise ValueError('无法确定一对一消息方向或号码')
                text,zh,kind = _content(m,side)
                yield 'message',(mid,peer,stamp,side,text,zh,kind,_asset(m,mid,peer,side,stamp))
            for status in _items(value.get('statuses',[])):
                mid,stamp = _identity(status)
                peer = _number(status.get('recipient_id'))
                state = status.get('status')
                if not peer or peer==own:
                    raise ValueError('回执收件号码不明')
                if not isinstance(state,str) or state not in RECEIPTS:
                    raise ValueError('尚不支持该回执状态')
                yield 'receipt',(mid,peer,state,stamp)
