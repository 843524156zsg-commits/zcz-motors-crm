"""本机 CRM 中文助理队列。仅保存指令与处理结果，绝不直接访问 WhatsApp。

pending                          列出待认领项目及禁止重发的在途项目
diagnostics                      只读查看未完成代回及等待原因，隐藏正文和电话号码
claim ID                         只有成功认领的本轮才可继续
resolve ID                       值班核实原会话并补全先后顺序后，认领从未被领取的近期单次交办
check ID --preview               代回必传 {"foreign":"拟发原话","attachment":"none"}，仅直译本次本人所写内容，可含报价
                                 带价和无价附件均须复看成品并注明 plateCheck 为 masked（整牌已遮）或 absent（无号牌）
check ID --preview --reviewed    单次核对原会话与费用边界，无需追加人工审批
check ID --preview --reviewed --first-ad   同一 JSON 的 proof 含 key、model、source、at、quote
finish ID answered --json        标准输入 {"answer":"中文","foreign":"外语稿"}
finish ID sent --json            标准输入 {"answer":"中文说明","foreign":"实际发文"}
finish ID delivered / read       后续只提高有证据的回执，不重复发送
finish ID uncertain --answer ... 实发不明时冻结，先核对真实聊天
"""
import argparse
from datetime import datetime, timezone
import json
import re
import secrets
import sys
import unicodedata
from contextlib import closing, contextmanager
from decimal import Decimal

import crm
import first_ad
import last_turn

MODES = ('ask', 'draft', 'reply')
RECEIPTS = ('sent', 'delivered', 'read')
FINALS = ('answered', 'needs_info', 'uncertain') + RECEIPTS
CONTEXT = ('need', 'next', 'market', 'language', 'latest', 'lastIn', 'lastOut',
           'receipt', 'category', 'owner', 'guard', 'locked', 'revision', 'ver')
SCHEMA = (
    'CREATE TABLE IF NOT EXISTS aq_jobs (id TEXT PRIMARY KEY NOT NULL, client TEXT NOT NULL, '
    'mode TEXT NOT NULL, payload TEXT NOT NULL)',
    'CREATE INDEX IF NOT EXISTS aq_client ON aq_jobs(client, mode)',
    'CREATE TABLE IF NOT EXISTS aq_nonces (nonce TEXT PRIMARY KEY NOT NULL, '
    'job TEXT NOT NULL REFERENCES aq_jobs(id), request TEXT NOT NULL)',
    'CREATE TABLE IF NOT EXISTS aq_events (seq INTEGER PRIMARY KEY, '
    'job TEXT NOT NULL REFERENCES aq_jobs(id), state TEXT NOT NULL, updated TEXT NOT NULL, '
    'answer TEXT NOT NULL, foreign_text TEXT NOT NULL)',
    'CREATE INDEX IF NOT EXISTS aq_event ON aq_events(job,seq)',
    'CREATE TABLE IF NOT EXISTS aq_checks (job TEXT PRIMARY KEY REFERENCES aq_jobs(id), '
    'checked TEXT NOT NULL, reviewed INTEGER NOT NULL)',
    'CREATE TABLE IF NOT EXISTS aq_previews (job TEXT PRIMARY KEY REFERENCES aq_jobs(id), digest TEXT NOT NULL)',
    'CREATE TABLE IF NOT EXISTS aq_first_ads (client TEXT PRIMARY KEY, model TEXT NOT NULL, '
    'source TEXT NOT NULL, proof TEXT NOT NULL, job TEXT NOT NULL REFERENCES aq_jobs(id), checked TEXT NOT NULL)',
)
SELECT = ('SELECT j.payload,e.state,e.updated,e.answer,e.foreign_text FROM aq_jobs j '
          'JOIN aq_events e ON e.seq=(SELECT MAX(seq) FROM aq_events WHERE job=j.id) ')


def _dump(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(',', ':'))


def _now():
    return crm.now().isoformat(timespec='seconds')


@contextmanager
def _writer():
    with closing(crm.connect()) as conn, conn:
        conn.execute('PRAGMA foreign_keys=ON')
        conn.execute('BEGIN IMMEDIATE')
        crm.daily_backup(crm.now().date().isoformat())
        for statement in SCHEMA:
            conn.execute(statement)
        yield conn


LITERAL = ('Frank、Henry、Derek 同权。点击代我回复仅授权当前客户这一条。按本人输入的中文原意直译为客户实际使用的语言，'
           '保留数字、币种、否定、条件和提问语气。本人明确写出的报价、运费或折扣一并直译，无需另做表或再次批准。'
           '不得代拟金额、补用旧价、改写润色或补充开场、追问、承诺和 AI 介绍。原意不明先退回经办人。')

# 准确保留金额和单位，允许不同语言采用空格或逗号分组、阿拉伯数字和本地化小数点。
_CURRENCY = {
    'USD': r'US\s*\$|\$|美[元金刀]|USD|доллар\w*|долл\.|долар\w*|долл\b|دالر|دلار|ډالر|ам\.?\s*доллар\w*|dollars?',
    'CNY': r'人民币|[¥￥]|CNY|RMB|юан\w*|yuan|یوان|(?<=[\d万千百十 ])元(?!年)',
    'MNT': r'MNT|₮|蒙[图币]|图格里克|төгрөг\w*|тугрик\w*|tugrik\w*',
    'TJS': r'TJS|索莫尼|сомон[ӣи]\w*|somoni',
    'AFN': r'AFN|؋|阿富汗尼|афгани|افغانی|افغانۍ|afghanis?',
    'EUR': r'EUR|€|欧元|евро|euros?',
    'NZD': r'NZ\$|NZD|纽[币元]|新西兰元',
}
_UNIT = re.compile('|'.join('(?P<'+code+'>'+pat+')' for code,pat in _CURRENCY.items()),re.I)
_NEG = re.compile(
    r'不(?!错|少)|没[有法]|无(?:法|需|货|现车|库存|此|该)|未(?:含|包|计|确认|核|到|发|收)|不能|没有|另(?:付|计|收|算)|除外|自行(?:承担|支付)|'
    r"\b(?:not|no|without|never|cannot|exclud\w*|extra|separate\w*|не|нет|без|нельзя|кроме|отдельно|"
    r"исключая|нест\w*|наме\w*|надор\w*|бе|ҷудо\w*|алоҳида|үгүй|биш|тусдаа|алга)\b|n['’]t\b|"
    r'гүй\b|نیست|ندار|نمی|شامل نه|\bنه\b|نشته|جداگانه|پرته',re.I)
_FEES = {
    '运费':re.compile(r'运费|运输费|含运|运价|freight|shipping|delivery|transport|доставк|перевозк|ҳамлу нақл|расондан|таҳвил|тээвр|тээвэр|хүргэлт|کرایه|حمل|لېږد',re.I),
    '清关':re.compile(r'清关|关税|customs|тамож|гумрук|гаал|گمرک|ګمرک',re.I),
}
_GROUP = re.compile(r'(?<!\d)\d{1,3}(?:[,٬ ]\d{3})+(?!\d)')
_NUMBER = re.compile(r'(\d+(?:[.,٫]\d+)?)(?:\s*(百万|万|千(?!米|瓦|克)|сая|мянга|млн|тыс\.?|million|thousand))?',re.I)
_SCALE = {'千':1000,'万':10000,'百万':1000000,'сая':1000000,'мянга':1000,'млн':1000000,
          'тыс':1000,'thousand':1000,'million':1000000}

def _normalized(text):
    # “440，14 座”的停顿不是小数点。保留带三位数字的千分组写法。
    text = re.sub(r'，(?!\d{3}(?!\d))','、',text)
    text = unicodedata.normalize('NFKC',text)
    return ''.join(str(unicodedata.decimal(c)) if c.isdecimal() else c
                   for c in text if c not in '\u200b\u200c\u200d\u200e\u200f\ufeff')

