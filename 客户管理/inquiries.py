"""只读的客户等级与奥克兰首询日期。只按完整客户编号归组，不变更跟进权限。"""
import csv
import re
from last_turn import _at

GRADES = ('A', 'B', 'C', 'D')
# 老台账只记录月/日或星期。以下仅用于核实过的这一批历史记录，不能滚到下一年。
_WEEK = dict(zip('六日一二三四五', range(19, 26)))
_EARLY = {}
_NON_SALES = set()
_ASK = re.compile(r'首询|新询|询|问(?!候)|想|索|找车|要(?:图|内饰|看|汽油|柴油)|要.{1,12}价格|图价|有意|预算|供货')
_SKIP = re.compile(r'未读占位|新增.{0,4}占位|网页提示|手机查看|手机上查看|未展开|未加载|无法展开|'
                   r'仅贴图|只有笑脸|表情回应|仅限时|系统通知|没有配文|无法辨认|待复听|未辨清|'
                   r'未附译文|未留原话|仅处理本次|已收到您的信息|将尽快回复|自动回复')
_REPLY = re.compile(r'^(?:好的?|谢谢(?:你们|您|你|了|大家|回复|您的回复)?|您好?|你好|明白了?|不需要.*|不用了.*|收到|是的?|知道了|ok|yes|thanks?|'
                    r'hello|hi|哈哈|再见|👍|[。.，,！？!? ]*)[。,.！! ]*$', re.I)
_COMMERCIAL = re.compile(r'车行|批量|经销商|长期供应|批发|下家|急提车|已定行程|准备下单|已付款|已付订金')
_SPECIFIC = re.compile(r'预算.{0,8}\d|交期|订金|定金|看实车|到货|看车|含运|总价|交货|送到|'
                       r'四驱|汽油|柴油|混动|电池|实拍|参数|载重|配置|采购|购买|分期|付款|贷款|'
                       r'\d+\s*(?:座|人|辆|台|吨|万|公斤|公里|美元)|[一两三四五六七八九十]辆')


def _history(row, legacy):
    """仅取有来信动词和明确日期的原询，回执、预约、复联及当日写入时间均不参与。"""
    text = row.get('history','').strip()
    if not text:
        return ''
    match = re.match(r'(\d{4}-\d{2}-\d{2})\s*(?:\d{2}:\d{2})?\s*(?:首询|新询|客户首问|首次询)', text)
    if match:
        return _at(match[1])
    if not legacy:
        return ''
    day, prefix = _EARLY.get(row['key'], (None, None))
    if prefix and text.startswith(prefix):
        return f'2026-12-{day:02d}'
    match = re.match(r'(?:首询实为\s*|客户只在\s*)?12/(\d{1,2})(?!\d)\s*([^。，；]{0,48})',text)
    if match and _ASK.search(match[2]) and not re.search(
            r'复联|原预约|已[回读发报送]|补发|回执|主动问|我方|定时|暂未|未见|仍待|追问|再问|待核|已询',match[2]):
        return _at('2026-12-'+match[1].zfill(2))
    # 只有 12 月 19–25 日复核的第一周记录才解析相对星期。
    match = re.match(r'(?:原会话|核到|12/2[34] [^。]{0,20}。(?:主动复联。)?)?周([六日一二三四五])\s*([^。，；]{0,32})', text)
    if match and _ASK.search(match[2]) and not re.search(r'复联|回执|我方|已[读发送]|原定|重新|再问',match[2]):
        return '2026-12-'+str(_WEEK[match[1]])
    return ''


