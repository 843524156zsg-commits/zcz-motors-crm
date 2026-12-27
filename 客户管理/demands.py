"""从双方已共用的核实资料提取待跟进需求。不做外部调用，不改变成交或发信权限。"""
import re
from last_turn import _at, _infer


_MANUAL = {'订单需求':'order', '订单意向':'order', '额外需求':'extra', '找车需求':'source'}
_DONE = '需求已处理'
_SKIP = re.compile(r'广告正文|自动问候|自动回复|自动欢迎|预填问句|回执|草稿|拟回复|待复听|'
                   r'正文不可见|沟通摘要|内部手记|原文与摘要|发送核查|原文未加载|待翻译|未附译文')
_NO = re.compile(r'不(?:再|打算|想|会|用)?(?:购买|下单|买|订购|找车)|取消(?:订单|订购|采购)|'
                 r'(?:已经|已)在别处买|不要再联系|不用再找|不考虑了|不需要(?:买|订|这辆车|车了)|'
                 r'(?:^|现在|暂时|目前|已经)不需要(?:了|[。！,，]|$)|不买了|取消找车|'
                 r'(?:暂时|暂|并|还)?不(?:再|准备|会|想)?(?:下单|订车|采购)|'
                 r'\b(?:cancel (?:my |our |the )?order|no longer interested|do not contact me)\b',re.I)
_AD = re.compile(r'(?:想|在|帮).{0,7}找(?:中国的)?(?:一辆)?车.{0,18}预算.{0,8}车型|'
                 r'(?:符合|适合|看看).{0,6}预算.{0,5}车型')
_COUNT = r'(?:\d{1,3}|[一两二三四五六七八九十百]+)\s*[辆台]'
_ORDER = re.compile(
    r'(?:我(?:们)?|准备|打算|计划|想|就|愿意|希望|决定|确认|可以先|会|要|需要|再|先)(?:要|想|先|再)?'
    r'(?:下单|订购|订车|采购|买(?!家|方|卖)|购买|付[订定]金|订\s*' + _COUNT + r')|'
    r'(?:^|[。！？ ，,])(?:准备|打算|采购|预订|想买|要|需要|先试|先要|想要|想先要|订|买|给我|只要|请给我|工作需要|我(?:们)?(?:想要|需要|要|只需要|先要))\s*' + _COUNT +
    r'|(?:我想要|我需要|我们要|我要|准备要|先要|要订).{1,36}' + _COUNT +
    r'|(?:批量(?:采购|订购|购买)|按订单进口|价.{0,6}(?:就买|愿买)|急(?:着|需|要)提车|怎么(?:下单|付[订定]金)|'
    r'预付[定订]金|什么时候能提车|先试一辆|我(?:们)?是买来)|'
    r'\b(?:we|i)\s+(?:(?:want|plan|need) to|will|would like to)\s+(?:order|buy|purchase)\b|'
    r'\b(?:хочу|планируем|хотим)\s+(?:купить|заказать)\b', re.I)
