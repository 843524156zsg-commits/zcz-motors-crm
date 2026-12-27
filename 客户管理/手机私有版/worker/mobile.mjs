// The queue is visible only to the same verified owner as the main snapshot.
// Acknowledgements follow a verified Mac publish. R2 CAS prevents racing edits.
const queueFile='management/owner-actions-v1.json'
const queued=t=>!t.retired&&(t.stage==='waiting'||t.stage==='taken')
// Internal creation is allowed before a customer has replied. It never grants read access.
const creating=t=>t.handoffFilter===1&&t.op==='save'&&t.action?.body?.create===true
async function queueScope(bucket,meta,state){
 if(!handoffReady(meta))return new Set()
 if(meta.digest&&state?.scopeDigest===meta.digest&&Array.isArray(state.visibleKeys))return new Set(state.visibleKeys)
 const current=await bucket.get(file)
 if(!current||current.customMetadata?.owner!==meta.owner||current.customMetadata.digest!==meta.digest)return new Set()
 return scopeKeys(await current.json())
}
const keyPattern=/^[1-9]\d{0,3}-\d{4}[A-Z]?$/
const uuidPattern=/^[a-f0-9]{8}-(?:[a-f0-9]{4}-){3}[a-f0-9]{12}$/
const queueProblem=(error,status=409)=>json({error,ok:false},status)
function nzTime(){
 return new Intl.DateTimeFormat('sv-SE',{timeZone:'Pacific/Auckland',year:'numeric',month:'2-digit',day:'2-digit',hour:'2-digit',minute:'2-digit',hourCycle:'h23'}).format(new Date()).replace(' ','T')
}
async function updateQueue(bucket,owner,run){
 for(let attempt=0;attempt<5;attempt++){
  const old=await bucket.get(queueFile)
  if(old&&old.customMetadata?.owner!==owner)return forbidden()
  const state=old?await old.json():{actions:[],jobs:[]}
  const out=await run(state)
  if(out instanceof Response)return out
  const live=state.actions.filter(queued)
  if(live.length>250)return queueProblem('待同步操作较多，请先检查 Mac 连接')
  const history=state.actions.filter(a=>!queued(a)).slice(-180)
  state.actions=[...history,...live]
  if(await bucket.put(queueFile,JSON.stringify(state),{
    onlyIf:old?{etagMatches:old.etag}:{etagDoesNotMatch:'*'},customMetadata:{owner},
    httpMetadata:{contentType:'application/json'}}))return json(out)
 }
 return queueProblem('有其他更新，请刷新核对')
}
async function takeQueue(bucket,owner){
 const snapshot=await bucket.head(file)
 if(!snapshot||owner!==snapshot.customMetadata.owner)return forbidden()
 if(!handoffReady(snapshot.customMetadata))return json({ok:true,items:[]})
 return updateQueue(bucket,owner,async state=>{
   const list=state.actions.filter(queued)
   if(!list.length)return json({ok:true,items:[]})
   const keys=await queueScope(bucket,snapshot.customMetadata,state)
   const lookup=new Set(state.lookupKeys||[])
   if(state.scopeDigest!==snapshot.customMetadata.digest&&list.some(creating)){
    const model=await bucket.get(file)
    if(!model||model.customMetadata.digest!==snapshot.customMetadata.digest)return json({ok:true,items:[]})
    for(const k of lookupKeys(await model.json()))lookup.add(k)
   }
   const items=list.filter(t=>(keys.has(t.key)||creating(t)&&!lookup.has(t.key))&&(!t.actor||authorized(snapshot.customMetadata,t.actor))).slice(0,12)
   if(!items.length||items.every(t=>t.stage==='taken'))return json({ok:true,items:items.map(t=>t.action)})
   for(const t of items)t.stage='taken'
   return {ok:true,items:items.map(t=>t.action)}
 })
}
function validJobs(items){
 const ids=new Set()
 for(const job of items){
  if(typeof job?.id!=='string'||!/^aq_[a-f0-9]{20}$/.test(job.id)||ids.has(job.id)||
     typeof job.key!=='string'||!keyPattern.test(job.key)||!['ask','draft','reply'].includes(job.mode)||
     !['queued','claimed','needs_info','uncertain','cancelled','answered','sent','delivered','read'].includes(job.state)||
     ('mediaIds' in job&&(!validMediaList(job.mediaIds)||job.mode!=='reply'))||
     (job.mode==='reply'?job.state==='answered':['uncertain','sent','delivered','read'].includes(job.state)))return false
  ids.add(job.id)
 }
 return true
}
function matchingResults(state,data){
 const ids=new Set(),jobs=new Map(data.mobileItems.map(j=>[j.id,j]))
 for(const r of data.mobileResults){
  if(typeof r?.id!=='string'||ids.has(r.id)||typeof r.ok!=='boolean')return false
  ids.add(r.id)
  const t=state.actions.find(x=>x.id===r.id)
  if(!t||t.key!==r.key||!['taken','ok','error'].includes(t.stage)||
     (t.stage==='ok'&&!r.ok)||(t.stage==='error'&&r.ok))return false
  if(!r.ok||!['assistant','cancel'].includes(t.op)){
   if(r.item!==undefined)return false
   continue
  }
  const item=r.item,job=jobs.get(item?.id)
  // The task may have advanced while the Mac generated its snapshot.
  // Its identity, customer and mode must still match the operation we pulled.
  if(!job||job.key!==t.key||item.key!==t.key||item.mode!==job.mode||
     (t.jobId&&item.id!==t.jobId))return false
  if(t.op==='assistant'&&t.stage==='taken'&&(item.mode!==t.action.body.mode||
     JSON.stringify(t.action.body.mediaIds||[])!==JSON.stringify(job.mediaIds||[])))return false
  if(t.op==='cancel'&&(item.state!=='cancelled'||job.state!=='cancelled'||
     (t.stage==='taken'&&t.action.body.id!==item.id)))return false
 }
 return true
}
async function checkResults(bucket,owner,data){
 const record=await bucket.get(queueFile)
 if(!record||record.customMetadata?.owner!==owner)return false
 return matchingResults(await record.json(),data)
}
async function acceptResults(bucket,owner,data,receipt){
 const results=data.mobileResults||[],remove=new Map()
 const response=await updateQueue(bucket,owner,state=>{
  remove.clear()
  if(!matchingResults(state,data))return queueProblem('手机回执待复核')
  for(const r of results){
   const t=state.actions.find(x=>x.id===r.id)
   if(t.stage!=='taken')continue
   t.stage=r.ok?'ok':'error'
   t.error=r.ok?'':String(r.error||'请重新核对').slice(0,180)
   t.updated=nzTime()
   if(r.item)t.jobId=r.item.id
   if(t.action?.body?.mediaIds)remove.set(t.id,t.action.body.mediaIds)
   if(r.ok)delete t.action
  }
  if(!state.generated||Date.parse(state.generated)<=Date.parse(data.generated)){
   const keys=scopeKeys(data)
   // Preserve prior action IDs and receipts internally. Never revive an out-of-scope
   // request if the customer later qualifies or an old phone retries that ID.
   state.lookupKeys=lookupKeys(data)
   const lookup=new Set(state.lookupKeys)
   for(const t of state.actions)if(!keys.has(t.key)&&!(queued(t)&&creating(t)&&!lookup.has(t.key)))t.retired=true
   state.scopeDigest=receipt.digest
   state.visibleKeys=[...keys]
   state.jobs=data.mobileItems
   state.generated=data.generated
  }
  return {...receipt,accepted:results.length}
 })
 if(response.ok){
  for(const [id,ids] of remove)await purgeMedia(bucket,ids,owner,id)
  await sweepMedia(bucket,owner)
 }
 return response
}
function phoneJob(t){
 const b=t.action.body
 return {id:t.id,key:t.key,created:t.at,updated:t.updated||t.at,
  mode:b.mode,text:b.text,...(b.mediaIds?{mediaIds:b.mediaIds}:{}),reviewOnce:b.reviewOnce===true,phoneStage:t.stage,
  state:({waiting:'queued',taken:'claimed',cancelled:'cancelled',error:'needs_info'})[t.stage],
  answer:t.error||'',foreign:''}
}
function publicQueue(state,keys,ownCreate=''){
 const {generated}=state
 const jobs=state.jobs.filter(t=>keys.has(t.key))
 const actions=state.actions.filter(t=>!t.retired&&keys.has(t.key))
 const tasks=actions.filter(t=>t.op==='assistant'&&t.action&&t.stage!=='ok').map(phoneJob)
 const history=actions.slice(-250).map(({id,key,op,at,stage,error,action,actorTag,jobId})=>({actorTag,
   id,key,op,at,stage,error,jobId,summary:stage==='error'&&action?
   [action.body.text,action.body.zh,action.body.note,action.body.next].find(v=>typeof v==='string'&&v)?.slice(0,1500)||'':''}))
 if(ownCreate){
   const t=state.actions.find(a=>a.id===ownCreate&&a.op==='save')
   if(t&&!actions.includes(t))history.push({id:t.id,op:t.op,key:t.key,at:t.at,stage:t.stage,actorTag:t.actorTag})
 }
 const cancels=new Set(actions.filter(t=>t.op==='cancel'&&queued(t)).map(t=>t.action.body.id))
 return {ok:true,handoffFilter:1,generated,history,items:[...jobs.map(t=>cancels.has(t.id)?{...t,cancelRequested:true}:t),...tasks]}
}
function replyProtected(r){
 return r.lookupOnly||!['open','once'].includes(r.replyAccess)||r.locked||['stop','manual','done'].includes(r.category)||['已停联','已完成'].includes(r.salesStage)||
      [r.guard,r.kind,r.stage,r.timeState].some(v=>['明确暂停','停联','停止跟进','已拒绝','拒绝','拒绝跟进','勿跟进','勿扰',
       '人工','人工接手','人工优先待核','人工处理','身份不明','身份待核','重号待核','同号待核','错号','暂缓购车',
       '待核发送','待核发信','待发','待发送','已定时','定时待发','发送中','待处理','正文未同步','核我方发送'].includes(v))
}
async function mobileApi(req,bucket,actor){
 const meta=await bucket.head(file)
 if(!meta||!authorized(meta.customMetadata,actor))return forbidden()
 const owner=meta.customMetadata.owner
 const desk=viewer(meta.customMetadata,actor)
 // 只用已验证账号确定经办人。页面切换筛选、负责人或手填姓名不影响授权。
 const actorTag=desk.viewerOwner||'成员 '+(meta.customMetadata.operators.split(',').indexOf(actor)+1)
 if(req.method==='GET'){
  const scopeDigest=handoffReady(meta.customMetadata)?meta.customMetadata.digest:''
  const headers=revision=>({...listHeaders(meta.customMetadata,actor),'X-Zcz-Revision':revision})
  const revision=record=>hash(encoder.encode(JSON.stringify([actor,desk.viewerOwner,scopeDigest,record?.etag||''])))
  const prior=req.headers.get('x-zcz-revision')
  if(prior&&/^[a-f0-9]{64}$/.test(prior)){
   const current=await bucket.head(queueFile)
   if(current&&current.customMetadata?.owner!==owner)return forbidden()
   if((!current||current.etag)&&await revision(current)===prior){
    return new Response(null,{status:204,headers:headers(prior)})
   }
  }
  const record=await bucket.get(queueFile)
  if(record&&record.customMetadata?.owner!==owner)return forbidden()
  const state=record&&scopeDigest?await record.json():null
  const value=state?publicQueue(state,await queueScope(bucket,meta.customMetadata,state)):{ok:true,handoffFilter:1,items:[],history:[]}
  return new Response(JSON.stringify({...value,...desk}),{headers:headers(!record||record.etag?await revision(record):'')})
 }
 const h=req.headers
 if(req.method!=='POST'||h.get('x-zcz-action')!=='owner-v1'||h.get('content-type')!=='application/json')return forbidden()
 // This authenticated request did not enter the queue. Preserve the
 // user's session and draft on older clients instead of signing them out.
 if(h.get('origin')==='null'&&h.get('sec-fetch-site')==='same-origin'&&h.get('sec-fetch-mode')==='same-origin'){
  return json({ok:false,error:'本次未提交。请保留输入，关闭并重新打开 App 后再试。',code:'origin_rejected'},422)
 }
 if(h.get('origin')!==new URL(req.url).origin)return forbidden()
 const raw=await req.text()
 if(raw.length>60000)return queueProblem('输入内容过长',413)
 let data
 try{data=JSON.parse(raw)}catch{return queueProblem('请检查输入',400)}
 const {id,op,body:b,approved}=data||{}
 if(typeof id!=='string'||/^0{8}-0{4}-0{4}-0{4}-0{12}$/.test(id)||typeof b?.key!=='string'||!uuidPattern.test(id)||!keyPattern.test(b?.key)||!['assistant','save','transcript','phone','cancel','withdraw'].includes(op))return queueProblem('请检查客户编号和提交类型',422)
 const digest=await hash(encoder.encode(raw))
 const record=await bucket.get(file)
 if(!record||record.customMetadata.owner!==owner||!authorized(record.customMetadata,actor))return forbidden()
 const error=message=>queueProblem(message,422)
 if(!handoffReady(record.customMetadata))return error('正在更新可见客户范围，请稍后刷新')
 const model=await record.json(),keys=scopeKeys(model),r=readableRows(model).find(x=>x.key===b.key&&keys.has(x.key))
 if(lookupKeys(model).includes(b.key))return error('仅供查询的历史档案不能操作')
 const isNew=op==='save'&&b.create===true
 if(!r&&!isNew)return error('本客不在当前工作台，请刷新')
 const visible=state=>publicQueue(state,keys,isNew?id:'')
 let withdrawn=null
 const response=await updateQueue(bucket,owner,async state=>{
  withdrawn=null
  const dupe=state.actions.find(t=>t.id===id)
  if(dupe)return !dupe.retired&&(!dupe.actor||dupe.actor===actor)&&dupe.digest===digest?json({...visible(state),duplicate:true}):error('操作编号已使用，请刷新')
  if(op==='withdraw'||op==='cancel'&&uuidPattern.test(b.id)){
    const t=state.actions.find(x=>x.id===b.id&&x.key===b.key)
    if(!t||t.retired||!['waiting','cancelled'].includes(t.stage))return error('Mac 已接收，请刷新后核对进度')
    if(t.action?.body?.mediaIds)withdrawn={id:t.id,ids:t.action.body.mediaIds}
    t.stage='cancelled';t.updated=nzTime()
    if(t.op!=='assistant')delete t.action
    return visible(state)
  }
  if(op!=='cancel'&&state.actions.some(t=>queued(t)&&t.key===b.key&&(op==='phone'||t.op==='phone')))return error('本客号码有操作待核，请在同步后核对')
  if(op==='save'&&b.create===true){
    if(r||state.actions.some(x=>queued(x)&&x.key===b.key))return error('编号已存在或正在建档')
  }else if(!r)return error('请更新客户资料')
  else if(op!=='cancel'&&(!r.revision||b.ver!==r.ver||b.revision!==r.revision))return error('档案已更新，请刷新后核对')
  if(op==='assistant'){
   // 只接受同一账号为此客户上传的照片或视频。附件与配文共用一个单次任务。
   const hasMedia='mediaIds' in b
   if(hasMedia&&(b.mode!=='reply'||!validMediaList(b.mediaIds)))return mediaProblem()
   if(!['reply','draft','ask'].includes(b.mode)||typeof b.text!=='string'||!hasMedia&&!b.text.trim()||b.text.length>2400||b.nonce!==id||
      Object.keys(b).some(k=>!['key','ver','revision','mode','text','nonce','reviewOnce','mediaIds'].includes(k))||
      ('reviewOnce' in b&&(b.mode!=='reply'||b.reviewOnce!==true)))return error('请核对中文交办内容')
   if(b.mode!=='reply'&&approved===true)return error('提问和只拟稿仅供内部使用')
   if(b.mode==='reply'){
    const once=r.replyAccess==='once'
    if(approved!==true||replyProtected(r)||once&&b.reviewOnce!==true)return error('本次代回须先核对收件人和联系权限')
    if(visible(state).items.some(t=>t.key===r.key&&t.mode==='reply'&&['queued','claimed','uncertain'].includes(t.state)))return error('已有该客的代回任务，请核对进度')
    if(hasMedia&&!await bindMedia(bucket,b.mediaIds,owner,actor,b.key,id))return mediaProblem('请核对当前客户的附件。每次可发最多 6 张图片或 1 条视频。')
   }
  }
  if(op==='phone'){
   if(typeof b.phone!=='string'||b.previous!==(r.phone||'')||b.verified!==true||b.phone===b.previous||!b.phone&&!r.waLinked)return error('请先核实号码和当前关联')
   if(b.phone&&(!validContact({...r,waLinked:true,phone:b.phone})||readableRows(model).some(x=>x.key!==r.key&&x.phone===b.phone)))return error('请核对区号、尾号及重复关联')
  }
  if(op==='cancel'&&!state.jobs.some(j=>j.id===b.id&&j.key===b.key&&['queued','needs_info'].includes(j.state)))return error('任务进度已变化，请刷新核对')
  if(op==='save'&&[b.need,b.next,b.model].some(v=>typeof v!=='string'||!v.trim()))return error('请填写需求、下一步及车型')
  if(op==='transcript'&&(typeof b.zh!=='string'||!b.zh.trim()||!b.at||b.kind==='对照译文'&&(typeof b.original!=='string'||!b.original.trim())))return error('请填写原文、中文和时间')
  if(state.actions.some(t=>queued(t)&&t.key===b.key&&t.op===op&&op!=='assistant'&&op!=='cancel'))return error('这位客户已有同类操作待同步，请先核对进度')
  state.actions.push({id,actor,actorTag,key:b.key,op,at:nzTime(),stage:'waiting',digest,handoffFilter:1,action:{id,op,body:b}})
  return visible(state)
 })
 if(response.ok&&withdrawn)await purgeMedia(bucket,withdrawn.ids,owner,withdrawn.id)
 return response
}
