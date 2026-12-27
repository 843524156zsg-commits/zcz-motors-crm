"""校验最近一轮实际检查的逐句记录，不读取 WhatsApp、不改动日志或客户资料。"""
import datetime as dt
import json
import re

import crm

_RECEIPTS = ('已发送', '已送达', '已读')
_PENDING = ('待核', '待复听', '待核发送')
_UNASSIGNED = set()


def _latest():
    # shift.py 允许检查开始后 60 分钟内交班。按实际登记时刻选轮次，
    # 因此晚完成的早一轮不会被误判成旧数据。忽略 PDF 和发送回执文件。
    latest = blocked = bad = None
    result = None
    files = (p for folder in ('同步日志','日志') for p in
             (crm.RUN / folder).glob('????????/????????T????Z.json'))
    for path in sorted(files, key=lambda p:p.stem, reverse=True):
        slot = path.stem
        if not re.fullmatch(r'[0-9]{8}T[0-9]{4}Z', slot) or slot[:8] != path.parent.name:
            continue
        try:
            started = dt.datetime.strptime(slot, '%Y%m%dT%H%MZ').replace(tzinfo=dt.timezone.utc)
        except ValueError:
            continue
        if latest and started + dt.timedelta(minutes=60) < latest[0]:
            break
        try:
            entry = json.loads(path.read_text(encoding='utf-8-sig'))
            if (not isinstance(entry, dict) or entry.get('slot', slot) != slot
                    or not isinstance(entry.get('checked'), str) or len(entry['checked']) < 16
                    or not isinstance(entry.get('events', []), list)):
                raise ValueError('轮次格式不正确')
            stamp = crm.plan.stamp(entry['checked'].replace('Z', '+00:00'))
            archive = path.parent.parent.name == '同步日志'
            if archive != (entry.get('kind') == 'archive-only'):
                raise ValueError('归档类型与目录不符')
            if archive:
                import shift
                entry['events'] = [shift.sync_event(e,stamp) for e in entry.get('events',[])]
        except (OSError, ValueError, OverflowError):
            bad = max(started, bad) if bad else started
            continue
        order = (stamp, slot)
        if entry.get('result') == 'blocked':
            if not blocked or order > blocked:
                blocked = order
            continue
        if not latest or order > latest:
            latest = order
            result = entry
    if latest is None:
        return '', '', True, [], False, blocked
    checked, slot = latest
    partial = bool(result.get('result') != 'ok' or (blocked and blocked > latest)
                   or (bad and bad >= checked))
    return checked.astimezone(crm.NZ).isoformat(timespec='seconds'), slot, partial, result.get('events', []), result.get('kind')=='archive-only', (blocked if blocked and blocked > latest else None)


def _key(event):
    market, tail = event.get('market'), event.get('id')
    code = crm.plan.MARKETS.get(market) if isinstance(market, str) else None
    if not code or not isinstance(tail, str) or not re.fullmatch('[0-9]{4}[A-Z]?', tail):
        return ''
    raw = code + '-' + tail
    return crm.ALIASES.get(raw, raw)


def _line(key, pair):
    if not isinstance(pair, dict) or pair.get('side') not in ('in', 'out'):
        return None
    if not all(isinstance(pair.get(k), str) and pair[k].strip() for k in ('original', 'at')):
        return None
    try:
        at = crm.local_minute(pair['at'])
    except OverflowError:
        return None
    if not at:
        return None
    # 与 crm.events 同样遮盖联系方式。不能按摘要、尾号或译文猜测匹配。
    return key, at, pair['side'], crm.slim(pair['original']).strip()


def describe(rows,*,visible_only=False):
    """返回最近实查与已归档对话的差异，时间统一为奥克兰时间。

    missing 只数有可核原话但没在同一客户档案找到的条目。
    unresolved 单列身份、正文、方向或回执不清的记录，不猜测缺失消息总数。
    """
    checked, slot, partial, events, archive, failed = _latest()
    customers = {r['key']: r for r in rows}
    changed, expected, unmatched = set(), set(), set()
    unresolved = 0
    for event in events:
        if not isinstance(event, dict):
            if not visible_only:unresolved += 1
            continue
        key = event['key'] if archive else _key(event)
        if visible_only and key not in customers:continue
        actual = {way for way, name in (('in', 'incoming'), ('out', 'sent')) if event.get(name) is True}
        if archive and event['observedOut']:
            actual.add('out')
        if actual:
            changed.add(key or (str(event.get('market')), str(event.get('id'))))
        # 不能把未带重号字母的记录塞进同尾号的其他档案。
        ambiguous = (not key or key in _UNASSIGNED or
                     (key not in customers and any(k.startswith(key) for k in customers)))
        pairs = event.get('dialog')
        pairs = pairs if isinstance(pairs, list) else []
        covered, invalid, unspecified = set(), 0, 0
        for pair in pairs:
            line = _line(key, pair)
            side = pair.get('side') if isinstance(pair, dict) else None
            if side in ('in', 'out'):
                covered.add(side)
            else:
                unspecified += 1
            if (ambiguous or not line or pair.get('key') != key or side not in actual
                    or (side == 'out' and pair.get('state') not in _RECEIPTS)
                    or not isinstance(pair.get('zh'), str) or not pair['zh'].strip()):
                invalid += 1
                continue
            expected.add(line)
        # 缺少整侧原话时每个方向只计一次。待复听等记录即使未确认收发也单列。
        gaps = invalid + max(0, len(actual - covered) - unspecified)
        if not gaps and (event.get('state') in _PENDING or (ambiguous and actual)):
            gaps = 1
        unresolved += gaps
        if gaps and not ambiguous:
            unmatched.add(key)
    present = set()
    for key in {line[0] for line in expected}:
        for pair in customers.get(key, {}).get('dialog') or []:
            line = _line(key, pair)
            if line:
                present.add(line)
    missing = expected - present
    unmatched.update(line[0] for line in missing)
    import sales_gate
    mode,_ = sales_gate.read(crm.DB.parent)
    return dict(checked=checked, slot=slot, partial=partial, changes=len(changed),
                **({'salesReply':mode} if mode!='offline' or sales_gate.deployed(crm.DB.parent) else {}),
                expected=len(expected), matched=len(expected)-len(missing), missing=len(missing),
                unresolved=unresolved, unmatchedKeys=sorted(unmatched),
                **({'failedAt':failed[0].astimezone(crm.NZ).isoformat(timespec='seconds')} if failed else {}),
                **({'archiveOnly':True} if archive else {}))
