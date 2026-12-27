// 按最后一条已归档消息核对，工作状态、国家和车型仍可单独选择。
const turnNames={in:'客户说的最后一句',reply:'未见我方后续回复',verify:'末句待核',protected:'受保护',gap:'本轮归档待核'}
function matchTurn(r,k){
 if(!k)return true
 if(k==='in')return r.lastSide==='in'
 if(k==='gap')return !!D?.syncState?.unmatchedKeys?.includes(r.key)
 return r.lastCheck===k
}
function turnNav(){
 const item=(k,icon)=>`<button class="turnNav ${S.last===k?'current':''}" data-turn="${k}" data-scope="nav" title="${turnNames[k]} · 全部客户">${ic(icon)}${turnNames[k]}<span class="num">${all.filter(r=>matchTurn(r,k)).length}</span></button>`
 return (all.some(r=>r.lastCheck)?item('in','chat')+item('verify','clock'):'')+(OFFLINE?'':`<button class="turnNav" data-aq="overview">${ic('file')}我的交办<span id="aqTotal" class="num">${aqTotal()}</span></button>`)
}
function turnBar(){
 if(!all.some(r=>r.lastCheck)&&!S.last)return ''
 const rows=getRows(true)
 const pill=(k,t)=>`<button data-turn="${k}" aria-pressed="${S.last===k}" title="${E(turnNames[k]||'全部末句')}">${t} <b>${rows.filter(r=>matchTurn(r,k)).length}</b></button>`
 return `<div class="turnBar" role="group" aria-label="按最后一句筛选">
 ${pill('','不限') }${pill('in','客户最后说') }${pill('reply','未见后续回复') }${pill('verify','末句待核') }${S.last==='gap'?pill('gap','归档待核'):pill('protected','受保护')}</div>`
}
function pickTurn(k,global=false){
 if(ed.open){dirty=false;ed.close()}
 if(global||!deskOn())return go('clients',{last:k,sort:'new'})
 const next=k===S.last?'':k
 const queue=S.view==='home'&&S.queue==='focus'?'all':S.queue
 deskPick({last:next,queue,sort:next?'new':S.sort})
}
function turnTag(r){
 if(!r.lastCheck)return ''
 const t=aqSingleTick(r)?'已发 · 待送达':r.lastCheck==='protected'?'受保护':r.lastCheck==='verify'?'待核':r.lastSide==='in'?'客户末句':''
 return t?`<span class="turnTag ${E(r.lastCheck)}" title="${E(r.lastWhy)}">${t}</span>`:''
}
// 本机读取、页面发现变更和 WhatsApp 实查是三个独立时间。刷新不能推进实查时间。
const live={error:false,changed:'',signature:null,request:null,composing:false,deferred:false}
const syncTime=t=>t?String(t).slice(0,19).replace('T',' '):'未记录'
function syncStatus(now=Date.now()){
 const s=D?.syncState||{},ms=now-Date.parse(s.checked)
 const checked=Number.isFinite(ms)&&ms>=-60000
 const minutes=Math.floor(ms/60000)
 const age=minutes<60?minutes+' 分钟':minutes<1440?Math.floor(minutes/60)+' 小时 '+minutes%60+' 分钟':Math.floor(minutes/1440)+' 天'
 const overdue=checked&&ms>600000
 const gaps=[s.failedAt&&('最近检查未完成 '+syncTime(s.failedAt).slice(11,16)),s.missing&&'缺 '+s.missing+' 条',s.unresolved&&'待核 '+s.unresolved+' 项'].filter(Boolean)
 const check=checked?(overdue?'上次实查距今 '+age:'实查 '+when(s.checked)):s.checked?'实查时间异常':'暂无实查记录'
 const text=[OFFLINE?'离线快照':live.error?'读取中断，自动重试中':'',check,checked&&s.partial?'部分覆盖':'',...gaps].filter(Boolean).join(' · ')
 const title=[text,'WhatsApp 实查 '+syncTime(s.checked),'本机读取 '+syncTime(D?.generated),
  live.changed?'页面发现变更 '+syncTime(live.changed):'','奥克兰时间，点击查看详情'].filter(Boolean).join('\n')
 return {text,title,warn:!!(OFFLINE||live.error||!checked||overdue||s.partial||gaps.length),checked,check}
}
function syncDetails(){
 const s=D.syncState||{},status=syncStatus(),checked=status.checked
 const keys=(s.unmatchedKeys||[]).filter(k=>all.some(r=>r.key===k))
 const pending=keys.length?`<button class="primary" data-turn="gap" data-scope="nav">查看待核客户 · ${keys.length}</button>`:''
 return `<h3>最近一次实查 · 奥克兰时间</h3>
 <p>${checked?E(syncTime(s.checked))+' · '+(s.partial?'仅部分覆盖，未核实范围可能仍有新消息。':'按本轮值班范围完成检查。'):E(status.check)+'，请核对值班记录。'}</p>
 ${status.check.startsWith('上次')?`<p class="syncAlert">${E(status.check)}，之后的消息仍需核实。</p>`:''}
 ${checked?`<div class="syncFigures">${[['收发客户',s.changes],['归档原话',(s.matched||0)+' / '+(s.expected||0)],['未匹配原话',s.missing],['待核记录',s.unresolved]].map(([t,v])=>`<span>${t}<b>${E(v??0)}</b></span>`).join('')}</div>
 <p>只核对本轮能确认的原话。缺少正文、无法定位客户或收发不明确的记录另计待核。无法归属的记录不会并入其他客户。</p>${pending}`:''}
 <h3>本机资料 · 奥克兰时间</h3>
 ${live.error?'<p class="syncAlert">读取中断，正在自动重试。页面保留上次成功读取的资料。</p>':''}
 <dl class="facts"><dt>${OFFLINE?'快照生成':'最近成功读取'}</dt><dd>${E(syncTime(D.generated))}</dd>
 <dt>跟进表修改</dt><dd>${E(syncTime(D.updatedFile))}</dd>
 ${OFFLINE?'':`<dt>页面发现变更</dt><dd>${live.changed?E(syncTime(live.changed)):'本次打开后尚未发现变更'}</dd>`}</dl>
 <p>${OFFLINE?'离线快照不自动更新。':'前台每 10 秒读取本机归档，返回页面时立即重读。实发后以 1 分钟内同步为目标。'}尚未核实或尚未归档的 WhatsApp 消息可能还未显示。</p>`
}
function paintSync(){
 const status=syncStatus()
 if(!OFFLINE)for(const [code,city,tz] of regions){
  const time=$(`[data-city="${code}"]`)
  if(time)time.textContent=city+' '+cityTime(tz)
 }
 for(const button of document.querySelectorAll('[data-op="syncReport"]')){
  button.classList.toggle('warn',status.warn)
  if(button.textContent!==status.text)button.textContent=status.text
  button.title=status.title
  button.setAttribute('aria-label',status.text+'，查看 WhatsApp 检查与归档')
 }
 const read=$('#feedRead')
 if(read)read.textContent=(OFFLINE?'离线快照 · ':live.error?'上次成功读取 · ':'前台每 10 秒更新 · 本机读取 ')+syncTime(D.generated)
 const report=ed.open&&$('#liveSync')
 if(report){
  const y=report.scrollTop,focused=report.contains(document.activeElement)
  report.innerHTML=syncDetails()
  if(focused)report.querySelector('button')?.focus({preventScroll:true})
  report.scrollTop=y
 }
}
function showSync(){
 if(!D||ed.open)return
 ed.innerHTML=`<div class="cap bar"><h2>WhatsApp 检查与归档</h2>${ico('cancel','cross','关闭检查详情')}</div>
 <section class="inside help" id="liveSync">${syncDetails()}</section>`
 dirty=false;ed.showModal()
}

