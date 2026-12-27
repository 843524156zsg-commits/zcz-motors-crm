
'use strict'
const $=s=>document.querySelector(s), E=x=>String(x??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]))
const I={
 home:'M3 3h7v7H3z M14 3h7v7h-7z M3 14h7v7H3z M14 14h7v7h-7z',people:'M3 20v-2a5 5 0 0 1 5-5h3a5 5 0 0 1 5 5v2M13 7a3.5 3.5 0 1 1-7 0 3.5 3.5 0 0 1 7 0M16 4a3 3 0 0 1 0 6m2 4q4 1 3 6', chart:'M4 3v17h17M9 15V9m5 6V4m5 11v-4',board:'M3 4h18v16H3z M9 4v16m6-16v16M5 8h2m4 0h2m4 0h2',clock:'M21 12a9 9 0 1 1-18 0 9 9 0 1 1 18 0M12 6v6l4 2',date:'M3 5h18v16H3zM7 3v4m10-4v4M3 10h18m-14 5h2m4 0h3',star:'m12 2 3.1 6.4 7 .9-5.1 4.9 1.3 7L12 18l-6.3 3.2 1.3-7-5.1-4.9 7-.9z',roll:'M21 11a9 9 0 1 0-1.5 6M21 4v7h-7',find:'M17 10a7 7 0 1 1-14 0 7 7 0 0 1 14 0m-2 5 6 6',back:'m15 6-6 6 6 6',right:'m9 6 6 6-6 6',down:'m6 9 6 6 6-6',up:'m6 15 6-6 6 6',expand:'M14 3h7v7m0-7-8 8M10 21H3v-7m0 7 8-8',cross:'M6 6l12 12M6 18 18 6',video:'M3 5h12v14H3z M15 10l6-4v12l-6-4',chat:'M3 4h18v13H9l-6 4zM7 9h10m-10 4h6',file:'M5 3h9l5 5v13H5zM14 3v6h5M9 13h6m-6 4h4',rise:'m3 17 7-7 4 4 7-9M14 5h7v7',filter:'M3 7h4m4 0h10M3 17h10m4 0h4M7 4h4v6H7zm6 10h4v6h-4z',download:'M12 3v12m-5-5 5 5 5-5M4 15v5h16v-5',menu:'M3 6h18M3 12h18M3 18h18',phone:'M6 2h12v20H6z M11 18h2',copy:'M9 9h11v12H9zM5 16H3V3h11v2',pencil:'M4 20l4-1L21 6l-3-3L5 16zM15 6l3 3',check:'m4 12 5 5L20 6',lock:'M5 11h14v10H5zM8 11V7a4 4 0 0 1 8 0v4'
}
function ic(k,fill=false){return `<svg class="ico" aria-hidden="true" viewBox="0 0 24 24" fill="${fill?'currentColor':'none'}" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round"><path d="${I[k]}"/></svg>`}
const ico=(op,k,t,c='plain',fill=false)=>`<button class="${c}" title="${E(t)}" aria-label="${E(t)}" data-op="${op}" type="button">${ic(k,fill)}</button>`
const flags={'992':'🇹🇯','976':'🇲🇳','93':'🇦🇫','966':'🇸🇦','971':'🇦🇪','92':'🇵🇰'}
const flag=k=>`<span class="flag">${flags[k]||'◎'}</span>`
const label={reply:'等我回复',supply:'等我补资料',progress:'可推进',waiting:'等客户',manual:'人工接手',hold:'待核或暂停',stop:'停止跟进',done:'跟进完成'}
const side={in:'客户',out:'我方',note:'内部记录'}
const dash=['reply','supply','progress'],calls=['催拨','等约','已约','未接','已完成','已处理']
const nzClock=new Intl.DateTimeFormat('sv-SE',{timeZone:'Pacific/Auckland',year:'numeric',month:'2-digit',day:'2-digit',hour:'2-digit',minute:'2-digit',hourCycle:'h23'})
const nz=()=>nzClock.format(new Date()).replace(' ','T')
function today(){return (OFFLINE?OFFLINE.generated:nz()).slice(0,10)}
function when(t){return !t?'未核':t.slice(0,10)===today()?('今天 '+t.slice(11,16)).trim():t.slice(5,16).replace('-','/').replace('T',' ')}
const iso=t=>t?t.slice(0,16).replace('T',' '):'时间未核'
const pill=(a,b)=>`<span class="pill ${a}">${E(b||label[a])}</span>`
const opt=(entries,v)=>Object.entries(entries).map(([x,n])=>`<option value="${E(x)}"${v===x?' selected':''}>${E(n)}</option>`).join('')
const values=l=>Object.fromEntries(l.map(x=>[x,x]))
const root=$('#main'),ed=$('#editor')
let D,all=[],tree=[],shown=[],page=0,selected='',wide=false,tab='chat',openFilter=false,expanded=false,loading=false,busy=false,dirty=false,tm,stars=new Set()
try{stars=new Set(JSON.parse(localStorage.getItem('zczFav')||'[]'))}catch{}
const initial=()=>({view:'home',code:'',model:'',spec:'',last:'',queue:'focus',query:'',inquiry:'',priority:'',owner:'',status:'',stage:'',has:'',sort:'priority',ins:'',title:''})
let S=initial(),cq='',cs=''
const PER=35
const points=r=>r.call==='催拨'?-200:(r.due&&r.due<=today()&&!['done','stop'].includes(r.category)?-100:0)+(dash.includes(r.category)?0:200)+({A:0,B:40,C:80,D:120}[r.priority]??120)+Math.min(r.rank,39)
const due=r=>!!(r.due&&r.due<=today()&&!['done','stop'].includes(r.category))
const isPhone=r=>['正文未同步','核我方发送'].includes(r.kind)
const hasOrig=r=>r.dialog.some(m=>m.original)
const judge={...deskQueues(),all:()=>true,focus:r=>dash.includes(r.category),call:r=>r.call==='催拨',videos:r=>['催拨','等约','未接','已约'].includes(r.call),review:r=>r.review,dates:due,plan:r=>!!(r.due||r.callAt),phone:isPhone,star:r=>stars.has(r.key),changed:r=>r.stale||r.updated,orig:hasOrig,missing:r=>!hasOrig(r),ins:r=>insightMatch(r,S.ins)}
const check=(r,k)=>judge[k]?judge[k](r):r.category===k
const count=(key,rows=all)=>rows.filter(r=>check(r,key)).length
const filtersOn=()=>['owner','priority','inquiry','status','stage','has','last'].some(k=>S[k])
const clean=x=>String(x||'').toLowerCase().normalize('NFKC').replace(/[\s\-+]/g,'')
const searchFields=r=>clean([r.key,r.alias,waNumber(r),r.company,countryName(r.code),r.market,r.model,r.firstAdVerified?r.firstAdModel:'',r.groups.join(' '),Object.values(r.specs).flat().join(' '),r.need,r.next,r.kind,r.original,r.owner,r.salesOwner,r.salesCategory,r.salesStage,r.tags,r.budget,r.language,r.dealStage,r.history,...r.dialog.map(m=>m.zh+' '+m.original)].join('|'))
function filterArchive(skipLast=false,omit=''){
 const phone=waQuery(S.query)
 const q=clean(S.query),num=/^\d{4}[a-z]?$/.test(q)&&all.some(r=>clean(r.tail).startsWith(q))
 return all.filter(r=>(skipLast||matchTurn(r,S.last))&&(!S.code||S.code===r.code)&&onModel(r,S.model)&&inVariant(r,S.model,S.spec)&&(phone?waNumber(r)===phone:!q||(num?clean(r.tail).startsWith(q):r.search.includes(q)))&&(omit==='priority'||!S.priority||r.priority===S.priority)&&(omit==='inquiry'||!S.inquiry||inquiryDay(r)===S.inquiry)&&(!S.owner||r.owner===S.owner)&&(!S.status||r.category===S.status)&&(!S.stage||r.dealStage===S.stage)&&(!S.has||check(r,S.has)))
}
function lookupRule(query){
 const digits={'零':0,'〇':0,'○':0,'一':1,'幺':1,'二':2,'两':2,'三':3,'四':4,'五':5,'六':6,'七':7,'八':8,'九':9}
 const text=String(query||'').normalize('NFKC').toUpperCase().replace(/\s+/g,'').replace(/^(尾号|尾號|号码|號碼)/,'').replace(/[零〇○一幺二两三四五六七八九]/g,c=>digits[c])
 const phone=waQuery(text)
 if(phone)return r=>waNumber(r)===phone
 if(/^[1-9]\d{0,3}-\d{4}[A-Z]?$/.test(text))return r=>r.key===text
 if(/^\d{4}[A-Z]?$/.test(text))return r=>text.length===4?r.tail.slice(0,4)===text:r.tail===text
 return null
}
function lookupRows(query){
 const match=lookupRule(query)
 return match?[...all,...(D?.directRows||[])].filter(match).sort((a,b)=>a.key.localeCompare(b.key)):null
}
function directMatch(query,key){
 const match=lookupRule(query)
 return match&&D?.directRows?.find(r=>(!key||r.key===key)&&match(r))
}
function requiresChoice(){return S.view==='search'&&shown.length>1&&!!lookupRule(S.query)}
function validDirect(response,keys){
 const rows=response.directRows
 if(response.handoffFilter!==1||!Array.isArray(rows)||rows.length>1000||typeof OFFLINE!=='undefined'&&OFFLINE)return []
 const seen=new Set(keys)
 let editable=0
 for(const r of rows){
  if(!r||r.directOnly!==true||r.salesVisible!==false||seen.has(r.key)||!Array.isArray(r.dialog)||
     !/^[1-9]\d{0,3}-\d{4}[A-Z]?$/.test(r.key)||r.key!==r.code+'-'+r.tail||
     ('lookupOnly' in r&&typeof r.lookupOnly!=='boolean'))return []
  if(r.lookupOnly){if(r.replyAccess!=='blocked')return []}
  else if(++editable>1)return []
  seen.add(r.key)
 }
 return rows
}
function getRows(skipLast=false){
 const exact=S.view==='search'&&lookupRows(S.query)
 if(exact)return exact
 const arr=filterArchive(skipLast)
 const recent=r=>S.last?r.lastAt||r.latest||'':r.latest||''
 const latest=(a,b)=>recent(b).localeCompare(recent(a))
 const order={priority:(a,b)=>points(a)-points(b)||latest(a,b),new:latest,tail:(a,b)=>a.tail.localeCompare(b.tail)||a.key.localeCompare(b.key),due:(a,b)=>(a.due||a.callAt||'z').concat(a.dueTime||'').localeCompare((b.due||b.callAt||'z')+(b.dueTime||'')),old:(a,b)=>(a.latest||'z').localeCompare(b.latest||'z')}
 return arr.sort(order[S.sort])
}
function toast(msg){clearTimeout(tm);$('#toast').textContent=msg;tm=setTimeout(()=>$('#toast').textContent='',3500)}
function nav(){
 const n=$('#nav'),scroll=n.scrollTop
 const item=(k,icon,title,tally)=>`<button data-view="${k}" class="${S.view===k&&!S.code&&!S.last?'current':''}">${ic(icon)}${title}${tally===undefined?'':`<span class="num">${tally}</span>`}</button>`
 n.innerHTML=(!OFFLINE&&salesReady()?item('personal','home','个人工作台'):'')+item('messages','chat','最新消息')+item('demands','file','客户需求',demandTotal())+item('home','home','跟进工作台',count('focus'))+item('clients','people','客户档案',all.length)+item('board','board','销售看板')+item('analysis','chart','业务分析')+
 turnNav()+
 (OFFLINE?'':`<button data-op="waList" class="${S.queue==='linked'?'current':''}">${ic('chat')}WhatsApp 已关联<span class="num">${count('linked')}</span></button>`)+
 '<h3>国家 / 车型</h3>'+tree.map(t=>`<button class="country ${S.code===t.code?'current':''}" data-country="${E(t.code)}" title="${E(t.name)} · +${t.code}" aria-expanded="${S.code===t.code}">${flag(t.code)}<span class="clip">${E(t.code==='7'?'+7 待核':t.name)}</span><span class="num">${t.count}</span>${ic(S.code===t.code?'down':'right')}</button>${S.code===t.code?`<div class="tree"><button data-model="" class="${S.model?'':'current'}">全部车型<span class="num">${t.count}</span></button>${t.models.map(m=>`<button class="${S.model===m.name?'current':''}" data-model="${E(m.name)}" title="${E(m.name)}"><span class="clip">${E(m.name)}</span><span class="num">${m.count}</span></button>`).join('')}</div>`:''}`).join('')+
 '<h3>常用清单</h3>'+item('star','star','星标客户',count('star'))+item('videos','video','通话安排',count('videos'))+`<button data-op="urgent" class="${S.queue==='call'?'current':''}">${ic('video')}催视频通话<span class="num">${count('call')}</span></button>`+item('plan','date','复查与预约',count('plan'))+item('phone','phone','手机核对',count('phone'))+item('manual','lock','人工接手',count('manual'))+item('missing','file','缺原文',count('missing'))
 n.scrollTop=scroll
}
function filterHTML(){
 const sel=(k,t,obj)=>`<select aria-label="${t}" data-filter="${k}">${opt({'':t,...obj},S[k])}</select>`
 return `<div class="filters" ${openFilter?'':'hidden'}>${sel('priority','客户等级',gradeLabels)}${sel('owner','负责人',values(D.roles))}${sel('status','跟进状态',label)}${sel('stage','交易阶段',values([...new Set(all.map(r=>r.dealStage).filter(Boolean))]))}${sel('has','更多条件',{star:'星标',orig:'有原文',missing:'缺原文',phone:'核手机',dates:'复查到期',changed:'台账有更新',videos:'待通话'})}<button data-op="clear">清空筛选</button></div>`
}
function priority(r){return `<span class="priority ${gradeClass[r.priority]||'hold'}" title="${E([gradeLabels[r.priority],r.gradeReason].filter(Boolean).join(' · '))}">${E(r.priority)}</span>`}
function listrow(r){
 const date=S.view==='plan'?r.due||r.callAt:S.last?r.lastAt||r.latest:r.latest
 const preview=S.last?(r.lastExcerpt||r.lastWhy||r.need):r.need
 return `<button data-key="${E(r.key)}" class="listrow ${r.key===selected?'active':''}" aria-label="打开 ${E(waTitle(r))} ${E(r.model)}"><div><div class="who">${priority(r)}<b>${waIdentity(r)}</b></div><small class="clip">${r.lookupOnly?'仅查阅 · ':''}${E(r.market)}${deskMark(r)}${stars.has(r.key)?' <span class="selected-star">★</span>':''}</small></div><div style="min-width:0"><span class="model clip" title="${E(r.model)}">${r.alias?E(r.alias)+' · ':''}${E(r.model)}</span><small class="issue" title="${E([r.lastWhy,preview].filter(Boolean).join(' · '))}">${turnTag(r)}${E(preview)}</small></div><div class="edge">${S.view==='videos'||r.call==='催拨'?pill('call',r.call==='催拨'?'催视频':r.call):pill(r.category)}<small class="${due(r)?'over':''}" title="最近记录 ${E(iso(r.latest))}">${due(r)?'复查 '+when(r.due):E(r.owner)+' · '+(date?when(date).replace('今天 ',''):'待核')}</small></div>${ic('right')}</button>`
}
function listHTML(base){
 const sorting=`<select data-filter="sort" aria-label="排序">${opt({priority:'优先处理',new:'最新互动',old:'最早互动',tail:'按尾号',due:'按复查日'},S.sort)}</select>`
 let ttl={focus:'重点待办',all:'客户列表',dates:'到期复查',review:'复联待核',phone:'核对手机',missing:'缺原文',videos:'通话清单',plan:'复查与预约',star:'已加星标',call:'催视频'}[S.queue]||label[S.queue]||'筛选结果'
 const tabs=[]
 const max=Math.max(1,Math.ceil(shown.length/PER))
 const note=S.view==='search'&&lookupRule(S.query)&&!shown.length?'当前同步的档案没有匹配号码。请核对编号、尾号或刷新后再查。':requiresChoice()?'有多位客户匹配，请核对完整号码、客户编号和车型后再选择。':{review:'已到复查时间。先核对会话、回执及接手情况，不会自动发消息。',phone:'需在手机核实客户正文或我方发送情况，避免重发。',plan:'这里只显示手工安排的复查和预约，按奥克兰时间记录。',star:'在客户详情点星号，即可保存在当前浏览器。',videos:'催拨、等约、已约、未接分开标注，不包括索要车辆短片。'}[S.queue]
 return `<section class="panel listPane">${deskOn()?workListTools(base,sorting):`<div class="bar listbar"><div class="line"><strong>${ttl}</strong><span class="count">${shown.length}</span></div><div class="line">${sorting}<button data-op="filter" class="selector ${filtersOn()||openFilter?'sel':''}">${ic('filter')}筛选${filtersOn()?' •':''}</button></div></div>${filterHTML()}`}${note?`<div class="listfoot">${note}</div>`:''}<div class="listhead"><span>尾号 · ${shown.length} 人</span><span>意向车型 / ${S.last?'末句摘录':'需求'}</span><span style="text-align:right">状态 / ${S.view==='plan'?'安排':'互动'}</span><span></span></div>${shown.slice(page*PER,(page+1)*PER).map(listrow).join('')||`<div class="empty">${ic('find')}没有符合条件的客户${deskOn()?'<button data-op="allInGroup">看本组全部客户</button>':'<button data-view="clients">查看所有档案</button>'}</div>`}${max>1?`<div class="bar pager"><small>第 ${page+1} / ${max} 页 · 共 ${shown.length} 人</small><div class="btns"><button data-page="${page-1}" ${page?'':'disabled'}>上一页</button><button data-page="${page+1}" ${page+1>=max?'disabled':''}>下一页</button></div></div>`:''}</section>`
}


