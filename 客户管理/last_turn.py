"""由脱敏档案推断末轮。只补展示字段，不改变负责人、工作状态或联系权限。"""
import re
from datetime import datetime
from zoneinfo import ZoneInfo

_NZ = ZoneInfo('Pacific/Auckland')
_SENT = {'已发送', '已送达', '已读', '已人工回复'}
_PENDING = {'待发', '待发送', '已定时', '待核发送', '定时待发', '发送中', '待处理'}
_BLOCKED = {'人工', '人工接手', '人工优先待核', '暂停', '表内暂停', '明确暂停',
            '停联', '停止跟进', '起点前', '求职', '旧价', '待核发信'}
_AUTO = re.compile(r'自动问候|自动欢迎|自动回复|广告正文')
_RECEIPT = re.compile(r'回执|核查记录|发送核查|草稿|计划|内部|备注|建议回复|拟回复|原文与摘要')
_UNSENT = re.compile(r'^(?:草稿|拟回复|建议回复|未发出|尚未发送|未发送|仅预览|待发送|发送失败)')
_PHONE = re.compile(r'(?:我方|本人方向|同分钟).{0,20}(?:待处理|无法加载|待发送)|先核我方消息|待处理消息')
_UNCLEAR = re.compile(r'未读占位|手机占位|原文不明|无法展开|无法加载|无法显示|手机查看|仅限时|'
                      r'只有限时|限时消息消失|原始消息已消失|待复听|未辨清|不明身份|正文不可见')
_POLITE = re.compile(r'^(?:谢谢(?:您|你)?|多谢|非常感谢|好的[，, ]?我明白了|明白了|'
                     r'谢谢[，, ]?我们考虑一下|收到|好的|ok|thanks?|thank you)[。！! .]*$', re.I)
_AUTO_ACK = re.compile(r'^(?:您好[！!，, ]*)?(?:已|我们已)收到您的?(?:消息|信息)[，,。 ]*'
                       r'(?:我们|我们的|我方)?(?:团队)?(?:将|会)?尽快回复(?:您)?[！!。 .]*(?:（[^）]*同义。?）)?$')


def _at(value):
    """只保留能证实的精度。纯日期不可作为当天零点参加收发排序。"""
    if not isinstance(value, str) or not re.fullmatch(
            r'\d{4}-\d\d-\d\d(?:[T ]\d\d:\d\d(?::\d\d(?:\.\d+)?)?(?:Z|[+-]\d\d:\d\d)?)?', value):
        return ''
    try:
        stamp = datetime.fromisoformat(value.replace('Z', '+00:00'))
        if stamp.tzinfo:
            stamp = stamp.astimezone(_NZ)
        return stamp.isoformat()[:16] if len(value) > 10 else value
    except (ValueError, OverflowError):
        return ''


def _brief(text):
    text = ' '.join((text or '').split())
    return text if len(text) <= 100 else text[:99] + '…'


def _protection(row, acts, last_out):
    if row.get('locked'):
        return str(row['locked'])
    if row.get('category') in ('stop', 'manual'):
        return '人工接手' if row['category'] == 'manual' else '停止跟进'
    for field in ('guard', 'timeState', 'stage'):
        value = row.get(field)
        if value in _BLOCKED or value in _PENDING:
            return value
    # 按真实先后复核。后来的成功发送能取代旧草稿，补查回执不算发送。
    for a in acts:
        state = a.get('state')
        at = _at(a.get('at') or a.get('when'))
        if (state in _PENDING or state == '暂停') and (not at or at >= last_out):
            return '暂停' if state == '暂停' else '我方消息待核发送'
    if _PHONE.search((row.get('next') or '') + ' ' + (row.get('need') or '')):
        return '手机端有待处理消息'
    return ''