// 输入内容只保留在当前页面内，按完整档案编号和任务类型隔离。只有点击明确的提交按钮才入队。
const aqModes={ask:'提问',draft:'只拟稿',reply:'代我回复'}
const aqLabels={queued:'排队中',claimed:'处理中',needs_info:'待补充',answered:'已答复',cancelled:'已撤销',sent:'已发送',delivered:'已送达',read:'已读',uncertain:'发送待核'}
const aqState={items:[],loaded:false,error:'',reading:false,seq:0,drafts:new Map(),writing:new Set()}
const aqTotal=()=>aqState.loaded?String(aqState.items.filter(x=>['queued','claimed','needs_info','uncertain'].includes(x.state)&&all.some(r=>r.key===x.key)).length):'—'
const aqJobs=key=>aqState.items.filter(x=>x.key===key).reverse()
const aqStatus=t=>t.mode==='reply'&&t.state==='queued'?'排队中 · 未发送':t.state==='answered'&&t.mode==='draft'?'草稿已备好':aqLabels[t.state]||'状态待核'
const aqClass=t=>['uncertain','needs_info'].includes(t.state)?'review':['sent','read','delivered','answered'].includes(t.state)?'complete':''
// 文件只留在这个账号当前页面的单客草稿。点击代回之前不上传，不把文件名或路径放进交办。
const aqMediaTypes=['image/jpeg','image/png','image/webp','video/mp4','video/quicktime']
const aqHasInput=d=>!!(d.text.trim()||d.media?.length)
const aqMediaBytes=n=>n<1048576?Math.max(1,Math.ceil(n/1024))+' KB':(n/1048576).toFixed(1)+' MB'
const aqMediaProblem=files=>{
 if(files.length>6)return '单次最多 6 张图片或 1 条视频。'
 if(files.length>1&&files.some(f=>f.type.startsWith('video/')))return '视频请单独发送，不能与其他文件混用。'
 if(files.some(f=>!aqMediaTypes.includes(f.type)||!f.size))return '请选择 JPG、PNG、WebP 图片或 MP4、MOV 视频。'
 if(files.some(f=>f.size>(f.type.startsWith('video/')?32:10)*1048576)||files.reduce((n,f)=>n+f.size,0)>48*1048576)
   return '每张图片最多 10 MB，图片合计最多 48 MB，视频最多 32 MB。'
 return ''
}
function aqFilesHTML(d){
 return (d.media||[]).map(({file,preview},i)=>`<div class="aqFile">
  ${preview?'<img src="'+preview+'" alt="照片 '+(i+1)+'">':''}
  <span>${file.type.startsWith('video/')?'视频':'照片 '+(i+1)} · ${aqMediaBytes(file.size)}</span>
  <button type="button" data-aq="removeMedia" data-index="${i}" aria-label="移除附件 ${i+1}">移除</button></div>`).join('')
}
function aqMediaHTML(d){
 return `<div id="aqMediaBox">
 <label class="aqMediaPick"><input id="aqMedia" type="file" multiple accept="${aqMediaTypes.join(',')}" aria-label="添加照片或视频">
 ${ic('file')}添加照片或视频</label>
 <small>最多 6 张图片或 1 条视频</small>
 <div class="aqFiles" id="aqFiles">${aqFilesHTML(d)}</div>
 <small class="aqMediaHelp">二手车请选整牌遮挡后的副本。可不写配文，点击代回后才上传。</small>
 </div>`
}
function aqRenderFiles(r,d){
 if(activeAssistant(r.key)?.dataset.mode!=='reply'||aqState.drafts.get(r.key+'|reply')!==d)return
 const el=$('#aqFiles')
 if(el)el.innerHTML=aqFilesHTML(d)
 assistantButtons()
}
async function aqThumbnail(r,d,entry){
 if(typeof createImageBitmap!=='function'||!entry.file.type.startsWith('image/'))return
 try{
  const bitmap=await createImageBitmap(entry.file)
  const canvas=document.createElement('canvas'),scale=Math.min(1,180/Math.max(bitmap.width,bitmap.height))
  canvas.width=Math.max(1,Math.round(bitmap.width*scale));canvas.height=Math.max(1,Math.round(bitmap.height*scale))
  canvas.getContext('2d').drawImage(bitmap,0,0,canvas.width,canvas.height)
  bitmap.close()
  entry.preview=canvas.toDataURL('image/jpeg',.83)
  aqRenderFiles(r,d)
 }catch{}
}
function aqChooseFiles(input){
 const r=rowNow()
 if(!r||OFFLINE||input!==$('#aqMedia')||activeAssistant(r.key)?.dataset.mode!=='reply'||
    aqBlocked(r)||aqState.writing.has(r.key)||!input.files?.length)return
 const d=aqDraft(r,'reply'),added=Array.from(input.files,file=>({file}))
 const media=[...(d.media||[]),...added],problem=aqMediaProblem(media.map(x=>x.file))
 input.value=''
 $('#aqFeedback').textContent=problem;$('#aqFeedback').className=''
 if(problem)return
 d.media=media;d.nonce=''
 aqRenderFiles(r,d)
 for(const entry of added)aqThumbnail(r,d,entry)
}
// 面板打开期间复用工作台现有的防重绘机制，避免 WKWebView 的文件输入被换掉。
let aqPicker=null
function aqReleasePicker(){
 if(!aqPicker)return
 clearTimeout(aqPicker.timer)
 aqState.writing.delete(aqPicker)
 aqPicker=null
}
document.addEventListener('click',ev=>{
 if(ev.target.id!=='aqMedia')return
 const r=rowNow()
 if(aqVoice||aqPicker||!r||!activeAssistant(r.key)||aqBlocked(r)||aqState.writing.size){
   ev.preventDefault();return
 }
 const p=aqPicker={input:ev.target,key:r.key,context:aqContext(r),draft:aqDraft(r,'reply')}
 aqState.writing.add(p)
 p.timer=setTimeout(()=>{if(aqPicker===p)aqReleasePicker()},300000)
},true)
document.addEventListener('cancel',ev=>{if(ev.target===aqPicker?.input)aqReleasePicker()},true)
document.addEventListener('change',ev=>{
 if(ev.target.id!=='aqMedia')return
 const p=aqPicker,r=rowNow()
 aqReleasePicker()
 if(aqVoice){aqCancelVoice();return}
 if(p&&(p.input!==ev.target||r?.key!==p.key||aqContext(r)!==p.context||aqDraft(r,'reply')!==p.draft))return
 aqChooseFiles(ev.target)
})
if(typeof window!=='undefined'&&window.addEventListener){
 window.zczPickerCancelled=aqReleasePicker
 window.addEventListener('focus',()=>{
   const p=aqPicker
   if(p&&!window.zczNativePicker)setTimeout(()=>{if(aqPicker===p)aqReleasePicker()},800)
 })
}
async function aqUpload(r,cmd,voice){
 const d=aqDraft(r,'reply'),media=d.media||[]
 if(!media.length)return
 const problem=aqMediaProblem(media.map(x=>x.file))
 if(problem||cmd.mode!=='reply'||cmd.nonce!==d.nonce||aqBlocked(r))throw Error(problem||'请重新核对本客附件。')
 if(d.upload?.nonce!==cmd.nonce)d.upload={nonce:cmd.nonce,ids:media.map(()=>crypto.randomUUID())}
 const chunk=256*1024,bytes=media.reduce((n,m)=>n+m.file.size,0)
 let sent=0
 for(const [i,{file}] of media.entries()){
  const total=Math.ceil(file.size/chunk),mediaId=d.upload.ids[i],kind=file.type.startsWith('image/')?'image':'video'
  for(let part=0;part<total;part++){
   if(voice&&!aqVoiceIntact(voice))throw Error('语音交办已取消，未提交。')
   const params=new URLSearchParams({key:r.key,uploadId:mediaId,kind,mime:file.type,size:file.size,part,total})
   const body=file.slice(part*chunk,(part+1)*chunk)
   if(activeAssistant(r.key))$('#aqFeedback').textContent='正在上传 '+(i+1)+'/'+media.length+' · '+Math.floor(sent*100/bytes)+'%'
   let res,data
   try{
    res=await fetch('/media?'+params,{method:'POST',credentials:'same-origin',mode:'cors',referrerPolicy:'same-origin',
      redirect:'manual',cache:'no-store',headers:{'Content-Type':'application/octet-stream','X-Zcz-Action':'owner-v1'},
      body,signal:AbortSignal.timeout(30000)})
    data=await res.json()
   }catch{throw Error('附件上传中断。已在本页保留草稿，请核对后重试。')}
   if(!res.ok||!data?.ok||data.mediaId!==mediaId||data.part!==part||data.total!==total)
     throw Error(data?.error||'附件回执待核，本次未提交发送。')
   sent+=body.size
  }
 }
 cmd.mediaIds=d.upload.ids
 if(activeAssistant(r.key))$('#aqFeedback').textContent='附件已上传，正在提交代回…'
}
const assistantUnsaved=()=>!!aqVoice||aqState.writing.size>0||[...aqState.drafts.values()].some(aqHasInput)
function assistantBadge(key){
 const jobs=aqJobs(key)
 return jobs.filter(t=>['queued','claimed','uncertain','needs_info'].includes(t.state)).length||''
}
function activeAssistant(key){
 const pane=$('#aqPane')
 return !OFFLINE&&tab==='assistant'&&selected===key&&pane?.dataset.client===key?pane:null
}
// 提交前检查号码、首询和对话有无变化，防止沿用旧内容。
const aqContext=r=>JSON.stringify([r.revision,r.ver,r.phone,r.waLinked,r.firstAdModel,r.firstAdVerified,
 r.replyAccess,r.salesOwner,r.handoff,r.salesStage,r.lastAt,r.lastSide,r.lastExcerpt,r.dialog])
