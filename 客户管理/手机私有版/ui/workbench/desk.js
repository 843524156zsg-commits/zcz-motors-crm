// 所有计数以档案为单位。市场依号码归属，意向、通话、工作队列可以交叉。
const regions=[['992','杜尚别','Asia/Dushanbe'],['976','乌兰巴托','Asia/Ulaanbaatar'],['93','喀布尔','Asia/Kabul']]
const deskViews=['home','clients']
const deskOn=()=>deskViews.includes(S.view)
const inCountry=(r,code)=>!code||r.code===code
const onModel=(r,model)=>!model||r.groups.includes(model)
const inVariant=(r,model,v)=>!v||!!model&&r.specs[model]?.includes(v)
const orderByCount=m=>[...m.entries()].sort((a,b)=>b[1]-a[1]||a[0].localeCompare(b[0],'zh-CN'))
function countsFor(rows,field){
 const m=new Map()
 for(const r of rows)for(const name of new Set(field(r)))m.set(name,1+(m.get(name)||0))
 return orderByCount(m)
}
function prepareDesk(rows){
 const byTail=new Map()
 for(const r of rows){
   r.groups=modelGroups(r)
   r.specs=Object.fromEntries(r.groups.map(g=>[g,marketVariants(r,g)]))
   const k=r.tail.slice(0,4)
   if(!byTail.has(k))byTail.set(k,[])
   byTail.get(k).push(r.key)
 }
 for(const r of rows)r.sameTail=byTail.get(r.tail.slice(0,4)).filter(k=>k!==r.key)
}
const focusTypes={frank:'Frank 待办',team:'团队待办',videos:'待通话',trade:'车行 / 批量',source:'明确找车',budget:'已给预算',finance:'付款 / 分期',dates:'到期复查',review:'复联待核',manual:'人工接手',hold:'待核或暂停',stop:'停止跟进',done:'跟进完成',star:'已加星标',linked:'已关联 WhatsApp',unlinked:'待关联 WhatsApp',collision:'有同尾号'}
function urgent(r){return ['催拨','等约','未接','已约'].includes(r.call)}
function deskQueues(){
 const signal=(r,k)=>insightMatch(r,'all|signal|'+k)
 return {
   frank:r=>r.owner==='Frank'&&dash.includes(r.category),
   team:r=>r.owner!=='Frank'&&dash.includes(r.category),
   trade:r=>signal(r,'trade')||signal(r,'batch'),
   source:r=>signal(r,'source')||(!['stop','done'].includes(r.category)&&r.dealStage==='找车核价'),
   budget:r=>signal(r,'budget'),finance:r=>signal(r,'finance'),
   linked:r=>!!waNumber(r),unlinked:r=>!waNumber(r),collision:r=>!!r.sameTail.length
 }
}
function cityTime(tz){
 return new Intl.DateTimeFormat('zh-CN',{timeZone:tz,hourCycle:'h23',hour:'2-digit',minute:'2-digit'}).format(new Date())
}
function deskBar(){
 const scoped=all.filter(r=>inCountry(r,S.code))
 const modelRows=scoped.filter(r=>onModel(r,S.model))
 const modelCounts=countsFor(scoped,r=>r.groups)
 const choices=S.model?countsFor(modelRows,r=>r.specs[S.model]||[]):[]
 const region=(code,title,sub,rows)=>`<button class="region" data-region="${E(code)}" aria-pressed="${S.code===code}">
  <span>${code?flag(code):ic('people')}${E(title)} <b>${rows.length}</b></span>
  <small>${sub?'<span data-city="'+E(code)+'">'+E(sub)+'</span> · ':''}待办 ${count('focus',rows)}</small></button>`
 const extra=tree.filter(t=>!regions.some(([code])=>t.code===code))
 const moreRegion=extra.find(t=>S.code===t.code)
 const main=regions.map(([code,city,tz])=>{
   const rows=all.filter(r=>r.code===code)
   return rows.length?region(code,countryName(code),OFFLINE?'+'+code:city+' '+cityTime(tz),rows):''
 }).join('')
 const extraSlot=extra.length?`<label class="region extra" aria-label="其他国家和区号" data-current="${!!moreRegion}">
  <span>${moreRegion?E(moreRegion.code==='7'?'+7 待核':moreRegion.name):'其他地区'} <b>${moreRegion?.count??extra.reduce((a,x)=>a+x.count,0)}</b>${ic('down')}</span>
  <small>${moreRegion?'待办 '+count('focus',scoped):extra.length+' 个区号'}</small>
  <select aria-label="选择其他地区" id="extraRegion">${opt({'':'所有地区',...Object.fromEntries(extra.map(t=>[t.code,t.name+' · '+t.count]))},S.code)}</select></label>`:''
 const mainModels=modelCounts.slice(0,5)
 if(S.model&&!mainModels.some(([m])=>m===S.model))mainModels.splice(4,0,[S.model,modelRows.length])
 const chip=(attr,active,name,total)=>`<button ${attr} aria-pressed="${active}">${E(name)} <b>${total}</b></button>`
 const first=chip('data-model=""',!S.model,'全部车型',scoped.length)
 const more=modelCounts.length>5?`<button class="openmodels" data-op="chooseModel">选车型 · ${modelCounts.length}${ic('down')}</button>`:''
 const models=mainModels.map(([m,n])=>chip('data-model="'+E(m)+'"',S.model===m,m,n)).join('')
 const vars=choices.length?`<div class="classify spec"><strong>配置</strong>${chip('data-spec=""',!S.spec,'不限',modelRows.length)}${choices.map(([v,n])=>chip('data-spec="'+E(v)+'"',v===S.spec,v,n)).join('')}</div>`:''
 return `<div class="regions">${region('','全部客户',tree.length+' 个区号',all)}${main}${extraSlot}</div>
 <section class="facets"><div class="classify">${first}${models}${more}</div>${vars}${gradeToolbar()}</section>`
}
function modelPicker(){
 const scope=all.filter(r=>inCountry(r,S.code))
 const models=countsFor(scope,r=>r.groups)
 const row=(m,n)=>{
   const a=scope.filter(r=>onModel(r,m))
   const extra=countsFor(a,r=>r.specs[m]||[]).map(([v])=>v).join(' ')
   return `<button data-model="${E(m)}" data-terms="${E(clean([m,extra,...a.map(r=>r.model)].join('|')))}">
     <span><strong>${E(m)}</strong><small>${E(extra||'查看全部配置')}</small></span>
     <span><b>${n} 人</b><small>待办 ${count('focus',a)}</small></span></button>`
 }
 ed.innerHTML=`<div class="cap bar"><h2>${E(S.code?countryName(S.code):'全部地区')} · 选车型</h2>${ico('cancel','cross','关闭车型')}</div>
 <div class="pickSearch"><input type="search" id="modelFind" placeholder="搜车型、别名或配置" aria-label="搜索车型"></div>
 <div class="modelGrid">${models.map(([m,n])=>row(m,n)).join('')}</div><div class="pickerNote">一位客户可询问多款车。人数按客户编号去重。</div>`
 dirty=false;ed.showModal();$('#modelFind').focus()
 $('#modelFind').oninput=ev=>{
   ev.stopPropagation()
   const term=clean(ev.target.value)
   const items=[...ed.querySelectorAll('[data-terms]')]
   items.forEach(b=>b.hidden=!b.dataset.terms.includes(term))
   ed.querySelector('.pickerNote').textContent=items.some(b=>!b.hidden)?'点击车型查看客户。车型之间可能重叠。':'此地区没有匹配车型，换个关键词试试。'
 }
}
function deskStatus(base){
 const qs=[['all','全部'],['focus','待办'],['reply','待回复'],['supply','待补资料'],['progress','可推进'],['waiting','等客户']]
 const tile=([k,t])=>`<button class="${k}" data-queue="${k}" aria-pressed="${S.queue===k}"><span>${t}</span><b>${count(k,base)}</b></button>`
 return `<div class="workCounts">${qs.map(tile).join('')}</div>`
}
function workListTools(base,sorting){
 const extra=Object.entries(focusTypes).filter(([k])=>!OFFLINE||!['linked','unlinked'].includes(k))
 const choose=Object.fromEntries(extra.map(([k,t])=>[k,t+' · '+count(k,base)]))
 const selectedName=focusTypes[S.queue]||''
 const q=(key,title)=>`<button data-queue="${S.queue===key?'all':key}" class="miniQuick ${S.queue===key?'on':''}">${title} <b>${count(key,base)}</b></button>`
 return `${turnBar()}${deskStatus(base)}<div class="bar listbar tools"><div class="line quick">
 ${q('frank','Frank 待办') }${q('videos','待通话')}
 <select id="extraQueue" aria-label="专项清单" class="${selectedName?'on':''}">${opt({'':selectedName?'返回全部':'更多清单',...choose},S.queue)}</select>
 </div><div class="line">${sorting}<button data-op="filter" class="selector ${filtersOn()||openFilter?'sel':''}" aria-label="筛选" title="按等级、负责人、阶段筛选">${ic('filter')}${filtersOn()?'•':''}</button></div></div>
 ${filterHTML()}${filtersOn()||S.query?`<div class="applied">${[gradeLabels[S.priority],S.inquiry&&inquiryLabel(S.inquiry),S.owner,S.stage,label[S.status],S.has&&'附加条件',turnNames[S.last],S.query&&'搜索 '+S.query].filter(Boolean).map(E).join(' · ')} <button data-op="clear">全部清除</button></div>`:''}`
}
function deskPick(change){
 if(ed.open){dirty=false;ed.close()}
 const from=deskOn()
 if(!from){go('clients',change);return}
 Object.assign(S,{view:'clients',queue:S.view==='home'&&S.queue==='focus'?'all':S.queue,...change})
 document.body.classList.remove('menuOpen')
 if('code' in change)$('#nav').scrollTop=0
 render(true)
}
function returnFromSearch(){
 const old=beforeSearch
 beforeSearch=null
 if(!old){go('clients');return}
 S=old.state;selected=old.selected;page=old.page;openFilter=old.filter;wide=false;tab='chat';cq=cs=''
 $('#q').value='';render()
 window.scrollTo(0,old.scroll)
}
function searchDesk(v){
 if(lookupRule(v)){
  if(S.view==='demands'&&!directMatch(v)&&/^\d{4}[a-z]$/i.test(v)){S.query=v;render(true);return}
  if(S.view!=='search')beforeSearch={state:{...S},selected,page,scroll:window.scrollY,filter:openFilter}
  return go('search',{query:v})
 }
 if(S.view==='search'&&beforeSearch&&lookupRule(S.query)){
   const old=beforeSearch
   beforeSearch=null;S=old.state;selected=old.selected;page=old.page;openFilter=old.filter;wide=false;tab='chat';cq=cs=''
   if(!v){S.query='';render(true);return}
 }
 if(S.view==='demands'){S.query=v;render(true);return}
 if(deskOn()){
  // 保留已选地区、等级和日期。关键词从全部队列开始，输入中不把名单切回待办。
  if(v&&!S.query)S.queue='all'
  S.query=v
  render(true)
  return
 }
 if(!v)return returnFromSearch()
 if(S.view!=='search')beforeSearch={state:{...S},selected,page,scroll:window.scrollY,filter:openFilter}
 go('search',{query:v})
}
let beforeSearch=null
// 分工由服务端提供。旧快照继续显示原消息页，不根据客户文字推断负责人。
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
function deskUrl(){
 const q=new URLSearchParams()
 if(S.view==='personal')personalUrl(q)
 else if(deskOn()){
   if(S.code)q.set('country',S.code)
   if(S.model)q.set('model',S.model)
   if(S.spec)q.set('spec',S.spec)
   if(S.queue!==(S.view==='home'?'focus':'all'))q.set('queue',S.queue)
   if(S.view==='home')q.set('view','home')
   if(S.view==='clients'&&!S.code&&!S.model)q.set('view','clients')
   for(const k of ['priority','inquiry','owner','stage','status','has','sort','last'])if(S[k]&&(S[k]!==initial()[k]||k==='sort'&&S.last))q.set(k,S[k])
 }else if(S.view==='demands'){
   q.set('view','demands')
   if(Object.hasOwn(demandKinds,S.demandKind))q.set('kind',S.demandKind)
   if(S.demandPriority)q.set('priority','1')
 }else if(S.view==='messages'){
   q.set('view','messages')
   if(S.messages&&S.messages!=='in')q.set('messages',S.messages)
 }else if(['star','videos','phone','manual','missing','plan','board','analysis'].includes(S.view))q.set('view',S.view)
 const path=location.pathname+(q.size||q.toString()?'?'+q.toString():'')
 return path+(wide&&selected&&!(S.view==='search'&&typeof directMatch==='function'&&directMatch(S.query))?'#client='+encodeURIComponent(selected):'')
}
function restoreDesk(params){
 if(!OFFLINE&&salesReady()&&(params.get('view')==='personal'||(!params.toString()&&!location.hash)))return personalLink(params)
 if(params.get('view')==='demands'){
  const kind=params.get('kind')
  return {...initial(),view:'demands',queue:'all',demandKind:Object.hasOwn(demandKinds,kind)?kind:'all',demandPriority:params.get('priority')==='1'}
 }
 if(params.get('view')==='messages'||(!params.toString()&&!location.hash)){
  const mode=params.get('messages')
  return {...initial(),view:'messages',queue:'all',messages:Object.hasOwn(messageModes,mode)?mode:'in'}
 }
 const code=tree.find(t=>t.code===params.get('country'))?.code||''
 const model=all.some(r=>inCountry(r,code)&&onModel(r,params.get('model')))?params.get('model')||'':''
 const spec=model&&all.some(r=>inCountry(r,code)&&onModel(r,model)&&inVariant(r,model,params.get('spec')))?params.get('spec')||'':''
 const view=params.get('view'),queue=params.get('queue')
 const pages=['star','videos','phone','manual','missing','plan','board','analysis']
 const shortcut=pages.includes(view)?view:!code&&!model&&!view&&['videos','phone','manual','missing'].includes(queue)?queue:''
 if(shortcut)return {...initial(),view:shortcut,queue:['board','analysis'].includes(shortcut)?'all':shortcut,sort:shortcut==='plan'?'due':'priority'}
 const last=params.get('last')
 const turn=['in','verify','reply','protected','gap'].includes(last)?last:''
 const day=params.get('inquiry')
 const inquiry=Object.hasOwn(inquirySpecial,day)||(validInquiryDate(day)&&day<=today())?day:''
 const clients=!!code||!!model||view==='clients'||!!turn||!!inquiry
 const out={...initial(),code,model,spec,inquiry,view:clients?'clients':'home',queue:clients?'all':'focus'}
 if(turn){out.last=turn;if(!queue)out.sort='new'}
 if(['all','focus',...dash,'waiting','call',...Object.keys(focusTypes)].includes(queue))out.queue=queue
 const permitted={priority:Object.keys(gradeLabels),owner:D.roles,stage:all.map(r=>r.dealStage),status:Object.keys(label),has:Object.keys(judge).filter(k=>k!=='ins'),sort:['new','old','tail','due','priority']}
 for(const [k,values] of Object.entries(permitted))if(params.get(k)&&values.includes(params.get(k)))out[k]=params.get(k)
 return out
}