_ZH_DIGIT = '〇零一二两三四五六七八九'
_ZH_SMALL = rf'(?:[一二两三四五六七八九]?十[{_ZH_DIGIT}]?|[零〇]?[{_ZH_DIGIT}])'
_CLOCK = re.compile(
    rf'(?<![0-9{_ZH_DIGIT}十百千万.])(?:(?P<period>凌晨|清晨|早晨|早上|上午|中午|下午|傍晚|晚上|夜里|午夜)\s*)?'
    rf'(?P<hour>\d{{1,2}}|{_ZH_SMALL})\s*'
    rf'(?:(?:点钟?|时)(?P<zhmin>半|一刻|三刻|整|(?:\d{{1,2}}|{_ZH_SMALL})(?:分(?!钟)|(?=$|[\s，、,。?!？！见到]|方便|开始)))?'
    r'|:(?P<minute>\d\d)(?!\d)(?:\s*(?P<suffix>[ap]\.?\s*m\.?)(?![a-z]))?'
    r'|(?P<ampm>[ap]\.?\s*m\.?)(?![a-z]))', re.I)
_QUANTITY = re.compile(
    rf'(?:\d+(?:[.,٫]\d+)?|{_ZH_SMALL})\s*(?:'
    r'(?P<cars>辆|台(?!币)|(?:vehicles?|units?|cars?|trucks?|vans?)\b)|'
    r'(?P<seats>座|(?:seats?|seaters?)\b)|'
    r'(?P<hours>小时|(?:hours?|hrs?|час(?:а|ов)?)\b)|(?P<minutes>分钟|(?:minutes?|mins?|минут[аы]?)\b)|'
    r'(?P<days>天|(?:days?|дня|дней|день)\b)|'
    r'(?P<km>公里|千米|(?:km|км|kilomet(?:er|re)s?)\b)|(?P<miles>英里|miles?\b)|'
    r'(?P<energy>千瓦时|(?:kwh|квт[·⋅]?ч)\b)|(?P<power>千瓦|(?:kw|квт)\b)|'
    r'(?P<tonnes>吨|(?:tons?|tonnes?|тонн[аы]?)\b)|(?P<kg>千克|公斤|(?:kg|кг|kilograms?)\b))',re.I)
_DAY = re.compile(r'(?P<after>后天|\b(?:the )?day after tomorrow\b)|(?P<tomorrow>明天|明日|\btomorrow\b|\bзавтра\b|\bмаргааш\b|\bпагоҳ\b)|'
                  r'(?P<today>今天|今日|\btoday\b|\bсегодня\b|\bөнөөдөр\b|\bимрӯз\b)',re.I)


def _small_number(s):
    if s.isdecimal():
        return int(s)
    s=s.replace('〇','零').replace('两','二')
    digits='零一二三四五六七八九'
    if '十' in s:
        a,b=s.split('十')
        return digits.index(a or '一')*10+digits.index(b or '零')
    return digits.index(s[-1])


def _clock_value(match):
    h=_small_number(match['hour'])
    m=match['zhmin'] or match['minute'] or '0'
    minute={'半':30,'一刻':15,'三刻':45,'整':0}.get(m)
    if minute is None:
        minute=_small_number(m.rstrip('分'))
    period=match['period']
    suffix=match['suffix'] or match['ampm']
    if h>23 or minute>59 or suffix and (period or h<1 or h>12):
        return ('invalid time',match[0])
    if suffix:
        h=h%12+12*(suffix[0].lower()=='p')
    elif (period in ('下午','傍晚','晚上','夜里') and 1<=h<=11 or
          period=='中午' and 1<=h<=2):
        h+=12
    elif period in ('午夜','凌晨','晚上','夜里') and h==12:
        h=0
    return ('time',h,minute)


def _plain_numbers(text):
    text = _GROUP.sub(lambda m:re.sub(r'[,٬ ]','',m[0]),text)
    # 只在紧邻明确单位时转写小整数，避免把“五菱”等车型名称误作数量。
    text = re.sub(rf'(?<![\d{_ZH_DIGIT}十百千万点])({_ZH_SMALL})(?=\s*(?:[万千]?(?:美[元金]|元|人民币|蒙图|索莫尼|阿富汗尼)|辆|台(?!币)|座|吨|小时|分钟|公里|千瓦|千克|公斤))',
                  lambda m:' '+str(_small_number(m[1])),text)
    return [Decimal(m[1].replace(',','.').replace('٫','.')) * _SCALE.get((m[2] or '').lower().rstrip('.'),1)
            for m in _NUMBER.finditer(text)]


def _numbers(text):
    # 单独比较时间和普通数字，避免“下午三点”被替换成金额 15，或把上午与下午混为一谈。
    result=[]
    start=0
    for match in _CLOCK.finditer(text):
        if match[0].strip()=='一点' and match.start() and text[match.start()-1] in '少多慢快便宜好贵低高小大晚早有差等做送':
            continue
        result.extend(_plain_numbers(text[start:match.start()]))
        result.append(_clock_value(match))
        start=match.end()
    result.extend(_plain_numbers(text[start:]))
    return result

def _currencies(text):
    units=[]
    for m in _UNIT.finditer(text):
        # “人民币 100 元”以及“US$ 100 USD”只标识同一币种。
        if not units or units[-1]!=m.lastgroup:
            units.append(m.lastgroup)
    return units

def _fee_polarity(text,fee):
    # 仅当分句中恰有一种费用时判断，避免在并列结构中猜测否定范围。
    result=set()
    for clause in re.split(r'[,，、;；。!?？؟،\n]',text):
        if fee.search(clause) and sum(bool(p.search(clause)) for p in _FEES.values())==1:
            if _NEG.search(clause):
                result.add(False)
            elif re.search(r'含|包括|inclu|вход|включ|дохил|багт|орсон|شامل',clause,re.I):
                result.add(True)
    return result

def _translation_issue(source, target):
    # 机器只核可明确比较的差异。值班仍须逐句核实原意、语种和范围。
    source,target=map(_normalized,(source,target))
    if _numbers(source)!=_numbers(target):
        return '数字与中文原话不一致。请按原文顺序核对金额、车型、数量、时间与单位。'
    for pattern,label in ((_QUANTITY,'数量单位'),(_DAY,'日期')):
        # 只比较两边都能辨明的单位或相对日期，不猜未覆盖语种。
        a,b=([m.lastgroup for m in pattern.finditer(s)] for s in (source,target))
        if a and b and len(a)==len(b) and a!=b:
            return label+'与中文原话不一致。请核对后再提交。'
    if _currencies(source)!=_currencies(target):
        return '币种与中文原话不一致。请勿自行换币、增加或省略币种。'
    if (re.search(r'价格|报价|售价|\bprice\b|цена|нарх|үнэ|قیمت|بیه',target,re.I)
            and not _currencies(source) and not _PRICE.search(source)
            and not re.search(r'价|金额|总计|折扣|优惠|多少钱',source)):
        return '译文加入了本人原话没有的报价内容。'
    if source.count('%')!=target.replace('٪','%').count('%'):
        return '百分比与中文原话不一致。'
    if bool(_NEG.search(source))!=bool(_NEG.search(target)):
        return '否定或费用包含关系与中文原话不一致。'
    for label,fee in _FEES.items():
        before,after=_fee_polarity(source,fee),_fee_polarity(target,fee)
        if before and after and before!=after:
            return label+'的包含关系和原话不符。'
    if not re.search(r'AI|人工智能|助手|机器人',source,re.I) and re.search(
            r'\bAI\b|ИИ[- ]?(?:ассистент|помощник)|хиймэл оюун|هوش مصنوعی|искусственн\w* интеллект|人工智能',target,re.I):
        return '译文加入了原话没有的助手介绍，请删除。'
    asked = len(re.findall(r'[?？؟]+',source))
    questions = len(re.findall(r'[?？؟]+',target))
    if questions > asked and (asked or questions>1 or not re.search(
            r'[吗呢么嘛几哪谁何怎啥]|是否|能否|可否|有无|问|多少|可不可以|要不要|有没有|能不能|行不行|帮我看看|请给他回一句',source)):
        return '译文多了问题，请只翻译原话。'
    if asked > questions:
        return '原话是问句，请保留提问语气。'
    return ''