function aqDraft(r,mode){
 const name=r.key+'|'+mode
 if(!aqState.drafts.has(name))aqState.drafts.set(name,{text:'',nonce:'',revision:r.revision,ver:r.ver})
 const draft=aqState.drafts.get(name)
 if(!aqHasInput(draft)){draft.revision=r.revision;draft.ver=r.ver;draft.context=aqContext(r)}
 return draft
}
// 单次人工授权仅适用于可核对的普通暂停，不能覆盖明确停联、人工接手或身份待核。
const aqHardBlock=r=>!!(r.lookupOnly||r.locked||isPhone(r)||['stop','manual','done'].includes(r.category)||
  r.phone&&!r.waLinked||['已停联','已完成'].includes(r.salesStage)||
  [r.guard,r.kind,r.stage,r.timeState].some(v=>['明确暂停','停联','停止跟进','已拒绝','拒绝','拒绝跟进','勿跟进','勿扰',
   '人工','人工接手','人工优先待核','人工处理','身份不明','身份待核','重号待核','同号待核','错号','暂缓购车',
   '待核发送','待核发信','待发','待发送','已定时','定时待发','发送中','待处理','正文未同步','核我方发送'].includes(v)))
const aqOnce=r=>r.replyAccess==='once'&&!aqHardBlock(r)
// 已发送但尚未送达的单勾只提示。签发的单客权限优先于待核、未知方向等展示字段。
const aqAllowed=r=>!aqHardBlock(r)&&(['open','once'].includes(r.replyAccess)||
  r.replyAccess==null&&!waGuard(r)&&!r.lastProtected&&r.lastCheck!=='protected')
