"""销售队列只决定首页归属，不授予权限，不发消息，不解除接手与暂停。"""
import re
import last_turn

TEAMS = {'Derek': '卡车', 'Henry': '新车', 'Frank': '二手车'}
TRUCK = re.compile(r'HOWO|豪沃|重汽|卡车|农用拖拉机|载货车|自卸|牵引车|重卡|货车|陕汽|陕重|奔驰.*Actros|\bActros\b|SHACMAN|FAW J[67]|борти|самосвал|грузовик|тягач|хово|дамп|ачааны машин|کمپرسی|کامیون|\b(?:dump |heavy |tipper )truck\b',re.I)
NEW = re.compile(r'五菱|扬光|中兴|江铃|福顺|瑞驰|wuling|ву?линг|F[- ]?ushun|фушун|ZX[ -]?(?:Auto|1949|1986)|JMC|(?:^|\s)440\s*EV|Labo|扬[光廣]',re.I)
USED = re.compile(r'雷克萨斯|凌志|丰田|本田|帕杰罗|RAV\s*-?4|欧蓝德|极氪|坦克|比亚迪|豹[58]|极石|斯巴鲁|奔驰|宝马|奥迪|陆巡|凯美瑞|JAC\s*T9|RX\s*450|NX\s*300|bZ3|Hilux|Navara|Prado|Bronco|Camry|Alphard|Land Cruiser|Korando|Toyota|Lexus|tank\s*[47]00|ZEEKR|Leopard|Monjaro|\bBYD\b|\bAudi\b|中国找车|综合找车|柴油皮卡|按预算找车|订单进口|中国车源|油电混动|经济型四驱|轿车|SUV|找车服务|两驱混动|二手|旧车|低里程|бу авто|подержан|хуучин|\bused\b',re.I)
WANT_USED = re.compile(r'二手|低里程|中古车|旧车|хуучин|подержан|\bused\b',re.I)
WANT_NEW = re.compile(r'全新|新车|未上牌|brand new|шинэ машин|новый автомобиль',re.I)

def classify(value):
    text = re.sub('不要二手|不考虑二手|不要新车|不要全新|非全新','',value or '')
    if TRUCK.search(text) and not re.search('皮卡|pickup',text,re.I): return 'Derek'
    if WANT_USED.search(text) and not WANT_NEW.search(text): return 'Frank'
    if WANT_NEW.search(text) and not WANT_USED.search(text): return 'Henry'
    if NEW.search(text): return 'Henry'
    return 'Frank' if USED.search(text) else ''

def route(r):
    model,need = r.get('model',''),r.get('need','')
    saved = (r.get('edits') or [{}])[0]
    if saved.get('salesAssignment') in TEAMS and not r.get('locked'):
        return saved['salesAssignment']
    owner = classify(model)
    # 当前明确车况比品牌默认值更重要。首询广告和实际意向分开保存。
    if owner!='Derek' and not saved.get('manualModel'):
        choice = re.search(r'(?:想要|客户要|转问|改要|只要|求购|找一台|想买|希望买|要买|想找|需要)([^。，；！？\n]{0,30})',need)
        if choice:
            request = choice.group(1)
            if TRUCK.search(request) or WANT_USED.search(request) or WANT_NEW.search(request):
                owner = classify(request) or owner
    if owner: return owner
    if model in ('系统通知','限时消息','身份待核','核对同尾号'): return ''
    for m in reversed(r.get('dialog') or []):
        if m.get('side')!='in' or '摘要' in m.get('kind',''): continue
        owner = classify(m.get('zh') or '') or classify(m.get('original') or '')
        if owner: return owner
    return classify(need) or (classify(r.get('firstAdModel')) if r.get('firstAdVerified') else '')

def missing(dialog):
    # 仅摘要或缺一边的收发均待补。重复索引与同一时刻的逐句原文不重复计数。
    seen=set()
    gaps=set()
    for m in dialog:
        if m.get('side') not in ('in','out') or re.search('回执|核查|内部|草稿|自动问候|邀约记录|附件记录', m.get('kind','')): continue
        t=(m['side'],last_turn._at(m.get('at')))
        src=(m.get('original') or '').strip()
        zh=(m.get('zh') or '').strip()
        if not src or not zh or re.search('待译|待补译|待复听|仅摘要',zh) or '摘要' in m.get('kind',''):
            gaps.add((t,src,zh))
        else: seen.add(t)
    return sum(1 for k,src,zh in gaps if src or not zh or len(k[1])!=16 or k not in seen)