function deskHeader(base){
 const chosen=[S.code?countryName(S.code):'',S.model,S.spec].filter(Boolean)
 const title=chosen.join(' / ')||(S.view==='home'?'跟进工作台':'客户档案')
 const calls=count('call',base)
 const sub=`${base.length} 位客户 · ${count('focus',base)} 位有待办`+(calls?' · '+calls+' 位催视频':'')
 const showPriority=!chosen.length&&!filtersOn()&&!S.query&&demandActionsReady()
 const urgent=showPriority?all.filter(r=>demandAction(r)&&demandItems(r).length).length:0
 return `<div class="heading bar deskHead"><div><h1>${E(title)}</h1><small>${sub}</small>${urgent?'<button class="goDemand" data-op="goPriority">优先需求 '+urgent+'</button>':''}<button class="turnSyncMini" data-op="syncReport">${E(syncStatus().text)}</button></div>
 <div class="btns">${chosen.length||filtersOn()||S.query?'<button data-view="clients">重置</button>':''}<button data-op="csv" title="导出当前筛选结果">${ic('download')}<span class="labeltxt">导出名单</span></button></div></div>${deskBar()}`
}
function deskMark(r){
 const badge=r.sameTail.length?`<span class="dupe" title="同尾号还有 ${E(r.sameTail.join('、'))}">重号</span>`:''
 const link=waNumber(r)?`<span title="已关联 WhatsApp" class="verified">${ic('chat')}</span>`:''
 return badge+link
}
function detailNavigator(r){
 if(!shown.some(x=>x.key===r.key))return `<div class="leftQueue bar">更新后已移出当前名单<button data-op="returnList">返回名单</button></div>`
 if(!wide)return ''
 const i=shown.findIndex(x=>x.key===r.key),status=syncStatus()
 return `<div class="browse bar"><button data-op="hide">${ic('back')}${S.view==='personal'?'返回工作台':S.view==='messages'?'返回消息':S.view==='demands'?'返回需求':'返回名单'}</button>
 <button class="turnSyncMini ${status.warn?'warn':''} ${status.critical?'late':''}" data-op="syncReport" data-compact="1" aria-label="${E(status.text)}，查看 WhatsApp 检查与归档">${E(status.compact)}</button><div class="line">
 <button data-step="-1" ${i<=0?'disabled':''} aria-label="上一位客户">${ic('up')}</button>
 <span>${i+1} / ${shown.length}</span>
 <button data-step="1" ${i<0||i===shown.length-1?'disabled':''} aria-label="下一位客户">${ic('down')}</button></div></div>`
}
function stepCustomer(delta){
 const next=shown[shown.findIndex(r=>r.key===selected)+delta]
 if(!next||!shown.some(r=>r.key===selected))return
 selected=next.key;tab='chat';cs=S.view==='personal'?'pair':'';cq='';page=Math.floor(shown.indexOf(next)/PER);render()
 if(!wide)$('.listrow.active')?.scrollIntoView({block:'nearest'})
}


