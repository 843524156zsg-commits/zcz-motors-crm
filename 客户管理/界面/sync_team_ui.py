"""Merge the personal dashboard into a workbench without replacing its transport or controls.

Usage: python3 -B 界面/sync_team_ui.py 手机私有版/ui/workbench
Then build and test the team site separately. This command does not publish.
"""
from pathlib import Path
from sys import argv

SOURCE = Path(__file__).resolve().parent


def add_ui(folder):
    mobile = (folder / 'phone.js').is_file()
    if not mobile:
        raise ValueError('请选择手机私有版/ui/workbench')
    changes = {n: (SOURCE / n).read_text() for n in ('personal.js', 'personal.css')}

    # The scoped team site already has its own authenticated transport and queue.
    # Avoid replaying the migration for a pre-scope UI on those files.
    if 'function handoffSnapshot(' in (folder / 'app.js').read_text():
        for name in ('personal.js', 'personal.css', 'markets.js', 'insights.js'):
            target = folder / name
            text = (SOURCE / name).read_text()
            if target.read_text() != text:
                target.write_text(text)
                print('更新', name)
        return

    def edit(name, operations):
        text = (folder / name).read_text()
        for old, new in operations:
            if text.count(new) == 1 and (old in new or old not in text):
                continue
            if text.count(old) != 1:
                raise ValueError(f'{name} 的原版已变动，请核对 {old[:34]}')
            text = text.replace(old, new)
        changes[name] = text

    edit('shell.html', [('</style>', '/*personal.css*/</style>'),
                        ('/*app.js*/', '/*personal.js*/\n/*app.js*/')])

    desk = """// 分工由服务端提供。旧快照继续显示原消息页，不根据客户文字推断负责人。
const salesReady=()=>!all.length||all.some(r=>Object.hasOwn(r,'salesOwner'))
function viewerMeta(headers,source={}){
 const owner=headers?.get?.('X-Zcz-Viewer')||source.viewerOwner
 const key=headers?.get?.('X-Zcz-Viewer-Key')||source.viewerKey
 return {viewerOwner:['Frank','Derek','Henry'].includes(owner)?owner:'',
         viewerKey:/^[0-9a-f]{16}$/i.test(key||'')?key:''}
}
function activeViewerChanged(a,b){
 return !!a&&(a.viewerKey!==b.viewerKey||a.viewerOwner!==b.viewerOwner)
}
"""
    edit('desk.js', [
        ('function deskUrl(){', desk+'function deskUrl(){'),
        ("const q=new URLSearchParams()\n if(deskOn()){",
         "const q=new URLSearchParams()\n if(S.view==='personal')personalUrl(q)\n else if(deskOn()){"),
        ("function restoreDesk(params){", """function restoreDesk(params){
 if(!OFFLINE&&salesReady()&&(params.get('view')==='personal'||(!params.toString()&&!location.hash)))return personalLink(params)"""),
        ("${ic('back')}${S.view==='messages'?",
         "${ic('back')}${S.view==='personal'?'返回工作台':"+"S.view==='messages'?"),
        ("selected=next.key;tab='chat';cs=cq='';page=", "selected=next.key;tab='chat';cs=S.view==='personal'?'pair':'';cq='';page="),
    ])
    app = [
        ("const pick=(k,t,choices,w='',lock=false)=>`<label", "const pick=(k,t,choices,w='',lock=false)=>k==='owner'&&transferEnabled(r,type)?transferOwnerField(r,choices):`<label"),
        (" if(type!=='add')obj.key=old.key", " if(type!=='add')obj.key=old.key\n setSalesTransfer(obj,old,type)"),
        ("const nz=()=>new Intl.DateTimeFormat", "const nzClock=new Intl.DateTimeFormat"),
        ("hourCycle:'h23'}).format(new Date()).replace(' ','T')", "hourCycle:'h23'})\nconst nz=()=>nzClock.format(new Date()).replace(' ','T')"),
        (r'''(S.view==='demands'&&r.demandNext)||r.next||'').replace(/^Frank\s*/u,r.owner==="Frank"?"":"Frank ")''',
          "(S.view==='demands'&&r.demandNext)||r.next||'')"),
        ("r.original,r.owner,r.tags", "r.original,r.owner,r.salesOwner,r.salesCategory,r.salesStage,r.tags"),
        ("n.innerHTML=item(", "n.innerHTML=(!OFFLINE&&salesReady()?item('personal','home','个人工作台'):'')+item("),
        ("const chatAt=m=>S.view", "const chatAt=m=>S.view==='personal'&&personalTime(m.at)||S.view"),
        ("filter(m=>hasDialogue(m)||S.view", "filter(m=>hasDialogue(m)||S.view==='personal'&&personalLine(m)||S.view"),
        ("box.innerHTML=threadHTML(found,r,lines)\n box.scrollTop=0",
         "box.innerHTML=threadHTML(found,r,lines)\n box.scrollTop=S.view==='personal'&&!cq?box.scrollHeight:0"),
        ("selected=k;wide=full;tab='chat';cs='';cq=''", "selected=k;wide=full;tab='chat';cs=S.view==='personal'?'pair':'';cq=''"),
        ("if(demands)return renderDemands(reset,preserve)", "if(S.view==='personal')return renderPersonal(reset,preserve)\n if(demands)return renderDemands(reset,preserve)"),
        (" if(S.view==='demands'){\n  if(state.y>8)", " if(S.view==='personal'&&state.y>8)state.work=personalAnchor()\n if(S.view==='demands'){\n  if(state.y>8)"),
        (" if(s.demand){", """ if(s.work){
  const el=[...root.querySelectorAll('[data-work-row]')].find(n=>n.dataset.key===s.work.key)
  if(el)window.scrollBy(0,el.getBoundingClientRect().top-s.work.top)
 }
 if(s.demand){"""),
        ("const signature=JSON.stringify(response.rows)", """if(!Array.isArray(response.roles))response.roles=[...new Set(response.rows.map(r=>r.owner).filter(Boolean))]
 const switched=activeViewerChanged(D,response)
 if(switched){
  mobileRetries.clear();mobileHistory=[];if(mSheet.open)mSheet.close()
  aqState.drafts.clear();aqState.items=[];aqState.seq++;aqState.loaded=false
  beforeSearch=null;selected='';wide=false;tab='chat';cq=cs='';$('#q').value=''
  S={...initial(),view:'personal',queue:'all'}
 }
 const signature=JSON.stringify(response.rows)"""),
        ("const repaint=!D||after||", "const repaint=!D||switched||JSON.stringify(D.roles)!==JSON.stringify(response.roles)||after||"),
        ("const saved=D&&!after?keepWorkspace():null", "const saved=D&&!after&&!switched?keepWorkspace():null"),
        ("selected=id;wide=true;page=", "selected=id;wide=true;cs=S.view==='personal'?'pair':'';page="),
        ("if(wide&&S.view==='demands'){", "if(wide&&['demands','personal'].includes(S.view)){"),
        ("const row=[...root.querySelectorAll('[data-demand-row]')]", "const row=[...root.querySelectorAll(S.view==='personal'?'[data-work-row]':'[data-demand-row]')]"),
        (" if(k==='goPriority'&&demandActionsReady())", """ if(S.view==='personal'&&(d.viewer||d.sales||d.work||k==='changeViewer'||k==='workMore'))return changePersonal(d)
 if(k==='goPriority'&&demandActionsReady())"""),
        ("(wide||S.view!=='demands')", "(wide||!['demands','personal'].includes(S.view))"),
        ("<h3>从国家找到一位客户</h3>", """<h3>个人工作台</h3><p>Frank 跟进各市场二手车，Derek 跟进卡车，Henry 跟进五菱、中兴、福顺等新车。点「待分配」可查看所有尚未分工的客户。切换查看范围不会改变权限。转派请打开客户，在「记录跟进」中选择负责人并保存。</p><p>AI 只接待符合条件的新客首条来信。第二条来信即交真人。Frank、Henry 和 Derek 都可为当前客户写中文原话，含报价也可直接点「代我回复」。只将这条内容按客户实际用语逐句直译，不润色、不增删，不补问候、问题或条件。</p>
 <h3>从国家找到一位客户</h3>"""),
        ("${pick('owner','负责人',values(D.roles),'third',r.locked)}", """${pick('owner','负责人',values(D.roles),'third',r.locked)}
 ${!add&&Object.hasOwn(r,'salesOwner')?`<div class="muted">当前销售分工 · ${E(salesLabel(r))} · ${E(r.salesCategory||'待核')}${r.locked?'':'。手工转派请选择负责人并保存。'}</div>`:''}"""),
        ("[['负责人',r.owner],['跟进状态'", "[...(Object.hasOwn(r,'salesOwner')?[['销售分工',salesLabel(r)],['接待进度',r.salesStage]]:[]),['负责人',r.owner],['跟进状态'"),
        (" +${r.code} · 当前意向", " +${r.code}${Object.hasOwn(r,'salesOwner')?' · '+E(salesLabel(r))+' · '+E(r.salesStage):''} · 当前意向"),
    ]
    app.append(("!Array.isArray(response?.rows)||!response.rows.length||", "!Array.isArray(response?.rows)||(all.length&&!response.rows.length)||"))
    edit('app.js', app)
    changes['app.js']='\n'.join(line for line in changes['app.js'].split('\n')
                               if 'state.undo=' not in line and 's.undo===' not in line)
    assistant = (folder / 'assistant.js').read_text()
    start = assistant.find('function aqOffer(')
    end = assistant.find('// 只解释已经被拦下',start)
    if start != -1 and end<0:
        raise ValueError('旧报价快捷填充区已更改，请核查。')
    amods = []
    if start!=-1:
        amods.append((assistant[start:end], '// 不在代回框预填旧报价。\n'))
    for left,right,insert in [
        (" ${mode!=='ask'&&!blocked&&aqOffer(r)?", " <textarea id=", """ ${mode!=='ask'?'<div class="workTranslation">按客户实际用语逐句直译，不润色、不增删，不加问候、问题或条件。金额、币种和交付地点按原文保留。</div>':''}
"""),
        (" if(conflict", " if(stale){", " // 交车地不符时要求人工修正，保留原输入。\n"),
        (" if(d.aq==='askCity'", " if(d.aq==='review'){", " // 不用预设问题或旧报价改写操作员输入。\n")
    ]:
        a=assistant.find(left)
        if a<0:
            if insert not in assistant:raise ValueError('原中文交办界面已变动')
            continue
        b=assistant.index(right,a)
        amods.append((assistant[a:b],insert))
    amods.extend([
        ('用中文写想回复客户的内容。涉及报价请写明币种和交车地点。','写下要发给客户的中文原话。'),
        ('请按我下面的意思写出外语草稿并附中文。','输入中文原话，逐句翻译并附中文回译。'),
        ('点击后排队翻译，核对后通过 WhatsApp 发给此客户。','点击即授权发送本客这条文字，可含报价。系统核对收件人和联系权限后通过 WhatsApp 发送。'),
        ('，或只询问客户的收车地点。','，修改后再交办。'),
        (' r.replyAccess,r.lastAt,r.lastSide,r.lastExcerpt,r.dialog]', ' r.replyAccess,r.salesOwner,r.handoff,r.salesStage,r.lastAt,r.lastSide,r.lastExcerpt,r.dialog]'),
    ])
    amods.append(("   aqState.items=data.items.filter", """   if(D&&(data.viewerKey||data.viewerOwner)){
    const viewer=viewerMeta(null,data)
    if(D.viewerKey&&viewer.viewerKey&&D.viewerKey!==viewer.viewerKey){refresh(true);return}
    if(!D.viewerKey&&!D.viewerOwner&&(viewer.viewerKey||viewer.viewerOwner)){
     Object.assign(D,viewer)
     if(S.view==='personal'&&!wide&&!S.sales&&!ed.open)render()
    }
   }
   aqState.items=data.items.filter"""))
    edit('assistant.js',amods)
    edit('phone.js', [
            ("if(res.status===204&&D&&headers['X-Zcz-Revision'])return null\n return {data:await res.json(),digest:",
             """if(res.status===204&&D&&headers['X-Zcz-Revision']){
  const viewer=viewerMeta(res.headers)
  if((viewer.viewerKey||viewer.viewerOwner)&&activeViewerChanged(D,viewer))return mobileRead(true)
  return null
 }
 const data=await res.json()
 Object.assign(data,viewerMeta(res.headers,data))
 return {data,digest:"""),
            ("const active=S.view==='messages'?", "const active=S.view==='personal'?'personal':S.view==='messages'?"),
            ("if(tabs.dataset.section===active && tabs.innerHTML)return", """const personal=String(salesReady())
 if(tabs.dataset.section===active&&tabs.dataset.personal===personal&&tabs.innerHTML)return
 tabs.dataset.personal=personal"""),
            ("tabs.innerHTML=tab('messages'", """tabs.innerHTML=(salesReady()?tab('personal','home','首页','data-view="personal"'):'')+tab('messages'"""),
        ])
    for name,text in changes.items():
        path=folder/name
        if not path.exists() or path.read_text()!=text:
            path.write_text(text)
            print('更新',name)


if __name__=='__main__':
    if len(argv)!=2:
        raise SystemExit('请指定手机私有版/ui/workbench 文件夹')
    add_ui(Path(argv[1]).resolve())