def after_first(r):
    # 首接后只回一句“好”也交给人看，绝不凭这个标记发信。
    from 首接 import START
    from 首接话术 import TEMPLATES
    stamp=last_turn._at(r.get('lastAt'))
    if len(stamp)!=16 or stamp<START:return False
    return any(m.get('side')=='out' and START<=last_turn._at(m.get('at'))<=stamp and
               m.get('state') in last_turn._SENT and
               (m.get('original') or '').strip().startswith(tuple(t[0] for t in TEMPLATES.values()))
               for m in r.get('dialog') or [])

def api_return(r):
    """A later, verified customer reply must remain visible after translation.

    This changes the human work list only. It never changes contact or send permissions.
    """
    if (r.get('waLinked') is not True or r.get('salesVisible') is not True or
            r.get('lastSide')!='in' or r.get('lastCheck')!='verify' or r.get('lastProtected') or
            r.get('guard') not in (None,'','待核') or r.get('locked') or
            r.get('category') in ('stop','manual','done') or
            (r.get('edits') or [{}])[0].get('category') in ('stop','hold','manual')):
        return False
    at=last_turn._at(r.get('lastAt'))
    out=last_turn._at(r.get('lastOut'))
    if len(at)!=16 or len(out)!=16 or at<=out or at!=last_turn._at(r.get('lastIn')):
        return False
    import whatsapp_events
    observed={m.get('original') for a in r.get('acts') or []
              if a.get('archiveOnly') and a.get('confirmed') and a.get('inbound')
              for m in a.get('dialog') or [] if m.get('side')=='in' and
              m.get('source')==whatsapp_events.SOURCE and m.get('at')==at and m.get('original')}
    return any(m.get('side')=='in' and m.get('at')==at and m.get('original') in observed
               and not last_turn._AUTO_ACK.fullmatch(m.get('zh') or m['original'])
               and not re.fullmatch(r'(?:已|我们已)收到您?的?(?:消息|信息)[。！! .]*',m.get('zh') or m['original'])
               and not last_turn._UNCLEAR.search(m.get('zh') or m['original'])
               for m in r.get('dialog') or [])

def annotate(r, returning=None):
    import 首接
    owner=route(r)
    if returning in TEAMS and (r.get('edits') or [{}])[0].get('salesAssignment') not in TEAMS:
        owner=returning
    guard,category,lock=r.get('guard'),r.get('category'),r.get('locked')
    side,check=r.get('lastSide'),r.get('lastCheck')
    if category=='stop' or lock=='停止跟进' or guard in ('停联','起点前','求职'): stage='已停联'
    elif lock=='明确暂停' or guard in ('暂停','表内暂停','旧价') or (category=='hold' and (r.get('edits') or [{}])[0].get('category')=='hold'): stage='暂停'
    elif lock or r.get('lastProtected') or category=='manual': stage='待核对'
    elif side=='in' and returning in TEAMS and check in ('reply','verify'): stage='待人工回复'
    elif side=='in' and check=='verify' and (after_first(r) or api_return(r)): stage='待人工回复'
    elif side=='in' and check=='reply' and 首接.eligible(r): stage='待首接'
    elif side=='in' and check=='reply': stage='待人工回复'
    elif category=='done': stage='已完成'
    elif category in ('supply','progress') or r.get('demandAction'): stage='待核对'
    elif r.get('pendingReceipt') and side=='out': stage='待送达'
    elif side=='out' and check=='out': stage='等客户'
    else: stage='待核对'
    r.update(salesOwner=owner,salesCategory=TEAMS.get(owner,'待分配'),salesStage=stage,
             returnReminder=bool(returning and stage=='待人工回复'),handoff=stage=='待人工回复',translationMissing=missing(r.get('dialog') or []))
    return r

def annotate_all(rows):
    import 回访
    returned=回访.return_map(rows)
    for r in rows: annotate(r,returned.get(r.get('key')))
    return rows