def _item(row):
    # 旧任务的 model 可能是后续意向。读取时按完整客户代号核准，保留库中原始记录。
    item = dict(json.loads(row[0]), state=row[1], updated=row[2], answer=row[3], foreign=row[4])
    item.pop('_direct',None)
    item.pop('_binding', None)
    item.pop('_dialog', None)
    item.pop('_channel',None)
    item.pop('_attachments',None)
    if item.get('mode')=='reply':item['translationRule']=LITERAL
    item.update(first_ad.assistant_scope(item['key']))
    return item


def _read(conn, job):
    if not isinstance(job, str) or not re.fullmatch(r'aq_[0-9a-f]{20}', job):
        raise ValueError('请核对任务编号')
    row = conn.execute(SELECT+'WHERE j.id=?', (job,)).fetchone()
    if row is None:
        raise ValueError('找不到该任务，请刷新')
    return _item(row)


def _event(conn, item, state, answer='', foreign=''):
    # 事件只追加。事务中的最新事件是该任务当前状态。
    at = _now()
    conn.execute('INSERT INTO aq_events(job,state,updated,answer,foreign_text) VALUES(?,?,?,?,?)',
                 (item['id'], state, at, answer, foreign))
    return dict(item, state=state, updated=at, answer=answer, foreign=foreign)


def agenda():
    if not crm.DB.exists():
        return {'items': []}
    with closing(crm.readonly()) as conn:
        if not conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='aq_jobs'").fetchone():
            return {'items': []}
        return {'items': [_item(row) for row in conn.execute(SELECT+'ORDER BY j.rowid')]}


def pending():
    items = agenda()['items']
    return {'items': [j for j in items if j['state'] == 'queued'],
            'blocked': [j for j in items if j['state'] in ('claimed', 'uncertain')]}


_DIAGNOSTIC_HINTS = {
    'unclaimed': '尚未认领，未确认发送。',
    'waiting_60s': '排队已满一分钟。请核对值班处理进度，勿重复交办。',
    'claimed': '已有值班认领，尚未登记结果。联系原处理人核对，不抢单、不重发。',
    'uncertain': '发送待核。先核对原会话及实际回执，禁止重发。',
    'time_unknown': '提交时间缺失或异常，无法确认等待时长。',
    'unavailable': '本机资料读取不完整，本轮无法核实。',
    'missing_customer': '未找到唯一对应的完整客户档案。',
    'lookup_only': '仅可查阅的历史档案，不能代回。',
    'number_unverified': '完整号码尚未唯一绑定，需核实原会话。',
    'binding_changed': '号码绑定或首询凭据已变动，须重新核对。',
    'dialog_changed': '交办后双方对话有变化。核对新收发和是否已发，不能直接沿用旧任务。',
    'record_changed': '客户档案版本已变化，需刷新核对。',
    'missing_first_ad': '缺少已核实的首询证据。查原广告或首条询盘并补录，不以当前意向替代。',
    'protected': '联系限制或末轮收发状态待核，暂不能代回。',
    'scope_changed': '客户、车型或交车地点与当前交办范围不符，需核对。',
    'media_review': '含附件。需核对实发副本、遮牌和配文，诊断不读取暂存原件。',
    'review_chat': '尚需值班核实原会话及发送前条件，诊断不构成发送许可。',
}


def _queued_reasons(job, row, rows):
    """仅比较原任务和当前快照，不认领、不核销，也不读取可写附件库。"""
    import handoff
    if row is None:
        return ['missing_customer']
    result = []
    if handoff.lookup_enabled() and handoff.lookup_allowed(row) and not (
            row.get('directOnly') or handoff.qualified_at(row)):
        result.append('lookup_only')
    if not row.get('phone') or row.get('waLinked') is not True:
        result.append('number_unverified')
    ad = {k:row[k] for k in ('firstAdModel','firstAdVerified','firstAdSource')}
    if job.get('_binding') != _binding(row, job['id'], ad):
        result.append('binding_changed')
    if '_dialog' in job and job['_dialog'] != _dialog_revision(row):
        result.append('dialog_changed')
    if not _same_record(row,job,job):
        result.append('record_changed')
    if not ad['firstAdVerified']:
        result.append('missing_first_ad')
    try:
        _reply_guard(row, job.get('reviewOnce') is True)
    except ValueError:
        result.append('protected')
    try:
        _scope(row, job, rows, ad)
    except ValueError:
        result.append('scope_changed')
    if job.get('mediaIds'):
        result.append('media_review')
    return result or ['review_chat']


def diagnostics():
    """仅排队中的代回及在途风险。所有输出字段均手工选择，绝不返回原文或底层异常。"""
    result = {'ok':True,'items':[],'blocked':[]}
    if not crm.DB.exists():
        return result
    try:
        import mobile_actions
        with closing(crm.readonly()) as conn:
            conn.execute('PRAGMA query_only=ON')
            conn.execute('BEGIN')
            if not conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='aq_jobs'").fetchone():
                return result
            entries = conn.execute("""
                SELECT j.id,j.client,j.payload,e.state FROM aq_jobs j
                JOIN aq_events e ON e.seq=(SELECT MAX(seq) FROM aq_events WHERE job=j.id)
                WHERE j.mode='reply' AND e.state IN ('queued','claimed','uncertain')
                ORDER BY j.rowid""").fetchall()
            rows = None
            if any(e[3]=='queued' for e in entries):
                try:
                    # full_snapshot 会更新单客档案。这里与认领时一样只读投影当前对话。
                    queued_keys = {e[1] for e in entries if e[3]=='queued'}
                    rows = mobile_actions._rows(crm.snapshot(con=conn,receipt_keys=queued_keys))
                except Exception:
                    result['ok'] = False
            now = crm.now().astimezone(timezone.utc)
            for uid,key,raw,state in entries:
                if not re.fullmatch(r'aq_[0-9a-f]{20}',uid) or not re.fullmatch(crm.KEY_RE,key):
                    raise ValueError
                job = json.loads(raw)
                if (job.get('id'),job.get('key'),job.get('mode')) != (uid,key,'reply'):
                    raise ValueError
                age = None
                try:
                    created = datetime.fromisoformat(job['created'].replace('Z','+00:00'))
                    if created.tzinfo and created <= now:
                        age = int((now-created.astimezone(timezone.utc)).total_seconds())
                except (AttributeError,ValueError,OverflowError,KeyError):
                    pass
                overdue = state=='queued' and age is not None and age>=60
                codes = ['unclaimed' if state=='queued' else state]
                if age is None:
                    codes.append('time_unknown')
                if overdue:
                    codes.append('waiting_60s')
                if state=='queued':
                    if rows is None:
                        codes.append('unavailable')
                    else:
                        matches = [r for r in rows if r['key']==key]
                        codes.extend(_queued_reasons(job, matches[0] if len(matches)==1 else None,rows))
                result['items' if state=='queued' else 'blocked'].append(dict(
                    id=uid, key=key, state=state, ageSeconds=age, overdue=overdue,
                    codes=codes, hints=[_DIAGNOSTIC_HINTS[c] for c in codes]))
    except Exception:
        return {'ok':False,'items':[],'blocked':[],'error':'无法完整读取代回队列，本轮未核实。'}
    return result


def _client(rows, key):
    row = next((r for r in rows if r['key'] == key), None)
    if not row:
        raise ValueError('客户档案已变动，请刷新核对')
    return row


