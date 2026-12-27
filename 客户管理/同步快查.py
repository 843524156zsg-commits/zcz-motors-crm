"""核实最近会话变动。只读本机归档，不访问外部、不取代 WhatsApp 实查。"""
import datetime as dt
import sys,json,re
import crm
import shift
def start_window(now=lambda:dt.datetime.now(crm.NZ),sleep=None,
                 registered=lambda slot:shift.syncfile(slot).exists()):
    """立即返回真实开始分钟。同一分钟可能另有新消息，不能等到下一分钟再冒充新一轮。"""
    t=now()
    slot=shift.sync_ticket(t)
    return t,slot,registered(slot)

def brief(rows,key):
    """定位单个客户。省略完整号码和自由文本，不作为发信依据。"""
    if not re.fullmatch(r'[0-9]{1,4}-[0-9]{4}[A-Z]*',key):
        raise ValueError('请用完整客户编号，含区号及适用的字母后缀')
    matches=[r for r in rows if r.get('key')==key and not crm.is_test_number(r.get('phone'))]
    if len(matches)!=1:
        raise ValueError('编号未唯一匹配，需核对客户档案')
    row=matches[0]
    allowed=('key','priority','market','model','stage','firstInquiry','firstAdVerified',
             'lastAt','lastSide','receipt','guard','lastProtected','replyAccess','waLinked')
    return {k:re.sub(r'\+?\d(?:[\s().-]*\d){6,}','[号码]',v)[:56]
            if k in ('market','model','stage','guard') and isinstance(v,str) else v
            for k in allowed if (v:=row.get(k)) is not None}

def detect(rows,items,now):
    # 输入来自操作者已经目视的业务会话。拒绝用尾号匹配。
    book={}
    for row in rows:
        if row.get('waLinked') and row.get('phone'):
            book.setdefault(row['phone'],[]).append(row)
    if not isinstance(items,list) or len(items)>512:raise ValueError('请提供近期业务会话数组')
    changes=[]
    checked=0
    for n,item in enumerate(items):
        if not isinstance(item,list) or len(item)!=4 or not all(isinstance(t,str) for t in item):
            raise ValueError('每项为国际号码、本地时间、方向、原文')
        phone,at,side,body=item
        if crm.is_test_number(phone):continue
        checked+=1
        people=book.get(re.sub(r'[\s()\-\u200e\u200f]','',phone),[])
        if len(people)!=1:
            changes.append([n,'核实新号或重号']);continue
        person=people[0]
        key=person['key']
        if not re.fullmatch(r'\d{4}-\d\d-\d\dT\d\d:\d\d',at) or at>now or side not in ('in','已发送','已送达','已读') or not body.strip():
            changes.append([n,key,'核时间或正文']);continue
        found=next((m for m in person['dialog'] if m.get('at')==at and m.get('side')==('in' if side=='in' else 'out') and m.get('original','').strip()==body.strip() and m.get('zh') and m.get('kind') in ('对照译文','来信译文','语音听译')),None)
        if not found:changes.append([n,key,'新收发或待核'])
        elif side!='in' and found.get('state')!=side:changes.append([n,key,'核回执'])
    return {'核对数':checked,'需处理':changes}
def main():
    t=dt.datetime.now(crm.NZ)
    if len(sys.argv)==1:
        import sync_state
        t,slot,done=start_window()
        stamp, _, partial, *_ = sync_state._latest()
        out={'奥克兰':t.isoformat(timespec='minutes'),'同步时点':shift.stamp(slot),'已登记':done,'上次实查':stamp,'上轮部分':partial}
    elif sys.argv[1]=='brief' and len(sys.argv)==3:
        try:out=brief(crm.full_snapshot(include_phone=True)['rows'],sys.argv[2])
        except ValueError as e:raise SystemExit(str(e))
    elif sys.argv[1]=='diff':out=detect(crm.full_snapshot(include_phone=True)['rows'],json.load(sys.stdin),t.isoformat(timespec='minutes')[:16])
    elif sys.argv[1]=='receipt':
        import sync_state
        rows=crm.full_snapshot(include_phone=True)['rows']
        import handoff
        all_count=len(rows)
        rows=handoff.workspace({'rows':rows})['rows']
        s=sync_state.describe(rows,visible_only=True)
        out={k:s.get(k)for k in ('checked','slot','matched','expected','missing','unresolved','partial')}
        if 'failedAt' in s:out['failedAt']=s['failedAt']
        out.update(内部原档=all_count,客户=len(rows),已关联=sum(r['waLinked'] for r in rows),记录=sum(len(r['dialog'])for r in rows))
    else:raise ValueError('未知操作')
    print(json.dumps(out,ensure_ascii=False,separators=(',',':')))
if __name__=='__main__':main()
