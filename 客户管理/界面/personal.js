// 个人首页只筛选已获授权的团队档案。账号提示、查看范围和手工转派互不影响。
const salesPeople={Frank:'二手车',Derek:'卡车',Henry:'新车'}
const salesScopes={...salesPeople,team:'全员',unassigned:'待分配'}
const workFilters={inbox:'待处理',reply:'待人工回复',verify:'待核对',first:'待首接',demand:'重点需求',all:'全部客户'}
const salesName=r=>Object.hasOwn(salesPeople,r.salesOwner)?r.salesOwner:''
const salesScope=r=>salesName(r)||'unassigned'
const salesLabel=r=>salesName(r)||'待分配'
const isTeamSite=()=>typeof mobileRead==='function'
const viewerAccount=()=>Object.hasOwn(salesPeople,D?.viewerOwner)?D.viewerOwner:''
const viewerPref=()=> 'zcz.sales.v1.'+(/^[0-9a-f]{16}$/i.test(D?.viewerKey||'')?D.viewerKey:'local')
let localViewer=null
function personalDefault(){
 if(viewerAccount())return viewerAccount()
 const k=viewerPref()
 if(localViewer?.key===k)return localViewer.name
 const name=typeof desktopSalesPref==='function'?desktopSalesPref(k):''
 return Object.hasOwn(salesPeople,name)?name:''
}
function chooseViewer(name){
 if(viewerAccount()||!Object.hasOwn(salesPeople,name))return
 const key=viewerPref()
 localViewer={key,name}
 if(typeof desktopSalesPref==='function')desktopSalesPref(key,name)
 go('personal')
}
function personalLink(params){
 const scope=params.get('sales'),filter=params.get('work')
 return {...initial(),view:'personal',queue:'all',sales:Object.hasOwn(salesScopes,scope)?scope:'',
    work:Object.hasOwn(workFilters,filter)?filter:''}
}
function personalUrl(q){
 q.set('view','personal')
 if(S.sales)q.set('sales',S.sales)
 if(S.work)q.set('work',S.work)
}
function changePersonal(d){
 if(d.viewer)return chooseViewer(d.viewer)
 if(d.op==='changeViewer'){S.chooseViewer=!S.chooseViewer;return render()}
 if(d.op==='workMore'){S.limit+=PER;return render()}
 if(Object.hasOwn(salesScopes,d.sales)){
  S.sales=d.sales===personalDefault()?'':d.sales
  S.work='';S.chooseViewer=false
 }else if(Object.hasOwn(workFilters,d.work))S.work=d.work
 else return
 render(true)
}
// 有更新的收发索引时宁可标「待补」，也不把旧的有译文消息贴到新时间上。
function personalTime(value){
 if(validInquiryDate(value))return value
 return isTeamSite()?messageTime(value):latestTime(value)
}
function personalLine(m){
 if(!['in','out'].includes(m.side)||!m.kind||unconfirmedMessage(m)||
   /自动问候|自动欢迎|自动回复|广告正文|回执|草稿|待处理|失败|计划|拟回复|建议回复|摘要|记录|核查|手记|备注|内部|台账/.test(m.kind+' '+(m.state||'')))return false
 if(typeof chatMedia==='function'&&chatMedia(m))return chatRecord(m)
 return hasDialogue(m)||!!m.original?.trim()&&/原文|原话|译文|听译|翻译|待译|预填问句/.test(m.kind)
}
function personalIncoming(r){
 let at=personalTime(r.lastIn),line=null
 if(r.lastSide==='in'){
  const t=personalTime(r.lastAt)
  if(t>at)at=t
 }
 for(const m of r.dialog){
  if(m.side!=='in'||!personalLine(m))continue
  const t=personalTime(m.at)
  if(!t)continue
  if(t>=at){at=t;line=m}
 }
 return {at,line}
}
function personalStatus(r){
 const stage=r.salesStage||'待核对'
 const hold=r.locked||(['stop','done','manual'].includes(r.category)&&label[r.category])||
   (['暂停','已停联','已完成'].includes(stage)&&stage)
 const protectedRow=r.replyAccess==='blocked'||r.lastProtected||r.lastCheck==='protected'||waGuard(r)
 const guard=aqSingleTick(r)?'已发 · 待送达':hold||(protectedRow&&(r.guard||'受保护'))||''
 const reply=!hold&&r.handoff===true
 const first=!hold&&!reply&&stage==='待首接'
 const verify=!hold&&!reply&&!first&&(stage==='待核对'||stage==='待人工回复'||matchTurn(r,'gap'))
 const needs=demandItems(r),demand=!!(!hold&&demandAction(r)&&needs.length)
 const inbox=reply||verify||first||demand
 const rank=reply?0:verify?1:first?2:demand?3:!hold?4:5
 const state=hold|| (reply?'待人工回复':verify?'待核对':stage)
 return {r,rank,guard,state,needs,reply,verify,first,demand,inbox,all:true}
}
function personalList(scope,filter){
 const counts=Object.fromEntries(Object.keys(workFilters).map(k=>[k,0]))
 const totals=Object.fromEntries(Object.keys(salesScopes).map(k=>[k,0]))
 const list=[]
 for(const r of all){
  const who=salesScope(r)
  totals.team++;totals[who]++
  if(scope!=='team'&&scope!==who)continue
  const item=personalStatus(r)
  for(const k of Object.keys(counts))if(item[k])counts[k]++
  if(item[filter])list.push({...item,...personalIncoming(r)})
 }
 list.sort((a,b)=>a.rank-b.rank||b.at.localeCompare(a.at)||a.r.key.localeCompare(b.r.key))
 return {list,counts,totals}
}
function personalCard({r,at,line,guard,state,reply,first,verify,needs,demand}){
 const media=typeof historyLabel==='function'?historyLabel(line):''
 const raw=media&&!historyCaption(line)?'':line?.original?.trim()
 const zh=[media,line&&hasDialogue(line)?line.zh:''].filter(Boolean).join(' · ')
 const time=!at?'来信时间待核':at.length===10?at+' · 时刻待核':when(at)
 const model=(r.firstAdVerified&&r.firstAdModel)||r.model||'车型待核'
 const focus=needs.reduce((latest,d)=>!latest||(d.at||'')>(latest.at||'')?d:latest,null)
 const need=focus?.text||r.need
 const stageClass=reply?'reply':verify?'supply':first?'progress':guard?'manual':'waiting'
 const demandType=focus?demandKinds[focus.kind]:'需求'
 return `<button class="personalRow" data-work-row data-key="${E(r.key)}">
  <span class="personalWho">
   <span class="personalName">${flag(r.code)} <b>${waIdentity(r)}</b> ${E(countryName(r.code))}${r.sameTail?.length?'<span class="dupe">重号</span>':''}</span>
   <strong>${E(model)}</strong>
   <small>${E([salesLabel(r),r.salesCategory!=='待分配'&&r.salesCategory,r.alias].filter(Boolean).join(' · '))}</small>
  </span>
  <span class="personalWords">
   <span class="personalMeta">${pill(stageClass,state)}${guard&&guard!==state?pill('manual',guard):''}
    ${demand?'<small class="workKey">重点需求</small>':''}
    ${r.translationMissing>0?'<small>待译 '+E(r.translationMissing)+' 条</small>':''}
    <time>${E(time)}</time></span>
   <span class="personalZh">${zh?E(zh):line?'中文待补':'来信内容待核'}</span>
   ${raw?'<bdi dir="auto">'+E(raw)+'</bdi>':media?'<small>查看完整对话</small>':'<small>未留逐字原文</small>'}
   ${need?'<span class="workNeed"><b>'+E(demandType)+'</b> '+E(need)+'</span>':''}
   ${line&&/摘录|片段/.test(line.kind)?'<small>仅留摘录</small>':''}
  </span>${ic('right')}</button>`
}
function personalAnchor(){
 const top=$('header')?.getBoundingClientRect().bottom||0
 const row=[...root.querySelectorAll('[data-work-row]')].find(n=>n.getBoundingClientRect().bottom>top)
 return row&&{key:row.dataset.key,top:row.getBoundingClientRect().top}
}
function renderPersonal(reset,preserve){
 const mine=personalDefault(),scope=S.sales||mine||(isTeamSite()?'team':'Frank')
 const filter=S.work||(scope==='unassigned'?'all':'inbox')
 const {list,counts,totals}=personalList(scope,filter)
 shown=list.map(x=>x.r)
 if(!wide||!rowNow()){selected='';wide=false}
 const idx=shown.findIndex(r=>r.key===(preserve?.work?.key||selected))
 S.limit=Math.max(reset?PER:S.limit||PER,idx+1)
 const more=list.length-S.limit
 const title=Object.hasOwn(salesPeople,scope)?scope+' 的工作台':scope==='team'?'团队工作台':'待分配客户'
 const menu=Object.entries(salesScopes).map(([k,t])=>
  `<button data-sales="${k}" aria-pressed="${scope===k}">${salesPeople[k]?`<b>${k}</b><small>${t}</small>`:t}<span>${totals[k]}</span></button>`).join('')
 const filters=Object.entries(workFilters).filter(([k])=>k!=='first'||counts.first).map(([k,t])=>
  `<button data-work="${k}" aria-pressed="${filter===k}">${t} <b>${counts[k]}</b></button>`).join('')
 const choose=!viewerAccount()&&(!mine||S.chooseViewer)
 const pick=choose?`<div class="workPick"><strong>选择我的首页</strong>
  ${Object.keys(salesPeople).map(name=>`<button data-viewer="${name}" aria-pressed="${mine===name}">${name}</button>`).join('')}
  <small>${isTeamSite()?'仅在本页有效，可随时切换':'仅在本机记住，可随时切换'}</small></div>`:''
 const empty=D.awaitingHandoff?'正在等待新的客户名单':!all.length?'暂时没有客户档案符合显示条件':!counts.all?'该分组暂无客户':filter==='inbox'?'暂时没有待处理的来信或需求':'当前筛选没有符合的客户'
 const fallback=counts.all&&filter!=='all'?`<button data-work="all">查看本组全部 ${counts.all} 位客户</button>`:scope!=='team'&&all.length?'<button data-sales="team">查看全员</button>':''
 document.body.classList.toggle('wide',wide)
 nav();updateLink()
 root.innerHTML=`<section id="personalList" aria-label="个人工作台">
  <div class="bar workHeading"><h1>${title}</h1><div class="btns">
   ${!viewerAccount()&&mine?'<button data-op="changeViewer">更换首页</button>':''}
   <button data-view="${isTeamSite()?'messages':'latest'}">${ic('chat')}最新消息</button></div></div>
  <div class="workHint"><button class="turnSyncMini" data-op="syncReport"></button>
   <small>奥克兰时间 · 仅显示我方回复后客户再次来信的档案</small></div>
  ${pick}<div class="workScopes" role="group" aria-label="按销售人员查看">${menu}</div>
  <div class="panel"><div class="workFilters" role="group" aria-label="按待办筛选">${filters}</div>
   <div class="workLegend"><span role="status">${list.length} 位客户 · 交接优先，组内按来信时间倒序</span>
    ${scope==='unassigned'?'<span>打开客户，在「记录跟进」中选择负责人</span>':''}</div>
   ${list.slice(0,S.limit).map(personalCard).join('')||'<div class="empty">'+empty+fallback+'</div>'}
   ${more>0?'<button class="workMore" data-op="workMore">再看 '+Math.min(PER,more)+' 位客户</button>':''}
  </div></section><section id="detail" class="panel"></section>`
 if(wide)detail(preserve?.key===selected?preserve.mode:'ask')
 paintSync()
 if(reset)window.scrollTo(0,0)
}

// 空值表示仅保存跟进，不把旧的档案负责人当作新转派。显式选择同名负责人也可以转派。
const transferEnabled=(r,type)=>type==='edit'&&!!r&&!r.locked&&Object.hasOwn(r,'salesOwner')
function transferOwnerField(r,choices){
 return `<label class="third">负责人<select name="owner">${opt({'':'保持原分工 · '+(r.owner||'待分配'),...choices},'')}</select></label>`
}
function setSalesTransfer(obj,r,type){
 if(transferEnabled(r,type)&&Object.hasOwn(salesPeople,obj.owner)&&D.roles.includes(obj.owner))
   obj.transferSales=true
}