_REVIEWABLE = {'待核', '暂停', '表内暂停', '等资料'}
_MISSING_ORDER = '需核实本客的完整号码和最近实际收发，暂时不能代回。'
_HARD = re.compile(
    r'停联|停止跟进|人工接手|明确暂停|已完成|已拒绝|明确拒绝|客户拒绝|拒绝联系|拒收|勿扰|勿联系|不再联系|'
    r'不主动联系|不联系|等客户主动恢复|暂缓购车|解除暂停再|重号待核|身份不明|身份待核|'
    r'暂不认作有效询盘|手机占位|正文未同步|未读占位|待手机展开|待复听|核我方发送|'
    r'先核手机|待处理消息|未加载|无法加载|无法展开|正文不可见|手机查看|无可读正文|'
    r'待核发送|发送(?:结果|状态)?不明|是否(?:已)?发出待核|实发不明|发出存疑|已定时待发|'
    r'(?:未确认|不确定|不清楚|待确认|待核)(?:是否|有没(?:有)?)(?:已(?:经)?)?(?:发出|发送|实发)|'
    r'(?:是否|有没(?:有)?)(?:已(?:经)?)?(?:发出(?:去)?|发送|实发)(?:尚未确认|未确认|不明|待核|待确认)')


def _reply_guard(row, once):
    """单次人工交办与自动复联分开。成功入队不代表可以跳过原会话复核。"""
    guard = row.get('guard') or ''
    category = row.get('category')
    last_out = row.get('lastOut') or ''
    soft = (category == 'hold' or any(row.get(k) in _REVIEWABLE for k in ('guard', 'stage', 'timeState'))
            or any(a.get('state') == '暂停' and (not a.get('at') or a['at'] >= last_out)
                   for a in row.get('acts', [])))
    detail = ' '.join(row.get(k) or '' for k in ('stage', 'kind', 'need', 'next', 'receipt'))
    # 先剔除可人工复核的暂停标记，再独立检查待发及硬保护，避免被暂停遮盖。
    probe = dict(row)
    for name in ('guard', 'timeState', 'stage'):
        if probe.get(name) in _REVIEWABLE:
            probe[name] = ''
    acts = [a for a in row.get('acts', []) if a.get('state') != '暂停']
    acts.extend(m for m in row.get('dialog', []) if m.get('side') == 'out' and m.get('state') in last_turn._PENDING)
    hard = last_turn._protection(probe, acts, last_out)
    if (category not in ('reply', 'progress', 'waiting', 'supply', 'hold') or row.get('locked') or hard
            or row.get('receipt') in (last_turn._PENDING | {'实发不明','发送不明','发送结果不明'})
            or any(row.get(k) in ('拒绝', '拒绝跟进', '勿跟进', '待核发送', '人工处理') for k in ('kind','stage'))
            or (guard and guard not in _REVIEWABLE) or _HARD.search(detail)
            or (row.get('phone') and not row.get('waLinked'))):
        raise ValueError('客户受保护、已完成或消息身份待核。可以提问或拟稿，不能代回。')
    if soft and not once:
        raise ValueError('本客已暂停或待核。未取得本次单独授权，不能代回。')
    if once:
        inbound = row.get('lastIn') or ''
        unanswered = (len(inbound) == 16 and last_turn._at(inbound) == inbound and inbound > last_out
                      and row.get('lastSide', 'in') == 'in'
                      and inbound >= (row.get('latest') or '') and not row.get('pendingReceipt'))
        # 只有已唯一绑定且有业务互动的档案可以交办补充。已发送未送达
        # 与待发、定时、发送中不同。后者仍由上面的硬限制拦截。
        recent = max(inbound, last_out, row.get('latest') or '')
        # 有些旧档只在逐句记录里能确定最后方向。软暂停会把最后方向
        # 标为 unknown，此时只接受与实收时间匹配、没有后续实发的来信。
        direction = row.get('lastSide')
        held_inbound = (row.get('lastCheck') == 'protected' and inbound > last_out
                        and row.get('lastAt') == inbound)
        # 后补的回执摘要有时会让最后方向变为 unknown。已发送单勾是待送达，
        # 并非不知道有没有发送。允许本人交办另一条，值班必须临发核原聊天。
        review_direction = (direction == 'unknown' and row.get('lastCheck') == 'verify'
                            and guard in ('', '待核', '等资料') and not row.get('lastProtected')
                            and (not row.get('pendingReceipt') or row.get('receipt') == '已发送'))
        ordered = (len(recent) == 16 and last_turn._at(recent) == recent
                   and (direction in (None, 'in', 'out') or held_inbound)
                   and bool(inbound or last_out or row.get('lastAt'))
                   and not (inbound and last_out and inbound == last_out and not direction))
        # 归档缺少精确时分时，仅接受已唯一绑定的本人单次委托。check --reviewed
        # 要求值班先在真实会话确认最新内容，绝不把历史缺口变成自动联系许可。
        supplemental = row.get('waLinked') is True and bool(row.get('phone')) and (ordered or review_direction)
        if not soft or not (unanswered or supplemental):
            raise ValueError(_MISSING_ORDER)


_CITY = {'喀布尔': re.compile(r'(?:喀|卡)布尔|kabul|[کك]ابل', re.I),
         '赫拉特': re.compile(r'赫拉特|herat|هرات', re.I)}
_PRICE = re.compile(r'报价|总价|价格|价钱|单价|含运|运费|货价|费用|清关费|售价|到手价|价位|报给|quote|price|قیمت|نرخ', re.I)
_AMOUNT = re.compile(r'\$|美[元金]|USD|دالر|دلار|\d\s*(?:万|[kw](?![a-z]))|\d{1,3}[,٬ ]\d{3}|\d{5,}', re.I)
_OTHER_MODEL = (
    r'豪沃|howo', r'中兴\s*1949|zx\s*(?:auto\s*)?1949', r'中兴\s*1986|zx\s*(?:auto\s*)?1986',
    r'福顺|e[- ]?fushun', r'扬光|yangguang', r'极氪\s*9x|zeekr\s*9x', r'坦克\s*400|tank\s*400',
    r'江淮|jac\s*t9', r'rav\s*4|荣放', r'雷克萨斯|lexus', r'凯美瑞|camry')


def _cities(text):
    clean = re.sub(r'[\u064b-\u065f\u200b-\u200f]', '', text)
    return {name for name, pattern in _CITY.items() if pattern.search(clean)}


def _destination(row, text):
    """取最近有地点的客户来信。没有逐句正文时以本客最新需求为准。"""
    stated = _cities(text)
    if not stated or not (_PRICE.search(text) or _AMOUNT.search(text)):
        return
    if (not _AMOUNT.search(text)
            and re.search(r'确认|核实|问问|请问|还是|是否|吗[？?]?$', text)
            and not re.search(r'报价给|给他报|告诉他|就报|按.+报', text)):
        return
    messages = list(row.get('dialog', []))
    for event in row.get('acts', []):
        messages.extend(event.get('dialog', []))
    by_time = {}
    for msg in messages:
        if msg.get('side') == 'in' and msg.get('at'):
            locations = _cities((msg.get('original') or '')+' '+(msg.get('zh') or ''))
            if locations:
                by_time.setdefault(msg['at'], set()).update(locations)
    expected = _cities(row.get('original') or '') or _cities(row.get('need') or '')
    if not expected:
        for event in row.get('acts', []):
            if (event.get('confirmed') and event.get('inbound') and not event.get('sent')
                    and event.get('at') == row.get('lastIn')):
                expected.update(_cities(event.get('what') or ''))
    if by_time and (not expected or max(by_time) >= (row.get('lastIn') or '')):
        expected = by_time[max(by_time)]
    if len(expected) != 1 or stated == expected:
        return
    if len(stated) == 2 and (re.search(r'另核|另计|分别|不适用|不含到|仅限|只适用|单独核|不同价格|不能套用', text)
                             or sum(bool(_cities(s) and _AMOUNT.search(s))
                                    for s in re.split(r'[，。；;\n]', text)) >= 2):
        return
    raise ValueError('客户最近询问的是'+next(iter(expected))+'。报价地点不一致，请核实目的地或分别说明两地费用。')