const aqSingleTick=r=>r.pendingReceipt===true&&r.lastSide!=='in'&&['once','open'].includes(r.replyAccess)&&aqAllowed(r)
const aqCityNames={kabul:'喀布尔',herat:'赫拉特'}
function aqCity(text){
 const k=/[喀卡]布尔|kabul|کابل/i.test(text), h=/赫拉特|herat|هرات/i.test(text)
 return k===h?'':(k?'kabul':'herat')
}
function aqDestination(r){
 if(r.code!=='93'||r.lastSide!=='in')return ''
 const msgs=chatLines(r).filter(m=>m.at===r.lastIn&&m.side==='in')
 return aqCity(msgs.map(m=>m.zh+' '+m.original).join(' '))
}
function aqConflict(r,text){
 const expected=aqDestination(r),actual=aqCity(text)
 if(!expected||!actual||expected===actual||!/[0-9۰-۹٠-٩]|价|美元|美金|运费|\$|usd/i.test(text))return ''
 if(!/[0-9۰-۹٠-٩]|美元|美金|\$|usd/i.test(text)&&/问问|确认|核实|请问|是否|吗[？?]?$/.test(text))return ''
 return '客户问的是'+aqCityNames[expected]+'，这段报价写的是'+aqCityNames[actual]+'。请核对交付城市，修改后再交办。'
}
// 不在代回框预填旧报价。
// 只解释已经被拦下的交办。使用档案标记，不从客户原话推断权限，也不回显号码。
function aqReviewHint(r){
 const protection=r.lastCheck==='protected'?String(r.lastWhy||'').split('，')[0]:''
 const flags=[r.locked,r.guard,r.kind,r.stage,r.timeState,protection]
 const has=(...values)=>values.some(v=>flags.includes(v))
 if(has('拒绝','已拒绝','拒绝跟进','勿跟进','勿扰'))return '档案标记为拒绝或勿跟进。请保留原记录，不再联系。'
 if(r.category==='stop'||has('停联','停止跟进','起点前','求职'))return '已停止跟进。请保留停联记录，不再联系。'
 if(r.category==='manual'||has('人工','人工优先待核','人工接手','人工处理'))
   return '已由人工接手。请在「跟进提醒」核对负责人，交由接手人处理。'
 if(r.category==='done'||has('已完成'))return '跟进已完成。如有新来信，请先核对原会话和跟进记录。'
 if(has('明确暂停','暂缓购车'))return '已明确暂停跟进。请保留暂停状态，等待恢复通知。'
 if(has('重号待核','同号待核'))return '重号待核。请对照 WhatsApp 完整号码、档案编号和原话，不能只看尾号。'
 if(has('错号'))return '号码与本客不符，请由负责人核对完整号码和档案。'
 if(has('身份不明','身份待核'))return '客户身份待核。请核对 WhatsApp 完整号码、首次广告和原话。'
 if(has('旧价'))return '原报价已标记为旧价。请先核实本车现价和交车地点。'
 if(has('正文未同步','手机占位','未读占位','待手机展开','正文不可见','待复听'))
   return '来信内容待核。请在手机 WhatsApp 打开原会话，核实正文或复听语音。'
 if(has('核我方发送','我方消息待核发送','手机端有待处理消息','待核发信','待核发送','待发','待发送','已定时','定时待发','发送中','待处理'))
   return '我方消息状态待核。请在手机 WhatsApp 核对待发记录和实发时间，避免重发。'
 if(r.phone&&!r.waLinked)return '档案号码尚未核实关联。请在「客户资料」对照 WhatsApp 完整号码和原会话。'
 if(r.pendingReceipt)return '上一条已发送，送达回执待核。当前档案未获代回权限，请由负责人核实收件人或最近的收发顺序。'
 if(r.category==='hold'||has('暂停','表内暂停','等资料','待核')){
   const state=has('暂停','表内暂停')?'跟进已暂停':has('等资料')?'资料待补':'跟进待核'
   return state+'。请在「跟进提醒」核对限制和负责人，并核实原会话的收发记录。'
 }
 if(r.sameTail?.length)return '有同尾号档案。请先核对 WhatsApp 完整号码、档案编号和原话。'
 return '档案限制代回。请在「跟进提醒」核对联系限制及负责人，再查原会话。'
}
function aqBlocked(r){
 if(!aqAllowed(r)){
   return '暂不能代回 · '+aqReviewHint(r)
 }
 const pending=aqJobs(r.key).find(t=>t.mode==='reply'&&['queued','claimed','uncertain'].includes(t.state))
 if(pending)return '已有代回任务 · '+aqStatus(pending)+'。'+(pending.state==='uncertain'?'请核对下方任务与 WhatsApp 实发记录。':'请在下方「本客交办记录」点「更新」查看结果。')
 return ''
}