_EXTRA = re.compile(
    r'(?:包括|要求|加上|包含|问).{0,5}清关(?:费用|费|和回收费)|'
    r'(?:自卸车|货车|卡车)(?:的)?总重|(?:最多|最高|载重|货重)\s*\d+(?:\.\d+)?\s*(?:公斤|吨)|'
    r'(?:请把|请发|确认清楚了).{0,12}(?:\d+|[一二三四五六七八九十]+)\s*(?:座|名乘客)(?:的|版本)|'
    r'货[厢箱]盖|(?:要|看|给|提供|发|有).{0,12}(?:技术参数|技术规格|照片和规格|车辆参数|品目清单)|'
    r'(?:要|看|发|给).{0,16}(?:\d+|[一二三四五六七八九十]+)\s*(?:名乘客|座).{0,10}(?:视频|实拍|照片)|'
    r'(?:需要|想要|要求|必须|只要).{0,6}\d{1,2}(?:\s*[-至–]\s*\d{1,2})?\s*(?:位乘客|名乘客|座)(?:另加司机|加司机|的车|版本)|'
    r'不要座椅|(?:核对|请问|需要|要看|询问).{0,12}(?:过道净高|载重证明|座位图)|'
    r'(?i:Excel).{0,10}(?:品目|产品|车价|清单|报价|型号)|'
    r'加装|改装|卷帘盖|拖车钩|安全带|电动(?:侧|滑|中)?门|自动(?:侧|滑)?门|地板|冷藏|冷冻|'
    r'铭牌|备件|配件|零件|大行李|行李(?:箱|舱)|带.{0,5}行李|放行李|后排的通道|'
    r'天窗|色车身.{0,8}色内饰|(?:需要|必须|希望|还要|要求|最好)(?:得|能|可以|要|是)?(?:带|有(?!必要|机会)|配备|提供|V8)|承受.{0,10}载荷|'
    r'另(?:找|外还|需|要|一款)|再帮我找|还(?:需要|要|想要|想找|想看|想了解|有别的).{0,15}(?:车|款|照片|视频|皮卡|型号)|'
    r'转要\s*(?:20\d\d|另一)|(?:根据|帮.{0,2}核).{0,8}(?:车架号|VIN)|需要三个座位|其他车型|(?:实车|底盘|发动机|冷启动|货斗|底部|仪表盘|车辆识别号|车架号|检测报告).{0,5}(?:视频|照片|特写)|'
    r'送到再收款|货到付款|包清关|分期付款|贷款买|(?:希望|要|请|帮).{0,12}(?:加长|加高|安装)|'
    r'\b(?:spare parts|sunroof|tow bar)\b', re.I)
_SOURCE = re.compile(
    r'(?:19|20)\d\d\s*(?:至|到|[-—–~])\s*(?:19|20)?\d{2}\s*年.{0,26}(?:公里|里程)|'
    r'(?:想找|要找|帮(?:我|我们)?找|在找|帮忙找|希望找|从中国找|找(?:黑色|白色|银色|一辆|一台|个|台))|'
    r'(?:想要|需要|我想买|只要|想订|想看|想了解|有没有|有[^。？]{0,8}座)[^。？]{0,18}(?:皮卡|货车|轿车|越野车|插混|四驱|混动车|二手车)|'
    r'转要\s*20\d\d|需要一辆中型车|对二手车感兴趣|(?:预算|万(?:元|蒙图|图格里克|人民币)|千美元).{0,16}(?:车|SUV|四驱)|'
    r'(?:四驱|汽油车|柴油车|SUV|皮卡|混动).{0,10}(?:预算|万元|万蒙图)|'
    r'(?:有|找|要|看|询|想|帮|了解).{0,16}(?:19|20)\d\d\s*(?:年|款).{0,14}(?:的车|低里程|款车)|'
    r'\b(?:looking for|ищу|хайж байна)\b', re.I)
# 多条短答合成同一客户的查找条件。只在已有找车背景时使用，不把广告里的车型当订单。
_MODEL = re.compile(
    r'RAV\s?4|凯美瑞|Camry|帕杰罗|海狮|欧蓝德|坦途|Tundra|丰田|雷克萨斯|陆巡|'
    r'坦克\s*\d|Tank\s*\d|Monjaro|吉利|三菱|斯巴鲁|森林人|烈马|Bronco|Lexus|Hilux|Navara|'
    r'RX\s*450|兰德酷路泽|哈弗|比亚迪|本田|普拉多|霸道|福特|极氪|豹\s*\d|'
    r'轿车|皮卡|越野车|小货车|轻卡|面包车|二手车|SUV', re.I)
_SPEC = re.compile(
    r'(?:19|20)\d{2}\s*(?:年|款)|四驱|[24]\s*[x×*]\s*[24]|排量|混动|插混|汽油|柴油|自动挡|手动挡|'
    r'低里程|万(?:元|蒙图|图格里克|人民币|公里)|万美元|预算.{0,8}(?:万|最低)|[0-9]\s*万|[Vv]8|'
    r'高配|低配|内饰.{0,4}色|车身.{0,4}色|只要.{0,6}品牌|不要.{0,6}品牌|希望.{0,6}品牌')