// 客户等级与首询日期只看每个档案一次，默认统计覆盖全部队列。
const gradeLabels={A:'A · 最重要',B:'B · 重点',C:'C · 常规',D:'D · 一般'}
const gradeClass={A:'reply',B:'supply',C:'waiting',D:'hold'}
const inquirySpecial={unknown:'首询日期待核',excluded:'非询盘'}
function validInquiryDate(d){
 if(!/^\d{4}-\d{2}-\d{2}$/.test(d||''))return false
 const stamp=Date.parse(d+'T00:00:00Z')
 return Number.isFinite(stamp)&&new Date(stamp).toISOString().slice(0,10)===d
}
function inquiryDay(r){
 if(r.firstInquiryStatus==='excluded')return 'excluded'
 return r.firstInquiryStatus!=='unknown'&&validInquiryDate(r.firstInquiry)?r.firstInquiry:'unknown'
}
function inquiryLabel(day){
 return !day?'不限日期':inquirySpecial[day]||day+' 新增'
}
function inquiryCounts(rows){
 const result=new Map()
 for(const r of rows){
   const day=inquiryDay(r)
   result.set(day,(result.get(day)||0)+1)
 }
 return result
}
function gradeToolbar(){
 const graded=filterArchive(false,'priority')
 const day=S.inquiry||today()
 const num=filterArchive(false,'inquiry').filter(r=>inquiryDay(r)===day).length
 const daily=day===today()?'今日新增':day==='unknown'?'日期待核':day==='excluded'?'非询盘':day.slice(5).replace('-','/')+' 新增'
 const grades=Object.entries(gradeLabels).map(([g,t])=>{
   const n=graded.filter(r=>r.priority===g).length
   return '<button data-grade="'+g+'" title="'+t+'" class="'+gradeClass[g]+'" aria-label="'+t+' '+n+'人" aria-pressed="'+(S.priority===g)+'"><strong>'+g+'</strong><span>'+t.slice(4)+'</span><b>'+n+'</b></button>'
 }).join('')
 return '<div class="gradeBar" role="group" aria-label="客户等级和新增询盘"><button data-grade="" aria-pressed="'+!S.priority+'" aria-label="全部等级">全部<span>等级</span></button>'+grades+
 '<button class="dailyEntry" data-op="inquiries" aria-haspopup="dialog" aria-label="按日查新增询盘，'+E(daily)+' '+num+' 人" aria-pressed="'+!!S.inquiry+'">'+ic('date')+E(daily)+' <b>'+num+'</b>'+ic('down')+'</button></div>'
}
function inquiryPicker(){
 const scope=filterArchive(false,'inquiry')
 const tally=inquiryCounts(scope),todayKey=today()
 const days=new Set([...tally.keys()].filter(validInquiryDate))
 if(validInquiryDate(S.inquiry))days.add(S.inquiry)
 for(let i=0;i<7;i++)days.add(new Date(Date.parse(todayKey)-i*86400000).toISOString().slice(0,10))
 const dayRows=[...days].sort().reverse()
 const prior=ed.open&&$('#inquiryDate')
 const selectedDate=prior&&validInquiryDate(prior.value)?prior.value:validInquiryDate(S.inquiry)?S.inquiry:todayKey
 const row=(d,t,n)=>'<button type="button" data-inquiry="'+d+'" aria-pressed="'+(S.inquiry===d)+'"><span>'+E(t)+'</span><b>'+n+' 人</b>'+ic('right')+'</button>'
 const context=[S.code&&countryName(S.code),S.model,S.spec,gradeLabels[S.priority],S.owner,S.stage,label[S.status],S.has&&'附加条件',turnNames[S.last],S.query&&'搜索 '+S.query].filter(Boolean).join(' · ')
 ed.innerHTML='<div class="cap bar"><h2>每日新增询盘</h2>'+ico('cancel','cross','关闭每日新增')+'</div>'+
 '<div class="inside inquiryBody"><p>'+E(context||'全部客户')+' · 全部队列</p><small>仅统计我方回复后客户再次来信的档案，按奥克兰首次询盘日期去重。老客再次询问、日期待核和非询盘不计入每日新增。</small>'+
 '<div class="inquiryFind"><input type="date" id="inquiryDate" aria-label="首询日期" required max="'+todayKey+'" value="'+selectedDate+'"><button type="button" class="primary" data-op="inquiryFind">查这一天</button></div>'+
 '<div class="inquiryDays">'+row('','不限日期 · 全部档案',scope.length)+dayRows.map(d=>row(d,(d===todayKey?'今天 · ':'')+d,tally.get(d)||0)).join('')+
 Object.entries(inquirySpecial).map(([d,t])=>row(d,t,tally.get(d)||0)).join('')+'</div></div>'
 dirty=false;if(!ed.open)ed.showModal()
}
function chooseInquiry(day){
 if(day&&!Object.hasOwn(inquirySpecial,day)&&(!validInquiryDate(day)||day>today()))return
 deskPick({inquiry:day,queue:'all'})
}
function findInquiry(){
 const el=$('#inquiryDate')
 if(el.reportValidity())chooseInquiry(el.value)
}