const rowNow=()=>all.find(r=>r.key===selected)||(S.view==='search'&&selected?directMatch(S.query,selected):undefined)
function board(){
 return `<div class="board">${Object.keys(label).map(k=>{
 const list=shown.filter(r=>r.category===k)
 return `<section class="lane"><div class="bar">${pill(k)} <b>${list.length}</b></div>${list.map(r=>`<button data-key="${E(r.key)}"><div class="bar"><strong>${priority(r)} ${waIdentity(r)}</strong><small>${E(r.market)}</small></div><div class="b">${E(r.model)}</div><p>${E(r.next)}</p><div class="bar"><small>${E(r.dealStage||r.kind)}</small><small>${E(r.owner)}</small></div></button>`).join('')||'<div class="empty">暂无客户</div>'}</section>`
 }).join('')}</div>`
}
function highlight(s){if(!cq)return E(s)
 const parts=String(s||'').split(new RegExp('('+cq.replace(/[.*+?^${}()|[\]\\]/g,'\\$&')+')','ig'))
 return parts.map((x,i)=>i%2?'<mark>'+E(x)+'</mark>':E(x)).join('')
}
// 同一对话只显示有明确说话人和译文的逐句记录。摘录的来源字段可能附有工作摘要。
const unconfirmedMessage=m=>/草稿|待发|待核发送|未发|发送待核|发送中|发送失败|定时|未确认|撤销|排队|处理中/.test([m.kind,m.state].join(' '))||
 /^(?:草稿|拟回复|建议回复|未发出|尚未发送|未发送|仅预览|待发送|发送失败)/.test(m.zh||'')