def _scope(row, req, rows, ad=None):
    """交办文本仅供本客使用。前端提示不能代替服务端校验。"""
    text = unicodedata.normalize('NFKC', req['text'])
    others = {r['key'] for r in rows} - {req['key']}
    tails = {k.split('-')[1] for k in others}
    own = req['key'].split('-')[1]
    if (re.search(r'群发|批量发|发给(?:所有|全部|其他|其它|另一位)|(?:所有|全部|其它|其他|别的|另一位)的?(?:买家|客户|客人)|给大家发|广播发送', text)
            or any(k.upper() in others for k in re.findall(r'(?<!\d)(\d{1,4}-\d{4}[A-Za-z]?)(?![A-Za-z\d])', text))
            or any(t.upper() in tails and t.upper() not in (own, own[:4])
                   for t in re.findall(r'(?:发给|转给|回复|尾号|客户|客人)\s*:?\s*(\d{4}[A-Za-z]?)(?![\dA-Za-z])', text))):
        raise ValueError('只处理当前客户，请在对应客户档案逐位交办。')
    if req['mode'] == 'ask':
        return
    action = re.sub(r'(?:不|别|禁止|无需|不要|不用)(?:再|去)?(?:换推|改推|另推|推销|推荐)', '', text)
    if re.search(r'换推|改推|另推|顺便(?:推|介绍)|再推荐|(?:推荐|推销|介绍|发给他).{0,10}(?:其他|别的|无关|其他款|别款|另一款|另一辆)', action):
        raise ValueError('只围绕本客首次广告车型交办，不能换推其他车型。')
    ad = ad or first_ad.fields(row['key'])
    if ad['firstAdVerified']:
        for sentence in re.split(r'[，。；;\n]', action):
            if not re.search(r'推荐|推销|介绍|报价|报给|给他报|给他推|换成|发给他|给他发', sentence):
                continue
            if re.search(r'不(?:要|能|可|给|报)|没有|暂不|未确认|无法|别推', sentence):
                continue
            if any(re.search(model, sentence, re.I) and not re.search(model, ad['firstAdModel'], re.I)
                   for model in _OTHER_MODEL):
                raise ValueError('指令中的车型与本客首次广告车型不一致，请先核对。')
    if req['mode'] == 'reply':
        _destination(row, text)


def _binding(row, job, ad=None):
    # 任务不复制电话，校验标记也不传给界面。首询与手机号均独立于跟进手记版本。
    return crm.signature([job, row['key'], row.get('phone', ''), row.get('waLinked', False),
                          ad or first_ad.fields(row['key'])])


def _dialog_revision(row):
    # 收发正文或顺序发生变化须复核。内部手记和同一条消息的回执升级不算新对话。
    return crm.signature([[m.get(k, '') for k in ('at', 'side', 'kind', 'original', 'zh')]
                          for m in row.get('dialog', []) if m.get('side') in ('in', 'out')])


def _same_record(row, req, saved=None):
    if row['ver'] != req.get('ver',row['ver']):
        return False
    if row['revision'] == req['revision']:
        return True
    # 新提交、旧任务恢复和无原文校验的历史任务不作例外。只允许同一条实发的回执升级。
    if not saved or req.get('mode')!='reply' or not row.get('phone') or not row.get('waLinked'):
        return False
    old=req.get('receipt')
    if (not req.get('lastOut') or not req.get('revision')
            or row.get('_receiptRevisions',{}).get(old)!=req['revision']
            or (old,row.get('receipt')) not in (('已发送','已送达'),('已发送','已读'),('已送达','已读'))
            or any(row.get(k)!=req.get(k) for k in ('key','ver','latest','lastIn','lastOut','guard','locked','owner','category'))
            or any(saved.get(k)!=req.get(k) for k in ('id','key','mode','revision','ver'))
            or not saved.get('_binding') or saved.get('_dialog')!=_dialog_revision(row)):
        return False
    at=req['lastOut']
    sent=[m for m in row.get('dialog',[]) if m.get('side')=='out' and m.get('at')==at]
    if len(sent)!=1 or not sent[0].get('original') or sent[0].get('state') not in crm.RECEIPT.values():
        return False
    # 归档会合并同分钟的摘要和重复原话。回到原始活动逐条核对，不能把第二次实发当作回执。
    raw=[]
    for act in row.get('acts',[]):
        outgoing=[m for m in act.get('dialog',[]) if m.get('side')=='out' and m.get('at')==at]
        if act.get('sent') or act.get('observedOut'):
            if not outgoing and act.get('when',act.get('at'))==at:
                return False
            raw.extend(outgoing)
        elif outgoing:
            return False
    return (len(raw)==1 and raw[0].get('state') in crm.RECEIPT.values()
            and raw[0].get('original')==sent[0]['original'])


def _verify(row, req, rows=(), *, saved=None):
    if req['mode'] == 'reply':
        # 列表、手机接收、认领及发前复查均按同一套逐句记录判定。
        # 不在缺少归档对话的精简快照上作出不同决定。
        if rows and 'dialog' not in row:
            import mobile_actions
            expanded = mobile_actions._rows({'rows':[dict(r) for r in rows]}, only=row['key'])
            row = _client(expanded, row['key'])
        _reply_guard(row, req.get('reviewOnce') is True)
    if not _same_record(row,req,saved):
        raise ValueError('客户有新记录，请刷新并核对最近消息后再交办。')
    _scope(row, req, rows)
    return row


def _text(value, limit=4000):
    if (not isinstance(value, str) or '\x00' in value or len(value) > limit or
            re.search(r'[\ud800-\udfff]', value)):
        raise ValueError('请核对文字格式，最多 %d 字' % limit)
    return value.strip()


def _cancel(body):
    if set(body) != {'op', 'id', 'key'}:
        raise ValueError('请核对取消内容')
    with _writer() as conn:
        item = _read(conn, body['id'])
        if item['key'] != body['key']:
            raise ValueError('任务与客户不符')
        if item['state'] == 'cancelled':
            return {'ok': True, 'item': item, 'duplicate': True}
        if item['state'] not in ('queued', 'needs_info'):
            raise ValueError('已认领或已处理，无法直接撤销。请先核对最新情况。')
        return {'ok': True, 'item': _event(conn, item, 'cancelled', item['answer'], item['foreign'])}