_PRICE_ONLY = re.compile(r'(?:多少钱|什么价格|价格多少|总共多少|一共多少|含运价|总价|报价)[？?。！ ]*$')
_IGNORE = re.compile(r'不需要(?:行李|配件|加装|安装|拖车钩|贷款|额外|天窗|技术参数)|不用(?:加装|改装|配件)|'
                     r'(?:不用|不要|不必|无需|不想|别)(?:给我|再|看|发|提供|安装|带){0,3}(?:照片|技术参数|技术规格|视频|货[厢箱]盖|天窗|拖车钩)|'
                     r'(?:我方|卖方|销售)(?:想|需要|要求|询问|能否|可以|建议|提供|承诺)|'
                     r'没有(?:订单|采购|购买|下单)计划|只是问问|暂不(?:下单|考虑|采购)|未谈批量|'
                     r'不是要买|寻找长期供应商(?!.*(?i:Excel))|想找工作|找司机|求职|未说明.{0,10}需求|如果你指的是|'
                     r'未确认购买|是否准备|是否想买|问客户|我方询|请问您|未说要买|不一定买')
_ARCHIVE = re.compile(r'我方|已[发送回报读]|复联|待复核|再答|核原图|等\s*Frank|建议|已询|已问')


def _tags(value):
    return set(re.split(r'[\s,，;；、|#]+', value or '')) - {''}


def _minute(s):
    value = _at(s)
    return value if len(value) == 16 else ''


def _since(edits, tag):
    """手记按新到旧。普通保存不移动此前加标签的时间。"""
    when = ''
    for edit in edits:
        if tag not in _tags(edit.get('tags')):
            break
        when = _minute(edit.get('saved'))
    return when


def _short(text):
    text = ' '.join(text.split())
    return text if len(text) <= 180 else text[:179] + '…'


def _signals(row, dialog):
    if row.get('category') == 'stop' or row.get('guard') in ('停联', '求职', '起点前'):
        return []
    edits = row.get('edits') or []
    tags = _tags(row.get('tags'))
    cutoff = _since(edits, _DONE) if _DONE in tags else ''
    closed = _DONE in tags or row.get('category') == 'done'
    if row.get('category') == 'done' or (closed and not cutoff):
        return []
    result = {}

    def add(kind, text, at, via):
        text = _short(text)
        if text:
            previous = result.get((kind, text))
            if previous and (previous['at'] > at or (previous['at']==at and previous['via']=='in')):
                return
            result[kind, text] = dict(kind=kind, text=text, at=at, via=via)

    # 优先采用实际来信。档案仅使用结构化数量、明确标签或手填需求，不扫描我方报价和行动计划。
    note = (row.get('need') or '').strip()
    if not closed:
        for label, kind in _MANUAL.items():
            if label in tags:
                edit = next((e for e in edits if label in _tags(e.get('tags'))), {})
                add(kind, edit.get('need') or note or label, _since(edits, label), 'tag')
        if not _NO.search(note):
            if tags.intersection(('批量','急提车','先试一辆','条件性购买')) or re.fullmatch(
                    r'[1-9]\d{0,3}\s*[台辆]?', str(row.get('qty') or '').strip()):
                add('order', note or ('数量 ' + str(row.get('qty') or '待核')), '', 'profile')
            if tags.intersection(('明确找车','找车')) or row.get('dealStage') == '找车核价':
                add('source', note or row.get('model') or '找车', '', 'profile')
        # 早期个别询盘只有档案摘要，保留明确描述，不引用后续我方报价。
        if not _NO.search(note) and not _IGNORE.search(note):
            short = re.split('。|，(?:已报|已问|已发|已回|我方)',note)[0]
            if re.match(r'^(?:客户|对方)?(?:想买|要订|订购|准备买|要|先买|需要)\s*'+_COUNT, short):
                add('order',short,'','profile')
            if row.get('kind') in ('找车','找车核价') and _SPEC.search(short) and _MODEL.search(short):
                add('source',short,'','profile')
            if re.search(r'要.{0,22}两套实拍|客户要实车照片|^要三座货车|(?:求|要|需要)\s*(?:Excel\s*品目|照片和技术规格|\d{1,2}座实拍)|'
                         r'^(?:需要|要求)\s*\d{1,2}[至–-]\d{1,2}\s*位乘客另加司机',short,re.I):
                add('extra',short,'','profile')
            if re.search(r'(?:同时要|想要|要找|找车|需要|要求).{0,16}20\d\d款.{0,8}20\d\d年首登',short):
                add('source',short,'','profile')
    source = any(d['kind']=='source' for d in result.values()) or bool(
        re.search('找车|按预算选车|中国车源', (row.get('model') or '') + (row.get('kind') or '')))
    # 先按已核对的时间排，时间未知的历史线索不能使已撤回的需求重新出现。
    for m in sorted(dialog,key=lambda item:_minute(item.get('at'))):
        if m.get('side') != 'in':
            continue
        at = _minute(m.get('at'))
        if cutoff and at <= cutoff:
            continue
        text = ' '.join((m.get('zh') or m.get('original') or '').split())
        if not text or _SKIP.search(m.get('kind') or '') or _SKIP.search(text):
            continue
        if _NO.search(text):
            # 客户撤回后不继续展示老意向。人工在撤回后重新确认的内容仍保留。
            if at:
                result = {k:v for k,v in result.items() if v['at'] > at}
                source = False
            continue
        if _IGNORE.search(text):
            continue
        if _AD.search(text):
            source = True
            text = _AD.sub('', text).strip('。！？. ，,')
            if not text:
                continue
        via = 'profile' if _ARCHIVE.search(text) or '摘要' in (m.get('kind') or '') else 'in'
        if _ORDER.search(text):
            add('order', text, at, via)
        if _EXTRA.search(text):
            add('extra', text, at, via)
        if _SOURCE.search(text) or (not _PRICE_ONLY.search(text) and (
                (_MODEL.search(text) and (_SPEC.search(text) or
                   re.search(r'有.{0,24}吗|想买|帮我|要便宜|想要', text))) or
                (source and (_MODEL.search(text) or _SPEC.search(text))))):
            if not re.search('^.{0,8}找车[，。 ]*(?:想)?看.{0,6}预算|^找一辆车[。！ ]*$',text):
                source = True
                add('source', text, at, via)
    return sorted(result.values(), key=lambda d:d['at'], reverse=True)