const hasChatMedia=m=>typeof storedMedia==='function'&&storedMedia(m)
function hasDialogue(m){
 if(hasChatMedia(m))return true
 if(!['in','out'].includes(m.side)||!m.zh?.trim()||unconfirmedMessage(m))return false
 if(!/译文|听译|翻译/.test(m.kind)||/摘要|待译|待补|核查|记录|备注|回执|手记|广告正文/.test(m.kind))return false
 if(/^(?:仅留原话|未附译文|尚无译文|暂无译文|原文未加载|只见贴图|消息未加载|正文待补)/.test(m.zh))return false
 if(!m.original&&/^(?:\d+\s*秒语音[，,]?|语音(?:催找|质疑)|两次索要|1949 询价)/.test(m.zh))return false
 return true
}
const chatPair=()=>cs.startsWith('pair')
const chatSpeaker=()=>cs.replace(/^pair/,'')
const chatSource=m=>(m.source||'').split(/\s*·\s*原记录[：:]/)[0]
const chatAt=m=>S.view==='personal'&&personalTime(m.at)||S.view==='messages'&&messageTime(m.at)||m.at||''
const chrono=(a,b)=>chatAt(a).localeCompare(chatAt(b))
const chatLines=r=>r.dialog.filter(m=>hasDialogue(m)||S.view==='personal'&&personalLine(m)||S.view==='messages'&&messageLine(m)).sort(chrono)
const msgKind=m=>hasChatMedia(m)?'':m.kind.includes('预填')?'预填问句':m.kind.includes('自动问候')?'自动问候':m.kind.includes('语音摘录')?'语音摘录':m.kind.includes('语音')?'语音听译':m.kind.includes('摘录')?'摘录译文':''
function chatMatches(m){
 if(chatSpeaker()&&m.side!==chatSpeaker())return false
 return !cq||[m.original,m.zh,chatSource(m),m.kind,m.state,m.at,side[m.side]].join(' ').toLowerCase().includes(cq.toLowerCase())
}
function chatCoverage(r,lines){
 const parts=[]
 const latest=[['in',r.lastIn,'来信'],['out',r.lastOut,'我方回复']].filter(([who,at])=>at&&
  !lines.some(m=>m.side===who&&hasDialogue(m)&&chatAt(m).slice(0,16)===chatAt({at}).slice(0,16))&&
  !r.dialog.some(m=>m.side===who&&m.at===at&&unconfirmedMessage(m)))
 for(const [,at,title] of latest)parts.push(when(at)+' '+title+'缺逐句译文')
 const seen=new Set(lines.filter(hasDialogue).map(m=>m.at))
 const summaries=r.dialog.filter(m=>!unconfirmedMessage(m)&&/^(沟通摘要|收发摘要|邀约记录|发送核查|原文与摘要)$/.test(m.kind)&&(!m.at||!seen.has(m.at)))
 if(summaries.length)parts.push('部分往来仅留摘要')
 if(r.dialog.some(m=>m.kind==='语音摘要'))parts.push('部分语音缺完整译文')
 const missing=lines.filter(m=>!m.original&&!hasChatMedia(m)&&!m.kind?.includes('附件')).length,partial=lines.filter(m=>m.kind?.includes('摘录')).length
 if(missing)parts.push(missing+' 条缺原文')
 if(partial)parts.push(partial+' 条为摘录')
 if(D?.syncState?.unmatchedKeys?.includes(r.key))parts.push('本轮有记录待核')
 return parts
}
function messageText(m){
 if(hasChatMedia(m)){
  if(/^(?:照片|图片|视频|photo|image|video)?$/i.test(m.original||'')&&/^(?:(?:客户发来)?(?:图片|照片|视频)(?:，图片内容)?待核|客户发来照片，图片内容待核。|照片|图片|视频)?$/.test(m.zh||''))return historyButtons(m)
  const caption=m.zh?.trim()?'<p class="cn">'+highlight(m.zh)+'</p>':m.original?'<p class="no-original">配文中文待补</p>':''
  const original=m.original&&(chatPair()||!m.zh?.trim())?'<p class="foreign"><bdi dir="auto">'+highlight(m.original)+'</bdi></p>':''
  return historyButtons(m)+caption+original
 }
 const translated=`<p class="cn">${hasDialogue(m)?highlight(m.zh):"中文待补"}</p>`
 const original=chatPair()&&m.original?`<p class="foreign"><span class="text-label">${m.kind.includes('摘录')?'原文摘录':'原文'}</span><bdi dir="auto" lang="und">${highlight(m.original)}</bdi></p>`:''
 return translated+original
}
function threadHTML(found,r,lines){
 let day=null
 const msg=found.map(m=>{
 const at=chatAt(m),dt=at.slice(0,10)
 let st=''
 if(day!==dt){day=dt;st=`<div class="day">${dt?E(dt.replaceAll('-',' / ')):'日期未核'}</div>`}
 const meta=[side[m.side],at.slice(11,16)||'时间未核',msgKind(m),m.state,!m.original&&!hasChatMedia(m)&&!m.kind?.includes('附件')?(m.kind.includes('语音')?'未留逐字稿':'原文未留存'):''].filter(Boolean)
 const source=chatSource(m)
 return st+`<article class="msg ${m.side}"><div class="meta">${E(meta.join(' · '))}</div><div class="bubble">${messageText(m)}${source?`<details><summary>来源</summary><small>${highlight(source)}</small></details>`:''}</div></article>`
 }).join('')
 if(!lines.length)return `<div class="empty chatEmpty"><b>暂无逐句译文</b><small>已留存的摘要和跟进记录可在「客户摘要」查看。</small><button data-tab="summary">查看客户摘要</button></div>`
 if(!msg)return '<div class="empty">没有匹配的对话<button data-op="resetChat">查看双方全部对话</button></div>'
 const gaps=chatCoverage(r,lines)
 const notice=gaps.length?`<div class="chatGap" role="note"><span>${E(gaps.join(' · '))}</span><button data-tab="summary">查看摘要</button></div>`:''
 return notice+`<div class="messages">${msg}</div>`
}
function chatUpdate(){
 const r=rowNow(),box=$('#stream')
 if(!r||!box||tab!=='chat')return
 const lines=chatLines(r),found=lines.filter(chatMatches)
 const incoming=found.filter(m=>m.side==='in').length
 const counts=cq||chatSpeaker()?`匹配 ${found.length} / ${lines.length} 条`:`客户 ${incoming} · 我方 ${found.length-incoming}`
 $('#chatStats').textContent=counts+' · 仅已归档，历史未核全 · 奥克兰时间'
 box.innerHTML=threadHTML(found,r,lines)
 if(typeof mountThumbs==='function')mountThumbs(box)
 box.scrollTop=S.view==='personal'&&!cq?box.scrollHeight:0
}
function toggleBilingual(){
 const box=$('#stream'),button=$('#bilingual')
 if(!box||!button||tab!=='chat')return
 // 原文展开后仍停在用户正在阅读的同一条消息。
 const top=box.getBoundingClientRect().top
 const nodes=Array.from(box.querySelectorAll('.msg'))
 const i=nodes.findIndex(n=>n.getBoundingClientRect().bottom>=top)
 const y=i<0?0:nodes[i].getBoundingClientRect().top
 cs=(chatPair()?'':'pair')+chatSpeaker()
 button.setAttribute('aria-pressed',String(chatPair()))
 button.textContent=chatPair()?'只看中文':'双语对照'
 chatUpdate()
 const current=box.querySelectorAll('.msg')[i]
 if(current)box.scrollTop+=current.getBoundingClientRect().top-y
}
function customerSummary(r){
 const notes=r.dialog.filter(m=>!hasDialogue(m)).sort((a,b)=>chrono(b,a))
 const archiveHTML=notes.map(m=>{
  const title=[iso(m.at),m.kind,m.state].filter(Boolean).join(' · ')
  return `<article class="record summaryEntry"><small>${E(title)}</small><p>${E(m.zh)}</p>${m.original?`<details><summary>查看原文摘录</summary><p class="foreign" dir="auto">${E(m.original)}</p></details>`:''}${m.source?`<small>${E(m.source)}</small>`:''}</article>`
 }).join('')
 return `<div class="profile summaryPage">
 <div class="record"><h3>客户需求</h3><p>${E(r.need||'待核')}</p></div>
 <div class="record"><h3>下一步 · ${E(r.locked||r.owner)}</h3><p>${E((S.view==='demands'&&r.demandNext)||r.next||'待核')}</p></div>
 <dl class="facts"><dt>首次广告车型</dt><dd>${r.firstAdVerified?E(r.firstAdModel):'待核'}</dd><dt>当前意向</dt><dd>${E(r.model)}</dd><dt>预算</dt><dd>${E(r.budget||'待核')}</dd></dl>
 <h3>摘要与内部记录 · ${notes.length}</h3><small>按最近记录在前排列。以下内容仅供内部参考。</small>
 ${archiveHTML||'<p class="summaryNone">暂无其他记录</p>'}</div>`
}
function chatToolbar(){
 return `<div class="drawer-tools"><input id="chatq" maxlength="150" aria-label="搜索本客对话" type="search" placeholder="搜索对话" value="${E(cq)}"><select aria-label="按说话人筛选" id="side">${opt({'':'双方',in:'客户',out:'我方'},chatSpeaker())}</select><button id="bilingual" data-op="bilingual" aria-pressed="${chatPair()}">${chatPair()?'只看中文':'双语对照'}</button>${ico('first','up','到最早记录','iconbtn')}${ico('end','down','到最新记录','iconbtn')}</div><div class="notehead"><span id="chatStats" role="status"></span><small>从早到晚</small></div>`
}
function detailFooter(r){
 if(r.lookupOnly)return '<div class="dfoot"><small>仅供查阅，未进入待办或交办。</small></div>'
 const link=contactBtn(r),dl=ico('transcript','download','导出此客户的完整归档文本','iconbtn')
 if(OFFLINE)return `<div class="dfoot">${dl}<small>离线只读快照</small></div>`
 const reply=tab==='chat'
 const locked=reply&&aqBlocked(r)
 const button=reply?`<button id="replyChinese" data-op="replyChinese" class="primary" title="${E(locked||'写下给当前客户的中文原话，可含报价')}">${locked?ic('lock'):ic('chat')}用中文回复</button>`:''
 return `<div class="dfoot">${link}${dl}${reply?ico('addmsg','file','补录对话','iconbtn'):'<button data-op="addmsg">补录对话</button>'}<button class="${reply?'followUp':'primary'}" data-op="edit">${ic('pencil')}记录跟进</button>${button}</div>`
}
function profile(r){
 const history=(r.edits||[]).map(e=>`<div class="record"><div class="bar"><b>${E(iso(e.saved))}</b>${pill(e.category)}</div><p>${E(e.note||e.next)}</p><details><summary>查看当时的档案</summary><p>${E([e.owner,e.model,e.need,e.next,e.dealStage,e.due].filter(Boolean).join('\n'))}</p></details></div>`).join('')
 const facts=arr=>`<dl class="facts">${arr.map(([k,v])=>`<dt>${k}</dt><dd>${E(v||'—')}</dd>`).join('')}</dl>`
 if(tab==='task')return `<div class="profile">
 ${r.locked||r.stale||r.guard?`<div class="callout">${E([r.locked||r.guard,r.stale?'有新收发，请重新核对上次手记':''].filter(Boolean).join(' · '))}</div>`:''}
 <div class="record"><h3>客户需求 · ${E(r.kind)}</h3><p>${E(r.need)}</p>${r.original?`<p dir="auto" class="foreign">${E(r.original)}</p>`:''}</div>
 ${facts([...(Object.hasOwn(r,'salesOwner')?[['销售分工',salesLabel(r)],['接待进度',r.salesStage]]:[]),['负责人',r.owner],['跟进状态',label[r.category]],['通话进度',r.call],['通话时间',r.callAt&&iso(r.callAt)],['复查提醒',[r.due,r.dueTime].filter(Boolean).join(' ')],['原表复查日',r.sourceDue],['复联核查',r.timeState],['最近来信',r.lastIn&&iso(r.lastIn)],['最近发出',r.lastOut&&iso(r.lastOut)],['可核回执',r.receipt]])}
 <h3>跟进手记 · ${r.edits.length}</h3>${history||'<small>尚未人工修改档案</small>'}
 <details class="record"><summary>查看原始跟进表 · ${r.row?'第 '+r.row+' 行':'未收录'}</summary><p>${E(r.history||'无原表摘录')}</p></details></div>`
 return `<div class="profile"><div class="bar"><h3>联系资料</h3>${OFFLINE||r.lookupOnly?'':`<button data-op="wa" class="waLookup">${r.phone?'管理':'关联'} WhatsApp</button>`}</div>${facts([['客户编号',r.key],['客户等级',gradeLabels[r.priority]],['分级依据',r.gradeReason],['首询日期',r.firstInquiry||inquiryLabel(inquiryDay(r))],['首询依据',r.firstInquirySource],['国家 / 区号',countryName(r.code)+'  +'+r.code],['客户称呼',r.alias],['公司',r.company],['联系电话',waNumber(r)?'+'+waNumber(r):OFFLINE?'':'号码待核'],['语言',r.language],['线索来源',r.channel||(r.row?'WhatsApp 台账':'')],['标签',r.tags]])}<h3>采购意向</h3>${facts([['车型归类',r.groups.join(' / ')],['首次广告车型',r.firstAdVerified?r.firstAdModel:'待核'],['当前意向车型',r.model],['预算',r.budget],['意向数量',r.qty],['交易阶段',r.dealStage],['预计金额',r.value?'USD '+r.value:'']])}<div class="callout soft">${E(r.key)}.sqlite3 · 独立客户档案<br>号码归属只用于分类，实际交车地以对话为准。</div></div>`
}
function detail(assistantMode='ask'){
 const r=rowNow(),box=$('#detail')
 if(!box)return
 box.setAttribute('aria-label','客户详情')
 if(!r){box.innerHTML='<div class="empty">选择客户查看对话和跟进</div>';return}
 if(r.lookupOnly&&tab==='assistant')tab='chat'
 const total=chatLines(r).length,star=stars.has(r.key)
 box.innerHTML=`${detailNavigator(r)}<div class="dhead"><div class="bar"><div class="line">${priority(r)}<h2>${waIdentity(r)}${r.alias?' · '+E(r.alias):''}</h2>${pill(r.category)}${r.sameTail.length?'<span class="dupe">重号</span>':''}</div><div class="btns">${r.lookupOnly?'':ico('star','star',star?'取消星标':'加星标',star?'plain selected-star':'plain',star)}${ico('copy','copy','复制客户编号')}${ico(wide?'hide':'wide',wide?'cross':'expand',wide?'关闭详情':'展开详情')}</div></div>
 <div class="caption clip" title="${E(r.model)}">${r.lookupOnly?'仅供查阅 · ':r.directOnly?'按编号查看 · ':''}${flag(r.code)} ${E(countryName(r.code))} +${r.code}${Object.hasOwn(r,'salesOwner')?' · '+E(salesLabel(r))+' · '+E(r.salesStage):''} · 当前意向 ${E(r.model)}</div>
 ${r.sameTail.length?`<div class="sameTail">同尾号还有 ${E(r.sameTail.join('、'))}，请按原话区分</div>`:''}
 ${tab==='chat'||tab==='summary'?'':`<div class="next"><strong>${E(r.locked||r.owner)} · 下一步</strong>${E(((S.view==='demands'&&r.demandNext)||r.next||''))}</div>`}</div>
 <div class="tabs">${[['chat','完整对话',total],['summary','客户摘要',''],...(OFFLINE||r.lookupOnly?[]:[['assistant','中文助手',assistantBadge(r.key)]]),['task','跟进提醒',''],['profile','客户资料','']].map(([k,t,n])=>`<button class="${tab===k?'sel':''}" aria-pressed="${tab===k}" data-tab="${k}">${t}<small>${n}</small></button>`).join('')}</div>
 ${tab==='chat'?chatToolbar():''}
 <div class="thread" id="stream">${tab==='chat'?'':tab==='summary'?customerSummary(r):tab==='assistant'&&!OFFLINE?assistantHTML(r,assistantMode):profile(r)}</div>
 ${detailFooter(r)}`
 if(tab==='chat')chatUpdate()
 if(tab==='assistant'&&!OFFLINE){assistantButtons();loadAssistant()}
}
function updateLink(){
 if(OFFLINE)return
 const url=deskUrl()
 if(location.pathname+location.search+location.hash!==url)history.replaceState(null,'',url)
}
function showCurrent(k,full){
 if(typeof closeHistory==='function'&&selected!==k)closeHistory()
 selected=k;wide=full;tab='chat';cs=S.view==='personal'?'pair':'';cq=''
 document.body.classList.toggle('wide',wide)
 document.querySelectorAll('.listrow').forEach(el=>el.classList.toggle('active',el.dataset.key===k))
 detail();updateLink()
}
function render(reset=false,preserve=null){
 if(!D)return
 if(wide&&selected&&!rowNow()){wide=false;selected='';tab='chat';cs=cq=''}
 if(reset){page=0;selected='';wide=false;tab='chat';cq='';cs=''}
 const finder=$('#q'),demands=S.view==='demands'
 finder.placeholder=demands?'搜号码、需求、车型、下一步':OFFLINE?'搜索尾号、车型、原文或中文译文':'搜完整号码、尾号、车型或对话'
 finder.ariaLabel=demands?'搜索号码、客户需求或车型':'全局搜索'
 if(S.view==='personal')return renderPersonal(reset,preserve)
 if(demands)return renderDemands(reset,preserve)
 if(S.view==='messages')return renderMessages(reset,preserve)
 const t=tree.find(m=>m.code===S.code),base=getRows()
 shown=S.view==='search'&&lookupRule(S.query)?base:base.filter(r=>check(r,S.queue))
 if(requiresChoice()&&!wide)selected=''
 page=Math.min(page,Math.max(0,Math.ceil(shown.length/PER)-1))
 if(!shown.some(r=>r.key===selected)&&!(preserve?.key===selected&&rowNow())){selected=requiresChoice()?'':shown[page*PER]?.key||'';cq='';cs='';tab='chat';if(!selected)wide=false}
 const current=shown.findIndex(r=>r.key===selected)
 if(!wide&&current>=0)page=Math.floor(current/PER)
 document.body.classList.toggle('wide',wide)
 updateLink()
 const h={home:'跟进工作台',clients:'客户档案',plan:'复查与预约',star:'星标客户',manual:'人工接手',videos:'通话安排',phone:'手机核对',missing:'待补原文',board:'销售看板',analysis:'业务分析',search:'搜索结果',ins:'分析明细'}[S.view]
 const stamp=iso(D.generated),title=S.title||(t?t.name+(S.model?' / '+S.model:''):h)
 const subtitle=t?`按号码归属分类 · ${t.count} 位客户 · ${t.models.length} 类车型 · 跨车型客户只计一次`:S.view==='home'?`${stamp.slice(0,10)}  ·  ${all.length} 份档案  ·  ${count('focus')} 位有待办  ·  通话可与待办重合`:S.view==='board'?'按跟进状态分栏，点一张卡片记录进展。左右滚动查看更多。':S.view==='analysis'?'点击各项数字查看具体客户。各项意向可能重合。':S.view==='clients'?`${all.length} 份档案 · ${count('orig')} 份含原文或摘录 · 选择左侧国家查看当地车型`:'按奥克兰时间显示 · 仅使用已归档资料'
 nav()
 root.innerHTML=`${deskOn()?deskHeader(base):`<div class="heading bar"><div><h1>${E(title)}</h1><small>${E(subtitle)}</small><button class="turnSyncMini" data-op="syncReport">${E(syncStatus().text)}</button></div><div class="btns">${S.view==='ins'?'<button data-view="analysis">返回分析</button>':''}${S.view==='search'?'<button data-op="backSearch">返回原名单</button>':''}${S.view==='board'?'<button data-view="clients">列表</button>':''}<button data-op="csv" ${shown.some(r=>r.lookupOnly)?'hidden':''} title="导出当前筛选结果">${ic('download')}<span class="labeltxt">导出名单</span></button></div></div>`}${OFFLINE?`<div class="callout" style="margin-bottom:12px">本机只读快照 · ${stamp} 奥克兰时间 · 编辑请打开客户管理台</div>`:''}${S.view==='analysis'?insightHTML(all,D):`<div class="split">${S.view==='board'?board():listHTML(base)}<section id="detail" class="panel"></section></div>`}`
 if(S.view==='board'&&!wide){$('.split').style.display='block';$('#detail').hidden=true}
 detail(preserve?.key===selected?preserve.mode:'ask')
 paintSync()
 if(reset)window.scrollTo(0,0)
}
function go(view,options={}){
 if(view==='demands'&&!wide){
  if(S.view==='messages')options.fromMessages={state:{...S},scroll:window.scrollY}
  else if(S.view==='demands')options.fromMessages=S.fromMessages
 }
 S={...initial(),view,queue:({home:'focus',star:'star',videos:'videos',phone:'phone',missing:'missing',manual:'manual',plan:'plan',ins:'ins'}[view]||'all'),sort:view==='plan'?'due':'priority',...options}
 if(view!=='search')$('#q').value=''
 openFilter=false;expanded=false;document.body.classList.remove('menuOpen');render(true)
}
// 只在收到新内容时重绘。客户变更类目后，正在阅读的档案仍保留在详情中。
function keepWorkspace(){
 const row=rowNow(),box=$('#stream'),a=document.activeElement
 const state={key:selected,message:messageAnchor(),mode:$('#aqPane')?.dataset.mode||'ask',x:window.scrollX,y:window.scrollY,
  board:$('.board')?.scrollLeft,tabs:$('#detail .tabs')?.scrollLeft,focus:null}
 if(S.view==='personal'&&state.y>8)state.work=personalAnchor()
 if(S.view==='demands'){
  if(state.y>8)state.demand=demandAnchor()
  state.demandHelp=$('#demandHelp')?.open
 }
 if(a&&(root.contains(a)||$('#nav').contains(a))){
  state.focus={id:a.id,tag:a.tagName,attrs:JSON.stringify(a.dataset),cursor:a.selectionStart,
   end:a.selectionEnd,direction:a.selectionDirection,top:a.scrollTop}
 }
 if(!row||!box)return state
 state.top=box.scrollTop
 state.atEnd=tab==='chat'&&box.scrollTop>0&&box.scrollHeight-box.clientHeight-box.scrollTop<=15
 state.open=Array.from(box.querySelectorAll('details'),d=>d.open?d.textContent:null)
 if(tab==='chat'){
  const top=box.getBoundingClientRect().top
  const cards=Array.from(box.querySelectorAll('.msg'))
  const i=cards.findIndex(n=>n.getBoundingClientRect().bottom>=top)
  if(i>=0){
   state.offset=cards[i].getBoundingClientRect().top-top
   state.anchor=chatLines(row).filter(chatMatches)[i]
  }
  state.input=$('#chatq')?.value
 }
 if(tab==='assistant'){
  state.text=$('#aqText')

 }
 return state
}
function restoreWorkspace(s){
 const box=$('#stream'),same=s.key===selected
 if(same&&box&&s.top!==undefined){
  box.querySelectorAll('details').forEach((el,i)=>{if(s.open[i]===el.textContent)el.open=true})
  if(s.input!==undefined&&$('#chatq'))$('#chatq').value=s.input
  if(s.text&&$('#aqText')){
   // 复用编辑框，保留草稿、原生撤销和输入位置；客户有新消息时提示重新核对。
   $('#aqText').replaceWith(s.text)

   assistantButtons()
  }
  box.scrollTop=s.atEnd?box.scrollHeight:s.top
  if(!s.atEnd&&s.top>0&&s.anchor&&tab==='chat'){
   const i=chatLines(rowNow()).filter(chatMatches).findIndex(m=>m.side===s.anchor.side&&m.at===s.anchor.at&&
    (m.original||m.zh)===(s.anchor.original||s.anchor.zh))
   const card=box.querySelectorAll('.msg')[i]
   if(card)box.scrollTop+=card.getBoundingClientRect().top-box.getBoundingClientRect().top-s.offset
  }
 }
 if(same&&s.tabs!==undefined&&$('#detail .tabs'))$('#detail .tabs').scrollLeft=s.tabs
 if(s.board!==undefined&&$('.board'))$('.board').scrollLeft=s.board
 if(s.focus&&same){
  const f=s.focus,el=f.id?document.getElementById(f.id):[...document.querySelectorAll('#main button,#nav button,#main select')]
   .find(n=>n.tagName===f.tag&&JSON.stringify(n.dataset)===f.attrs)
  if(el&&!el.disabled){
   el.focus({preventScroll:true})
   if(typeof f.cursor==='number')el.setSelectionRange(f.cursor,f.end,f.direction)
   el.scrollTop=f.top
  }
 }
 window.scrollTo(s.x,s.y)
 if(s.work){
  const el=[...root.querySelectorAll('[data-work-row]')].find(n=>n.dataset.key===s.work.key)
  if(el)window.scrollBy(0,el.getBoundingClientRect().top-s.work.top)
 }
 if(s.demand){
  const el=[...root.querySelectorAll('[data-demand-row]')].find(n=>n.dataset.key===s.demand.key)
  if(el)window.scrollBy(0,el.getBoundingClientRect().top-s.demand.top)
 }
 if(s.message){
  const node=[...document.querySelectorAll('[data-message]')].find(el=>el.dataset.message===s.message.id)
  if(node)window.scrollBy(0,node.getBoundingClientRect().top-s.message.top)
 }
}
// 常规名单统计只计来回沟通达标的客户。手查档案仅在精确号码搜索时加入。
function handoffSnapshot(response){
 const tagged=response?.handoffFilter===1
 if(!Array.isArray(response?.rows))throw Error('名单格式不完整')
 const rows=tagged?response.rows.filter(r=>r?.salesVisible===true&&!r.directOnly&&!r.lookupOnly):[]
 const keys=new Set(rows.map(r=>r.key))
 response.directRows=validDirect(response,keys)
 if(!tagged||rows.length!==response.rows.length||response.syncState?.unmatchedKeys?.some(k=>!keys.has(k)))
   response.syncState=null
 if(!tagged)response.awaitingHandoff=true
 response.rows=rows
 delete response.mobileItems
 delete response.mobileResults
 return keys
}
function pruneSalesScope(keys){
 aqState.items=aqState.items.filter(t=>keys.has(t.key))
 aqState.seq++;aqState.queueRevision=''
 // 同一账号暂存本人写下的文字。客户重新出现后也不能沿用旧任务编号或旧对话。
 for(const [id,draft] of aqState.drafts)if(!keys.has(id.split('|')[0])){
   if(!aqHasInput(draft))aqState.drafts.delete(id)
   else aqState.drafts.set(id,{text:draft.text,media:draft.media,nonce:'',context:null})
 }
 if(beforeSearch?.selected&&!keys.has(beforeSearch.selected))beforeSearch=null
 if(ed._row&&!ed.open&&!keys.has(ed._row.key)){ed._row=null;ed.innerHTML=''}
 if(!ed.open)ed.innerHTML=''
 if(!keys.has(selected)&&!rowNow()?.lookupOnly){$('#toast').textContent='';selected='';wide=false;tab='chat';cs=cq=''}
 mobileHistory=mobileHistory.filter(t=>keys.has(t.key))
 if(!mSheet.open)$('#mList').innerHTML=''
 updateMobile({history:mobileHistory})
}
const postponeRead=()=>busy||dirty||live.composing||aqState.writing.size||ed.open&&!$('#liveSync')&&!$('#aqOverview')&&!$('#inquiryDate')
async function refresh(manual=false,after=''){
 if(live.reading)return
 if(D&&postponeRead()){live.deferred=true;return}
 live.reading=true;live.deferred=false;loading=manual||!D;$('#refresh').disabled=true
 try{
 const result=await mobileRead(manual)
 // 网络请求期间也可能打开编辑框，暂缓应用并保留旧版本标识，关闭后重读。
 if(D&&postponeRead()){live.deferred=true;return}
 const stamp=new Intl.DateTimeFormat('sv-SE',{timeZone:'Pacific/Auckland',year:'numeric',month:'2-digit',day:'2-digit',
   hour:'2-digit',minute:'2-digit',second:'2-digit',hourCycle:'h23'}).format(new Date())
 if(!result){
  live.error=false;live.last=stamp;paintSync()
  if(manual)loadAssistant()
  return
 }
 const {data:response,digest}=result
 const keys=handoffSnapshot(response)
 if(typeof reconcileHistory==='function')reconcileHistory(response)
 if(!Number.isFinite(Date.parse(response.generated))||
    response.rows.some(r=>!r?.key||!Array.isArray(r.dialog))||new Set(response.rows.map(r=>r.key)).size!==response.rows.length||
    D&&Date.parse(response.generated)<Date.parse(D.generated))throw Error('台账未能完整读取')
 if(!Array.isArray(response.roles))response.roles=[...new Set(response.rows.map(r=>r.owner).filter(Boolean))]
 const scopeChanged=!!D&&(all.length!==keys.size||all.some(r=>!keys.has(r.key))||
    JSON.stringify((D.directRows||[]).map(r=>[r.key,r.lookupOnly]))!==JSON.stringify(response.directRows.map(r=>[r.key,r.lookupOnly])))
 for(const r of response.directRows)if(!r.lookupOnly)keys.add(r.key)
 const switched=activeViewerChanged(D,response)
 if(switched){
  mobileRetries.clear();mobileHistory=[];if(mSheet.open)mSheet.close()
  aqState.drafts.clear();aqState.items=[];aqState.seq++;aqState.loaded=false
  beforeSearch=null;selected='';wide=false;tab='chat';cq=cs='';$('#q').value=''
  S={...initial(),view:'personal',queue:'all'}
 }
 const signature=JSON.stringify([response.rows,response.directRows])
 const repaint=!D||switched||D.awaitingHandoff!==response.awaitingHandoff||JSON.stringify(D.roles)!==JSON.stringify(response.roles)||after||live.signature!==signature||D.generated.slice(0,10)!==response.generated.slice(0,10)||
   JSON.stringify(D.syncState?.unmatchedKeys)!==JSON.stringify(response.syncState?.unmatchedKeys)
 if(!repaint){
   D={...response,rows:all,directRows:D.directRows}
   live.error=false;live.last=stamp;mobileDigest=digest;paintSync();if(manual)loadAssistant()
   if(manual)toast('已读取站点，客户资料暂无变化')
   return
 }
 const id=!D&&location.hash.startsWith('#client=')?location.hash.slice(8):'',firstLoad=!D
 const saved=D&&!after&&!switched?keepWorkspace():null
 const nextTree=marketTree(response.rows)
 prepareDesk(response.rows)
 prepareDesk(response.directRows)
 response.rows.forEach(r=>{r.search=searchFields(r)})
 D=response;all=D.rows;tree=nextTree
 if(scopeChanged||switched)pruneSalesScope(keys)
 if(firstLoad){
  S=restoreDesk(new URLSearchParams(location.search))
  openFilter=filtersOn()
  if(id&&all.some(r=>r.key===id)){
   if(S.view==='analysis'||!getRows().some(r=>r.key===id&&check(r,S.queue)))S={...initial(),view:'clients',queue:'all'}
   selected=id;wide=true;cs=S.view==='personal'?'pair':'';page=Math.floor(getRows().filter(r=>check(r,S.queue)).findIndex(r=>r.key===id)/PER)
  }
 }
 if(after&&keys.has(after)){
 const nxt=all.find(r=>r.key===after)||directMatch(S.query,after)
 if(nxt&&!getRows().some(r=>r.key===after&&check(r,S.queue))){S={...initial(),view:'clients',queue:'all',code:nxt.code};$('#q').value=''}
 selected=after;wide=true;tab='chat';cq='';cs=''
 }
 live.error=false;live.last=stamp
 render(false,saved)
 if(saved)restoreWorkspace(saved)
 if(ed.open&&$('#aqOverview'))showAssistantOverview(true)
 if(ed.open&&$('#inquiryDate'))inquiryPicker()
 live.signature=signature;mobileDigest=digest
 if(after&&rowNow()?.key===after&&wide)updateLink()
 if(tab!=='assistant'&&(firstLoad||manual||after||switched||scopeChanged))loadAssistant()
 if(manual)toast('已读取同步档案 · '+all.length+' 人')
 }catch(ex){
  live.error=true
  if(!D){
    paintTeamBar()
    $('#sync').textContent='读取失败'
    root.innerHTML=`<div class="empty">${E(ex.message)}<button data-op="reload">重试读取</button></div>`
  }else{
    paintSync()
    if(manual)toast('读取失败，保留上次数据并自动重试。')
  }
 }finally{
  live.reading=false;loading=false;$('#refresh').disabled=false
  if(tab==='assistant'&&D)assistantButtons()
 }
}