def submit(body, *, mobile_revision=None):
    if not isinstance(body, dict):
        raise ValueError('请核对交办内容')
    if body.get('op') == 'cancel':
        return _cancel(body)
    fields = {'key', 'text', 'mode', 'nonce', 'revision'}
    if (set(body)-{'mediaIds'} not in (fields, fields | {'ver'}, fields | {'ver','reviewOnce'})
            or not isinstance(body['key'], str)
            or not re.fullmatch(crm.KEY_RE, body['key']) or body['mode'] not in MODES
            or not isinstance(body['nonce'], str) or not re.fullmatch(r'[A-Za-z0-9_.:-]{1,128}', body['nonce'])
            or not isinstance(body['revision'], str) or not re.fullmatch('[a-f0-9]{18}', body['revision'])
            or ('ver' in body and type(body['ver']) is not int)
            or ('reviewOnce' in body and (body['mode'] != 'reply' or body['reviewOnce'] is not True))):
        raise ValueError('请核对客户编号、交办方式和档案版本')
    req = dict(body, text=_text(body['text']))
    media=req.get('mediaIds')
    if 'mediaIds' in req and (req['mode']!='reply' or not isinstance(media,list) or not media):
        raise ValueError('仅代我回复可添加照片或视频。')
    if not req['text'] and not media:
        raise ValueError('请写中文或选择照片、视频。')
    nonce = req.pop('nonce')
    key, mode = req['key'], req['mode']
    fingerprint = crm.signature(req)
    with _writer() as conn:
        prior = conn.execute('SELECT job,request FROM aq_nonces WHERE nonce=?', (nonce,)).fetchone()
        if prior:
            if prior[1] != fingerprint:
                raise ValueError('本次编号已用于另一条交办，请刷新')
            return {'ok': True, 'item': _read(conn, prior[0]), 'duplicate': True}
        rows = crm.snapshot(con=conn)['rows']
        row = _client(rows, key)
        row = _verify(row, req, rows)
        if mode == 'reply' and mobile_revision is not None and row['mobileRevision'] != mobile_revision:
            raise ValueError('客户对话或绑定已更新，请刷新核对后重试')
        channel='team' if mobile_revision is not None else 'desk'
        if media:
            import reply_media
            attachments=reply_media.collect(key,media,channel)
        item = None
        for record in conn.execute(SELECT+'WHERE j.client=? AND j.mode=? ORDER BY j.rowid DESC', (key, mode)):
            prev = _item(record)
            if prev['state'] in ('cancelled', 'needs_info'):
                continue
            same = ' '.join(req['text'].split()) == ' '.join(prev['text'].split())
            current = (prev['revision'], prev['ver']) == (row['revision'], row['ver'])
            if same and media and prev.get('mediaIds') and media!=prev['mediaIds'] and (
                    current or prev['state'] in RECEIPTS and prev['lastIn']==row['lastIn']):
                old=json.loads(record[0]).get('_attachments',[])
                if sorted(x['sha256'] for x in old)==sorted(x['sha256'] for x in attachments):
                    raise ValueError('相同附件和配文已提交过，请查看上次回复记录，避免重复发送。')
            same=same and prev.get('mediaIds')==media
            if same and (current or (mode == 'reply' and prev['state'] in RECEIPTS and
                                     prev['lastIn'] == row['lastIn'])):
                item = prev
                break
            if mode == 'reply' and prev['state'] in ('queued', 'claimed', 'uncertain'):
                raise ValueError('此客户已有代回任务尚未核清，请先处理上一条，避免重复发送。')
        duplicate = item is not None
        if not item:
            item = {f: row.get(f, '') for f in CONTEXT}
            item.update(first_ad.assistant_scope(key))
            item.update(id='aq_'+secrets.token_hex(10), key=key, text=req['text'], mode=mode, created=_now())
            if media:item['mediaIds']=media
            payload = dict(item)
            if media:payload.update(_attachments=attachments,_channel=channel)
            if mode == 'reply':
                if req.get('reviewOnce'):
                    item['reviewOnce'] = payload['reviewOnce'] = True
                item['translationRule']=LITERAL
                payload['_binding'] = _binding(row, item['id'])
                payload['_dialog'] = _dialog_revision(row)
                # Bind this explicit mobile authorization to exactly the mode that was visible.
                if mobile_revision is not None:
                    import sales_gate
                    phase,epoch=sales_gate.read(crm.DB.parent)
                    if not epoch and (row.get('_replyPhase') or sales_gate.deployed(crm.DB.parent)):
                        raise ValueError('回复服务暂时离线，本次未受理，未发送。请等恢复后重新提交。')
                    if epoch and row.get('_replyPhase')!=(phase,epoch):
                        raise ValueError('回复通道刚刚切换，请刷新后再提交。')
                    if epoch: payload['_direct']=[phase,epoch]
            conn.execute('INSERT INTO aq_jobs(id,client,mode,payload) VALUES(?,?,?,?)',
                         (item['id'], key, mode, _dump(payload)))
            item = _event(conn, item, 'queued')
        conn.execute('INSERT INTO aq_nonces(nonce,job,request) VALUES(?,?,?)',
                     (nonce, item['id'], fingerprint))
        return {'ok': True, 'item': item, 'duplicate': duplicate}


def _ad_proof(item, proof):
    """仅供值班核对原会话后使用。前端交办请求不能自己指定广告身份。"""
    from datetime import datetime
    if not isinstance(proof,dict) or set(proof)!={'key','model','source','at','quote'} or proof['key']!=item['key']:
        raise ValueError('首询证据需与本客完整编号一致。')
    source=_text(proof['source'],24)
    at=_text(proof['at'],16)
    model,quote=_text(proof['model'],80),_text(proof['quote'],380)
    if source not in ('首次广告卡','首次关联预填','首条明确询盘') or last_turn._at(at)!=at or len(at)!=16:
        raise ValueError('请按原始会话登记首询来源及准确的奥克兰日期和时间。')
    if datetime.fromisoformat(at)>crm.now().replace(tzinfo=None) or (item.get('lastIn') and at[:10]>item['lastIn'][:10]):
        raise ValueError('请复核首条询盘的日期。')
    def norm(s):
        return re.sub(r'[^\w]+','',unicodedata.normalize('NFKC',s).casefold())
    if (len(norm(model))<2 or norm(model) not in norm(quote) or len(norm(quote))<5
            or re.search(r'未知|待核|不明|未确定|[\n\r]',model) or re.search(r'\+\d(?:[\s()-]*\d){7,}',quote)):
        raise ValueError('只摘录不含号码的原广告车型短句，车型须在原话内。')
    return dict(firstAdModel=model,firstAdVerified=True,firstAdSource=at.replace('T',' ')+' · '+source+'已核')


def _verify_resolution(conn, item):
    """仅在补齐原话后由值班指定单条任务。已领、取消、实发不明、被后单替代均不能恢复。"""
    from datetime import datetime
    age = (crm.now() - datetime.fromisoformat(item['created'])).total_seconds()
    events = [e[0] for e in conn.execute(
        'SELECT state FROM aq_events WHERE job=? ORDER BY seq', (item['id'],))]
    newer = conn.execute("SELECT 1 FROM aq_jobs WHERE client=? AND mode='reply' "
                         "AND rowid>(SELECT rowid FROM aq_jobs WHERE id=?) LIMIT 1",
                         (item['key'], item['id'])).fetchone()
    if (item['mode'] != 'reply' or not item.get('reviewOnce') or not 0 <= age <= 900
            or events != ['queued','needs_info'] or item['answer'] != _MISSING_ORDER
            or item.get('foreign') or newer
            or conn.execute('SELECT 1 FROM aq_checks WHERE job=?',(item['id'],)).fetchone()):
        raise ValueError('只可认领近期因收发顺序待核、从未领过且没有后续交办的原任务。')



_OFFER = re.compile(
    r'报价|报个价|发价|价目|价格表|报给|给[他她您你]报|就报|广告价|底价|原价|旧价|上次的?价|'
    r'按.{0,12}价.{0,6}(?:发|回|报)|给.{0,6}(?:折扣|优惠)|'
    r'重发.{0,6}价|发.{0,6}价表|按[零一二三四五六七八九十百千两]+万(?!公里)|'
    r'quotation|price\s*list|(?:old|send|price)\s*quote|үнийн\s*санал|коммерческое предложение|прайс', re.I)
_MONEY = re.compile(
    r'[$¥€₮￥]|\b(?:USD|MNT|CNY|RMB|TJS|AFN)\b|美[元金刀]|人民币|蒙图|图格里克|'
    r'доллар|долар|төгрөг|сомон[ӣи]|долл\.|دالر|دلار|افغانی|'
    r'\d\s*(?:USD|MNT|CNY|RMB|TJS|AFN|сая|мянга|млн|тыс\.|块钱|元(?!年)|万(?!\s*(?:公里|千米|km|英里|里程))|[wk]\b)|'
    r'(?<!\d)(?:\d{5,}|\d{1,3}[,٬. ]\d{3})(?!\d)(?!\s*(?:km|км|公里|英里|кг|kg|米|毫升|cc|miles?))',re.I)


