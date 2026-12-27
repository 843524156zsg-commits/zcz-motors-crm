let mobileHistory=[],mobileDigest=''
const mSheet=document.getElementById('mSheet')
const mLabels={waiting:'等待 Mac 接收',taken:'Mac 接收中',ok:'Mac 已接收',error:'未写入',cancelled:'已撤销'}
const mOps={save:'档案与跟进',transcript:'补录对话',assistant:'中文交办',cancel:'申请撤销',phone:'关联号码'}
// 仅在本页内复用结果未明的操作编号。网络失败或回执不完整时不自动重发。
const mobileRetries=new Map()
const receiptUnknown='提交结果待核，请保留输入并更新同步记录，避免重复操作。'
function mobileReceipt({id,op,body},data){
 if(!Array.isArray(data?.items)||!Array.isArray(data?.history))throw Error(receiptUnknown)
 // 手机待同步的操作直接撤销，更新原记录；已进入 Mac 的交办另建撤销申请。
 const immediate=op==='withdraw'||op==='cancel'&&!body.id?.startsWith('aq_')
 const target=immediate?body.id:id
 const expected=op==='withdraw'?mobileHistory.find(t=>t.id===target&&t.key===body.key)?.op:immediate?'assistant':op
 const matches=data.history.filter(t=>t?.id===target),receipt=matches[0]
 if(!target||matches.length!==1||!Object.hasOwn(mOps,expected)||receipt.key!==body.key||receipt.op!==expected)throw Error(receiptUnknown)
 if(!immediate&&['error','cancelled'].includes(receipt.stage))return {receipt,failed:true}
 if(immediate?receipt.stage!=='cancelled':!['waiting','taken','ok'].includes(receipt.stage))throw Error(receiptUnknown)
 if(!['assistant','cancel'].includes(op))return {receipt}
 // Mac 接收后会分配新的交办编号，重试时须按回执中的关联编号核对。
 const mac=receipt.stage==='ok'
 const jobId=op==='cancel'?body.id:mac?receipt.jobId:id
 const jobs=data.items.filter(t=>t?.id===jobId),item=jobs[0]
 if(!jobId||jobs.length!==1||item.key!==body.key||!Object.hasOwn(aqModes,item.mode)||
    !Object.hasOwn(aqLabels,item.state)||mac&&(!/^aq_[a-f0-9]{20}$/.test(jobId)||receipt.jobId!==jobId))throw Error(receiptUnknown)
 if(op==='cancel'){
  const confirmed=immediate||mac
  if(confirmed?item.state!=='cancelled'||immediate&&item.phoneStage!=='cancelled':item.cancelRequested!==true)throw Error(receiptUnknown)
 }else{
  const normalized=t=>typeof t==='string'?t.trim().replace(/\s+/g,' '):''
  if(item.mode!==body.mode||JSON.stringify(item.mediaIds||[])!==JSON.stringify(body.mediaIds||[])||normalized(item.text)!==normalized(body.text)||
     (item.mode==='reply'?item.state==='answered':['sent','delivered','read','uncertain'].includes(item.state))||
     (mac?item.phoneStage||item.state==='cancelled':item.phoneStage!==receipt.stage||
     item.state!==(receipt.stage==='waiting'?'queued':'claimed')))throw Error(receiptUnknown)
 }
 return {receipt,item}
}
function updateMobile(data){
 const keys=new Set(all.map(r=>r.key))
 mobileHistory=(data.history||[]).filter(t=>keys.has(t.key)).sort((a,b)=>b.at.localeCompare(a.at))
 const waiting=mobileHistory.filter(a=>['waiting','taken'].includes(a.stage)).length
 const failed=mobileHistory.filter(a=>a.stage==='error').length
 const btn=$('#mTasks')
 btn.textContent=waiting?'待同步 '+waiting:failed?'待核 '+failed:'同步'
 btn.classList.toggle('mWarning',!!failed)
 if(mSheet.open)renderMobileQueue()
}
function renderMobileQueue(){
 const list=$('#mList')
 list.innerHTML='<div id="mTimes">'+timePanel()+'</div><p>Mac 接收后会核对收件人与原会话。请在「我的交办」查看实发状态，待核时不要重复提交。</p>'+
 (aqState.error?'<p role="alert">'+E(aqState.error)+'</p>':'')+
 (mobileHistory.map(a=>'<article><div class="bar"><b>'+waIdentity(all.find(r=>r.key===a.key)||{key:a.key})+' · '+E(mOps[a.op])+'</b><span class="m'+E(a.stage)+'">'+E(mLabels[a.stage])+'</span></div><small>'+E(when(a.at))+' · '+E(a.actorTag||'团队')+'</small>'+(a.error?'<p>'+E(a.error)+'</p>':'')+(a.summary?'<p>'+E(a.summary)+'</p>':'')+(a.stage==='waiting'&&a.op!=='cancel'?'<button data-unqueue="'+E(a.id)+'">撤销</button>':'')+'</article>').join('')||'<p>暂时没有手机操作记录。</p>')
}
async function mobilePost(op,body,submitReply=false){
 if(D?.directRows?.some(r=>r.lookupOnly&&r.key===body.key))throw Error('此客户仅供查阅。')
 if(typeof navigator!=='undefined' && navigator.onLine===false)throw Error('连接中断，请保留当前输入，恢复后重试。')
 if(live.error){
  // A form may postpone refresh while it has unsaved input. Compare against
  // the current customer without repainting it or losing the unsaved text.
  const previous=all.find(row=>row.key===body.key)
  const read=await mobileRead(false)
  const current=read?.data?.rows?.find(row=>row.key===body.key)
  if(read && (!Array.isArray(read.data?.rows)||previous?.ver!==current?.ver||
     previous?.revision!==current?.revision||Boolean(previous)!==Boolean(current)))
    throw Error('客户记录已变动，请保留输入并刷新后核对。')
 }
 const approved=op==='assistant'&&body.mode==='reply'&&submitReply===true
 const fingerprint=JSON.stringify([op,body,approved])
 const payload={id:body.nonce||mobileRetries.get(fingerprint)||crypto.randomUUID(),op,body,approved}
 if(!body.nonce)mobileRetries.set(fingerprint,payload.id)
 let res,data
 try{
  res=await fetch('/mobile',{method:'POST',credentials:'same-origin',mode:'cors',referrerPolicy:'same-origin',redirect:'manual',headers:{'Content-Type':'application/json','X-Zcz-Action':'owner-v1'},body:JSON.stringify(payload),signal:AbortSignal.timeout(20000)})
  if(!teamSessionExpired(res))data=await res.json()
 }catch{throw Error(receiptUnknown)}
 if(teamSessionExpired(res))throw clearTeamSession()
 if(!res.ok||data?.ok!==true){
  if(res.status===422&&data?.ok===false)mobileRetries.delete(fingerprint)
  throw Error(data?.error||receiptUnknown)
 }
 const result=mobileReceipt(payload,data)
 mobileRetries.delete(fingerprint)
 updateMobile(data)
 if(result.failed)throw Error(mLabels[result.receipt.stage]+'，请保留输入并核对同步记录。')
 return {...data,...result}
}
function teamSessionExpired(res){
 return res.status===401||res.status===403||res.type==='opaqueredirect'||res.redirected||
   res.ok&&res.headers?.get?.('content-type')?.includes('text/html')
}
function clearTeamSession(){
   if(typeof closeHistory==='function')closeHistory()
   live.last='';live.signature=null;live.composing=false
   if(aqPicker)aqReleasePicker()
   D=null;all=[];shown=[];tree=[];selected='';wide=false;dirty=false;mobileDigest='';mobileHistory=[]
   aqState.items=[];aqState.drafts.clear();mobileRetries.clear();aqState.loaded=false;aqState.queueRevision='';aqState.seq++
   for(const el of [ed,mSheet])if(el.open)el.close()
   for(const id of ['#nav','#main','#editor','#mList','#toast'])$(id).innerHTML=''
   S=initial();beforeSearch=null;ed._row=null;$('#q').value='';document.body.classList.remove('wide','menuOpen')
   $('#main').innerHTML='<div class="empty">请用受邀账号重新登录团队工作台。<button data-op="reload">重新读取</button></div>'
   return Error('请用受邀邮箱登录自己的 ChatGPT 账号，接受邀请后等待 Mac 同步。')
}
async function mobileRead(full){
 const headers=!full&&mobileDigest?{'X-Zcz-Revision':mobileDigest}:{}
 const res=await fetch('/list',{headers,cache:'no-store',signal:AbortSignal.timeout(25000)})
 if(teamSessionExpired(res))throw clearTeamSession()
 if(!res.ok)throw Error('无法读取私有工作台')
 if(res.status===204&&D&&headers['X-Zcz-Revision']){
  const viewer=viewerMeta(res.headers)
  if((viewer.viewerKey||viewer.viewerOwner)&&activeViewerChanged(D,viewer))return mobileRead(true)
  return null
 }
 const data=await res.json()
 Object.assign(data,viewerMeta(res.headers,data))
 return {data,digest:res.headers.get('X-Zcz-Revision')||''}
}
function mobileResume(){
 if(!document.hidden){paintSync();return refresh()}
}
function teamOffline(){
 return live.error || (typeof navigator!=='undefined' && navigator.onLine===false)
}
function paintTeamBar(){
 const tabs=$('#teamTabs'),warn=$('#teamConnection')
 if(!tabs||!warn)return
 tabs.hidden=!D
 warn.hidden=!D||!teamOffline()
 if(!D){tabs.innerHTML='';warn.innerHTML='';return}
 if(!warn.hidden)warn.innerHTML='正在显示上次资料 · 奥克兰 '+E(syncTime(live.last))+'<button data-op="reload">重新读取</button>'
 const active=S.view==='personal'?'personal':S.view==='messages'?'messages':S.view==='plan'?'plan':S.view==='clients'||S.view==='search'?'clients':S.view==='home'?'clients':''
 const personal=String(salesReady())
 if(tabs.dataset.section===active&&tabs.dataset.personal===personal&&tabs.innerHTML)return
 tabs.dataset.personal=personal
 tabs.dataset.section=active
 const tab=(name,icon,label,attrs)=>'<button type="button" '+attrs+(name===active?' aria-current="page"':'')+'>'+ic(icon)+'<span>'+label+'</span></button>'
 tabs.innerHTML=(salesReady()?tab('personal','home','首页','data-view="personal"'):'')+tab('messages','chat','消息','data-view="messages"')+tab('clients','people','客户','data-view="clients"')+
  tab('days','chart','每日新增','data-op="inquiries" aria-haspopup="dialog"')+
  tab('plan','date','跟进','data-view="plan"')+
  tab('tasks','file','交办','data-aq="overview" aria-haspopup="dialog"')+
  tab('sync','roll','同步','data-op="teamSync" aria-haspopup="dialog"')
}
function mobileStart(){
 addEventListener('offline',paintTeamBar)
 document.addEventListener('click',ev=>{
  if(ev.target.closest?.('a.waDirect') && (!D||teamOffline())){
   ev.preventDefault();ev.stopPropagation();toast('请先重新读取，再打开 WhatsApp。')
  }
 },true)
 for(const name of ['pageshow','online','focus'])addEventListener(name,mobileResume)
 document.addEventListener('visibilitychange',mobileResume)
 document.addEventListener('compositionstart',()=>{live.composing=true})
 document.addEventListener('compositionend',()=>{live.composing=false;if(live.deferred)mobileResume()})
 for(const dialog of [ed,mSheet])dialog.addEventListener('close',mobileResume)
 setInterval(mobileResume,10000)
}
document.getElementById('mTasks').onclick=()=>{renderMobileQueue();mSheet.showModal();loadAssistant()}
document.getElementById('mDone').onclick=()=>mSheet.close()
document.getElementById('mCheck').onclick=()=>{mSheet.close();showSync()}
document.getElementById('mReload').onclick=async()=>{await refresh(true);await loadAssistant();renderMobileQueue()}
document.getElementById('mList').onclick=async ev=>{
 const btn=ev.target.closest('[data-unqueue]')
 if(!btn)return
 const a=mobileHistory.find(x=>x.id===btn.dataset.unqueue)
 if(!a||a.stage!=='waiting')return
 btn.disabled=true
 try{await mobilePost('withdraw',{id:a.id,key:a.key});await loadAssistant()}catch(e){btn.disabled=false;btn.textContent=e.message}
}