def annotate(rows, grouped):
    """桌面、团队网页和原生 App 共用同一份证据，完整编号含后缀，零需求也传空数组。"""
    for row in rows:
        row['demands'] = _signals(row, grouped.get(row['key'], ()))
    return rows


def priorities(rows, grouped):
    """需求清单的内部待办，不改客户状态、自动跟进或发送权限。"""
    for row in rows:
        row['demandAction']=row['demandNext']=''
        if not row.get('demands'):
            continue
        turn=_infer(dict(row,dialog=grouped.get(row['key'],())))
        row['demandAction'], row['demandNext'] = _action(row,turn)
    return rows


def _action(row,turn):
    category,guard=row.get('category'),row.get('guard')
    step=row.get('next') or ''
    if (category in ('done','stop') or row.get('firstInquiryStatus')=='excluded' or
            guard in ('停联','起点前','求职','暂停','明确暂停','表内暂停','旧价','重号待核','待核发信') or
            row.get('locked') in ('停止跟进','明确暂停') or row.get('pendingReceipt')):
        return '', ''
    if category=='manual' or row.get('locked')=='人工接手' or guard in ('人工','人工优先待核'):
        # 仅标记有明确内部动作的人工接手项目。等反馈、保留未读不当作催联。
        if row.get('owner')=='Frank' and re.search('备样车|备同版|准备资料|核外观|核车源|核报价|待确认价格|核实供应',step):
            return 'Frank处理',step
        return '', ''
    if turn['lastProtected']:
        return '', ''
    if turn['lastSide']=='in' and turn['lastCheck']=='reply':
        return ('核对来信' if guard or category=='hold' else '待回客户',
                step if category=='reply' and step else '先核对最新来信和已发记录，再决定如何回复。')
    if category=='hold' and turn['lastCheck']=='verify' and (
            row.get('kind')=='新来信待复判' or row.get('stale') and turn['lastSide']=='in') and not re.search('暂停|不联系|不主动|不再|等银行|无需追发',step):
        return '核对来信','核对最新来信、待发和已发记录，再确认下一步。'
    if category in ('supply','progress'):
        if row.get('owner')=='Frank':
            return 'Frank处理',step
        return ('待补资料' if category=='supply' else '待推进'),step
    if category=='reply' and turn['lastCheck']=='verify' and turn['lastSide']=='in':
        return '核对来信',step
    return '', ''