def _preview_offer(instruction, text, attachment):
    # 用于 AI 自主首接禁价，不适用于本人明确输入的单客代回复。
    if attachment in ('quote', 'unknown'):
        return True
    for part in (instruction, text):
        clean = re.sub(r'[\u200b-\u200f\ufeff]', '', unicodedata.normalize('NFKC', part))
        if _OFFER.search(clean) or _MONEY.search(clean):
            return True
        if (_PRICE.search(clean) or re.search(r'үнэ|цена|нарх|пешниҳод|服务费|到手|折扣|打折|车价|总计|合计',clean,re.I)) and re.search(r'(?<![a-z])\d{2,}|[一二三四五六七八九十百千]万',clean,re.I):
            return True
        if re.fullmatch(r'[\d\s,.،٬–—~+-]{3,}', clean.strip()) or re.search(r'(?:给他发|给他回|告诉他|只要|便宜|减免|减|收)\s*\d{2,}', clean):
            return True
    return False


_VAGUE = re.compile(
    r'(?:按|照|套用|沿用|重发|发一下|发给他|给他发).{0,10}(?:原价|旧价|上次|广告价|之前的价格|之前的报价|昨天的价|老价格|标准价)|'
    r'(?:你|自行|自己|帮我|替我|看着|酌情|随便|按行情|按市场).{0,9}(?:定价|报价|报个价|算价|算运费|决定折扣|给个价|给个优惠)|'
    r'(?:报价|运费|价格|折扣).{0,8}(?:自己定|你决定|你来定|看着给|随便报|自行估|酌情)|'
    r'^(?:(?:请|帮我|直接|给他|给客户|再|发个|回个|报个|发|报|重发|做个|一个|一下)\s*)*(?:价|报价|价格|运费|折扣|优惠|底价|报价单)[。！! ]*$')
_QUOTED_FILE = re.compile(r'附件|价目表|报价单|报价表|分项表|带价(?:图|视频|文件)|含价(?:图|视频|文件)|PDF|附图|图中|视频里|文件中',re.I)


def _instruction_issue(text,attachment):
    """发送授权来自三位经办人当次提交的原文，不从广告或历史档案取价。"""
    if attachment=='unknown':
        return '尚未发送。附件类型或金额待核，请先确认本次指定的文件。'
    if attachment=='quote' and not _QUOTED_FILE.search(text):
        return '尚未发送。本次中文未明确指定带价附件，不能自行添加报价文件。'
    # 听写出的时间、车辆数量或参数不能替代本人给出的金额。
    amount_text = _QUANTITY.sub(' ',_CLOCK.sub(' ',_normalized(text)))
    explicit_amount = bool(_plain_numbers(amount_text) and (_currencies(text) or '%' in text))
    if (not explicit_amount and attachment!='quote'
            and (_VAGUE.search(text) or re.search(r'给.{0,6}(?:报价|报个价|报运费|报价格|给个折扣)',text))):
        return '尚未发送。请经办人写明本次要说的内容或明确指定附件，不能代拟金额或自行套用旧价。'
    return ''


def _language_issue(row,foreign):
    """仅在语言证据明确且文字体系完全不符时拦截。相同字母体系仍须逐句核实语种。"""
    scripts={'蒙古语':r'[А-Яа-яЁёӨөҮү]', '俄语':r'[А-Яа-яЁё]', '塔吉克语':r'[А-Яа-яЁёҚқҒғҶҷҲҳӮӯӢӣ]',
             '达里语':r'[\u0620-\u06ff]', '普什图语':r'[\u0620-\u06ff]'}
    expected=scripts.get(row.get('language'))
    if not expected:
        return ''
    latest=next((m['original'] for m in reversed(row.get('dialog',[])) if m.get('side')=='in'
                 and m.get('original') and '摘要' not in m.get('kind','')), '')
    if latest and not re.search(expected,latest):
        return ''  # 客户可能切换了语言，不按国别或历史标签猜测。
    words=_UNIT.sub('',foreign)
    if not re.search(expected,words) and re.search(r'[A-Za-zА-Яа-я\u0620-\u06ff\u4e00-\u9fff]{4,}',words):
        return '译文和客户的语言记录不符。请复核最新原话，使用客户实际语言。'
    return ''


def _preview_issue(item,row,preview):
    text,foreign,attachment=item['text'],preview['foreign'],preview['attachment']
    if not row.get('phone') or row.get('waLinked') is not True:
        return '完整号码未唯一绑定，请先核实本客。'
    if attachment in ('unpriced','quote') and preview.get('plateCheck') not in ('masked','absent'):
        return '暂不上传。复看所有最终附件、封面、视频全程和背景车牌。整牌已遮填 plateCheck=masked，确无号牌填 absent，再次核对。'
    if attachment=='none' and 'plateCheck' in preview:
        return '附件类型与车牌复核不一致。请核实本次是否带附件。'
    if item.get('mediaIds') and not text and not foreign.strip():return ''
    issue=_translation_issue(text,foreign) or _language_issue(row,foreign)
    if issue:
        return issue
    if _cities(text)!=_cities(foreign) and (_AMOUNT.search(text) or _PRICE.search(text)):
        return '译文的交车地点与中文不一致。'
    if re.search(r'(?<!\d)\d{1,4}-\d{4}[A-Za-z]?(?!\d)',foreign) and not re.search(
            r'(?<!\d)\d{1,4}-\d{4}[A-Za-z]?(?!\d)',text):
        return '译文出现未指定的客户编号，请核对。'
    return ''


def _acquire(job, check_only=False, reviewed=False, proof=None, resolve=False, preview=None, *, literal_epoch=None):
    with _writer() as conn:
        item = _read(conn, job)
        if resolve:
            if check_only or proof is not None:
                raise ValueError('补齐资料后仍需单独核查。')
            _verify_resolution(conn, item)
        elif item['state'] != ('claimed' if check_only else 'queued'):
            raise ValueError('任务已由其他轮次处理，或尚未认领。不要重复发送。')
        if proof is not None and (not check_only or not reviewed or item['mode']!='reply' or item.get('firstAdVerified')):
            raise ValueError('只有已认领、首次广告待核且已复查原会话的代回任务可以补首询证据。')
        try:
            can_upgrade = item['mode']=='reply' and not resolve
            saved = json.loads(conn.execute('SELECT payload FROM aq_jobs WHERE id=?', (job,)).fetchone()[0])
            rows = crm.snapshot(con=conn,receipt_keys=(item['key'],) if can_upgrade else ())['rows']
            row = _client(rows, item['key'])
            row = _verify(row, item, rows, saved=saved if can_upgrade else None)
            if item['mode'] == 'reply':
                if item.get('mediaIds'):
                    import reply_media
                    if reply_media.collect(item['key'],item['mediaIds'],saved['_channel'])!=saved['_attachments']:
                        raise ValueError('附件内容已改变，请勿发送。')
                if saved.get('_binding') != _binding(row, job):
                    raise ValueError('首次广告或号码关联发生变化，需重新核对本客并交办。')
                dialog = _dialog_revision(row)
                if resolve:
                    # 此路径专供核完真实收发并补齐顺序后重新认领，发前仍会核对新版本。
                    saved['_dialog'] = dialog
                    conn.execute('UPDATE aq_jobs SET payload=? WHERE id=?', (_dump(saved), job))
                elif '_dialog' in saved and saved['_dialog'] != dialog:
                    raise ValueError('客户对话已更新，请核对最新收发后重新交办。')
                # An operator can answer a general sourcing inquiry without inventing a first ad.
                # This path never authorizes a recommendation, model switch or AI-generated offer.
                human_literal=(check_only and reviewed is True and literal_epoch and
                    saved.get('_direct')==['on',literal_epoch] and not item.get('mediaIds') and
                    not re.search(r'推荐|另推|改推|换推|介绍其他|代拟|帮我|替我|再推',item['text']))
                if check_only and not item.get('firstAdVerified') and not human_literal:
                    if proof is None:
                        raise ValueError('缺少本客已核实的首次广告车型，先核对原广告再交办。')
                    ad=_ad_proof(item,proof)
                    _scope(row,item,rows,ad)
                    conn.execute('INSERT INTO aq_first_ads(client,model,source,proof,job,checked) VALUES(?,?,?,?,?,?)',
                                 (item['key'],ad['firstAdModel'],ad['firstAdSource'],_dump(proof),job,_now()))
                    item.update(ad,model=ad['firstAdModel'])
                    saved.update(ad,model=ad['firstAdModel'],_binding=_binding(row,job,ad))
                    conn.execute('UPDATE aq_jobs SET payload=? WHERE id=?',(_dump(saved),job))
        except ValueError as err:
            if resolve:
                raise
            item = _event(conn, item, 'needs_info', str(err))
            return {'ok': False, 'item': item, 'error': str(err)}
        if not check_only:
            item = _event(conn, item, 'claimed')
        elif item['mode'] == 'reply':
            if item.get('reviewOnce') and reviewed is not True:
                raise ValueError('请先核对本客原会话、首次广告、交车地和费用边界，再用 check ID --preview --reviewed 确认。')
            if (not isinstance(preview, dict) or set(preview)-{'plateCheck'} != {'foreign','attachment'}
                    or preview['attachment'] not in ('none','unpriced','quote','unknown')
                    or (not _text(preview['foreign'],12000) and not (item.get('mediaIds') and not item['text']))):
                raise ValueError('代回请用 --preview 输入拟发原文 foreign 与附件种类 attachment（none/unpriced/quote/unknown）。')
            # 每次预检都先撤掉旧版通过记录。失败时不让另一版借用上一次检查。
            conn.execute('DELETE FROM aq_checks WHERE job=?',(job,))
            conn.execute('DELETE FROM aq_previews WHERE job=?',(job,))
            if item.get('mediaIds') and (preview['attachment'] not in ('unpriced','quote') or bool(item['text'])!=bool(preview['foreign'].strip())):
                return {'ok':False,'item':item,'error':'请按原交办核对附件和配文，不能漏发或另加文字。'}
            issue=_instruction_issue(item['text'],preview['attachment']) if not (item.get('mediaIds') and preview['attachment']=='quote') else ''
            if issue:
                item=_event(conn,item,'needs_info',issue)
                return {'ok':False,'item':item,'error':issue}
            issue=_preview_issue(item,row,preview)
            if issue:
                # 译文错漏或附件尚未核完可由执行人就原交办修正，不要求再次点击。
                return {'ok':False,'item':item,'error':issue}
            conn.execute('INSERT INTO aq_checks(job,checked,reviewed) VALUES(?,?,?)',
                         (job, _now(), int(reviewed is True)))
            conn.execute('INSERT INTO aq_previews(job,digest) VALUES (?,?)',
                         (job, crm.signature([item['key'],item['text'],preview['foreign'].strip()])))
        return {'ok': True, 'item': item}