// Mac 仅接受本机主窗口的普通话听写。原声和麦克风对象从不进入网页。
let aqVoice=null
function aqVoiceBridge(){
 if(OFFLINE||typeof window==='undefined'||window.top!==window||
    window.location?.origin!=='http://127.0.0.1:28761'||window.location.pathname!=='/')return null
 return window.webkit?.messageHandlers?.zczVoice
}
function aqVoiceHTML(){
 if(!aqVoiceBridge())return ''
 return `<div id="aqVoice">
  <div class="aqVoiceActions"><button type="button" data-aq="speak">说中文</button>
  <button type="button" data-aq="endVoice" hidden>结束并提交</button>
  <button type="button" data-aq="cancelVoice" hidden>取消语音</button></div>
  <small id="aqVoiceStatus" role="status"></small><p id="aqVoicePreview" hidden></p></div>`
}
function aqVoiceSuffix(d){
 const media=d.media||[]
 return !media.length?'':media[0].file.type.startsWith('video/')?' · 含 1 条视频':' · 含 '+media.length+' 张照片'
}
function aqVoiceIntact(v){
 const r=rowNow(),d=v.draft,files=d.media||[]
 return aqVoice===v&&!document.hidden&&document.hasFocus()&&!ed.open&&!loading&&!live.error&&
  !aqState.error&&aqState.loaded&&!!aqVoiceBridge()&&r?.key===v.key&&v.pane===activeAssistant(v.key)&&
  v.pane.dataset.mode==='reply'&&v.viewer===JSON.stringify([D.viewerKey,D.viewerOwner])&&
  v.context===aqContext(r)&&!aqBlocked(r)&&!!waNumber(r)&&
  aqState.drafts.get(v.key+'|reply')===d&&d.text===v.text&&$('#aqText')?.value===v.text&&
  d.context===v.context&&d.revision===r.revision&&d.ver===r.ver&&
  files.length===v.files.length&&files.every((item,i)=>item.file===v.files[i])
}
function aqVoicePost(v,action){
 const bridge=aqVoiceBridge()
 if(!bridge)return false
 try{bridge.postMessage({token:v.token,key:v.key,action});return true}catch{return false}
}
function aqVoicePaint(r,d,disabled){
 if(!aqVoiceBridge())return
 const box=$('#aqVoice')
 if(!box)return
 const v=aqVoice,suffix=aqVoiceSuffix(d)
 const start=box.querySelector('[data-aq="speak"]'),end=box.querySelector('[data-aq="endVoice"]')
 start.hidden=!!v;start.disabled=disabled||!!d.text||!!aqPicker||!waNumber(r)
 start.textContent='说中文'+suffix
 end.hidden=v?.phase!=='listening';end.disabled=end.hidden
 end.textContent='结束并提交'+suffix
 box.querySelector('[data-aq="cancelVoice"]').hidden=!v
 box.classList.toggle('recording',v?.phase==='listening')
 $('#aqVoiceStatus').textContent=v?({permission:'正在请求麦克风权限',model:'正在准备本机普通话听写，首次可能需下载资源。',
   listening:'正在听 · '+v.seconds+' / 60 秒',finishing:'正在完成听写…',uploading:'正在核对附件和收件人…'})[v.phase]:
   d.text?'已有文字草稿，请先处理后再说中文。':!waNumber(r)?'请先核实本客完整号码。':
   '点「结束并提交」后自动翻译文字发给 '+waTitle(r)+'。不发录音。'+(suffix?'已选附件一并提交。':'')
 $('#aqVoicePreview').textContent=v?.preview||''
 $('#aqVoicePreview').hidden=!v?.preview
}
function aqDropVoice(v){
 if(v!==aqVoice)return
 clearTimeout(v.timer)
 v.observer?.disconnect()
 aqState.writing.delete(v)
 aqVoice=null
}
function aqCancelVoice(message='已取消语音，未提交。'){
 const v=aqVoice
 if(!v)return
 aqDropVoice(v)
 aqVoicePost(v,'cancel')
 if(activeAssistant(v.key)===v.pane){
  $('#aqFeedback').textContent=message
  $('#aqFeedback').className=''
  assistantButtons()
 }
}
function aqBeginVoice(r,pane,draft){
 if(!aqVoiceBridge()||aqVoice||aqPicker||pane.dataset.mode!=='reply'||draft.text||$('#aqText').value||
    aqState.writing.size||aqState.error||!aqState.loaded||aqBlocked(r)||!waNumber(r)||live.error||loading)return
 const v=aqVoice={token:crypto.randomUUID(),key:r.key,pane,draft,files:(draft.media||[]).map(m=>m.file),
  phase:'permission',context:aqContext(r),viewer:JSON.stringify([D.viewerKey,D.viewerOwner]),seconds:0,text:'',preview:''}
 if(!aqVoiceIntact(v)){aqCancelVoice('客户或附件已变化，未开始录音。');return}
 aqState.writing.add(v)
 $('#aqFeedback').textContent=''
 v.timer=setTimeout(()=>{if(v===aqVoice)aqCancelVoice('听写已超时，未提交。')},205000)
 v.observer=new MutationObserver(()=>{
  if(aqVoice===v&&!aqVoiceIntact(v))aqCancelVoice('客户、草稿或附件已变化，未提交。')
 })
 v.observer.observe(document.body,{subtree:true,childList:true})
 assistantButtons()
 if(!aqVoicePost(v,'start'))aqCancelVoice('无法开始本机听写，请直接输入中文。')
}
function aqEndVoice(){
 const v=aqVoice
 if(!v||v.phase!=='listening')return
 if(!aqVoiceIntact(v))return aqCancelVoice()
 v.phase='finishing'
 assistantButtons()
 if(!aqVoicePost(v,'stop'))aqCancelVoice()
}
function aqVoiceEvent(event){
 const v=aqVoice
 if(!v||event?.token!==v.token||event.key!==v.key||typeof event.text!=='string')return false
 if(event.phase==='error'){aqCancelVoice(event.text||'听写失败，未提交。');return true}
 if(!aqVoiceIntact(v)){aqCancelVoice();return false}
 const r=rowNow()
 if(event.phase==='result'||event.phase==='review'){
  if(v.phase!=='finishing')return false
  const text=event.text.trim()
  if(!/[\p{L}\p{N}]/u.test(text)||text.length>2400||text.includes('\0')){
    aqCancelVoice('没有识别到完整的中文，未提交。');return false
  }
  if(event.phase==='review'){
    v.draft.text=v.text=$('#aqText').value=text
    v.draft.nonce=''
    aqCancelVoice('听写有歧义，请核对文字后提交。')
    return true
  }
  const reason=aqScope(text,r,'reply')||aqConflict(r,text)
  if(reason){aqCancelVoice(reason);return false}
  v.phase='uploading'
  v.draft.text=v.text=$('#aqText').value=text
  v.draft.nonce=v.token
  const cmd={key:v.key,mode:'reply',text,nonce:v.token,revision:r.revision,ver:r.ver,...(aqOnce(r)?{reviewOnce:true}:{})}
  void aqWrite(r,cmd,'reply',v)
  return true
 }
 if(event.phase==='preview')v.preview=event.text
 if(event.phase==='clock')v.seconds=Number(event.text)
 if(['permission','model','listening'].includes(event.phase)&&!['uploading','finishing'].includes(v.phase))v.phase=event.phase
 aqVoicePaint(r,v.draft,true)
 return true
}
if(typeof window!=='undefined'&&window.addEventListener){
 window.zczVoiceEvent=aqVoiceEvent
 for(const type of ['pagehide','beforeunload'])window.addEventListener(type,()=>aqCancelVoice())
 window.addEventListener('blur',()=>{if(aqVoice?.phase!=='permission')aqCancelVoice()})
 document.addEventListener('visibilitychange',()=>{if(document.hidden)aqCancelVoice()})
 document.addEventListener('click',ev=>{
   if(aqVoice&&!ev.target.closest('#aqVoice'))aqCancelVoice()
 },true)
 document.addEventListener('keydown',ev=>{
   if(aqVoice&&ev.key==='Escape'){ev.preventDefault();ev.stopImmediatePropagation();aqCancelVoice()}
 },true)
}
function aqSendHelp(mode,blocked){
 if(mode!=='reply')return '仅供内部查看，不会发给客户。'
 if(blocked)return '可切换到「提问」或「只拟稿」，内容只供内部查看。'
 return '点击即授权发送本客这条消息，可含报价、照片或视频。Mac 本地版请用 WhatsApp Business 发信。团队直发请用手机或私有网页。排队中的交办尚未发出，请勿重复提交。'
}
function aqStatusPill(t){
 return `<span class="aqPill ${aqClass(t)}">${E(aqStatus(t))}</span>`
}
function aqHistory(key){
 const jobs=aqJobs(key)
 if(!jobs.length)return `<small class="aqEmpty">${aqState.loaded?'这位客户还没有交办记录':aqState.error?'请点击更新重试':'正在读取交办记录…'}</small>`
 return jobs.map(t=>{
  const outbound=['sent','delivered','read'].includes(t.state)
  const foreign=outbound?'实发原文':t.state==='uncertain'?'外语内容 · 发送待核':'外语草稿 · 未发送'
  const cancel=['queued','needs_info'].includes(t.state)?`<button data-aq="cancel" data-id="${E(t.id)}">撤销</button>`:''
  return `<article class="aqCard">
  <div class="bar"><div class="line"><b>${E(aqModes[t.mode])}</b>${aqStatusPill(t)}</div><small title="提交于 ${E(iso(t.created))}">${E(when(t.updated))}</small></div>
  ${t.mediaIds?.length?'<small>附件 · '+E(t.mediaIds.length)+' 个</small>':''}
  <p class="aqRequest">${E(t.text)}</p>
  ${t.answer?`<p class="aqAnswer">${E(t.answer)}</p>`:''}
  ${t.foreign?`<small>${foreign}</small><p dir="auto" class="aqForeign">${E(t.foreign)}</p>`:''}
  ${t.state==='uncertain'?'<small class="aqWarn">尚未确认是否发出，请先查原会话，避免重发。</small>':''}
  ${t.state==='needs_info'?'<small>请在上方补充要求，重新交办。</small>':''}
  <div class="aqCardActions">${cancel}${t.foreign?`<button data-aq="copy" data-id="${E(t.id)}">${ic('copy')}复制外语</button>`:''}</div>
  </article>`
 }).join('')
}
// 这里只切换界面。受保护客户仍由提交按钮和服务端共同拦截。
function openChineseReply(){
 const r=rowNow()
 if(OFFLINE||tab!=='chat'||!r||r.lookupOnly||r.key!==selected||ed.open)return
 tab='assistant'
 detail('reply')
 if(activeAssistant(r.key))$('#aqText')?.focus({preventScroll:true})
}
function assistantHTML(r,mode='ask'){
 if(r.lookupOnly)return ''
 const draft=aqDraft(r,mode),blocked=aqBlocked(r)
 const hint={ask:'他想买什么？现在还需要我们做什么？',draft:'输入中文原话，逐句翻译并附中文回译。',reply:'输入中文原话。已选照片或视频时，配文可留空。'}[mode]
 const singleTick=mode==='reply'&&r.pendingReceipt===true
 const once=mode==='reply'&&aqOnce(r)
 const action={ask:'提交问题',draft:'提交拟稿',reply:'代我回复'}[mode]
 const desc={ask:'内部答复',draft:'外语草稿和中文回译',reply:'WhatsApp 单次回复'}[mode]
 const finalLine=chatLines(r).reverse().find(m=>(hasDialogue(m)||chatMedia(m))&&m.side===r.lastSide&&m.at===r.lastAt)
 const media=historyLabel(finalLine)
 const last=media?[media,hasDialogue(finalLine)?finalLine.zh:historyCaption(finalLine)?finalLine.original:''].filter(Boolean).join(' · '):finalLine?.zh||r.need
 return `<section id="aqPane" data-client="${E(r.key)}" data-mode="${mode}">
 <div class="aqWho"><strong>${waIdentity(r)} · ${E(desc)}</strong><small>${E(when(r.lastAt||r.latest))}</small></div>
 <div class="aqFirst ${r.firstAdVerified?'':'unverified'}"><b>首次广告车型 · ${r.firstAdVerified?E(r.firstAdModel):'待核'}</b>
 <small>${r.firstAdVerified?E(r.firstAdSource)+'。仅按此车型跟进。':'以原广告或早期对话为准，不能用当前意向推断。'}</small></div>
 ${last?`<details class="aqContext"><summary>${E(finalLine?({in:'客户末句',out:'我方末句'}[r.lastSide]||'末句待核'):'客户摘要')} · ${E(last)}</summary><p>${E(last)}</p><small>${E(r.lastWhy)}</small></details>`:''}
 ${media?'<button type="button" data-op="lastMedia">在完整对话中查看附件</button>':''}
 <div class="aqModes" role="group" aria-label="选择交办方式">${Object.entries(aqModes).map(([k,title])=>`<button data-aq="mode" data-mode="${k}" aria-pressed="${mode===k}" ${k==='reply'&&blocked?'disabled':''}>${k==='reply'?'写回复':title}</button>`).join('')}</div>

 ${singleTick||once?`<div class="aqOnce" ${blocked?'hidden':''}>${singleTick?'上一条已发送（单勾），暂未确认送达。可发送新内容，请勿重复上一条。':'自动跟进仍暂停。可单独交办一条回复或补充消息。'}</div>`:''}
 ${mode!=='ask'?'<div class="workTranslation">按客户实际用语逐句直译，不润色、不增删，不加问候、问题或条件。金额、币种和交付地点按原文保留。</div>':''}
 <textarea id="aqText" aria-label="给中文助手的要求" rows="3" maxlength="4000" autocomplete="off" autocorrect="off" autocapitalize="off" spellcheck="false" placeholder="${E(hint)}">${E(draft.text)}</textarea>
 ${mode==='reply'&&!blocked?aqMediaHTML(draft)+aqVoiceHTML():''}
 <small id="aqBlocked" class="aqWarn" ${blocked?'':'hidden'}>${E(blocked)}</small>

 <div class="bar aqSend"><small id="aqSendHelp">${aqSendHelp(mode,blocked)}</small>
 <button class="primary" data-aq="submit" disabled>${action}</button></div>
 <div id="aqFeedback" role="alert"></div>
 <div class="aqHeading bar"><b>本客交办记录</b><button data-aq="refresh">${ic('roll')}更新</button></div>
 <div id="aqLoadError" role="status">${E(aqState.error)}</div>
 <section id="aqHistory" aria-live="polite">${aqHistory(r.key)}</section></section>`
}

