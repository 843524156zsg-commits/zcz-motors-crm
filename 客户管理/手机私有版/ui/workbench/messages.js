// 最新消息只用本次已授权的档案，不持久化消息，也不触发交办。
const messageModes={in:'客户来信',both:'双方收发',reply:'待回末句'}
const messageClock=new Intl.DateTimeFormat('sv-SE',{timeZone:'Pacific/Auckland',year:'numeric',month:'2-digit',day:'2-digit',hour:'2-digit',minute:'2-digit',second:'2-digit',hourCycle:'h23'})
function messageTime(value){
 const t=String(value||'').replace(' ','T')
 if(!/^\d{4}-\d\d-\d\d(?:T(?:[01]\d|2[0-3]):[0-5]\d(?::[0-5]\d(?:\.\d+)?)?(?:Z|[+-]\d\d:\d\d)?)?$/.test(t)||!validInquiryDate(t.slice(0,10)))return ''
 const instant=Date.parse(t)
 if(!Number.isFinite(instant))return ''
 return /(?:Z|[+-]\d\d:\d\d)$/.test(t)?messageClock.format(instant).replace(' ','T'):t.slice(0,19)
}
function excludeMessage(m){
 return unconfirmedMessage(m)||/自动问候|自动欢迎|自动回复|广告正文|回执|草稿|待处理|失败|计划|拟回复|建议回复/.test([m.kind,m.state].join(' '))||
  m.side==='out'&&/^(?:草稿|拟回复|建议回复|尚未发送|未发送|待发送|自动问候|自动回复)/.test(m.original||'')
}
function messageLine(m){
 return ['in','out'].includes(m.side)&&!excludeMessage(m)&&!/摘要|记录|核查|手记|备注|内部|台账/.test(m.kind)&&
  (hasDialogue(m)||!!m.original?.trim()&&/原文|原话|译文|听译|翻译|待译/.test(m.kind))
}
function messageState(r){
 if(aqSingleTick(r))return ['out','我方已发 · 送达待核']
 const block=r.locked||r.guard||(['stop','manual','hold','done'].includes(r.category)&&label[r.category])
 if(block||r.lastProtected||r.lastCheck==='protected'||r.replyAccess==='blocked'||isPhone(r))
  return ['locked','受保护'+(block?' · '+block:'')]
 if(matchTurn(r,'gap'))return ['verify','归档待核']
 if(r.lastCheck==='reply'&&r.lastSide==='in')return ['reply','未见后续回复']
 if(r.lastCheck==='out'&&r.lastSide==='out')return ['out','我方末句']
 return ['verify','末句待核']
}
function messageEntries(mode){
 const result=[]
 for(const r of all){
  const status=messageState(r),records=[],seen=new Map()
  if(mode==='reply'&&status[0]!=='reply')continue
  const accept=(side,at,m,i)=>{
   if(!at||mode!=='both'&&side!=='in')return
   const ref=r.key+'_'+side+'_'+at,n=seen.get(ref)||0
   seen.set(ref,n+1)
   records.push({r,side,at,m,i,status,id:ref+'_'+n})
  }
  const excluded=new Set()
  r.dialog.forEach((m,i)=>{
   if(!['in','out'].includes(m.side))return
   const at=messageTime(m.at)
   if(excludeMessage(m)){
    excluded.add(m.side+at.slice(0,16));return
   }
   if(messageLine(m))accept(m.side,at,m,i)
  })
  // 收发索引有时先于逐句归档，仅展示时间和方向。复核时间和客户摘要不充当原话。
  for(const [side,value] of [['in',r.lastIn],['out',r.lastOut],[r.lastSide,r.lastAt]]){
   const at=messageTime(value).slice(0,16)
   if(!['in','out'].includes(side)||!at||excluded.has(side+at))continue
   if(!records.some(item=>item.side===side&&item.at.startsWith(at)))accept(side,at,null,-1)
  }
  const last=messageTime(r.lastAt).slice(0,16)
  const current=records.filter(item=>item.side===r.lastSide&&last&&item.at.startsWith(last))
   .sort((a,b)=>b.at.localeCompare(a.at)||b.i-a.i)[0]
  if(current)current.current=true
  if(mode==='reply'){if(current)result.push(current)}
  else result.push(...records)
 }
 return result.sort((a,b)=>b.at.localeCompare(a.at)||a.r.key.localeCompare(b.r.key)||b.i-a.i)
}
function messageCard({r,m,side,at,status,current,id,i}){
 const zh=m&&hasDialogue(m)?m.zh:'',raw=m?.original?.trim()
 const text=m?'<span class="fmText">'+(zh?E(zh):'<small>中文译文待补</small>')+'</span>'+
   (raw?'<bdi dir="auto">'+E(raw)+'</bdi>':'<small>未留逐字原文</small>'):'<small>仅有收发索引，逐句内容待核</small>'
 const tag=status[0]==='locked'||status[0]==='verify'||current||status[0]==='out'
 const stamp=at.length===10?at+' · 时刻待核':at.slice(5,16).replace('T',' ').replace('-','/')
 return `<button class="fmCard ${side}" data-key="${E(r.key)}" data-message="${E(id)}" data-line="${i}">
 <span class="fmMeta">${flag(r.code)}<b>${waIdentity(r)}</b><span class="clip">${E(countryName(r.code))}</span><time>${E(stamp)}</time></span>
 <span class="fmModel">${E([r.alias,r.firstAdVerified&&r.firstAdModel||r.model].filter(Boolean).join(' · '))}</span>
 <span class="fmLabel"><strong>${side==='in'?'客户':'我方'}</strong>${m&&/摘录|片段/.test(m.kind)?'摘录':''}${tag?'<em class="'+status[0]+'">'+E(status[1])+'</em>':''}</span>
 ${text}</button>`
}
function messageAnchor(){
 if(S.view!=='messages'||window.scrollY<30)return null
 const node=[...document.querySelectorAll('[data-message]')].find(n=>n.getBoundingClientRect().bottom>80)
 return node?{id:node.dataset.message,top:node.getBoundingClientRect().top}:null
}
function renderMessages(reset,preserve){
 const mode=S.messages||'in',rows=messageEntries(mode)
 shown=[...new Set(rows.map(x=>x.r))]
 if(!rowNow()){selected='';wide=false}
 const anchor=preserve?.message,idx=anchor?rows.findIndex(x=>x.id===anchor.id):-1
 S.limit=Math.max(S.limit||PER,idx+1)
 document.body.classList.toggle('wide',wide)
 nav();updateLink()
 const modes=Object.entries(messageModes).map(([key,name])=>`<button data-messages="${key}" aria-pressed="${mode===key}">${name}</button>`).join('')
 root.innerHTML=`<section id="fmList" aria-label="最新消息">
 <div class="bar"><h1>最新消息</h1>${demandEntry()}</div>
 <small>奥克兰时间 · 前台每 10 秒刷新</small><br>
 <button data-op="syncReport" class="turnSyncMini"></button>
 <div id="fmRead"></div><div class="fmModes" role="group" aria-label="按消息筛选">${modes}</div>
 ${rows.slice(0,S.limit).map(messageCard).join('')||'<div class="empty">暂无符合条件的已归档消息</div>'}
 ${rows.length>S.limit?'<button class="fmMore" data-op="messageMore">查看更多消息</button>':''}
 </section><section id="detail" class="panel"></section>`
 if(wide)detail(preserve?.key===selected?preserve.mode:'ask')
 paintSync()
 if(reset)window.scrollTo(0,0)
}
function openMessage(key,index){
 const r=all.find(row=>row.key===key)
 if(!r)return
 selected=key;wide=true;tab='chat';cq='';cs='pair'
 document.body.classList.add('wide')
 detail();updateLink()
 const box=$('#stream'),i=chatLines(r).indexOf(r.dialog[index])
 const node=box?.querySelectorAll('.msg')[i]
 if(node){
  box.scrollTop+=node.getBoundingClientRect().top-box.getBoundingClientRect().top-32
  node.classList.add('fmFocus')
 }else if(box)box.scrollTop=box.scrollHeight
}