def claim(job):
    return _acquire(job)


def check(job, reviewed=False, proof=None, preview=None):
    try:
        return _acquire(job, check_only=True, reviewed=reviewed, proof=proof, preview=preview)
    except ValueError:
        # 输入格式错误时原事务会回滚，已认领任务也须撤掉旧的发送前核验。
        if isinstance(job,str) and re.fullmatch(r'aq_[0-9a-f]{20}',job):
            with _writer() as conn:
                if _read(conn,job)['state']=='claimed':
                    conn.execute('DELETE FROM aq_checks WHERE job=?',(job,))
                    conn.execute('DELETE FROM aq_previews WHERE job=?',(job,))
        raise


def finish(job, state, answer='', foreign=''):
    """登记实际结果。无自动重试，不从本机向客户发送任何文字。"""
    if state not in FINALS:
        raise ValueError('请核对要登记的状态')
    answer, foreign = _text(answer, 12000), _text(foreign, 12000)
    with _writer() as conn:
        item = _read(conn, job)
        before, mode = item['state'], item['mode']
        if before in RECEIPTS:
            if state not in RECEIPTS or RECEIPTS.index(state) <= RECEIPTS.index(before):
                raise ValueError('实发已登记，只能更新到更高回执，不能重发或回退。')
            if foreign and foreign != item['foreign']:
                raise ValueError('回执不能修改实发原文')
            answer, foreign = answer or item['answer'], item['foreign']
        elif before == 'uncertain':
            if state not in RECEIPTS + ('needs_info',) or not answer:
                raise ValueError('请先核对原会话，确认后填入中文核查结果，不能重试发送。')
            foreign = foreign or item['foreign']
        elif before != 'claimed':
            raise ValueError('请先认领待办，已处理的任务不能重新执行。')
        if mode != 'reply' and state in RECEIPTS + ('uncertain',):
            raise ValueError('仅提问或拟稿，不能登记实发。')
        if mode == 'reply' and state == 'answered':
            raise ValueError('代回任务请区分尚待补充、实发不明和已确认实发。')
        if not answer:
            raise ValueError('请填写中文处理结果')
        if item.get('mediaIds') and not item['text'] and foreign:raise ValueError('原交办无配文，不能额外加字。')
        if (state in RECEIPTS or (mode == 'draft' and state == 'answered')) and not foreign and not (item.get('mediaIds') and not item['text']):
            raise ValueError('请填写外语原文或草稿')
        if before in ('claimed','uncertain') and state in RECEIPTS:
            passed=conn.execute('SELECT p.digest FROM aq_checks c JOIN aq_previews p ON p.job=c.job '
                                'WHERE c.job=?',(job,)).fetchone()
            if before=='claimed' and not passed:
                raise ValueError('尚未通过发送前核对，请先执行 check。实发情况不明请登记 uncertain。')
            if passed and passed[0]!=crm.signature([item['key'],item['text'],foreign]):
                raise ValueError('实发文字与本客最后一次 check 原文不符，请核对实际记录，勿重发。')
        item = _event(conn, item, state, answer, foreign)
        return {'ok': True, 'item': item}


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest='cmd', required=True)
    commands.add_parser('pending')
    commands.add_parser('diagnostics')
    for op in ('claim', 'resolve', 'check', 'finish'):
        sub = commands.add_parser(op)
        sub.add_argument('id')
        if op == 'check':
            sub.add_argument('--preview', action='store_true', help='从标准输入读取拟发原文与附件类别。带价及无价附件须注明 plateCheck。仅直译经办人本次明确输入的内容')
            sub.add_argument('--reviewed', action='store_true', help='已核对本客原会话、首次广告、交车地及费用边界')
            sub.add_argument('--first-ad',action='store_true', help='从标准输入补录已核首询证据')
    sub.add_argument('state', choices=FINALS)
    sub.add_argument('--answer', default='')
    sub.add_argument('--foreign', default='')
    sub.add_argument('--json', action='store_true', help='从标准输入读取 answer、foreign')
    args = parser.parse_args()
    try:
        if args.cmd == 'pending':
            result = pending()
        elif args.cmd == 'diagnostics':
            result = diagnostics()
        elif args.cmd == 'resolve':
            result = _acquire(args.id, resolve=True)
        elif args.cmd == 'finish':
            data = {'answer':args.answer, 'foreign':args.foreign}
            if args.json:
                data = json.load(sys.stdin)
                if not isinstance(data, dict) or set(data) - {'answer', 'foreign'}:
                    raise ValueError('回填只接受 answer 和 foreign')
            result = finish(args.id, args.state, **data)
        elif args.cmd == 'claim':
            result = claim(args.id)
        else:
            data = json.load(sys.stdin) if args.preview else None
            if args.first_ad and (not isinstance(data, dict) or not isinstance(data.get('proof'),dict)):
                raise ValueError('请在 --preview 的 JSON 内提供 proof 首询证据。')
            proof = data.pop('proof') if args.first_ad else None
            result = check(args.id, reviewed=args.reviewed, proof=proof, preview=data)
    except ValueError as err:
        result = {'ok': False, 'error': str(err)}
    print(_dump(result))
    return 0 if result.get('ok', True) else 1


if __name__ == '__main__':
    raise SystemExit(main())
