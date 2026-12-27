"""将原始收件箱和三人的可见销售工作台分开。不要在采集、首接或历史归档前过滤。"""
import re
import last_turn as lt

_IGNORE = re.compile(r'系统通知|广告正文|送达回执|自动回复|自动问候|自动欢迎|内部|回执|核查记录|草稿|未发出|未发送|拟稿|建议回复|待发送|发送失败|占位|仅手机可见|已撤回|已删除|加密通知|原文与摘要')
def _direction(m):
    side=m.get('side')
    state=m.get('state') or ''
    kind=m.get('kind') or ''
    src=(m.get('original') or '').strip()
    zh=(m.get('zh') or '').strip()
    if side not in ('in','out') or _IGNORE.search(kind) or not (src or zh):return ''
    if state in lt._PENDING or state in ('草稿','失败','发送失败','未发送','待核发送'):return ''
    if (src or zh).startswith(('仅自动问候','自动问候','广告自动','自动回复','自动欢迎','仅回执','仅核查')):return ''
    if lt._UNSENT.search(zh or src) or lt._RECEIPT.search(kind):return ''
    if side=='in':
        if state in lt._SENT or lt._AUTO_ACK.match(zh or src) or (not src and lt._UNCLEAR.search(zh)):return ''
        # 收发摘要没有独立方向。沟通摘要仅在有已确认的单向时间证据时保留。
        return 'in' if src or kind in ('语音听译','语音摘录译文','来信译文','沟通摘要','媒体来信') else ''
    if state in lt._SENT:return 'out'
    if not state and src and kind=='对照译文' and ('会话复核' in (m.get('source') or '') or re.search(r'\.md L[0-9]+$',m.get('source') or '')):return 'out'
    return ''

def qualified_at(row,dialog=None):
    if row.get('firstInquiryStatus')=='excluded':return ''
    msgs=row.get('dialog') if dialog is None else dialog
    if not msgs:return ''
    rounds={}
    for m in msgs:
        at=lt._at(m.get('at'))
        if len(at)!=16:continue
        d=_direction(m)
        if d:rounds.setdefault(at,[]).append((d,m))
    phase=0
    for stamp,events in sorted(rounds.items()):
        sides=set(d for d,_ in events)
        if len(sides)>1:
            # 不把两份来源碰巧同分钟的消息拼出一次来回。只信同一份有序原文。
            sources={m.get('source') for _,m in events}
            if len(sources)!=1 or not next(iter(sources)) or any(not m.get('original') or '摘要' in (m.get('kind') or '') for _,m in events):
                if phase==2:return stamp
                if phase==0:phase=1
                continue
        for d,m in events:
            if d==('out' if phase==1 else 'in'):
                phase+=1
                if phase==3:return stamp
    return ''

def one_offs(data):
    import json
    path=data/'手动直达.json'
    return json.loads(path.read_text()) if path.is_file() else {}

def allow_direct(row,allow):
    # 仅限本人点名、已查原会话的确切号码，不能仅凭尾号解锁，换号或新来信立即失效。
    import crm
    k=row['key']
    return bool(k in allow and not row.get('salesVisible') and row.get('waLinked') and
                not row.get('locked') and row.get('category')=='reply' and
                allow[k]==crm.signature([k,row.get('phone'),row.get('lastIn')]))

def lookup_enabled():
    import crm
    return (crm.DATA/'全号检索启用').is_file()

def lookup_allowed(row):
    return bool(row.get('waLinked') and row.get('phone') and
                row.get('firstInquiryStatus')!='excluded')

def workspace(model,lookup=False):
    rows=[]; direct=[]
    for row in model['rows']:
        when=qualified_at(row)
        if not when:
            if row.get('directOnly') and row.get('waLinked'):
                direct.append(dict(row,salesVisible=False,handoff=False,returnReminder=False))
            elif lookup and lookup_allowed(row):
                direct.append(dict(row,salesVisible=False,handoff=False,returnReminder=False,
                                   directOnly=True,lookupOnly=True,replyAccess='blocked'))
            continue
        row.pop('directOnly',None)
        row.pop('lookupOnly',None)
        row.update(salesVisible=True, qualifiedAt=when)
        rows.append(row)
    # 不向任何展示或统计出口泄漏未过首接的编号、总数和待办。
    data=dict(model,rows=rows,directRows=direct,index=len(rows),tracked=len(rows),handoffFilter=1)
    if 'syncState' in data:
        import sync_state
        data['syncState']=sync_state.describe(rows,visible_only=True)
    return data
