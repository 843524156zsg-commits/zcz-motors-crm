
'use strict'
const $=s=>document.querySelector(s), E=x=>String(x??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]))
const I={
 home:'M3 3h7v7H3z M14 3h7v7h-7z M3 14h7v7H3z M14 14h7v7h-7z',people:'M3 20v-2a5 5 0 0 1 5-5h3a5 5 0 0 1 5 5v2M13 7a3.5 3.5 0 1 1-7 0 3.5 3.5 0 0 1 7 0M16 4a3 3 0 0 1 0 6m2 4q4 1 3 6', chart:'M4 3v17h17M9 15V9m5 6V4m5 11v-4',board:'M3 4h18v16H3z M9 4v16m6-16v16M5 8h2m4 0h2m4 0h2',clock:'M21 12a9 9 0 1 1-18 0 9 9 0 1 1 18 0M12 6v6l4 2',date:'M3 5h18v16H3zM7 3v4m10-4v4M3 10h18m-14 5h2m4 0h3',star:'m12 2 3.1 6.4 7 .9-5.1 4.9 1.3 7L12 18l-6.3 3.2 1.3-7-5.1-4.9 7-.9z',roll:'M21 11a9 9 0 1 0-1.5 6M21 4v7h-7',find:'M17 10a7 7 0 1 1-14 0 7 7 0 0 1 14 0m-2 5 6 6',back:'m15 6-6 6 6 6',right:'m9 6 6 6-6 6',down:'m6 9 6 6 6-6',up:'m6 15 6-6 6 6',expand:'M14 3h7v7m0-7-8 8M10 21H3v-7m0 7 8-8',cross:'M6 6l12 12M6 18 18 6',video:'M3 5h12v14H3z M15 10l6-4v12l-6-4',chat:'M3 4h18v13H9l-6 4zM7 9h10m-10 4h6',file:'M5 3h9l5 5v13H5zM14 3v6h5M9 13h6m-6 4h4',rise:'m3 17 7-7 4 4 7-9M14 5h7v7',filter:'M3 7h4m4 0h10M3 17h10m4 0h4M7 4h4v6H7zm6 10h4v6h-4z',menu:'M3 6h18M3 12h18M3 18h18',phone:'M6 2h12v20H6z M11 18h2',check:'m4 12 5 5L20 6',lock:'M5 11h14v10H5zM8 11V7a4 4 0 0 1 8 0v4'
}
function ic(k,fill=false){return `<svg class="ico" aria-hidden="true" viewBox="0 0 24 24" fill="${fill?'currentColor':'none'}" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round"><path d="${I[k]}"/></svg>`}
const ico=(op,k,t,c='plain',fill=false)=>`<button class="${c}" title="${E(t)}" aria-label="${E(t)}" data-op="${op}" type="button">${ic(k,fill)}</button>`
const flags={'992':'🇹🇯','976':'🇲🇳','93':'🇦🇫','966':'🇸🇦','971':'🇦🇪','92':'🇵🇰'}
const flag=k=>`<span class="flag">${flags[k]||'◎'}</span>`
const label={reply:'待回复',supply:'待补资料',progress:'可推进',waiting:'等客户',manual:'人工接手',hold:'待核或暂停',stop:'停止跟进',done:'跟进完成'}
const side={in:'客户',out:'我方',note:'内部记录'}
const dash=['reply','supply','progress'],calls=['催拨','等约','已约','未接','已完成','已处理']
const nz=()=>new Intl.DateTimeFormat('sv-SE',{timeZone:'Pacific/Auckland',year:'numeric',month:'2-digit',day:'2-digit',hour:'2-digit',minute:'2-digit',hourCycle:'h23'}).format(new Date()).replace(' ','T')
function today(){return nz().slice(0,10)}
function when(t){return !t?'未核':t.slice(0,10)===today()?('今天 '+t.slice(11,16)).trim():t.slice(5,16).replace('-','/').replace('T',' ')}
const iso=t=>t?t.slice(0,16).replace('T',' '):'时间未核'
const pill=(a,b)=>`<span class="pill ${E(a)}">${E(b||label[a])}</span>`
const opt=(entries,v)=>Object.entries(entries).map(([x,n])=>`<option value="${E(x)}"${v===x?' selected':''}>${E(n)}</option>`).join('')
const values=l=>Object.fromEntries(l.map(x=>[x,x]))
const root=$('#main'),ed=$('#editor')
let D,all=[],tree=[],shown=[],page=0,selected='',wide=false,tab='chat',openFilter=false,expanded=false,loading=false,tm,stars=new Set()
try{stars=new Set(JSON.parse(localStorage.getItem('zczFav')||'[]'))}catch{}
const initial=()=>({view:'home',code:'',model:'',queue:'focus',query:'',priority:'',owner:'',status:'',stage:'',has:'',sort:'priority',ins:'',title:''})
let S=initial(),cq='',cs='',mobileRevision='',refreshFailed=false
const PER=35
const points=r=>r.call==='催拨'?-200:(r.due&&r.due<=today()&&!['done','stop'].includes(r.category)?-100:0)+(dash.includes(r.category)?0:200)+({A:0,B:40,C:80}[r.priority]||0)+Math.min(r.rank,39)
const due=r=>!!(r.due&&r.due<=today()&&!['done','stop'].includes(r.category))
const isPhone=r=>['正文未同步','核我方发送'].includes(r.kind)
const hasOrig=r=>r.dialog.some(m=>m.original)
const judge={all:()=>true,focus:r=>dash.includes(r.category),call:r=>r.call==='催拨',videos:r=>['催拨','等约','未接','已约'].includes(r.call),review:r=>r.review,dates:due,plan:r=>!!(r.due||r.callAt),phone:isPhone,star:r=>stars.has(r.key),changed:r=>r.stale||r.updated,orig:hasOrig,missing:r=>!hasOrig(r),ins:r=>insightMatch(r,S.ins)}
const check=(r,k)=>judge[k]?judge[k](r):r.category===k
const count=(key,rows=all)=>rows.filter(r=>check(r,key)).length
const filtersOn=()=>['owner','priority','status','stage','has'].some(k=>S[k])
const clean=x=>String(x||'').toLowerCase().normalize('NFKC').replace(/[\s\-+]/g,'')
// 展示和搜索只采用当前档案已核实的完整绑定。代号、历史文本和档案尾号均不能补齐号码。
function waNumber(r){
 const n=r?.phone
 return D&&r?.waLinked===true&&typeof n==='string'&&/^\+[1-9]\d{6,14}$/.test(n)&&
  /^[1-9]\d{0,3}-\d{4}[A-Z]?$/.test(r.key)&&r.key===r.code+'-'+r.tail&&
  n.startsWith('+'+r.code)&&n.endsWith(String(r.tail).slice(0,4))?n.slice(1):''
}
function waTitle(r){
 const n=waNumber(r)
 return n?'+'+n+' · '+r.key:r.key+(' · 号码待核')
}
function waIdentity(r){
 const n=waNumber(r)
 return '<bdi class="contactNumber" dir="ltr">'+E(n?'+'+n:r.key)+'</bdi>'+
  (n?'<small class="contactCode">'+E(r.key)+'</small>':'<small class="contactCode">号码待核</small>')
}
function waQuery(value){
 const s=String(value||'').normalize('NFKC').trim()
 if(!s||/^[1-9]\d{0,3}-\d{4}[A-Z]?$/i.test(s))return ''
 const n=s.replace(/[\s.()\-\u200e\u200f\u202a-\u202e\u2066-\u2069]/g,'').replace(/^(?:\+|00)/,'')
 return /^[1-9]\d{6,14}$/.test(n)?n:''
}
const searchFields=r=>clean([r.key,r.alias,waNumber(r),r.company,countryName(r.code),r.market,r.model,r.groups.join(' '),r.need,r.next,r.kind,r.original,r.owner,r.tags,r.budget,r.language,r.dealStage,r.history,...r.dialog.map(m=>m.zh+' '+m.original)].join('|'))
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
function getRows(){
 const exact=S.view==='search'&&lookupRows(S.query)
 if(exact)return exact
 const phone=waQuery(S.query)
 const q=clean(S.query),num=/^\d{4}[a-z]?$/.test(q)&&all.some(r=>clean(r.tail).startsWith(q))
 const arr=all.filter(r=>(!S.code||S.code===r.code)&&(!S.model||r.groups.includes(S.model))&&(phone?waNumber(r)===phone:!q||(num?clean(r.tail).includes(q):r.search.includes(q)))&&(!S.priority||r.priority===S.priority)&&(!S.owner||r.owner===S.owner)&&(!S.status||r.category===S.status)&&(!S.stage||r.dealStage===S.stage)&&(!S.has||check(r,S.has)))
 const latest=(a,b)=>(b.latest||'').localeCompare(a.latest||'')
 const order={priority:(a,b)=>points(a)-points(b)||latest(a,b),new:latest,tail:(a,b)=>a.tail.localeCompare(b.tail)||a.key.localeCompare(b.key),due:(a,b)=>(a.due||a.callAt||'z').concat(a.dueTime||'').localeCompare((b.due||b.callAt||'z')+(b.dueTime||'')),old:(a,b)=>(a.latest||'z').localeCompare(b.latest||'z')}
 return arr.sort(order[S.sort])
}
function toast(msg){clearTimeout(tm);$('#toast').textContent=msg;tm=setTimeout(()=>$('#toast').textContent='',3500)}
function nav(){
 const n=$('#nav'),scroll=n.scrollTop
 const item=(k,icon,title,tally)=>`<button data-view="${k}" class="${S.view===k&&!S.code?'current':''}">${ic(icon)}${title}${tally===undefined?'':`<span class="num">${tally}</span>`}</button>`
 n.innerHTML=item('home','home','跟进工作台',count('focus'))+item('clients','people','客户档案',all.length)+item('board','board','销售看板')+item('analysis','chart','业务分析')+
 '<h3>国家 / 车型</h3>'+tree.map(t=>`<button class="country ${S.code===t.code?'current':''}" data-country="${E(t.code)}" title="${E(t.name)} · +${t.code}" aria-expanded="${S.code===t.code}">${flag(t.code)}<span class="clip">${E(t.code==='7'?'+7 待核':t.name)}</span><span class="num">${t.count}</span>${ic(S.code===t.code?'down':'right')}</button>${S.code===t.code?`<div class="tree"><button data-model="" class="${S.model?'':'current'}">全部车型<span class="num">${t.count}</span></button>${t.models.map(m=>`<button class="${S.model===m.name?'current':''}" data-model="${E(m.name)}" title="${E(m.name)}"><span class="clip">${E(m.name)}</span><span class="num">${m.count}</span></button>`).join('')}</div>`:''}`).join('')+
 '<h3>常用清单</h3>'+item('star','star','星标客户',count('star'))+item('videos','video','通话安排',count('videos'))+item('plan','date','复查与预约',count('plan'))+item('phone','phone','手机核对',count('phone'))+item('manual','lock','人工接手',count('manual'))+item('missing','file','缺原文',count('missing'))
 n.scrollTop=scroll
}
function cards(){
 const card=(k,cls,icon,t,desc)=>`<button class="metric ${cls} ${S.queue===k?'chosen':''}" data-queue="${k}"><span>${t}</span><i>${ic(icon)}</i><strong>${count(k)}</strong><small>${E(desc)}</small></button>`
 return `<div class="metrics">${card('reply','reply','chat','待回复','客户已提问，待团队答复')}${card('supply','supply','file','待补资料','已回消息，仍欠报价或资料')}${card('progress','progress','rise','可推进','可同步找车、核价或备资料')}${card('call','call','video','催视频通话','另有 '+all.filter(r=>r.call==='等约').length+' 人等约 · '+all.filter(r=>r.call==='未接').length+' 人未接')}</div>`
}
function trays(t){
 const models=t?t.models:all.flatMap(r=>r.groups).reduce((m,x)=>(m.set(x,(m.get(x)||0)+1),m),new Map())
 const pairs=t?models:[...models].map(([name,count])=>({name,count})).sort((a,b)=>b.count-a.count)
 const show=(m)=>`<button class="${S.model===m.name?'sel':''}" data-model="${E(m.name)}">${E(m.name||'全部车型')} <b>${m.count}</b></button>`
 return `<div class="tray">${show({name:'',count:t?t.count:all.length})}${pairs.filter((m,i)=>expanded||i<6||S.model===m.name).map(show).join('')}${pairs.length>6?`<button class="fold" data-op="more">${expanded?'收起车型':'全部 '+pairs.length+' 类'}${ic(expanded?'up':'down')}</button>`:''}</div>`
}
function filterHTML(){
 const sel=(k,t,obj)=>`<select aria-label="${t}" data-filter="${k}">${opt({'':t,...obj},S[k])}</select>`
 return `<div class="filters" ${openFilter?'':'hidden'}>${sel('priority','优先级',{A:'A · 优先',B:'B · 常规',C:'C · 后续'})}${sel('owner','负责人',values(D.roles||[...new Set(all.map(r=>r.owner).filter(Boolean))]))}${sel('status','跟进状态',label)}${sel('stage','交易阶段',values([...new Set(all.map(r=>r.dealStage).filter(Boolean))]))}${sel('has','更多条件',{star:'星标',orig:'有原文',missing:'缺原文',phone:'核手机',dates:'复查到期',changed:'台账有更新',videos:'待通话'})}<button data-op="clear">清空筛选</button></div>`
}
function priority(r){return `<span class="priority ${{A:'reply',B:'supply',C:'hold'}[r.priority]}" title="优先级 ${r.priority}">${E(r.priority)}</span>`}
function listrow(r){
 const date=S.view==='plan'?r.due||r.callAt:r.latest
 return `<button data-key="${E(r.key)}" class="listrow ${r.key===selected?'active':''}" aria-label="打开 ${E(waTitle(r))} ${E(r.model)}"><div><div class="who">${priority(r)}<b>${waIdentity(r)}</b></div><small class="clip">${E(r.market)}${stars.has(r.key)?' <span class="selected-star">★</span>':''}</small></div><div style="min-width:0"><span class="model clip" title="${E(r.model)}">${r.alias?E(r.alias)+' · ':''}${E(r.model)}</span><small class="issue">${E(r.need)}</small></div><div class="edge">${S.view==='videos'||r.call==='催拨'?pill('call',r.call==='催拨'?'催视频':r.call):pill(r.category)}<small class="${due(r)?'over':''}" title="最近记录 ${E(iso(r.latest))}">${due(r)?'复查 '+when(r.due):E(r.owner)+' · '+(date?when(date).replace('今天 ',''):'待核')}</small></div>${ic('right')}</button>`
}
function listHTML(base){
 const sorting=`<select data-filter="sort" aria-label="排序">${opt({priority:'优先处理',new:'最新互动',old:'最早互动',tail:'按尾号',due:'按复查日'},S.sort)}</select>`
 let ttl={focus:'重点待办',all:'客户列表',dates:'到期复查',review:'复联待核',phone:'核对手机',missing:'缺原文',videos:'通话清单',plan:'复查与预约',star:'已加星标',call:'催视频'}[S.queue]||label[S.queue]||'筛选结果'
 const tabs=S.view==='home'?[['focus','待办'],['review','复联待核'],['dates','复查到期'],['all','全部']]:S.view==='clients'?[['all','全部'],['focus','待办'],['waiting','等客户'],['hold','待核'],['manual','人工'],['stop','停联']]:[]
 const max=Math.max(1,Math.ceil(shown.length/PER))
 const note=S.view==='search'&&lookupRule(S.query)&&!shown.length?'当前同步的档案没有匹配号码。请核对编号、尾号或刷新后再查。':requiresChoice()?'有多位客户匹配，请核对完整号码、客户编号和车型后再选择。':{review:'已到复查时间。先核对会话、回执及接手情况，不会自动发消息。',phone:'需在手机核实客户正文或我方发送情况，避免重发。',plan:'这里只显示手工安排的复查和预约，按奥克兰时间记录。',star:'在客户详情点星号，即可保存在当前浏览器。',videos:'催拨、等约、已约、未接分开标注，不包括索要车辆短片。'}[S.queue]
 return `<section class="panel"><div class="bar listbar"><div class="line"><strong>${ttl}</strong><span class="count">${shown.length}</span></div><div class="line">${sorting}<button data-op="filter" class="selector ${filtersOn()||openFilter?'sel':''}">${ic('filter')}筛选${filtersOn()?' •':''}</button></div></div>${filterHTML()}${tabs.length?`<div class="tabs">${tabs.map(([k,t])=>`<button data-queue="${k}" class="${S.queue===k?'sel':''}">${t}<small>${count(k,base)}</small></button>`).join('')}</div>`:''}${note?`<div class="listfoot">${note}</div>`:''}<div class="listhead"><span>客户尾号</span><span>意向车型 / 需求</span><span style="text-align:right">状态 / ${S.view==='plan'?'安排':'互动'}</span><span></span></div>${shown.slice(page*PER,(page+1)*PER).map(listrow).join('')||`<div class="empty">${ic('find')}没有符合条件的客户<button data-view="clients">查看所有档案</button></div>`}${max>1?`<div class="bar pager"><small>第 ${page+1} / ${max} 页 · 共 ${shown.length} 人</small><div class="btns"><button data-page="${page-1}" ${page?'':'disabled'}>上一页</button><button data-page="${page+1}" ${page+1>=max?'disabled':''}>下一页</button></div></div>`:''}</section>`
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
// Keep source records on their own page. A note or a summary is never a translated turn.
const hasText=s=>typeof s==='string'&&s.trim().length>0
const hasSource=m=>hasText(m.original)
const unconfirmedMessage=m=>/草稿|待发|待核发送|未发|发送待核|发送中|发送失败|定时|未确认|撤销|排队|处理中/.test([m.kind,m.state].join(' '))||/^(?:草稿|拟回复|建议回复|未发出|尚未发送|未发送|仅预览|待发送|发送失败)/.test(m.zh||'')
const recordKind=m=>/摘要|核查|记录|手记|台账|备注|回执|广告正文/.test(m.kind||'')
const isClip=m=>/摘录|节选|片段/.test(m.kind||'')
const translationKind=m=>/译文|听译|翻译/.test(m.kind||'')&&!/待译|待补|未译/.test(m.kind||'')&&!recordKind(m)
function isTranslation(m){
 if(!translationKind(m)||!hasText(m.zh))return false
 if(/^(?:仅留原话|未附译文|尚无译文|暂无译文|原文未加载|只见贴图|消息未加载|正文待补|待译|缺译|待补译文|未翻译|中文待补|译文待补|尚未翻译|待翻译|未译)/.test(m.zh.trim()))return false
 if(!hasSource(m)&&/^(?:\d+\s*秒语音[，,]?|语音(?:催找|质疑)|两次索要|1949 询价)/.test(m.zh.trim()))return false
 return true
}
const hasChatMedia=m=>typeof storedMedia==='function'&&storedMedia(m)
function hasDialogue(m){
 if(hasChatMedia(m))return true
 if(!['in','out'].includes(m.side)||unconfirmedMessage(m)||recordKind(m))return false
 if(isClip(m)&&m.kind!=='摘录译文')return false
 return isTranslation(m)||(hasSource(m)&&/原话|原文|译文|听译|翻译/.test(m.kind||''))
}
const chatSource=m=>String(m.source||'').split(/\s*·\s*原记录[：:]/)[0].trim()
const chronological=(a,b)=>(a.at||'').localeCompare(b.at||'')
const chatRows=r=>r.dialog.filter(hasDialogue).sort(chronological)
let bilingual=false
function chatMatches(m){
 if(cq&&![m.original,isTranslation(m)?m.zh:'',chatSource(m),m.kind,m.state,m.at,side[m.side]].join(' ').toLowerCase().includes(cq.toLowerCase()))return false
 switch(cs){
 case 'original':return hasSource(m)
 case 'pair':return isTranslation(m)&&hasSource(m)
 case 'missing':return !isTranslation(m)||!hasSource(m)||isClip(m)
 case 'in':case 'out':return m.side===cs
 default:return true
 }
}
function messageText(m){
 if(hasChatMedia(m)){
  if(/^(?:照片|图片|视频|photo|image|video)?$/i.test(m.original||'')&&/^(?:(?:客户发来)?(?:图片|照片|视频)(?:，图片内容)?待核|客户发来照片，图片内容待核。|照片|图片|视频)?$/.test(m.zh||''))return historyButtons(m)
  const caption=m.zh?.trim()?'<p class="cn">'+highlight(m.zh)+'</p>':m.original?'<p class="no-original">配文中文待补</p>':''
  const original=m.original&&(bilingual||!m.zh?.trim())?'<p class="foreign"><bdi dir="auto">'+highlight(m.original)+'</bdi></p>':''
  return historyButtons(m)+caption+original
 }
 const translated=isTranslation(m),voice=/语音|听译/.test(m.kind||''),clip=isClip(m)
 const missing=[clip?'仅有摘录，内容不全':'',!hasSource(m)?voice?'语音缺逐字原文':'缺原文':'',!translated?'缺中文译文':''].filter(Boolean).join(' · ')
 const cn=translated?`<p class="cn">${voice?'<span class="text-label">语音听译</span>':''}${highlight(m.zh)}</p>`:''
 const original=hasSource(m)&&(bilingual||!translated)?`<p class="foreign"><span class="text-label">${clip?'原文摘录':'原文'}</span><bdi dir="auto" lang="und">${highlight(m.original)}</bdi></p>`:''
 return (missing?`<p class="no-original">${missing}</p>`:'')+cn+original
}
function threadHTML(found){
 let day=null
 const msg=found.map(m=>{
 const at=m.at||'',dt=at.slice(0,10)
 let st=''
 if(day!==dt){day=dt;st=`<div class="day">${dt?E(dt.replaceAll('-',' / ')):'时间未核'}</div>`}
 return st+`<article class="msg ${E(m.side)}"><div class="meta">${E([side[m.side],at.slice(11,16)||'时间未核',m.kind,m.state].filter(Boolean).join(' · '))}</div><div class="bubble">${messageText(m)}${chatSource(m)?'<details><summary>来源</summary><small>'+highlight(chatSource(m))+'</small></details>':''}</div></article>`
 }).join('')
 if(msg)return `<div class="messages">${msg}</div>`
 if(cq||cs)return '<div class="empty">没有匹配的对话<button data-op="resetChat">清除筛选</button></div>'
 return '<div class="empty">尚无可核实的逐句对话<p>已留存的摘要和内部记录单独展示。</p><button data-tab="summary">查看客户摘要</button></div>'
}
function chatUpdate(){
 const r=rowNow(),box=$('#stream')
 if(!r||!box||tab!=='chat')return
 const turns=chatRows(r),found=turns.filter(chatMatches)
 const noOriginal=turns.filter(m=>!hasSource(m)&&!hasChatMedia(m)).length
 const noZh=turns.filter(m=>!isTranslation(m)&&(!hasChatMedia(m)||m.original&&!m.zh)).length
 const clips=turns.filter(isClip).length
 const details=[cq||cs?'匹配 '+found.length+' / '+turns.length+' 条':'已归档 '+turns.length+' 条',noOriginal?'缺原文 '+noOriginal:'',noZh?'缺译 '+noZh:'',clips?'摘录 '+clips:''].filter(Boolean).join(' · ')
 $('#chatStats').textContent=details+' · 历史未核全'
 box.innerHTML=threadHTML(found)
 if(typeof mountThumbs==='function')mountThumbs(box)
 box.scrollTop=cq?0:box.scrollHeight
}
function summaryPage(r){
 const entries=r.dialog.filter(m=>!hasDialogue(m)).sort((a,b)=>chronological(b,a))
 const records=entries.map(m=>`<section class="record"><h3>${E(m.kind||'内部记录')}</h3><small>${E([iso(m.at),unconfirmedMessage(m)?'收发未核':side[m.side],m.state].filter(Boolean).join(' · '))}</small>${isClip(m)?'<p class="excerpt">摘录，内容不全</p>':''}${m.zh?'<p>'+E(m.zh)+'</p>':''}${m.original?'<p class="foreign"><bdi dir="auto">'+E(m.original)+'</bdi></p>':''}${m.source?'<details><summary>来源</summary><small>'+E(m.source)+'</small></details>':''}</section>`).join('')
 return `<div class="profile summary-page">
 <section class="record"><h3>需求概览</h3><p>${E(r.need||'暂无需求摘要')}</p>${r.original?'<details><summary>需求原文或摘录</summary><p dir="auto">'+E(r.original)+'</p></details>':''}</section>
 <h3>摘要和内部记录 · ${entries.length}</h3>
 ${records||'<small>暂无额外记录</small>'}
 ${r.history?'<details class="record"><summary>原始跟进表摘录</summary><p>'+E(r.history)+'</p></details>':''}
 ${r.edits?.length?'<div class="record"><h3>人工手记 · '+r.edits.length+'</h3>'+r.edits.map(e=>'<small>'+E(iso(e.saved))+'</small><p>'+E(e.note||e.next)+'</p>').join('')+'</div>':''}
 </div>`
}
function profile(r){
 const history=(r.edits||[]).map(e=>`<div class="record"><div class="bar"><b>${E(iso(e.saved))}</b>${pill(e.category)}</div><p>${E(e.note||e.next)}</p><details><summary>查看当时的档案</summary><p>${E([e.owner,e.model,e.need,e.next,e.dealStage,e.due].filter(Boolean).join('\n'))}</p></details></div>`).join('')
 const facts=arr=>`<dl class="facts">${arr.map(([k,v])=>`<dt>${k}</dt><dd>${E(v||'—')}</dd>`).join('')}</dl>`
 if(tab==='task')return `<div class="profile">
 ${r.locked||r.stale||r.guard?`<div class="callout">${E([r.locked||r.guard,r.stale?'有新收发，请重新核对上次手记':''].filter(Boolean).join(' · '))}</div>`:''}
 <div class="record"><h3>客户需求 · ${E(r.kind)}</h3><p>${E(r.need)}</p>${r.original?`<p dir="auto" class="foreign">${E(r.original)}</p>`:''}</div>
 ${facts([['负责人',r.owner],['跟进状态',label[r.category]],['通话进度',r.call],['通话时间',r.callAt&&iso(r.callAt)],['复查提醒',[r.due,r.dueTime].filter(Boolean).join(' ')],['原表复查日',r.sourceDue],['复联核查',r.timeState],['最近来信',r.lastIn&&iso(r.lastIn)],['最近发出',r.lastOut&&iso(r.lastOut)],['可核回执',r.receipt]])}
 <h3>跟进手记 · ${r.edits.length}</h3>${history||'<small>尚未人工修改档案</small>'}
 <details class="record"><summary>查看原始跟进表 · ${r.row?'第 '+r.row+' 行':'未收录'}</summary><p>${E(r.history||'无原表摘录')}</p></details></div>`
 return `<div class="profile"><h3>客户资料</h3>${facts([['联系电话',waNumber(r)?'+'+waNumber(r):'号码待核'],['客户编号',r.key],['国家 / 区号',countryName(r.code)+'  +'+r.code],['客户称呼',r.alias],['公司',r.company],['语言',r.language],['线索来源',r.channel||(r.row?'WhatsApp 台账':'')],['标签',r.tags]])}<h3>采购意向</h3>${facts([['车型归类',r.groups.join(' / ')],['原始车型',r.model],['预算',r.budget],['意向数量',r.qty],['交易阶段',r.dealStage],['预计金额',r.value?'USD '+r.value:'']])}<div class="callout soft">独立客户档案<br>号码归属只用于分类，实际交车地以对话为准。</div></div>`
}
function detail(){
 const r=rowNow(),box=$('#detail')
 if(!box)return
 box.setAttribute('aria-label','客户详情')
 if(!r){box.innerHTML='<div class="empty">选择客户查看对话和跟进</div>';return}
 const star=stars.has(r.key)
 const action=tab==='chat'?'':`<div class="next"><strong>${E(r.locked||r.owner)} · 下一步</strong>${E(r.next)}</div>`
 box.innerHTML=`<div class="dhead"><div class="bar"><div class="line"><h2>${waIdentity(r)}${r.lookupOnly?' · 仅供查阅':''}${r.alias?' · '+E(r.alias):''}</h2>${pill(r.category)}</div><div class="btns">${r.lookupOnly?'':ico('star','star',star?'取消星标':'加星标',star?'plain selected-star':'plain',star)}${ico(wide?'hide':'wide',wide?'cross':'expand',wide?'关闭详情':'展开详情')}</div></div>
 <div class="context-line"><div class="caption clip" title="${E(r.model)}">${flag(r.code)} ${E(countryName(r.code))} +${r.code} · ${E(r.model)}</div><span class="syncTime${refreshFailed?' warn':''}">${E(mobileStamp())}</span></div>
 ${action}</div>
 <div class="tabs case-tabs">${[['chat','完整对话'],['summary','客户摘要'],['task','跟进提醒'],['profile','客户资料']].map(([k,t])=>`<button class="${tab===k?'sel':''}" aria-pressed="${tab===k}" data-tab="${k}">${t}</button>`).join('')}</div>
 ${tab==='chat'?`<div class="drawer-tools"><input id="chatq" maxlength="150" aria-label="搜索本客对话" type="search" placeholder="搜原文或中文" value="${E(cq)}"><select aria-label="对话筛选" id="side">${opt({'':'全部',in:'客户来信',out:'我方回复',original:'带原文',pair:'有双语',missing:'有缺口'},cs)}</select>${ico('first','up','到最早记录','iconbtn')}${ico('end','down','到最新记录','iconbtn')}</div>
 <div class="notehead coverage"><div><span id="chatStats" role="status"></span><small>奥克兰时间 · 仅显示已归档对话，可能不全</small></div>
 <div class="view-mode" aria-label="对话语言"><button data-lang="zh" aria-pressed="${!bilingual}">中文</button><button data-lang="both" aria-pressed="${bilingual}">双语</button></div></div>`:''}
 <div class="thread" id="stream">${tab==='chat'?'':tab==='summary'?summaryPage(r):profile(r)}</div>
 `
 if(tab==='chat')chatUpdate()
}
function updateLink(){{const link=wide&&selected&&!rowNow()?.directOnly?'#client='+selected:location.pathname;if(location.hash||wide)history.replaceState(null,'',link)}}
function showCurrent(k,full){
 if(typeof closeHistory==='function'&&selected!==k)closeHistory()
 bilingual=false;selected=k;wide=full;tab='chat';cs='';cq=''
 document.body.classList.toggle('wide',wide)
 document.querySelectorAll('.listrow').forEach(el=>el.classList.toggle('active',el.dataset.key===k))
 detail();updateLink()
}
function render(reset=false){
 if(!D)return
 if(reset){page=0;selected='';wide=false;tab='chat';cq='';cs=''}
 const t=tree.find(m=>m.code===S.code),base=getRows()
 shown=S.view==='search'&&lookupRule(S.query)?base:base.filter(r=>check(r,S.queue))
 if(requiresChoice()&&!wide)selected=''
 page=Math.min(page,Math.max(0,Math.ceil(shown.length/PER)-1))
 if(!shown.some(r=>r.key===selected)){selected=requiresChoice()?'':shown[page*PER]?.key||'';cq='';cs='';tab='chat';if(!selected)wide=false}
 if(!wide&&shown.length&&selected)page=Math.floor(shown.findIndex(r=>r.key===selected)/PER)
 document.body.classList.toggle('wide',wide)
 updateLink()
 const h={home:'跟进工作台',clients:'客户档案',plan:'复查与预约',star:'星标客户',manual:'人工接手',videos:'通话安排',phone:'手机核对',missing:'待补原文',board:'销售看板',analysis:'业务分析',search:'搜索结果',ins:'分析明细'}[S.view]
 const title=S.title||(t?t.name+(S.model?' / '+S.model:''):h)
 const subtitle=t?`按号码归属分类 · ${t.count} 位客户 · ${t.models.length} 类车型 · 跨车型客户只计一次`:S.view==='home'?`${all.length} 份档案  ·  ${count('focus')} 位有待办  ·  通话可与待办重合`:S.view==='board'?'按跟进状态分栏，点卡片查看进展。左右滚动查看更多。':S.view==='analysis'?'点击各项数字查看具体客户。各项意向可能重合。':S.view==='clients'?`${all.length} 份档案 · ${count('orig')} 份含原文或摘录 · 选择国家查看车型`:'按奥克兰时间显示 · 仅显示已同步档案'
 mobileStatus()
 nav();mobileDock()
 root.innerHTML=`<div class="heading bar"><div><h1>${E(title)}</h1><small>${E(subtitle)}</small></div><div class="btns">${S.view==='ins'?'<button data-view="analysis">返回分析</button>':''}${S.view==='search'?'<button data-view="clients">清除搜索</button>':''}${S.view==='board'?'<button data-view="clients">列表</button>':''}</div></div>${S.view==='home'||S.view==='clients'?quickCountries():''}${S.view==='home'?cards():''}${S.view==='clients'?trays(t):''}${S.view==='analysis'?insightHTML(all,D):`<div class="split">${S.view==='board'?board():listHTML(base)}<section id="detail" class="panel"></section></div>`}`
 if(S.view==='board'&&!wide){$('.split').style.display='block';$('#detail').hidden=true}
 detail()
 if(reset)window.scrollTo(0,0)
 const selectedCountry=$('.quick .active')
 if(selectedCountry)selectedCountry.parentElement.scrollLeft=Math.max(0,selectedCountry.offsetLeft-15)
}
function go(view,options={}){
 S={...initial(),view,queue:({home:'focus',star:'star',videos:'videos',phone:'phone',missing:'missing',manual:'manual',plan:'plan',ins:'ins'}[view]||'all'),sort:view==='plan'?'due':'priority',...options}
 if(view!=='search')$('#q').value=''
 openFilter=false;expanded=false;document.body.classList.remove('menuOpen');render(true)
}
function mobileStamp(){
 if(!D?.generated)return '同步时间未核'
 return (refreshFailed?'刷新失败 · ':'同步 ')+iso(D.generated).slice(5)+' NZ'
}
function mobileStatus(){
 if(!D)return
 for(const el of document.querySelectorAll('#sync,.syncTime')){
  el.classList.toggle('warn',refreshFailed)
  el.textContent=mobileStamp()
  el.title='Mac 归档时间（奥克兰） '+iso(D.generated)+'。前台每 10 秒检查一次，未同步的记录暂不可见。'
 }
}
function mobileDock(){
 const tabs=[['home','home','待办'],['clients','people','客户'],['videos','video','通话'],['star','star','星标'],['more','menu','更多']]
 const current=S.view==='search'?'clients':tabs.some(t=>S.view===t[0])?S.view:'more'
 $('#dock').innerHTML=tabs.map(([v,i,t])=>`<button type="button" ${v==='more'?'data-op="nav"':'data-view="'+v+'"'}${v===current?' aria-current="page"':''}>${ic(i)}${t}</button>`).join('')
}
function installGuide(){
 ed.innerHTML=`<div class="cap bar"><h2>添加到主屏幕</h2>${ico('cancel','cross','关闭说明')}</div>
 <div class="inside launch"><div class="appTitle"><img src="/apple-touch-icon.png" width="50" height="50" alt=""><div><h3>ZCZ CRM</h3><small>团队只读 · 需联网</small></div></div>
 <p>请用受邀邮箱登录你自己的 ChatGPT 账号。团队成员各自登录，无需共用账号。</p>
 <h3>iPhone · Safari</h3>
 <ol><li>在 Safari 打开本页，点「共享」。</li>
 <li>选「添加到主屏幕」。如果出现「作为网页 App 打开」，保持开启，再点「添加」。</li></ol>
 <h3>安卓 · Chrome</h3>
 <ol><li>在 Chrome 打开本页，点右上角的「⋮」菜单。</li>
 <li>选「添加到主屏幕」或「安装应用」，按提示确认。</li></ol>
 <p>以后可从主屏幕打开。顶部显示已同步档案的生成时间。此版本仅供受邀成员查看。</p>
 </div>`
 ed.showModal()
}
function resetReaderSession(){
   if(typeof closeHistory==='function')closeHistory()
   D=null;all=[];shown=[];tree=[];selected='';wide=false;S=initial();cs=cq=mobileRevision='';refreshFailed=false
   $('#dock').replaceChildren();history.replaceState(null,'','/');if(ed.open)ed.close()
   $('#nav').replaceChildren();$('#q').value='';document.body.classList.remove('wide','menuOpen')
   $('#sync').textContent='请重新登录';$('#sync').className='warn'
   root.innerHTML='<div class="empty"><h2>团队只读 · 仅限受邀成员</h2><p>请用受邀邮箱登录你自己的 ChatGPT 账号。如仍无法访问，请联系管理员核对邀请。</p><a href="/" target="_top">重新进入客户管理台</a></div>'
}
async function refresh(manual=false,after=''){
 if(loading)return
 loading=true;$('#refresh').disabled=true
 const controller=new AbortController(),timeout=setTimeout(()=>controller.abort(),25000)
 try{
 const req=await fetch('/list',{method:'GET',credentials:'same-origin',cache:'no-store',redirect:'manual',
  headers:D&&mobileRevision?{'X-Zcz-Revision':mobileRevision}:{},signal:controller.signal})
 if(req.status===204&&D&&mobileRevision){
   const key=req.headers.get('X-Zcz-Viewer-Key')||''
   if(key!==D.viewerKey){resetReaderSession();return}
   refreshFailed=false;mobileStatus();if(manual)toast('已是最新同步版本');return}
 if(req.status===401||req.status===403||req.type==='opaqueredirect'||(req.ok&&!req.headers.get('content-type')?.includes('application/json'))){
   resetReaderSession()
   return
 }
 if(!req.ok)throw Error('暂时无法读取档案，请稍后重试。')
 const response=await req.json()
 if(!Array.isArray(response.rows))throw Error(response.error||'台账未能读取')
 response.rows=response.handoffFilter===1?response.rows.filter(r=>r?.salesVisible===true&&!r.directOnly&&!r.lookupOnly):[]
 delete response.mobileItems;delete response.mobileResults;response.directRows=validDirect(response,new Set(response.rows.map(r=>r.key)))
 response.viewerKey=req.headers.get('X-Zcz-Viewer-Key')||''
 reconcileHistory(response)
 const id=!D&&location.hash.startsWith('#client=')?location.hash.slice(8):'',firstLoad=!D
 const prev=rowNow(),box=$('#stream'),y=box?.scrollTop,bottom=box?box.scrollHeight-box.clientHeight-y:0
 D=response;all=D.rows;tree=marketTree(all)
 mobileRevision=req.headers.get('X-Zcz-Revision')||'';refreshFailed=false
 ;[...all,...response.directRows].forEach(r=>{r.groups=modelGroups(r);r.dialog=r.dialog||[];r.search=searchFields(r)})
 if(firstLoad&&!id){
 const params=new URLSearchParams(location.search),code=params.get('country'),group=tree.find(t=>t.code===code),queue=params.get('queue')
 if(group)S={...initial(),view:'clients',code,model:group.models.find(m=>m.name===params.get('model'))?.name||'',queue:'all'}
 else if([...dash,'call','all'].includes(queue))S={...initial(),queue}
 else if(['videos','phone','manual','missing'].includes(queue))S={...initial(),view:queue,queue}
 if(location.search)history.replaceState(null,'',location.pathname)
 }
 // Preserve the open customer when a refresh changes their queue or classification.
 if(wide&&prev&&!after&&!getRows().some(r=>r.key===prev.key&&check(r,S.queue))){
   if(all.some(r=>r.key===prev.key)){S={...initial(),view:'clients',queue:'all'};$('#q').value='';selected=prev.key}
   else {wide=false;selected='';tab='chat';cs=cq='';toast('该客户已不在当前同步版本')}
 }
 if(id&&all.some(r=>r.key===id)){S={...initial(),view:'clients',queue:'all'};selected=id;wide=true}
 if(after){
 const nxt=all.find(r=>r.key===after)
 if(nxt&&!getRows().some(r=>r.key===after&&check(r,S.queue))){S={...initial(),view:'clients',queue:'all',code:nxt.code};$('#q').value=''}
 selected=after;wide=true;tab='chat';cq='';cs=''
 }
 render()
 if(after&&rowNow()?.key===after&&wide) updateLink()
 if(!after&&prev?.key===selected&&box&&$('#stream'))$('#stream').scrollTop=tab==='chat'&&!cq&&bottom<=15?$('#stream').scrollHeight:y
 if(manual)toast('已读取团队档案 · '+all.length+' 人')
 }catch(ex){refreshFailed=true;$('#sync').className='warn';$('#sync').textContent='刷新失败';if(!D)root.innerHTML='<div class="empty">暂时无法读取档案，请检查网络或稍后再试。<button data-op="reload">重新读取</button><a href="/" target="_top">重新进入客户管理台</a></div>';else {mobileStatus();if(manual)toast('未能刷新，保留上次数据。')}}
 finally{clearTimeout(timeout);loading=false;$('#refresh').disabled=false}
}


function quickCountries(){
 return '<div class="quick" aria-label="按国家选择客户"><button data-view="clients" class="'+(S.view==='clients'&&!S.code?'active':'')+'">全部 '+all.length+'</button>'+tree.map(t=>`<button class="${S.code===t.code?'active':''}" data-country="${E(t.code)}">${flag(t.code)}${E(t.code==='7'?'+7 待核':t.name)} <b>${t.count}</b></button>`).join('')+'</div>'
}
function help(){
 ed.innerHTML=`<div class="cap bar"><h2>团队只读 · 客户档案</h2>${ico('cancel','cross','关闭说明')}</div><div class="inside help">
 <h3>登录</h3><p>请用受邀邮箱登录自己的 ChatGPT 账号。每位成员单独登录，无需共用账号。</p>
 <h3>国家与车型</h3><p>点国家后选车型，或在左上角打开完整列表。国家按区号归类，实际交车地请看对话。同一客户可归入多款车型，档案只计一次。</p>
 <h3>查号码和聊天</h3><p>输入已绑定的完整国际号码、四位尾号、车型或对话内容。打开客户后，先看中文逐句对话，点“双语”对照原话。缺原文或缺译文会标出，只有摘要时请切到“客户摘要”。遇到重号请核对区号和后缀。星标只保留在当前浏览器。</p>
 <h3>数据与隐私</h3><p>常规名单只计我方回复后客户再次来信的档案。输入四位尾号或对应中文数字可跨分类查阅已同步的历史档案。顶部显示已同步档案的生成时间，按奥克兰时间计算。回到页面时和前台每 10 秒检查一次更新，也可点右上角刷新。已登录的受邀成员可查已核实的完整号码。只读版不能改档、交办、导出或发消息。请勿对外转发客户资料。</p></div>`
 ed.showModal()
}








function pin(){
 if(!rowNow()||rowNow().lookupOnly)return
 if(stars.has(selected))stars.delete(selected);else stars.add(selected)
 try{localStorage.setItem('zczFav',JSON.stringify([...stars]))}catch{toast('星标仅在本次打开期间有效')}
 render()
}
function hide(){
 if(typeof closeHistory==='function')closeHistory()
 document.body.classList.remove('menuOpen','wide')
 if(wide){wide=false;render();updateLink()}
}
function access(key){showCurrent(key,true)}
document.addEventListener('click',ev=>{
 const b=ev.target.closest('button,[data-op]')
 if(!b||b.disabled)return
 const d=b.dataset,k=d.op
 if(k==='closeHistory')return closeHistory()
 if(d.historyMedia)return openHistory(d.historyMedia)

 if(k==='cancel')return ed.close()
 if(k==='reload')return refresh(true)
 if(k==='install')return installGuide()
 if(!D)return
 if('key'in d){$('#q').blur();if(S.view==='board')$('#detail').hidden=false;return access(d.key)}
 if('view'in d)return go(d.view)
 if('country'in d)return go('clients',{code:d.country})
 if('model'in d)return go('clients',{code:S.code,model:d.model})
 if('ins'in d)return go('ins',{ins:d.ins,title:d.title})
 if('queue'in d){S.queue=d.queue;render(true);return}
 if('page'in d){page=Number(d.page);selected=requiresChoice()?'':shown[page*PER]?.key||'';tab='chat';cq='';cs='';render();$('.listbar')?.scrollIntoView({block:'start'});window.scrollBy(0,-75);return}
 if('tab'in d){tab=d.tab;detail();return}
 if('lang'in d&&tab==='chat'){
   const box=$('#stream'),nearEnd=box.scrollHeight-box.clientHeight-box.scrollTop<=15
   const visible=[...box.querySelectorAll('article')].findIndex(el=>el.getBoundingClientRect().bottom>box.getBoundingClientRect().top)
   bilingual=d.lang==='both';detail()
   if(!nearEnd&&visible>=0)$('#stream').querySelectorAll('article')[visible]?.scrollIntoView({block:'start'})
   return
 }
 const actions={
 nav:()=>document.body.classList.toggle('menuOpen'),hide,more:()=>{expanded=!expanded;render()},
 wide:()=>{wide=true;document.body.classList.add('wide');detail();updateLink()},
 star:pin,help,
 first:()=>$('#stream').scrollTop=0,end:()=>$('#stream').scrollTop=$('#stream').scrollHeight,
 resetChat:()=>{cq='';cs='';detail()},filter:()=>{openFilter=!openFilter;render()},
 clear:()=>{Object.assign(S,{priority:'',owner:'',stage:'',status:'',has:''});openFilter=false;render(true)}
 }
 if(k&&Object.hasOwn(actions,k))actions[k]()
})
document.addEventListener('change',ev=>{
 const a=ev.target
 if(a.dataset.filter){S[a.dataset.filter]=a.value;render(true)}
 if(a.id==='side'){cs=a.value;detail();$('#side').focus()}
})
document.addEventListener('input',ev=>{
 const a=ev.target
 if(a.id==='chatq'){cq=a.value.trim();chatUpdate()}
 if(a.id==='q'&&D){const v=a.value.trim();v?go('search',{query:v}):go('clients')}
})
document.addEventListener('keydown',ev=>{
 if(typeof historyPreview!=='undefined'&&historyPreview)return
 if(ed.open||ev.isComposing||!D)return
 const writing=ev.target.matches('input,textarea,select')
 if(((ev.ctrlKey||ev.metaKey)&&ev.key.toLowerCase()==='k')||(ev.key==='/'&&!writing)){ev.preventDefault();hide();$('#q').focus();$('#q').select();return}
 if(ev.key==='Escape'){if(wide||document.body.classList.contains('menuOpen'))hide();else if(S.view==='search')go('clients');return}
 if(ev.target.id==='q'&&ev.key==='Enter'&&shown.length){if(requiresChoice()){ev.preventDefault();return}$('#q').blur();access(shown[0].key);return}
 if(writing||ev.altKey||ev.metaKey||ev.ctrlKey)return
 if(['ArrowDown','ArrowUp'].includes(ev.key)&&shown.length&&S.view!=='analysis'&&(wide||S.view!=='board')){
 ev.preventDefault();const next=shown[shown.findIndex(r=>r.key===selected)+(ev.key==='ArrowDown'?1:-1)]
 if(next){selected=next.key;tab='chat';cs=cq='';render();if(!wide)$('.listrow.active')?.scrollIntoView({block:'nearest'})}
 }
})

$('#mag').innerHTML=ic('find');$('#refresh').innerHTML=ic('roll');$('#menu').innerHTML=ic('menu')
function onForeground(){
 if(!document.hidden)refresh()
}
$('#install').hidden=!!navigator.standalone||matchMedia('(display-mode: standalone)').matches
refresh()
setInterval(()=>{if(!ed.open&&!document.activeElement?.matches('input,select,textarea'))onForeground()},10000)
document.addEventListener('visibilitychange',onForeground)
window.addEventListener('online',onForeground)
window.addEventListener('pageshow',ev=>{if(ev.persisted)onForeground()})

addEventListener('hashchange',()=>{
 if(!D)return
 if(ed.open){updateLink();return}
 if(!location.hash){if(wide)hide();return}
 const id=location.hash.startsWith('#client=')?location.hash.slice(8):''
 if(!all.some(r=>r.key===id)){updateLink();toast('未找到对应的客户编号');return}
 if(!shown.some(r=>r.key===id)||S.view==='analysis')go('clients')
 access(id)
})
