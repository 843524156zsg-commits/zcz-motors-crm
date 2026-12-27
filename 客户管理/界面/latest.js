// 只读本机归档。时间、方向和正文均取逐句记录，不用客户资料修改时间替代。
let latestItems=[],latestLimit=50
const latestNZ=new Intl.DateTimeFormat('sv-SE',{timeZone:'Pacific/Auckland',year:'numeric',month:'2-digit',day:'2-digit',hour:'2-digit',minute:'2-digit',second:'2-digit',hourCycle:'h23'})
function latestTime(value){
 const t=String(value||'').replace(' ','T')
 if(!/^\d{4}-\d\d-\d\dT(?:[01]\d|2[0-3]):[0-5]\d(?::[0-5]\d(?:\.\d+)?)?(?:Z|[+-]\d\d:\d\d)?$/.test(t)||!validInquiryDate(t.slice(0,10)))return ''
 if(!/(?:Z|[+-]\d\d:\d\d)$/.test(t))return t.slice(0,19)
 const ms=Date.parse(t)
 return Number.isFinite(ms)?latestNZ.format(ms).replace(' ','T'):''
}
function latestLine(m){
 if(!['in','out'].includes(m.side)||!m.kind||unconfirmedMessage(m)||/自动问候|自动回复|自动欢迎|核查|回执|待处理|失败|建议回复|拟回复|备注|手记|计划|广告正文/.test(m.kind+' '+(m.state||'')))return false
 if(m.side==='out'&&/^(?:草稿|拟回复|建议回复|尚未发送|未发送|待发送|自动问候|自动回复)/.test(m.original||''))return false
 if(chatMedia(m))return chatRecord(m)
 return hasDialogue(m)||!!m.original?.trim()&&/原话摘录|原文与摘要|对照译文|预填问句|待译|原文待翻译/.test(m.kind)
}
function latestEvidence(r){
 if(aqSingleTick(r))return ['progress','我方已发 · 送达待核']
 const guard=r.locked||(['manual','stop'].includes(r.category)?label[r.category]:'')||
  (r.lastProtected||r.lastCheck==='protected'?(r.lastWhy||'受保护').split('，')[0]:'')||r.guard
 if(guard)return ['manual',guard]
 if(matchTurn(r,'gap'))return ['supply','归档待核']
 if(isPhone(r)||r.category==='hold')return ['supply','待核或暂停']
 if(r.category==='done')return ['hold','跟进完成']
 if(r.replyAccess==='blocked')return ['manual','受保护']
 if(r.lastCheck==='reply'&&r.lastSide==='in')return ['reply','待回']
 if(r.lastCheck==='out'&&r.lastSide==='out')return ['progress',r.pendingReceipt?'我方已发 · 送达待核':'我方已回']
 return ['supply','待核']
}
function latestData(rows){
 const result=[]
 for(const r of rows){
  const status=latestEvidence(r)
  for(const [i,m] of r.dialog.entries()){
   if(!latestLine(m))continue
   const at=latestTime(m.at)
   if(!at)continue
   result.push({r,m,i,at,status})
  }
 }
 return result.sort((a,b)=>b.at.localeCompare(a.at)||a.r.key.localeCompare(b.r.key)||b.i-a.i)
}
// 同一客户一分钟内可能连发多条。待回只列最新一条，完整对话保留每条消息。
function pendingLatest(incoming){
 const seen=new Set()
 return incoming.filter(x=>{
  if(x.status[0]!=='reply'||seen.has(x.r.key)||x.at.slice(0,16)!==latestTime(x.r.lastAt).slice(0,16))return false
  seen.add(x.r.key)
  return true
 })
}
function latestRow({r,m,at,status},index){
 const media=historyLabel(m)
 const zh=[media,hasDialogue(m)?m.zh:media&&!historyCaption(m)?'':'中文待补'].filter(Boolean).join(' · ')
 const original=media&&!historyCaption(m)?'查看完整对话':m.original||'原文未留存'
 const meta=[side[m.side],msgKind(m),m.side==='out'&&m.state].filter(Boolean).join(' · ')
 const model=r.firstAdVerified&&r.firstAdModel?'首询 '+r.firstAdModel:r.model
 return `<button class="feedRow" data-feed="${index}" data-key="${E(r.key)}" title="查看双语对话">
  <span class="feedPerson"><b>${flag(r.code)} ${E(countryName(r.code))} · ${waIdentity(r)}</b><small>+${E(r.code)} · ${E(model)}</small></span>
  <span class="feedWords"><span class="feedSpeaker ${m.side}">${E(meta)}</span>
   <span class="feedZh">${E(zh)}</span><bdi dir="auto" class="feedRaw">${E(original)}</bdi></span>
  <span class="feedWhen"><time datetime="${E(at)}">${E(when(at))}</time><span title="${E(r.lastWhy)}">${pill(...status)}</span></span>
  ${ic('right')}</button>`
}
function renderLatest(reset,preserve){
 if(reset)latestLimit=50
 const data=latestData(all),incoming=data.filter(x=>x.m.side==='in')
 const waiting=pendingLatest(incoming)
 latestItems=S.messages==='both'?data:S.messages==='pending'?waiting:incoming
 shown=[...new Set(latestItems.map(x=>x.r))]
 if(!wide||!rowNow()){wide=false;selected=''}
 const anchor=preserve?.feed
 if(anchor){
  const pos=latestItems.findIndex(x=>x.r.key===anchor.key&&x.m.side===anchor.side&&x.at===anchor.at&&(x.m.original||x.m.zh)===anchor.text)
  if(pos>=0){preserve.feedPos=pos;latestLimit=Math.max(latestLimit,pos+15)}
 }
 const button=(k,title,total)=>`<button data-messages="${k}" aria-pressed="${(S.messages||'in')===k}">${title} <b>${total}</b></button>`
 const more=latestItems.length-latestLimit
 document.body.classList.toggle('wide',wide)
 updateLink();nav()
 root.innerHTML=`<div class="heading bar feedTitle"><div><h1>最新消息</h1>
 <small>WhatsApp · 仅显示已归档且有收发时刻的消息 · 奥克兰时间</small></div>
 <div class="btns">${demandEntry()}<div class="feedSync"><button data-op="syncReport"></button><small id="feedRead"></small></div></div></div>
 <section class="panel feedPanel">
 <div class="feedTabs" role="group" aria-label="消息范围">
 ${button('in','客户来信',incoming.length)}${button('pending','待回末轮',waiting.length)}${button('both','双方消息',data.length)}
 <small>最新在前 · 状态按当前会话显示</small></div>
 ${latestItems.slice(0,latestLimit).map(latestRow).join('')||'<div class="empty">当前范围暂无可显示的消息</div>'}
 ${more>0?'<button class="feedMore" data-op="moreMessages">再看 '+Math.min(50,more)+' 条</button>':''}
 </section><section id="detail" class="panel feedDetail"></section>`
 if(wide)detail(preserve?.key===selected?preserve.mode:'ask')
 paintSync()
 if(reset)window.scrollTo(0,0)
}
function openLatest(index){
 const x=latestItems[index]
 if(!x)return
 selected=x.r.key;wide=true;tab='chat';cs='pair';cq=''
 document.body.classList.add('wide')
 detail();updateLink()
 const box=$('#stream'),i=chatLines(x.r).indexOf(x.m)
 const card=box?.querySelectorAll('.msg')[i]
 if(card){
  box.scrollTop+=card.getBoundingClientRect().top-box.getBoundingClientRect().top-40
  card.classList.add('feedTarget')
 }
}
function latestAnchor(){
 const header=$('header')?.getBoundingClientRect().bottom||0
 const el=[...root.querySelectorAll('[data-feed]')].find(e=>e.getBoundingClientRect().bottom>header)
 const x=el&&latestItems[el.dataset.feed]
 if(x)return {key:x.r.key,side:x.m.side,at:x.at,text:x.m.original||x.m.zh,top:el.getBoundingClientRect().top}
}

// 仅本机网页版可保存未识别用户的首页选择，团队站点不加载此模块。
function desktopSalesPref(key,name){
 try{
  if(name)return localStorage.setItem(key,name)
  return localStorage.getItem(key)
 }catch{if(name)toast('本次打开期间记住首页选择')}
}