function assistantInput(el){
 if(aqVoice)aqCancelVoice('草稿已变化，未提交。')
 const r=rowNow()
 const pane=r&&activeAssistant(r.key)
 if(!pane||el!==$('#aqText'))return
 const draft=aqDraft(r,pane.dataset.mode)
 draft.text=el.value;draft.nonce=''
 if(!aqHasInput(draft)){draft.revision=r.revision;draft.ver=r.ver}

 $('#aqFeedback').textContent=''
 assistantButtons()
}
function assistantButtons(){
 if(aqVoice&&!aqVoiceIntact(aqVoice))aqCancelVoice('客户、草稿或附件已变化，未提交。')
 const r=rowNow(),pane=r&&activeAssistant(r.key)
 if(!pane)return
 const mode=pane.dataset.mode,draft=aqDraft(r,mode),blocked=aqBlocked(r)
 const stale=aqHasInput(draft)&&(draft.revision!==r.revision||draft.ver!==r.ver||draft.context!==aqContext(r))
 const lock=aqState.writing.has(r.key)||!!aqVoice
 const sending=mode==='reply'
 const conflict=sending&&!blocked?aqConflict(r,draft.text):''
 const why=stale?'档案已变动，请重新核对本客末句和需求后再交办。':
  sending&&live.error?'本机读取中断，恢复后请重新核对本客资料。':blocked||conflict
 $('#aqBlocked').textContent=why
 $('#aqBlocked').hidden=!why
 const help=$('#aqSendHelp'),once=pane.querySelector('.aqOnce')
 if(help)help.textContent=aqSendHelp(mode,blocked)
 if(once)once.hidden=!!blocked
 aqVoicePaint(r,draft,lock||loading||!aqState.loaded||!!aqState.error||!!why)
 // 交车地不符时要求人工修正，保留原输入。
 if(stale){
  const b=document.createElement('button')
  b.textContent='已核对新记录';b.dataset.aq='review'
  $('#aqBlocked').append(b)
 }
 $('#aqText').disabled=lock
 if($('#aqMedia'))$('#aqMedia').disabled=lock||!!blocked
 pane.querySelectorAll('[data-aq="removeMedia"]').forEach(b=>b.disabled=lock)
 pane.querySelectorAll('[data-aq="mode"]').forEach(b=>b.disabled=lock||b.dataset.mode==='reply'&&!!blocked)
 pane.querySelectorAll('[data-aq="cancel"]').forEach(b=>b.disabled=lock)
 pane.querySelector('[data-aq="submit"]').disabled=lock||loading||!aqState.loaded||!!aqState.error||!aqHasInput(draft)||stale||
   sending&&!!why
}
function assistantRepaint(){
 const r=rowNow()
 if($('#aqTotal'))$('#aqTotal').textContent=aqTotal()
 const badge=$('[data-tab="assistant"] small')
 if(badge&&r)badge.textContent=assistantBadge(r.key)
 if(r&&activeAssistant(r.key)){
  const history=aqHistory(r.key)
  if($('#aqHistory')._content!==history){
    $('#aqHistory').innerHTML=history
    $('#aqHistory')._content=history
  }
  $('#aqLoadError').textContent=aqState.error
  assistantButtons()
 }
 if(ed.open&&$('#aqOverview'))showAssistantOverview(true)
}
async function loadAssistant(){
 if(OFFLINE||aqState.reading||aqState.writing.size)return
 const seq=++aqState.seq
 aqState.reading=true
 try{
   const res=await fetch('/assistant',{cache:'no-store',signal:AbortSignal.timeout(12000)})
   const data=await res.json()
   if(!res.ok||!Array.isArray(data?.items))throw Error('invalid')
   if(seq!==aqState.seq)return
   const keys=new Set([...all,...(D?.directRows||[]).filter(r=>!r.lookupOnly)].map(r=>r.key))
   aqState.items=data.items.filter(t=>t&&keys.has(t.key)&&Object.hasOwn(aqModes,t.mode)&&Object.hasOwn(aqLabels,t.state)&&typeof t.key==='string'&&typeof t.id==='string')
   aqState.loaded=true;aqState.error=''
 }catch{
   if(seq===aqState.seq)aqState.error='暂时读不到本机交办进度，请点更新重试。'
 }finally{
   aqState.reading=false
   assistantRepaint()
 }
}
function startAssistantPolling(){
 // 即使未打开助手，手机端交办也可能新增，刷新左侧数量。
 const poll=()=>{if(D&&!document.hidden)loadAssistant()}
 setInterval(()=>{if(aqState.items.some(t=>['queued','claimed'].includes(t.state))&&!aqPicker)poll()},2000)
 setInterval(()=>{if(!aqState.items.some(t=>['queued','claimed'].includes(t.state))&&!aqPicker)poll()},10000)
 document.addEventListener('visibilitychange',poll)
}
function aqSwitch(r,mode){
 if(!activeAssistant(r.key)||!Object.hasOwn(aqModes,mode)||mode==='reply'&&aqBlocked(r))return
 $('#stream').innerHTML=assistantHTML(r,mode)
 $('#stream').scrollTop=0
 assistantButtons()
}
function aqScope(text,r,mode){
 // 客户明确说过的数字、价格、规格不按尾号判断。只拒绝显式跨客、群发及无关推荐。
 const f=text.normalize('NFKC')
 if(/群发|批量发|发给(?:所有|全部|其他|其它|另一位)|(?:所有|全部|其它|其他|别的|另一位)(?:的)?(?:买家|客户|客人)|给大家发|广播发送/.test(f)||
    [...f.matchAll(/(?:^|[^\d])(\d{1,4}-\d{4}[A-Za-z]?)(?![A-Za-z\d])/g)].some(m=>all.some(a=>a.key===m[1].toUpperCase()&&a.key!==r.key))||
    [...f.matchAll(/(?:发给|转给|回复|尾号|客户|客人)\s*[:：]?\s*(\d{4}[A-Za-z]?)(?![\dA-Za-z])/g)].some(m=>{
       const tail=m[1].toUpperCase()
       return tail!==r.tail&&tail!==r.tail.slice(0,4)&&all.some(a=>a.tail===tail)
    }))return '只处理当前客户。请打开对应客户的档案，逐位交办。'
 const action=f.replace(/(?:不|别|禁止|无需|不要|不用)(?:再|去)?(?:换推|改推|另推|推销|推荐)/g,'')
 if(mode!=='ask'&&/换推|改推|另推|顺便(?:推|介绍)|再推荐|(?:推荐|推销|介绍|发给他).{0,10}(?:其他|别的|无关|其他款|别款|另一款|另一辆)/.test(action))
  return '请只围绕本客首次广告车型交办，若不确定，可先提问核对。'
 return ''
}
function matchingAssistantReceipt(data,cmd,mode){
 const item=data?.item
 if(data?.ok!==true||!item||item.key!==cmd.key||item.mode!==mode||
    !/^aq_[a-f0-9]{20}$/.test(item.id)||!Object.hasOwn(aqLabels,item.state))return false
 if(cmd.op==='cancel')return item.id===cmd.id&&item.state==='cancelled'
 if(JSON.stringify(item.mediaIds||[])!==JSON.stringify(cmd.mediaIds||[]))return false
 if(data.nonce!==undefined&&data.nonce!==cmd.nonce||typeof item.text!=='string'||item.state==='cancelled')return false
 if(mode==='reply'?item.state==='answered':['sent','delivered','read','uncertain'].includes(item.state))return false
 // 重复请求可能返回已推进的原任务，服务端按合并空白后的内容去重。
 if(data.duplicate===true)return item.text.trim().replace(/\s+/g,' ')===cmd.text.trim().replace(/\s+/g,' ')
 return item.state==='queued'&&item.text===cmd.text.trim()&&item.revision===cmd.revision&&item.ver===cmd.ver&&
  (item.reviewOnce===true)===(cmd.reviewOnce===true)
}
async function aqWrite(r,cmd,mode,voice=null){
 if(OFFLINE||r.lookupOnly||!activeAssistant(r.key)||aqState.writing.has(r.key)||cmd.key!==r.key)return
 const cancelling=cmd.op==='cancel'
 aqState.writing.add(r.key);aqState.seq++
 assistantButtons()
 $('#aqFeedback').textContent=''
 try{
   if(!cancelling&&mode==='reply')await aqUpload(r,cmd,voice)
   if(voice){
     if(!aqVoiceIntact(voice))throw Error('语音或客户状态已变化，未提交。')
     aqDropVoice(voice)
     assistantButtons()
   }
   const res=await fetch('/assistant',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(cmd),signal:AbortSignal.timeout(18000)})
   const data=await res.json()
   if(!res.ok||!matchingAssistantReceipt(data,cmd,mode))
     throw Error(!res.ok&&data?.error||'提交结果待核，请保留输入并更新交办记录，避免重复操作。')
   const item=data.item,idx=aqState.items.findIndex(t=>t.id===item.id&&t.key===r.key)
   if(idx>=0)aqState.items[idx]=item
   else aqState.items.push(item)
   aqState.error=''
   if(!cancelling&&aqDraft(r,mode).nonce===cmd.nonce){
      aqState.drafts.delete(r.key+'|'+mode)
      if(activeAssistant(r.key)?.dataset.mode===mode)aqSwitch(rowNow(),'ask')
   }
   const msg=(data.duplicate?'已有记录 · ':'')+r.key+' · '+aqStatus(item)
   toast(msg)
   if(activeAssistant(r.key)){
      $('#aqFeedback').textContent=msg
      $('#aqFeedback').className='success'
   }
 }catch(err){
   const msg=err.name==='Error'?err.message:'提交结果待核。请先更新记录，不要重复交办。'
   if(activeAssistant(r.key)){
     $('#aqFeedback').textContent=msg;$('#aqFeedback').className=''
   }else toast(r.key+' · 交办结果请回本客档案核对')
 }finally{
   if(voice)aqDropVoice(voice)
   aqState.writing.delete(r.key)
   assistantRepaint()
   loadAssistant()
 }
}
function showAssistantOverview(update=false){
 if(OFFLINE||ed.open&&!update)return
 if(!update){
   ed.innerHTML=`<div class="bar cap"><h2>我的交办</h2>${ico('cancel','cross','关闭交办清单')}</div>
   <div class="inside aqOverview"><div class="bar"><small>按最近更新排序 · 点客户查看本客记录</small><button data-aq="refresh">${ic('roll')}更新</button></div><div id="aqOverview"></div></div>`
   dirty=false;ed.showModal();loadAssistant()
 }
 const html=(aqState.error?`<small class="aqWarn">${E(aqState.error)}</small>`:'')+
  (aqState.items.filter(t=>all.some(r=>r.key===t.key)).reverse().sort((a,b)=>b.updated.localeCompare(a.updated)).map(t=>{
   const exists=all.some(r=>r.key===t.key)
   return `<button data-aq="open" data-id="${E(t.id)}" ${exists?'':'disabled'}>
    <span><b>${waIdentity(all.find(r=>r.key===t.key)||{key:t.key})} · ${E(aqModes[t.mode])}</b><small class="clip">首次广告 · ${t.firstAdVerified?E(t.firstAdModel):'待核'}</small></span>
    <span>${aqStatusPill(t)}<small>${E(when(t.updated))}</small></span></button>`
  }).join('')||`<p class="aqEmpty">${aqState.loaded?'还没有交办。点客户档案里的「中文助手」开始。':aqState.error?'交办记录未载入':'正在读取…'}</p>`)
 const box=$('#aqOverview')
 if(box&&box._content!==html){box.innerHTML=html;box._content=html}
}
async function assistantAction(d){
 if(OFFLINE)return
 if(d.aq==='cancelVoice')return aqCancelVoice()
 if(d.aq==='endVoice')return aqEndVoice()
 if(aqVoice)return
 if(d.aq==='overview')return showAssistantOverview()
 if(d.aq==='refresh')return loadAssistant()
 if(d.aq==='open'){
   const t=aqState.items.find(x=>x.id===d.id)
   if(!ed.open||!$('#aqOverview')||!t||!all.some(r=>r.key===t.key))return
   ed.close()
   if(!shown.some(r=>r.key===t.key)||['board','analysis'].includes(S.view))go('clients')
   access(t.key);tab='assistant';detail()
   return
 }
 const r=rowNow(),pane=r&&activeAssistant(r.key)
 if(!pane)return
 const mode=pane.dataset.mode,draft=aqDraft(r,mode)
 if(d.aq==='speak')return aqBeginVoice(r,pane,draft)
 if(d.aq==='mode')return aqSwitch(r,d.mode)
 // 不用预设问题或旧报价改写操作员输入。
 if(d.aq==='removeMedia'&&mode==='reply'&&!aqState.writing.has(r.key)){
   const i=Number(d.index)
   if(Number.isInteger(i)&&draft.media?.[i]){
     draft.media.splice(i,1);draft.nonce='';draft.upload=null
     $('#aqFeedback').textContent=''
     aqRenderFiles(r,draft)
   }
   return
 }
 if(d.aq==='review'){
    draft.revision=r.revision;draft.ver=r.ver;draft.context=aqContext(r);draft.nonce=''

    return assistantButtons()
 }
 if(d.aq==='submit'){
   assistantButtons()
   if(pane.querySelector('[data-aq="submit"]').disabled||!Object.hasOwn(aqModes,mode))return
   const raw=$('#aqText').value
   if(raw!==draft.text||(!raw.trim()&&!(mode==='reply'&&draft.media?.length)))return
   const text=mode==='reply'&&raw.trim()?raw:raw.trim()
   const warning=aqScope(text,r,mode)
   if(warning){$('#aqFeedback').textContent=warning;$('#aqFeedback').className='';return}
   if(!draft.nonce)draft.nonce=crypto.randomUUID()
   const once=mode==='reply'&&aqOnce(r)
   return aqWrite(r,{key:r.key,text,mode,nonce:draft.nonce,revision:r.revision,ver:r.ver,...(once?{reviewOnce:true}:{})},mode)
 }
 const job=aqJobs(r.key).find(x=>x.id===d.id)
 if(!job)return
 if(d.aq==='cancel'&&['queued','needs_info'].includes(job.state))return aqWrite(r,{op:'cancel',id:job.id,key:r.key},job.mode)
 if(d.aq==='copy'&&job.foreign){
   try{await navigator.clipboard.writeText(job.foreign);toast('已复制 '+r.key+' 外语内容')}
   catch{toast('请选中外语内容手动复制')}
 }
}