def _infer(row):
    """索引只给时间，逐句记录给原话。核查时刻永不充当实际发出时刻。"""
    acts = row.get('acts') or []
    latest = _at(row.get('latest'))
    incoming, outgoing = _at(row.get('lastIn')), _at(row.get('lastOut'))
    # (时间、方向、摘要、回执、来源)。同一分钟只有同一份逐句记录保留顺序。
    events, lines, checks, hints = [], [], [], []
    excluded_out, only_check = set(), set()
    for m in row.get('dialog') or []:
        side, kind = m.get('side'), m.get('kind') or ''
        at, state = _at(m.get('at')), m.get('state') or ''
        if side == 'out' and state in _PENDING:
            checks.append(dict(at=at, state=state))
        if side == 'note' and _RECEIPT.search(kind):
            only_check.add(at)
        if side not in ('in', 'out') or not at:
            continue
        original, zh = m.get('original') or '', m.get('zh') or ''
        if not (original or zh):
            continue
        if _RECEIPT.search(kind) or _AUTO.search(kind) or side == 'out' and (
                state in _PENDING or state in ('草稿', '失败', '发送失败', '未发送')
                or _UNSENT.search(zh or original) or (zh or original).startswith(('自动问候', '广告自动', '自动回复'))):
            if side == 'out':
                excluded_out.add(at)
            continue
        text = _brief(zh or original)
        line = (at, side, text, state, m.get('source') or '')
        # 来信可只有译文。外发的孤立摘要和回执不能覆盖客户原话。
        if side == 'out' and ('摘要' in kind or not original and kind != '语音听译'):
            if at == outgoing and state in _SENT:
                lines.append(line)
            elif state in _SENT:
                hints.append(at)
            continue
        if side == 'in' and '摘要' in kind and not original and at != incoming:
            continue
        lines.append(line)
    events.extend(lines)
    for a in acts:
        stamp = _at(a.get('at') or a.get('when'))
        state = a.get('state') or ''
        text = _brief(a.get('what'))
        if not stamp:
            continue
        sent, received = a.get('sent') is True, a.get('inbound') is True
        if not (sent or received):
            only_check.add(stamp)
            continue
        if sent and (state not in _SENT or _UNSENT.search(text) or
                     text.startswith(('仅自动问候', '仅有自动问候', '草稿未发'))):
            sent = False
            excluded_out.add(stamp)
        if not (sent or received):
            continue
        if not a.get('confirmed'):
            # 登记日期可说明先后范围，精确到分钟的登记时间本身不可展示为收发时间。
            checks.append(dict(at=stamp, state=state, sent=sent, inbound=received, text=text))
            continue
        if sent and received:
            # 同一日志兼记来回，不能理解为两条同一时间的消息。
            if re.search(r'客户(?:又|再)?(?:致谢|追问|回了|随后回复)|已读后(?:客户|对方)回复', text):
                events.append((stamp, 'in', text, '', ''))
            elif not any(m[0] == stamp for m in lines) and not (
                    re.search('昨晚|昨日|昨天', text)
                    or any(t < stamp[11:] for t in re.findall(r'\d\d:\d\d', text))):
                events.append((stamp, 'unknown', text, '', ''))
        if sent:
            events.append((stamp, 'out', text, state, ''))
        elif received:
            events.append((stamp, 'in', text, '', ''))
    if incoming:
        events.append((incoming, 'in', '', '', ''))
    if outgoing and outgoing not in excluded_out:
        events.append((outgoing, 'out', '', row.get('receipt') or '', ''))

    # 仅有登记时间的日志必须含明确收发标志。若无更精确的同向记录，保留日期。
    latest_check = max((a for a in checks if 'text' in a), key=lambda a: a['at'], default=None)
    if latest_check:
        a = latest_check
        side = 'unknown' if a['sent'] and a['inbound'] else 'out' if a['sent'] else 'in'
        known = max((e[0] for e in events), default='')
        if a['at'] > known and a['at'] >= latest:
            if known[:10] == a['at'][:10] and known and len(known) > 10:
                # 同一次核查补写了已知双方的时刻时，登记不再引入一条新消息。
                paired = (side == 'unknown' and known == outgoing and incoming[:10] == known[:10]
                          and incoming < outgoing and incoming[11:] in a['text'] and outgoing[11:] in a['text'])
                if not paired and not any(e[:2] == (known, side) for e in events):
                    events.append((a['at'][:10], 'unknown', a['text'], '', ''))
            else:
                events.append((a['at'][:10], side, a['text'], a['state'], ''))

    when = max((m[0] for m in events), default='')
    sides = {m[1] for m in events if m[0] in (when, when[:10])}
    same = [m for m in lines if m[0] == when and m[4]]
    ordered = (len(when) == 16 and len(sides) > 1
               and {m[1] for m in same} == {'in', 'out'}
               and len({m[4] for m in same}) == 1
               and not any(m[0] == when[:10] for m in events))
    side = same[-1][1] if ordered else next(iter(sides)) if len(sides) == 1 else 'unknown'
    why = ''
    if side == 'unknown':
        why = '同一时段的收发先后不明，核对原会话' if events else '缺少可核实的收发记录'
    elif latest not in excluded_out and latest not in only_check and (
            latest[:10] > when[:10] or len(when) == 16 and latest > when):
        side, why = 'unknown', '较新的互动缺少方向，核对原会话'
    elif side == 'in' and any(h > when or (h == when[:10] or h == when) and not ordered for h in hints):
        why = '另有外发摘要，先核对实际发送顺序'
    elif side == 'in' and len(latest) == 10 and latest == when[:10] and row.get('receipt'):
        why = '同日有回执，缺少实际发出时刻'
    excerpt = next((m[2] for m in reversed(lines) if m[:2] == (when, side) and m[2]), '')
    if not excerpt:
        excerpt = next((m[2] for m in events if m[:2] == (when, side) and m[2]), '')
    if not excerpt and side == 'out' and latest_check and latest_check.get('sent') and (
            when[:10] == latest_check['at'][:10] and when[11:] in latest_check['text']):
        excerpt = latest_check['text']
    # 仅在我方上一条有已读凭据时标明。这个回执不说明我方是否读过客户来信。
    previous = max((m[0] for m in events if m[1] == 'out'), default='')
    read = bool(side == 'in' and len(previous) == 16 and len(when) == 16
                and (previous < when or ordered and previous == when)
                and any(m[:2] == (previous, 'out') and m[3] == '已读' for m in events))
    # 新的实际发送覆盖早先的待发标记，保留原日志的核查上界用于比较。
    sent_until = max([previous] + [a['at'] for a in checks if a.get('sent')])
    protection = _protection(row, acts + checks, sent_until)
    context = ' '.join(row.get(k) or '' for k in ('need', 'next'))
    if protection:
        check, why = 'protected', protection + '，仅供核对，勿重复发送'
    elif why:
        check = 'verify'
    elif side == 'out':
        check, why = 'out', '末条为我方发出，尚无后续来信'
        if len(when) == 10:
            why = '有我方实发记录，具体时刻待核'
    elif _AUTO_ACK.fullmatch(excerpt):
        check, why = 'verify', '对方自动收悉，核对前文待办，勿重复回复'
    elif _UNCLEAR.search(excerpt + ' ' + context) or row.get('category') == 'hold':
        check, why = 'verify', '客户有来信，先核正文、身份或发送状态'
    elif (_POLITE.fullmatch(excerpt) or re.search(r'不因简短致谢|等银行意见|无需追发|节日致谢', context)
          or any(a.get('state') == '无需回复' and _at(a.get('at')) == when for a in acts)):
        check, why = 'verify', '末条为客户消息，核对是否还需答复，勿催发'
    else:
        check, why = 'reply', '客户最后来信，未见后续实发'
        if ordered:
            why = '同分钟逐句记录中客户最后回复'
        if read:
            why += '。已读回执属于我方先前消息'
    if side == 'unknown':
        # 待核条目保留真实互动索引日期与摘要，不把它们当作某一方的原话。
        if latest and latest not in excluded_out and latest not in only_check and latest > when and latest_check is None:
            when = latest
    if not excerpt:
        excerpt = _brief('档案摘要 · ' + row['need']) if row.get('need') else '未留末条原文'
    return dict(lastSide=side, lastAt=when, lastWhy=why, lastProtected=bool(protection),
                lastCheck=check, lastExcerpt=excerpt, lastReadBeforeIn=read)


def annotate(rows):
    """原地标注意向与末轮证据，返回同一批档案方便调用方串接。"""
    for row in rows:
        row.update(_infer(row))
    return rows
