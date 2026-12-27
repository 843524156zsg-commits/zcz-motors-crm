// Only deploy inside the private team Site. Hosted access is checked by dispatch first.
const file = 'management/latest.json'
const encoder = new TextEncoder()
const version = 'zcz-view-1'
const maxBody = 12*1024*1024
const baseHeaders = {
  'Content-Type':'application/json; charset=utf-8',
  'Cache-Control':'no-store, private, max-age=0',
  'Content-Security-Policy':"default-src 'none'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; connect-src 'self'; img-src 'self' data: blob:; media-src blob:; manifest-src 'self'; frame-ancestors 'none'; base-uri 'none'; object-src 'none'; form-action 'none'",
  'X-Content-Type-Options':'nosniff','Referrer-Policy':'no-referrer',
  'X-Robots-Tag':'noindex, nofollow, noarchive',
  'Permissions-Policy':'camera=(), microphone=(), geolocation=()'
}
const json=(d,status=200)=>new Response(JSON.stringify(d),{status,headers:baseHeaders})
const forbidden=()=>json({error:'请使用受邀账号登录，接受邀请后等待 Mac 同步。'},403)
async function hash(bytes) {
  return Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',bytes)),b=>b.toString(16).padStart(2,'0')).join('')
}
const binding=email=>hash(encoder.encode('zcz-view-1/'+email.toLowerCase().trim()))
function validContact(r){
  return r.phone ? r.waLinked===true && /^\+[1-9]\d{6,14}$/.test(r.phone) && r.phone.startsWith('+'+r.code) && r.phone.endsWith(r.tail.slice(0,4)) : !r.waLinked
}
// Only the trusted Mac computes which customers replied after a substantive answer.
// The version marker is issued after validation. A pre-filter snapshot is never a fallback.
const handoffReady=meta=>meta?.handoffFilter==='1'
const readableRows=d=>d?.handoffFilter===1?[
 ...d.rows.filter(r=>r.salesVisible===true&&!r.directOnly&&!r.lookupOnly),
 ...(d.directRows||[]).filter(r=>r.directOnly===true&&r.salesVisible===false&&(!r.lookupOnly||r.replyAccess==='blocked'))
]:[]
const scopeKeys=d=>new Set(readableRows(d).filter(r=>!r.lookupOnly).map(r=>r.key))
const lookupKeys=d=>(d.directRows||[]).filter(r=>r.lookupOnly===true).map(r=>r.key)
function valid(d){
  if(d?.handoffFilter!==1||!Array.isArray(d.rows)||d.rows.length>20000||!Number.isFinite(Date.parse(d.generated)))return false
  if('directRows' in d&&(!Array.isArray(d.directRows)||d.directRows.length>1000||
    d.directRows.filter(r=>r?.lookupOnly!==true).length>1||
    d.directRows.some(r=>r?.directOnly!==true||r.salesVisible!==false||
       ('lookupOnly' in r&&typeof r.lookupOnly!=='boolean')||r.lookupOnly&&r.replyAccess!=='blocked')))return false
  if(d.rows.some(r=>r?.salesVisible!==true||r.directOnly||r.lookupOnly))return false
  const seen=new Set()
  for (const r of readableRows(d)){
    if(typeof r.key!=='string'||!/^[1-9]\d{0,3}-\d{4}[A-Z]?$/.test(r.key)||seen.has(r.key)||r.key!==r.code+'-'+r.tail||!validContact(r)||!Array.isArray(r.dialog)||!Array.isArray(r.edits)||typeof r.model!=='string'||typeof r.need!=='string'||typeof r.next!=='string')return false
    if(!r.dialog.every(m=>m&&['in','note','out'].includes(m.side)&&typeof m.original==='string'&&typeof m.zh==='string'&&historyMessage(m)))return false
    seen.add(r.key)
  }
  if(d.syncState?.unmatchedKeys&&(!Array.isArray(d.syncState.unmatchedKeys)||d.syncState.unmatchedKeys.some(k=>!seen.has(k))))return false
  const editable=scopeKeys(d)
  if(Array.isArray(d.mobileItems)&&d.mobileItems.some(j=>!editable.has(j?.key)))return false
  // A previously pulled task may leave scope before the Mac sends its refusal.
  if(Array.isArray(d.mobileResults)&&d.mobileResults.some(t=>!editable.has(t?.key)&&(t?.ok!==false||t?.item!==undefined)))return false
  return true
}
async function upload(req,bucket){
  // Dispatch consumes the service bearer; browser sessions always have visitor identity.
  const h=req.headers
  if(h.has('oai-authenticated-user-id')||h.has('oai-authenticated-user-email')||h.has('origin')||h.has('sec-fetch-site')||h.get('x-zcz-format')!==version||h.get('content-type')!=='application/json')return forbidden()
  const owner=h.get('x-zcz-owner')||''
  const operators=h.get('x-zcz-operators')||''
  const desks=h.get('x-zcz-desks')||''
  if(desks&&(!operators||!/^(Henry|Derek|unset)(,(Henry|Derek|unset))?$/.test(desks)||
      desks.split(',').length!==operators.split(',').length||/^(Henry,Henry|Derek,Derek)$/.test(desks)))return forbidden()
  if(operators&&(!/^[0-9a-f]{64}(,[0-9a-f]{64})?$/.test(operators)||operators.split(',').includes(owner)||
     new Set(operators.split(',')).size!==operators.split(',').length))return forbidden()
  if(!/^[0-9a-f]{64}$/.test(owner)||Number(h.get('content-length'))>maxBody)return forbidden()
  const bytes=await req.arrayBuffer()
  if(bytes.byteLength>maxBody)return json({error:'过大'},413)
  const digest=await hash(bytes)
  if(digest!==h.get('x-zcz-digest'))return json({error:'传输不完整'},422)
  let data
  try{data=JSON.parse(new TextDecoder().decode(bytes))}catch{return json({error:'格式有误'},400)}
  if(new URL(req.url).pathname==='/internal/history-media')return storeHistory(bucket,owner,data)
  if(new URL(req.url).pathname==='/internal/media')return mediaDownload(bucket,owner,data)
  if(new URL(req.url).pathname==='/internal/pull')return takeQueue(bucket,owner)
  if(!valid(data)||('mobileItems' in data||'mobileResults' in data)&&
     (!Array.isArray(data.mobileItems)||!Array.isArray(data.mobileResults)||!validJobs(data.mobileItems)))return json({error:'档案校验未通过'},422)
  const old=await bucket.head(file)
  if(old&&old.customMetadata?.owner!==owner)return forbidden()
  if(old?.customMetadata?.queue==='on'&&!data.mobileItems)return json({error:'请使用双向同步版本'},409)
  if(old&&Date.parse(old.customMetadata.generated)>Date.parse(data.generated))return json({error:'保留现有版本，请检查台账'},409)
  // Check before replacing /list, then again inside the queue's conditional write.
  if(data.mobileResults?.length&&!await checkResults(bucket,owner,data))return queueProblem('手机回执待复核')
  const scope=scopeKeys(data)
  const privateReceipts=!!data.mobileResults?.some(t=>!scope.has(t.key))
  if(!handoffReady(old?.customMetadata)||old?.customMetadata?.digest!==digest||(old?.customMetadata?.operators||'')!==operators||(old?.customMetadata?.desks||'')!==desks){
    const saved=await bucket.put(file,bytes,{onlyIf:old?{etagMatches:old.etag}:{etagDoesNotMatch:'*'},httpMetadata:{contentType:'application/json'},customMetadata:{owner,digest,operators,desks,handoffFilter:'1',privateReceipts:privateReceipts?'yes':'no',queue:data.mobileItems?"on":"off",count:String(data.rows.length),generated:data.generated}})
    if(!saved)return json({error:'已更新，请重试'},409)
  }
  const back=await bucket.get(file)
  if(!back||!handoffReady(back.customMetadata)||await hash(await back.arrayBuffer())!==digest||back.customMetadata.owner!==owner||(back.customMetadata.operators||'')!==operators||(back.customMetadata.desks||'')!==desks)return json({error:'未能核对新版本'},503)
  const receipt={ok:true,operators:operators?operators.split(',').length:0,count:data.rows.length,generated:data.generated,digest,entries:data.rows.reduce((n,r)=>n+r.dialog.length,0)}
  if(data.mobileItems)return acceptResults(bucket,owner,data,receipt)
  return json(receipt)
}
const manifest={
 id:'/',name:'ZCZ Motors 客户管理台',short_name:'ZCZ CRM',lang:'zh-CN',
 description:'按国家和车型管理询盘、查看逐句译文，用中文交办回复。',
 start_url:'/',scope:'/',display:'standalone',background_color:'#f4f7f8',theme_color:'#ffffff',
 icons:[{src:'/icon-192.png',sizes:'192x192',type:'image/png',purpose:'any'},
        {src:'/icon-512.png',sizes:'512x512',type:'image/png',purpose:'any'},
        {src:'/icon-512.png',sizes:'512x512',type:'image/png',purpose:'maskable'}]
}
function installedAssets(path){
 if(path==='/manifest.webmanifest')return new Response(JSON.stringify(manifest),
   {headers:{...baseHeaders,'Content-Type':'application/manifest+json; charset=utf-8'}})
 const paths={'/apple-touch-icon.png':180,'/apple-touch-icon-precomposed.png':180,
              '/icon-192.png':192,'/icon-512.png':512,'/favicon.ico':192}
 const size=paths[path]
 if(!size)return null
 return new Response(Uint8Array.from(atob(icons[size]),c=>c.charCodeAt(0)),
   {headers:{...baseHeaders,'Content-Type':'image/png'}})
}
// The hosted site and this server must independently allow the signed-in team member.
// 仅在认证、团队校验后计算个人首页。角色本身无任何授权能力。
function viewer(meta,actor){
 const i=(meta.operators||'').split(',').indexOf(actor)
 const name=i>=0?(meta.desks||'').split(',')[i]:''
 return {viewerOwner:actor===meta.owner?'Frank':['Derek','Henry'].includes(name)?name:'',viewerKey:actor.slice(0,16)}
}
function listHeaders(meta,actor){
 const {viewerOwner,viewerKey}=viewer(meta,actor)
 return {...baseHeaders,'X-Zcz-Revision':meta.digest||'','X-Zcz-Viewer':viewerOwner,'X-Zcz-Viewer-Key':viewerKey}
}
function authorized(meta,who){
 return !!who&&(meta?.owner===who||!!meta?.operators?.split(',').includes(who))
}
export default {
 async fetch(req,env){
   const path=new URL(req.url).pathname,h=req.headers
   try{
     if(['/internal/publish','/internal/pull','/internal/media','/internal/history-media'].includes(path)&&req.method==='POST')return await upload(req,env.BUCKET)
     if(path==='/mobile'||path==='/media'||path==='/history-media'){
       if(!h.get('oai-authenticated-user-id')||!h.get('oai-authenticated-user-email')||!['none','same-origin'].includes(h.get('sec-fetch-site')||'none'))return forbidden()
       const actor=await binding(h.get('oai-authenticated-user-email'))
       if(path==='/history-media')return await readHistory(req,env.BUCKET,actor)
       return path==='/media'?await mediaUpload(req,env.BUCKET,actor):await mobileApi(req,env.BUCKET,actor)
     }
     if(req.method!=='GET')return json({error:'不可直接写入'},405)
     if(path==='/'||path==='/reader')return new Response(path==='/'?WORKBENCH:UI,{headers:{...baseHeaders,'Content-Type':'text/html; charset=utf-8'}})
     if(path!=='/list'&&path!=='/native')return installedAssets(path)||json({},404)
     if(!h.get('oai-authenticated-user-id')||!h.get('oai-authenticated-user-email')||!['none','same-origin'].includes(h.get('sec-fetch-site')||'none'))return forbidden()
     const owner=await binding(h.get('oai-authenticated-user-email'))
     if(path==='/native'){
       const current=await env.BUCKET.head(file)
       if(!current||!authorized(current.customMetadata,owner))return forbidden()
       const page='<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><meta name="zcz-team-entry" content="ready-v1"><title>ZCZ CRM</title></head><body style="margin:14vh 24px;text-align:center;color:#154e46;font:17px system-ui"><h2>团队身份已确认</h2><p>正在打开客户列表…</p><p style="color:#526666;font-size:14px">若未自动打开，请点上方「继续进入」。</p></body></html>'
       // A no-referrer document can cause WebKit's same-origin mode to
       // send a literal null Origin on POST. Keep the strict origin check.
       return new Response(page,{headers:{...baseHeaders,'Referrer-Policy':'same-origin','X-ZCZ-Team-Entry':'ready-v1','Content-Type':'text/html; charset=utf-8'}})
     }
     // Conditional foreground refresh. Revalidate the logged-in owner even for a metadata-only check.
     const prior=h.get('x-zcz-revision')
     if(prior&&/^[0-9a-f]{64}$/.test(prior)){
       const current=await env.BUCKET.head(file)
       if(current&&!authorized(current.customMetadata,owner))return forbidden()
       if(current&&handoffReady(current.customMetadata)&&current.customMetadata.digest===prior)return new Response(null,{status:204,headers:listHeaders(current.customMetadata,owner)})
     }
     const record=await env.BUCKET.get(file)
     if(!record)return json({error:'还在准备首次同步，请稍后刷新。'},503)
     if(!authorized(record.customMetadata,owner)){await record.body.cancel();return forbidden()}
     const meta=record.customMetadata
     if(!handoffReady(meta)){
       await record.body.cancel()
       return new Response(JSON.stringify({handoffFilter:1,rows:[],generated:meta.generated,awaitingHandoff:true}),
          {headers:listHeaders({...meta,digest:''},owner)})
     }
     if(meta.privateReceipts==='yes'){
       const data=await record.json(),visible=scopeKeys(data)
       data.mobileResults=data.mobileResults.filter(r=>visible.has(r.key))
       return new Response(JSON.stringify(data),{headers:listHeaders(meta,owner)})
     }
     return new Response(record.body,{headers:listHeaders(meta,owner)})
   }catch{return json({error:'暂时无法读取私有工作台，请稍后重试。'},503)}
 }
}