def _inquiry(row, dialog, today, prior='', legacy=False):
    if row.get('guard') == '求职' or row.get('kind') in ('非销售','非购车','误联','系统通知') or (
        legacy and row['key'] in _NON_SALES and row.get('category')=='stop'):
        return '', '非购车或系统记录', 'excluded', []
    history = _history(row,legacy)
    candidates = [(history, '已核历史台账')] if history and history<=today else []
    inbound = []
    for m in dialog:
        day = _at(m.get('at'))[:10]
        if not day or day>today or m.get('side') not in ('in','out'):
            continue
        kind = m.get('kind','')
        if re.search(r'草稿|系统通知|回执|内部|核查|广告正文|自动问候|自动回复|待发',kind):
            continue
        if m['side']=='out':
            if m.get('state') in ('已发送','已送达','已读','已人工回复'):
                prior = min(prior or day,day)
            continue
        words=(m.get('zh') or m.get('original') or '').strip()
        if not words or _SKIP.search(words) or (_REPLY.fullmatch(words) and not re.search(
                r'[，。！？,;；]\s*(?:另外|还|我|请|想|需要|有|能|问|多少钱|帮|价格|可以)',words)):
            continue
        # 核对过的来信摘要仅在明确询车时使用，日志登记时点不能替代来信日期。
        if '摘要' in kind and not m.get('original'):
            if '登记时间' in m.get('source','') or not _ASK.search(words) or (
                    not m['at'][10:] and '原定时消息' in row.get('history','')):
                continue
            source='历史来信摘录'
        else:
            source='最早可核客户来信'
        candidates.append((day,source))
        inbound.append(words)
    if not candidates:
        return '', '缺少可确认日期的询盘', 'unknown', inbound
    day, source = min(candidates,key=lambda pair:(pair[0],pair[1]!='最早可核客户来信'))
    if prior and prior<day:
        return '', '有更早联系，首询日期待核', 'unknown', inbound
    return day,source,'dated',inbound


def _grade(row, reviewed, incoming):
    edit=(row.get('edits') or [{}])[0]
    if edit.get('priority') in GRADES and edit.get('manualPriority',True):
        return edit['priority'], '沿用团队手动设置的客户等级。'
    if row.get('category')=='stop' or row['firstInquiryStatus']=='excluded':
        return 'D','已停止跟进或非购车咨询。'
    if row.get('kind') in ('正文未同步','身份待核','系统通知') or (
            not incoming and row.get('kind') in ('索引待核','待核') and row['firstInquiryStatus']=='unknown'):
        return 'D','暂缺有效购车需求，保留档案待核。'
    tags = row.get('tags','')
    # 否定身份、否定付款或批量的句子不能单独把一般询盘升级为 A。
    demand = ' '.join(re.sub(r'(?:不是|并非|没(?:有)?|尚未|还未|不(?:是|打算|做|想|考虑|需要)?|未)'
                             r'\s*(?:已|要|准备)?(?:车行|经销商|批量|批发|下家|急提车|定行程|下单|付款|付订金|付定金|长期供应)',
                             '',text) for text in incoming)
    if _COMMERCIAL.search(tags+' '+demand) or re.fullmatch(r'(?:[2-9]|\d{2,})',row.get('qty','')):
        return 'A','有批量采购、经销合作或明确成交意向。'
    if row.get('call') in ('已约','催拨') or row.get('dealStage') in ('已收定','已签约','确认订单','已付款'):
        return 'A','有已约通话、催拨或明确成交节点。'
    if reviewed.get('priority')=='A':
        return 'A','已列为重点跟进，按原逐客复核结果保留。'
    if row.get('budget') or _SPECIFIC.search(demand) or row.get('category') in ('reply','supply','progress'):
        return 'B','有具体需求、方案或待跟进事项。'
    if reviewed.get('priority')=='B':
        return 'B','已确认跟进需求，沿用逐客复核结果。'
    if row.get('kind') in ('暂缓购车','暂停','起点前') or not (incoming or row.get('history') or row.get('original')):
        return 'D','需求较弱或仍缺可核实的询盘内容。'
    return 'C','一般初询或已回复，等待进一步确认需求。'


def annotate(rows, reviewed, run, today, messages, legacy_keys=()):
    # 基线只有最后互动日期，用来阻止把老客户复联误记为新增，绝不把它直接认作首询。
    base = run/'复联基线.tsv'
    earlier = {}
    if base.is_file():
        with base.open(encoding='utf-8-sig') as f:
            earlier={m['key']:_at(m['latest_nz'])[:10] for m in csv.DictReader(f,delimiter='\t')}
    for r in rows:
        key = r['key']
        day,source,status,incoming = _inquiry(r,messages.get(key,()),today,
                                             earlier.get(key,''),key in legacy_keys or key in earlier)
        r.update(firstInquiry=day,firstInquirySource=source,firstInquiryStatus=status)
        r['priority'],r['gradeReason']=_grade(r,reviewed.get(r['key'],{}),incoming)