// 从消息进入后保留消息筛选、翻页和位置；不写入链接或本地存储。
function backMessages(){
 const from=S.fromMessages
 if(!from)return go(typeof renderMessages==='function'?'messages':'latest')
 S=from.state;selected='';wide=false;tab='chat';cq=cs=''
 $('#q').value='';render();window.scrollTo(0,from.scroll)
}

// 仅查看档案提供的需求记录。每个客户编号只占一行，可同时出现在多个分类。
const demandKinds={order:'订单意向',extra:'额外需求',source:'找车需求'}
const demandVia={in:'客户来信',profile:'档案摘要',tag:'人工标签'}
const demandItems=r=>Array.isArray(r.demands)?r.demands.filter(d=>d&&Object.hasOwn(demandKinds,d.kind)&&typeof d.text==='string'&&d.text.trim()):[]
const demandReady=()=>!all.length||all.some(r=>Array.isArray(r.demands))
const demandTotal=()=>demandReady()?all.filter(r=>demandItems(r).length).length:'—'
// 只有档案给出的待办才算优先处理。缺少新字段的旧快照仍可按类别查看。
const demandAction=r=>typeof r.demandAction==='string'?r.demandAction.trim():''
const demandActionsReady=()=>demandReady()&&all.every(r=>!demandItems(r).length||typeof r.demandAction==='string')
function demandEntry(){
 const count=demandActionsReady()?'优先 '+all.filter(r=>demandAction(r)&&demandItems(r).length).length:demandTotal()
 return `<button class="demandEntry" data-view="demands">${ic('file')}客户需求 <b>${count}</b>${ic('right')}</button>`
}
function demandRows(rows,kind,query,priorityOnly=false){
 const words=(query||'').split(/\s+/).map(clean).filter(Boolean),counts={all:0,order:0,extra:0,source:0,priority:0},list=[]
 // 按客户匹配，再筛分类。年份和尾号可能相同，车型、年份、驱动也可能分在多条消息中。
 for(const r of rows){
  let items=demandItems(r)
  if(!items.length)continue
  if(clean(query)==='frank处理'&&demandAction(r)!=='Frank处理')continue
  if(words.length){
   const fields=[r.key,r.tail,r.alias,r.company,r.market,countryName(r.code),r.model,r.firstAdVerified&&r.firstAdModel,
    r.demandNext||r.next,r.owner,r.dealStage,demandAction(r),label[r.category],...(r.groups||[]),...Object.values(r.specs||{}).flat(),
    ...items.flatMap(d=>[d.text,demandKinds[d.kind]])].map(clean)
   if(!words.every(word=>fields.some(x=>x.includes(word))))continue
  }
  const kinds=new Set(items.map(d=>d.kind)),action=demandAction(r)
  if(action&&(kind==='all'||kinds.has(kind)))counts.priority++
  if(priorityOnly&&!action)continue
  counts.all++
  for(const k of kinds)counts[k]++
  if(kind!=='all')items=items.filter(d=>d.kind===kind)
  if(!items.length)continue
  items.sort((a,b)=>(b.at||'').localeCompare(a.at||''))
  list.push({r,items,at:items[0].at||''})
 }
 const grade=r=>Object.hasOwn(gradeLabels,r.priority)?r.priority:'Z'
 list.sort((a,b)=>(priorityOnly&&grade(a.r).localeCompare(grade(b.r)))||b.at.localeCompare(a.at)||a.r.key.localeCompare(b.r.key))
 return {list,counts}
}
function demandCard({r,items}){
 const action=demandAction(r),next=r.demandNext||r.next
 const protectedRow=waGuard(r)||r.lastProtected||r.lastCheck==='protected'||r.replyAccess==='blocked'
 const status=aqSingleTick(r)?'已发 · 待送达':r.locked||r.guard||(['manual','hold','stop','done'].includes(r.category)&&label[r.category])||
  (protectedRow?'受保护':label[r.category])
 const model=r.model||(r.firstAdVerified&&r.firstAdModel)||'车型待核'
 const ad=r.firstAdVerified&&r.firstAdModel&&r.firstAdModel!==model?'首询 '+r.firstAdModel:''
 const notes=new Map()
 for(const d of items){
  const key=JSON.stringify([d.at,d.via,d.text])
  if(!notes.has(key))notes.set(key,{...d,kinds:new Set()})
  notes.get(key).kinds.add(d.kind)
 }
 const lines=[...notes.values()].map(d=>`<span class="demandNote">
   <span class="demandMeta">${[...d.kinds].map(k=>`<strong class="dk-${k}">${demandKinds[k]}</strong>`).join('')}
   <small>${Object.hasOwn(demandVia,d.via)?demandVia[d.via]:'来源待核'}</small><time>${E(iso(d.at))}</time></span>
   <bdi dir="auto">${E(d.text)}</bdi></span>`).join('')
 return `<button class="demandCard" data-demand-row data-key="${E(r.key)}" title="查看客户详情">
  <span class="demandPerson">
   <span class="demandWho">${priority(r)}${flag(r.code)}<b>${waIdentity(r)}</b> ${E(countryName(r.code))}${r.sameTail?.length?'<span class="dupe">重号</span>':''}</span>
   ${r.alias||r.company?'<bdi dir="auto">'+E(r.alias||r.company)+'</bdi>':''}
   <strong>${E(model)}</strong>${ad?'<small>'+E(ad)+'</small>':''}
   <span class="demandState">${action?pill(dash.includes(r.category)?r.category:'progress',action):''}
   ${status&&(!action||protectedRow)?`<span class="pill ${protectedRow?'manual':E(r.category)}">${protectedRow?ic('lock'):''}${E(status)}</span>`:''}
   ${r.dealStage?'<small>交易阶段 · '+E(r.dealStage)+'</small>':''}</span>
  </span><span class="demandNotes">
   ${next||r.owner?`<span class="demandNext"><strong>${E([next&&'下一步',r.owner].filter(Boolean).join(' · '))}</strong> ${E(next)}</span>`:''}
   ${lines}</span>${ic('right')}</button>`
}
function demandAnchor(){
 const edge=$('header')?.getBoundingClientRect().bottom||0
 const el=[...root.querySelectorAll('[data-demand-row]')].find(n=>n.getBoundingClientRect().bottom>edge)
 if(el)return {key:el.dataset.key,top:el.getBoundingClientRect().top}
}
function renderDemands(reset,preserve){
 const kind=S.demandKind||'all'
 const ready=demandReady(),actionsReady=demandActionsReady(),priorityOnly=!!S.demandPriority&&actionsReady
 const {list,counts}=demandRows(all,kind,S.query,priorityOnly)
 shown=list.map(item=>item.r)
 const assigned=actionsReady&&!S.query?shown.filter(r=>demandAction(r)==='Frank处理').length:0
 if(!wide||!rowNow()){selected='';wide=false}
 const anchor=preserve?.demand
 const index=shown.findIndex(r=>r.key===(anchor?.key||selected))
 S.limit=Math.max(reset?PER:S.limit||PER,index+1)
 const tabs=Object.entries({all:'全部',...demandKinds}).map(([key,name])=>
  `<button class="dk-${key}" data-demand-kind="${key}" aria-pressed="${kind===key}">${name}<b>${ready?counts[key]:'—'}</b></button>`).join('')
 const empty=!ready?'当前档案尚未包含需求分类，请在同步后重试。':kind!=='all'||priorityOnly||S.query?'没有符合条件的客户<button data-view="demands">清除筛选</button>':
  '暂无待处理的客户需求'
 const more=list.length-S.limit
 document.body.classList.toggle('wide',wide)
 nav();updateLink()
 root.innerHTML=`<section id="demandList" aria-label="客户需求">
  <div class="bar"><h1>客户需求</h1><button data-op="backMessages">${ic('back')}最新消息</button></div>
  <button class="turnSyncMini" data-op="syncReport"></button>
  <div class="demandTabs" role="group" aria-label="按需求分类">
   <button class="dk-priority" data-op="demandPriority" aria-pressed="${priorityOnly}" ${actionsReady?'':'disabled'}>优先处理<b>${actionsReady?counts.priority:'待同步'}</b></button>
   ${tabs}</div>
  <div class="demandInfo"><span role="status">${ready?shown.length+' 位客户 · '+(priorityOnly?'按等级、最新需求排序':'最新需求在前')+' · 奥克兰时间':'等待需求分类'}</span>
  ${assigned?'<button data-op="showAssigned">Frank 处理 '+assigned+'</button>':''}
  ${S.query?'<button data-op="clearDemandQuery">清除搜索 '+ic('cross')+'</button>':''}</div>
  <div class="demandGuide"><span>订单意向不代表已下单。分类可重叠，优先处理可叠加筛选。</span>
   <details id="demandHelp" ${preserve?.demandHelp?'open':''}><summary>如何标记需求</summary>
   在「记录跟进」填写客户需求，展开「客户资料与交易阶段」，在「标签」中添加「订单需求」「额外需求」或「找车需求」，多个标签可用逗号或空格分隔。添加「需求已处理」可隐藏此前的需求（含人工标签），移除此标签可恢复。客户发来新的明确需求时会再次显示。请在详情里核对原对话和跟进限制。</details>
  </div>
  <div class="panel">${list.slice(0,S.limit).map(demandCard).join('')||'<div class="empty">'+empty+'</div>'}</div>
  ${more>0?'<button class="demandMore" data-op="demandMore">再看 '+Math.min(PER,more)+' 位客户</button>':''}
 </section><section id="detail" class="panel"></section>`
 if(wide)detail(preserve?.key===selected?preserve.mode:'ask')
 paintSync()
 if(reset)window.scrollTo(0,0)
}