function openEditor(type){
 if(!['add','help'].includes(type)&&(!rowNow()||rowNow().lookupOnly))return
 if(OFFLINE&&type!=='help')return
 const r=type==='add'?{key:'',priority:'B',owner:'值班',category:'reply',model:S.model||''}:rowNow()
 const field=(k,t,w='',placeholder='',input='text',attr='')=>`<label class="${w}">${t}<input type="${input}" name="${k}" value="${E(r?.[k]||'')}" placeholder="${E(placeholder)}" ${attr}></label>`
 const pick=(k,t,choices,w='',lock=false)=>k==='owner'&&transferEnabled(r,type)?transferOwnerField(r,choices):`<label class="${w}">${t}<select name="${k}" ${lock?'disabled':''}>${opt(choices,r?.[k]||'')}</select></label>`
 const area=(k,t,n,ph='',req=false)=>`<label class="full">${t}<textarea name="${k}" rows="${n}" placeholder="${E(ph)}" ${req?'required':''}>${E(r?.[k]||'')}</textarea></label>`
 const form=(title,content,save)=>`<form id="form" data-type="${type}" autocomplete="off"><div class="cap bar"><h2>${E(title)}</h2>${ico('cancel','cross','关闭窗口')}</div><div class="inside">${content}</div><footer><span class="error" role="alert"></span><button type="button" data-op="cancel">${save?'取消':'知道了'}</button>${save?`<button type="submit" class="primary">${save}</button>`:''}</footer></form>`
 if(type==='help')ed.innerHTML=form('客户管理台 · 使用说明',`<div class="help">
 <h3>个人工作台</h3><p>待办和统计只计我方回复后客户再次来信的档案。新建档案先内部保存，符合条件后才出现在名单和统计里。</p><p>Frank 跟进各市场二手车，Derek 跟进卡车，Henry 跟进五菱、中兴、福顺等新车。点「待分配」可查看所有尚未分工的客户。切换查看范围不会改变权限。转派请打开客户，在「记录跟进」中选择负责人并保存。</p><p>AI 只接待符合条件的新客首条来信。第二条来信即交真人。Frank、Henry 和 Derek 都可为当前客户写中文原话，含报价也可直接点「代我回复」。只将这条内容按客户实际用语逐句直译，不润色、不增删，不补问候、问题或条件。</p>
 <h3>从国家找到一位客户</h3><p>在顶部或左侧选国家，再点车型和有明确依据的配置。人数按客户去重。点「选车型」可用关键词查找。车型可用斜杠分隔，同一人会在多个车型下出现。分类按号码归属，+7 等共用区号需要再确认。总数按区号、尾号和重号字母去重。</p>
 <h3>客户等级与新增询盘</h3><p>点 A、B、C、D 按等级查找，再点一次取消。点「今日新增」按奥克兰日期查找每位客户首次询盘，可叠加地区、车型和关键词。首询日期待核和非询盘分别列出。点「客户资料」查看依据，点「记录跟进」调整等级。</p><h3>搜索与跟进</h3><p>按 ⌘ K 或 / 开始搜索。输入完整号码、编号或四位尾号，跨负责人查找已同步的客户。尾号也可以用中文数字输入。重号请核对全号、车型和编号。标注「仅供查阅」的档案可看对话，不能交办或改档。用 ↑ ↓ 切换客户，按 Esc 关闭详情。完整国际号码可精确查找当前绑定，输入四位尾号可查重，点星号可收藏。在「记录跟进」安排复查、分配责任人和登记通话。</p>
 <h3>怎样理解对话记录</h3><p>打开「完整对话」可按奥克兰时间从早到晚查看双方中文译文。点击「双语对照」展开原文。摘录、缺原文和时间未核的记录会单独注明。只有摘要时，前往「客户摘要」查看需求、下一步和内部记录。手动补录只存档，不发给客户，也不修改复联时间。</p>
 <h3>末句与中文助手</h3><p>「客户说的最后一句」按发言方筛选，包括致谢和人工接手的会话。「末句待核」用于查缺失内容或顺序不明的对话。点击顶部实查时间，可核对最近一轮逐句归档的缺口。</p><p>打开客户的「用中文回复」，输入要发的中文原话，点「代我回复」即授权单次发送。「提问」和「只拟稿」只供内部使用。停联、人工接手或身份不明等限制继续生效。也可选最多 6 张照片或 1 条视频，配文可留空。二手车素材只用已核实整牌遮挡的副本。</p><p>到「我的交办」看进度。排队中可撤销。仅「已发送」「已送达」「已读」表示已通过 WhatsApp 实发。实发记录以 1 分钟内同步为目标，状态待核时请勿重复提交。</p>
 <h3>工作台口径</h3><p>待答、待补和可推进按一人一个主状态归类。催视频与主状态可能重合。人工接手、停联和需核手机的档案分开处理。复查时间为奥克兰时间，非自动外发提醒。</p>
 <h3>WhatsApp</h3><p>查找时可复制尾号到已登录的 WhatsApp 搜索。核对区号、车型和原话后关联完整号码。已关联的联系人可以直接打开会话，管理号码请进「客户资料」。此入口不自动发送或读取聊天。已关联号码仅供授权团队使用。</p><h3>档案与隐私</h3><p>点同步查看操作回执。手机写入经 Mac 核对，冲突时请更新资料后重试。读取时间不代表 WhatsApp 全量同步。导出文件可能包含私密对话，请只在内部保管。</p></div>`)
 else if(type==='msg'){
 ed.innerHTML=form('补录对话 · '+E(waTitle(r)),`<div class="formGrid"><div class="callout soft">${E(r.model)} · 仅保存到此客户档案，不发送消息。</div>${pick('side','说话人',side)}${pick('kind','记录类型',values(['对照译文','语音听译','沟通摘要']))}${field('at','对话发生时间 · 奥克兰','full','','datetime-local','required')}<label class="full">原文<textarea rows="4" dir="auto" name="original" placeholder="粘贴原始消息，语音听译或摘要可省略"></textarea></label>${area('zh','中文内容',4,'请按所选类型填写译文或摘要',true)}</div>`,'保存到档案')
 ed.querySelector('[name=at]').value=nz()
 }else{
 const add=type==='add'
 ed.innerHTML=form(add?'新增客户':'记录跟进 · '+E(waTitle(r)),`<div class="formGrid">
 ${add?field('key','区号-尾号（同号加字母）','','例如 992-1234B','text','required pattern="[1-9][0-9]{0,3}[-][0-9]{4}[A-Z]?"')+field('alias','客户称呼')+'<div class="muted" id="matches">输入编号可检查同尾号档案</div>':''}
 ${r.locked?`<div class="callout">${E(r.locked)} · 保留既定分工，仅作内部记录</div>`:''}
 ${field('model','意向车型 · 多款用 / 分隔','full','例如 坦克 400 Hi4-T / 极氪 9X','text','required')}
 ${pick('category','跟进状态',label,'third',r.locked)}${pick('priority','客户等级',gradeLabels,'third')}${pick('owner','负责人',values(D.roles),'third',r.locked)}
 ${!add&&Object.hasOwn(r,'salesOwner')?`<div class="muted">当前销售分工 · ${E(salesLabel(r))} · ${E(r.salesCategory||'待核')}${r.locked?'':'。手工转派请选择负责人并保存。'}</div>`:''}
 ${area('need','客户需求',2,'客户希望我们解决什么',true)}${area('next','下一步',2,'具体该做什么',true)}
 ${field('due','复查日期 · 奥克兰','','','date')}${field('dueTime','复查时间','','','time')}
 <div class="btns"><button type="button" data-day="0">今天</button><button type="button" data-day="1">明天</button><button type="button" data-day="3">三天后</button><button type="button" data-day="7">一周后</button><button type="button" data-day="">取消提醒</button></div>
 ${pick('call','通话进度',{'':'未安排',...values(calls)})}${field('callAt','预约时间 · 奥克兰','','','datetime-local')}
 ${area('note','本次手记',2,'可选，保存后追加至内部记录')}
 <details ${add?'open':''}><summary>客户资料与交易阶段</summary><div class="formGrid">${add?'':field('alias','客户称呼')}${add?field('phone','已核实的 WhatsApp（可留空）','','+ 国家区号和完整号码','tel'):''}${field('company','公司')}${field('language','语言')}${field('channel','线索来源','','例如 Facebook')}${field('tags','标签','','车行，批量，订单需求')}${field('budget','客户预算（注明币种）')}${field('qty','意向数量')}${pick('dealStage','交易阶段',{'':'未登记',...values(['新询盘','需求确认','找车核价','已报价','洽谈中','已成交','已流失',r.dealStage].filter(Boolean))})}${field('value','预计金额 · USD','','仅填数字','number','min="0" step="0.01"')}</div></details>
 </div>`,add?'建立档案':'保存跟进')
 if(add&&S.code)ed.querySelector('[name=key]').value=S.code+'-'
 }
 ed._row=r;dirty=false;ed.showModal()
}
function cancel(){if(busy)return;if(!dirty||confirm('放弃本次尚未保存的内容？')){dirty=false;ed.close()}}
ed.addEventListener('cancel',e=>{e.preventDefault();cancel()})
ed.addEventListener('input',e=>{
 if(e.target.id==='inquiryDate')return
 dirty=true
 if(e.target.name==='key'){
 const key=e.target.value,tail=key.split('-')[1]?.slice(0,4)||''
 const found=all.filter(r=>r.tail.startsWith(tail)&&tail.length===4)
 $('#matches').textContent=found.length?'核对同尾号档案 · '+found.map(r=>r.key+' '+r.model).join(' / '):tail.length===4?'未找到相同尾号':'请填写区号和四位尾号'
 }
})
ed.addEventListener('submit',async ev=>{
 ev.preventDefault()
 if(busy||loading)return
 const form=ev.target,type=form.dataset.type,old=ed._row,btn=form.querySelector('[type=submit]')
 if(type==='wa')return bindWa()
 if(!btn||type==='help')return
 const obj=Object.fromEntries(new FormData(form))
 if(type!=='add')obj.key=old.key
 setSalesTransfer(obj,old,type)
 if(type==='msg')Object.assign(obj,{ver:old.ver,revision:old.revision})
 if(type!=='msg')Object.assign(obj,{create:type==='add',stamp:old.stamp,revision:old.revision,ver:old.ver,category:obj.category||old.category,owner:obj.owner||old.owner})
 busy=true;btn.disabled=true
 try{
 const ans=await mobilePost(type==='msg'?'transcript':'save',obj)
 dirty=false;ed.close();toast(obj.key+' · '+mLabels[ans.receipt.stage]+(type==='add'?' · 客户再次回信后列入工作台':''))
 }catch(ex){ed.querySelector('.error').textContent=ex.message}
 finally{busy=false;btn.disabled=false}
})
function download(name,txt,mime){
 const a=document.createElement('a');a.href=URL.createObjectURL(new Blob(['\ufeff',txt],{type:mime+';charset=utf-8'}));a.download=name;a.click();setTimeout(()=>URL.revokeObjectURL(a.href),5000)
}
function exportList(){
 if(shown.some(r=>r.lookupOnly))return toast('仅供查阅的客户不能导出')
 if(teamOffline())return toast('请先重新读取，再导出最新资料。')
 const safe=x=>{const str=String(x??'');return '"'+(/^[\s]*[=+\-@＝＋－＠]/.test(str)?"'":'')+str.replace(/"/g,'""')+'"'}
 const matrix=[['客户编号','国家（按区号）','称呼','车型归类','意向车型','客户等级','分级依据','首询日期（奥克兰）','首询依据','状态','负责人','客户需求','下一步','复查日期','复查时间','通话','预约','最近互动','回执','交易阶段','意向数量','预算','预计金额 USD','标签','留存条目','含原文'],...shown.map(r=>[r.key,countryName(r.code),r.alias,r.groups.join(' / '),r.model,r.priority,r.gradeReason,r.firstInquiry||inquiryLabel(inquiryDay(r)),r.firstInquirySource,label[r.category],r.owner,r.need,r.next,r.due,r.dueTime,r.call,r.callAt,r.latest,r.receipt,r.dealStage,r.qty,r.budget,r.value,r.tags,r.dialog.length,r.dialog.filter(m=>m.original).length])]
 download('ZCZ-客户清单-'+today()+'.csv',matrix.map(a=>a.map(safe).join(',')).join('\r\n'),'text/csv')
}
function exportChat(r){
 if(!r||r.lookupOnly)return
 if(teamOffline())return toast('请先重新读取，再导出最新资料。')
 const lines=r.dialog.map(m=>[iso(m.at)+' · '+side[m.side]+' · '+m.kind+' '+m.state,m.original,m.zh,'来源  '+m.source].filter(Boolean).join('\n'))
 download('ZCZ-'+r.key+'-对话记录.txt',['ZCZ Motors   '+r.key+'   '+r.model,'仅包含已同步资料。摘要非逐字译文，时间按奥克兰显示。','需求  '+r.need,'下一步  '+r.next,...lines].join('\n\n'),'text/plain')
}
function pin(){
 if(!rowNow()||rowNow().lookupOnly)return
 const saved=keepWorkspace()
 if(stars.has(selected))stars.delete(selected);else stars.add(selected)
 try{localStorage.setItem('zczFav',JSON.stringify([...stars]))}catch{toast('星标仅在本次打开期间有效')}
 render(false,saved);restoreWorkspace(saved)
}
function hide(){
 if(typeof closeHistory==='function')closeHistory()
 document.body.classList.remove('menuOpen','wide')
 if(wide&&['demands','personal'].includes(S.view)){
  const key=selected
  wide=false;render(false,{demandHelp:$('#demandHelp')?.open})
  const row=[...root.querySelectorAll(S.view==='personal'?'[data-work-row]':'[data-demand-row]')].find(n=>n.dataset.key===key)
  row?.focus({preventScroll:true})
  if(row&&(row.getBoundingClientRect().top<60||row.getBoundingClientRect().top>innerHeight-90))row.scrollIntoView({block:'center'})
  return
 }
 if(wide){wide=false;render();updateLink();const a=$('.listrow.active');if(a&&(a.getBoundingClientRect().top<66||a.getBoundingClientRect().bottom>innerHeight))a.scrollIntoView({block:'center'})}
}
function access(key){showCurrent(key,true)}
async function copyKey(){try{await navigator.clipboard.writeText(selected);toast('已复制 '+selected)}catch{toast('客户编号 '+selected)}}
document.addEventListener('click',ev=>{
 const b=ev.target.closest('button,[data-op]')
 if(!b||b.disabled)return
 const d=b.dataset,k=d.op
 if(k==='closeHistory')return closeHistory()
 if(d.historyMedia)return openHistory(d.historyMedia)
 if('day'in d){const f=$('#form');f.elements.due.value=d.day===''?'':new Date(Date.parse(today())+86400000*Number(d.day)).toISOString().slice(0,10);if(!d.day)f.elements.dueTime.value='';dirty=true;return}
 if(k==='cancel')return cancel()
 if(k==='reload')return refresh(true)
 if(!D)return
 if(S.view==='personal'&&(d.viewer||d.sales||d.work||k==='changeViewer'||k==='workMore'))return changePersonal(d)
 if(k==='goPriority'&&demandActionsReady())return go('demands',{demandPriority:true})
 if(k==='showAssigned'&&demandActionsReady()){$('#q').value='Frank处理';return searchDesk('Frank处理')}
 if(k==='demandPriority'&&demandActionsReady()){S.demandPriority=!S.demandPriority;return render(true)}
 if('demandKind'in d){S.demandKind=d.demandKind;return render(true)}
 if(k==='demandMore'){S.limit+=PER;return render()}
 if(k==='clearDemandQuery'){$('#q').value='';return searchDesk('')}
 if('grade'in d)return deskPick({priority:S.priority===d.grade?'':d.grade,queue:'all'})
 if('inquiry'in d)return chooseInquiry(d.inquiry)
 if(k==='teamSync')return $('#mTasks').click()
 if(k==='inquiries')return inquiryPicker()
 if(k==='inquiryFind')return findInquiry()
 if('turn'in d)return pickTurn(d.turn,d.scope==='nav')
 if('aq'in d)return assistantAction(d)
 if('messages'in d)return go('messages',{messages:d.messages})
 if(k==='messageMore'){S.limit+=PER;render();return}
 if('message'in d)return openMessage(d.key,Number(d.line))
 if('key'in d){if(S.view==='board')$('#detail').hidden=false;return access(d.key)}
 if('view'in d)return go(d.view)
 if('country'in d)return deskPick({code:d.country===S.code&&!S.model?'':d.country,model:'',spec:''})
 if('region'in d)return deskPick({code:d.region,model:'',spec:''})
 if('model'in d)return deskPick({code:S.code,model:d.model,spec:''})
 if('spec'in d)return deskPick({spec:d.spec})
 if('step'in d)return stepCustomer(Number(d.step))
 if('ins'in d)return go('ins',{ins:d.ins,title:d.title})
 if('queue'in d){S.queue=d.queue;S.status='';render(true);return}
 if('page'in d){page=Number(d.page);selected=requiresChoice()?'':shown[page*PER]?.key||'';tab='chat';cq='';cs='';render();$('.listbar')?.scrollIntoView({block:'start'});window.scrollBy(0,-75);return}
 if('tab'in d){tab=d.tab;detail();return}
 const actions={
 syncReport:showSync,backMessages,nav:()=>document.body.classList.toggle('menuOpen'),hide,returnList:()=>{wide=false;render()},chooseModel:modelPicker,backSearch:returnFromSearch,
 wa:waEditor,waCopy:copyTail,unlink:()=>bindWa(true),waList:()=>go('clients',{queue:'linked'}),urgent:()=>go('home',{queue:'call'}),
 allInGroup:()=>go('clients',{code:S.code,model:S.model,spec:S.spec}),
 wide:()=>{wide=true;document.body.classList.add('wide');detail();updateLink()},
 copy:copyKey,star:pin,edit:()=>openEditor('edit'),add:()=>openEditor('add'),addmsg:()=>openEditor('msg'),help:()=>openEditor('help'),transcript:()=>exportChat(rowNow()),csv:exportList,
 first:()=>$('#stream').scrollTop=0,end:()=>$('#stream').scrollTop=$('#stream').scrollHeight,
 resetChat:()=>{cq='';cs='';detail()},bilingual:toggleBilingual,replyChinese:openChineseReply,filter:()=>{openFilter=!openFilter;render()},
 clear:()=>{$('#q').value='';Object.assign(S,{query:'',inquiry:'',priority:'',owner:'',stage:'',status:'',has:'',last:''});openFilter=false;render(true)}
 }
 if(k&&Object.hasOwn(actions,k))actions[k]()
})
document.addEventListener('change',ev=>{
 const a=ev.target

 if(a.id==='extraRegion')return deskPick({code:a.value,model:'',spec:''})
 if(a.id==='extraQueue'){S.queue=a.value||'all';S.status='';return render(true)}
 if(a.dataset.filter){S[a.dataset.filter]=a.value;if(['status','priority'].includes(a.dataset.filter)&&a.value&&deskOn())S.queue='all';render(true)}
 if(a.id==='side'){cs=(chatPair()?'pair':'')+a.value;chatUpdate()}
})
document.addEventListener('input',ev=>{
 const a=ev.target
 if(a.id==='aqText')assistantInput(a)
 if(a.id==='chatq'){cq=a.value.trim();chatUpdate()}
 if(a.id==='q'&&D){searchDesk(a.value.trim())}
})
document.addEventListener('keydown',ev=>{
 if(typeof historyPreview!=='undefined'&&historyPreview)return
 if(ed.open||mSheet.open||ev.isComposing||!D)return
 const writing=ev.target.matches('input,textarea,select')
 if(((ev.ctrlKey||ev.metaKey)&&ev.key.toLowerCase()==='k')||(ev.key==='/'&&!writing)){ev.preventDefault();hide();$('#q').focus();$('#q').select();return}
 if(ev.key==='Escape'){if(wide||document.body.classList.contains('menuOpen'))hide();else if(S.view==='search')returnFromSearch();else if(S.query){$('#q').value='';searchDesk('')}return}
 if(ev.target.id==='q'&&ev.key==='Enter'&&shown.length){if(requiresChoice()){ev.preventDefault();return}$('#q').blur();access(shown[0].key);return}
 if(writing||ev.altKey||ev.metaKey||ev.ctrlKey)return
 if(['ArrowDown','ArrowUp'].includes(ev.key)&&(wide||!['demands','personal'].includes(S.view))&&shown.length&&S.view!=='analysis'&&(wide||!['board','messages'].includes(S.view))){
 ev.preventDefault();stepCustomer(ev.key==='ArrowDown'?1:-1)
 }
})
addEventListener('beforeunload',e=>{if(dirty||assistantUnsaved()){e.preventDefault();e.returnValue=''}})
$('#mag').innerHTML=ic('find');$('#refresh').innerHTML=ic('roll');$('#menu').innerHTML=ic('menu');$('#new').hidden=!!OFFLINE;$('#refresh').hidden=!!OFFLINE
refresh()
if(!OFFLINE)startAssistantPolling()
mobileStart()

addEventListener('hashchange',()=>{
 if(!D||OFFLINE)return
 if(ed.open||dirty){updateLink();return}
 if(!location.hash){if(wide)hide();return}
 const id=location.hash.startsWith('#client=')?location.hash.slice(8):''
 if(!all.some(r=>r.key===id)){updateLink();toast('未找到对应的客户编号');return}
 if(!shown.some(r=>r.key===id)||S.view==='analysis')go('clients')
 access(id)
})
