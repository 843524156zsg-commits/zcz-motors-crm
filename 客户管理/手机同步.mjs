// Local-only transport. Never store or log the Sites credential or signed-in identity.
import {readFileSync,statSync,writeFileSync,renameSync} from 'node:fs'
import {homedir} from 'node:os'
import {execFileSync} from 'node:child_process'
import {createHash} from 'node:crypto'
import {fileURLToPath,pathToFileURL} from 'node:url'
import {createInterface} from 'node:readline'
import https from 'node:https'
const here=fileURLToPath(new URL('.',import.meta.url))
const url='https://crm.example.invalid'
const project='appgprj_00000000000000000000000000000000'
const sha=s=>createHash('sha256').update(s).digest('hex')
function abort(t){throw new Error(t)}
async function hidden(){
 if(!process.stdin.isTTY)abort('需要隐式输入')
 execFileSync('/bin/stty',['-echo'],{stdio:['inherit','ignore','ignore']})
 const stream=createInterface({input:process.stdin,terminal:false})
 try{
  console.log('READY ZCZ PRIVATE')
  for await(const line of stream)return JSON.parse(line)
 }finally{
  stream.close()
  execFileSync('/bin/stty',['echo'],{stdio:['inherit','ignore','ignore']})
 }
}
const client=/^[1-9]\d{0,3}-\d{4}[A-Z]?$/
const uuid=/^[a-f0-9]{8}-(?:[a-f0-9]{4}-){3}[a-f0-9]{12}$/i
const job=/^aq_[0-9a-f]{20}$/
const jobStates=new Set(['queued','claimed','needs_info','uncertain','cancelled','answered','sent','delivered','read'])
const ops=new Set(['assistant','cancel','save','transcript','phone'])
const jobFields=['id','key','mode','state','created','updated','reviewOnce','text','answer','foreign','firstAdModel','firstAdVerified','mediaIds']

function local(run,args,stdin){
 // 业务数据只走管道。不得把请求、号码或认证信息放进命令行或错误日志。
 try{
  return JSON.parse(run('/usr/bin/python3',['-B',...args],{cwd:here,maxBuffer:32*1024*1024,
   input:stdin===undefined?undefined:JSON.stringify(stdin),stdio:['pipe','pipe','pipe']}))
 }catch{abort('本机同步尚未确认，待办保留至下次重试')}
}

function assistantItem(t,key){
 if(typeof t?.id!=='string'||!job.test(t.id)||typeof t.key!=='string'||!client.test(t.key)||t.key!==key||
   !['ask','draft','reply'].includes(t.mode)||!jobStates.has(t.state))abort('本机交办回执不符')
 return Object.fromEntries(jobFields.filter(k=>Object.hasOwn(t,k)).map(k=>[k,t[k]]))
}

function pendingItems(pull){
 if(pull?.ok!==true||!Array.isArray(pull.items))abort('未获得站点待办')
 const ids=new Set()
 return pull.items.map(item=>{
  const {id,op,body}=item??{}
  if(typeof id!=='string'||!uuid.test(id)||ids.has(id.toLowerCase())||!ops.has(op)||
     typeof body?.key!=='string'||!client.test(body.key))abort('站点待办格式异常')
  ids.add(id.toLowerCase())
  const media=body.mediaIds
  if(media!==undefined&&(op!=='assistant'||body.mode!=='reply'||!Array.isArray(media)||
     !media.length||media.length>6||new Set(media).size!==media.length||
     media.some(v=>typeof v!=='string'||!uuid.test(v)||v!==v.toLowerCase())))abort('站点附件信息异常')
  return {id,op,body}
 })
}
function processPending(run,items){
 if(!items.length)return []
 const {results}=local(run,['mobile_actions.py'],{items})
 if(!Array.isArray(results)||results.length!==items.length)abort('本机操作回执不齐')
 return results.map((r,i)=>{
  const {id,body,op}=items[i]
  if(!r||r.id!==id||r.key!==body.key||typeof r.ok!=='boolean')abort('本机操作回执不符')
  const ack={id,ok:r.ok,key:r.key}
  if(!r.ok){
   // 验证失败要告知本人。尚未确定是否提交的任务仍留在站点，以相同 UUID 重试。
   if(typeof r.error!=='string'||!r.error||r.error.includes('本机暂时无法确认'))abort('本机同步尚未确认，待办保留至下次重试')
   ack.error=r.error
  }else if(op==='assistant'||op==='cancel'){
   ack.item=assistantItem(r.item,r.key)
   if(op==='assistant'?ack.item.mode!==body.mode||!sameMedia(ack.item,body):ack.item.id!==body.id||ack.item.state!=='cancelled')abort('本机交办回执不符')
  }
  return ack
 })
}

// 与本机 CRM 采用相同的档案和逐句来源。只读合并，预检和发布都不写入单客库。
const readSnapshot=[
 'import crm, first_ad, mobile_actions, json',
 'd = crm.snapshot()',
 'import sync_state, handoff',
 'd["rows"] = mobile_actions._rows(d)',
 'd = handoff.workspace(d,lookup=handoff.lookup_enabled())',
 'd["syncState"] = sync_state.describe(d["rows"],visible_only=True)',
 'ads = first_ad.reviewed_ads()',
 'for row in d["rows"]+d.get("directRows",[]): row.update(first_ad.fields(row["key"], ads))',
 'crm.without_numbers({"rows":d.get("directRows",[])})',
 'print(json.dumps(crm.without_numbers(d),ensure_ascii=False))'
].join('\n')
function scrub(k,v,localNumbers){
 if(k==='phone')return ''
 if(typeof v!=='string'||(k==='id'&&(uuid.test(v)||job.test(v)||/^[0-9a-f]{64}$/.test(v)))||(k==='key'&&client.test(v)))return v
 return v.replace(/\/Users\/[^/\n]+\/Documents\/ChatGPT\/出口\//g,'')
  .replace(/[+＋][\p{Zs}()\-.\u200b-\u200f]*(?:\p{Nd}[\p{Zs}()\-.\u200b-\u200f]*){6,14}\p{Nd}|(?<![\p{Nd}a-zA-Z])(?:992|976|93|966|971|7|92)(?:[\p{Zs}()\-.\u200b-\u200f]*\p{Nd}){8,11}(?!\p{Nd})|(?<![\p{Nd}a-zA-Z])\p{Nd}{8,15}(?![\p{Nd}a-zA-Z])/gu,
   m=>'…'+m.replace(/[^\p{Nd}]/gu,'').slice(-4))
  .replace(/(?<!\d)\d(?:[\p{Zs}()\-.\u200b-\u200f]*\d){5,14}(?!\d)/gu,m=>{
    const digits=m.replace(/\D/g,'')
    return localNumbers.has(digits)?'…'+digits.slice(-4):m
  })
}
function snapshot(run,mobileResults){
 const d=local(run,['-c',readSnapshot])
 const extra=local(run,['mobile_actions.py','export'])
 if(d?.handoffFilter!==1||!Array.isArray(d.rows)||d.rows.some(r=>r.salesVisible!==true)||!Array.isArray(extra?.rows)||!Array.isArray(extra?.items)
    ||extra.rows.length<d.rows.length)abort('当前档案缺失')
 const index=new Map(extra.rows.map(r=>[r.key,r])),seen=new Set(),phones=new Set(),localNumbers=new Set()
 for(const r of [...d.rows,...(d.directRows||[])]){
  if(!r.salesVisible&&(!r.directOnly||r.salesVisible!==false))abort('当前档案手动入口不符')
  const m=index.get(r.key)
  if(!client.test(r.key)||seen.has(r.key)||!Array.isArray(r.dialog)||!m||r.ver!==m.ver||
    !Number.isSafeInteger(m.ver)||m.ver<0||!['open','once','blocked'].includes(m.replyAccess)||
    !/^[a-f0-9]{18}$/.test(m.revision)||r.mobileRevision!==m.revision)abort('当前档案发生变动，待下次重新同步')
  seen.add(r.key)
  const [code,tail]=r.key.split('-')
  if(typeof m.waLinked!=='boolean'||typeof m.phone!=='string'||(m.waLinked?
    (!/^\+[1-9]\d{6,14}$/.test(m.phone)||!m.phone.startsWith('+'+code)||!m.phone.endsWith(tail.slice(0,4))||phones.has(m.phone)):
    m.phone!==''))abort('当前档案的号码关联需核对')
  if(m.waLinked){
   phones.add(m.phone)
   localNumbers.add(m.phone.slice(code.length+1))
  }
  for(const field of ['acts','stamp','revision','mobileRevision','waLinked','phone'])delete r[field]
 }
 const safeJobs=extra.items.map(t=>assistantItem(t,t?.key))
 const active=new Set([...d.rows,...(d.directRows||[])].filter(r=>!r.lookupOnly).map(r=>r.key))
 d.mobileItems=safeJobs.filter(t=>active.has(t.key))
 const jobs=new Map(d.mobileItems.map(t=>[t.id,t]))
 if(jobs.size!==d.mobileItems.length)abort('本机交办回执重复')
 d.mobileResults=mobileResults.map(r=>{
  if(!active.has(r.key)&&(r.item||seen.has(r.key)))return {id:r.id,key:r.key,ok:false,error:'客户未进入销售工作台。'}
  if(!r.item)return r
  const item=jobs.get(r.item.id)
  if(!item||item.key!==r.key||item.mode!==r.item.mode||!sameMedia(item,r.item)||
    (r.item.state==='cancelled'&&item.state!=='cancelled'))abort('本机交办回执与最新任务不符')
  // 交办后到快照生成期间可能已被认领或办结，统一回传本次导出的进度。
  return {...r,item}
 })
 // 仅在清理所有摘要、历史、手记、任务和回执后，恢复本人可见的已核实号码栏。
 const payload=JSON.parse(JSON.stringify(d,function(k,v){
  return Array.isArray(this)&&typeof v==='string'&&uuid.test(v)?v:scrub(k,v,localNumbers)
 }))
 for(const r of [...payload.rows,...(payload.directRows||[])]){
  const {ver,revision,replyAccess,phone,waLinked}=index.get(r.key)
  Object.assign(r,{ver,revision,replyAccess:r.lookupOnly?'blocked':replyAccess,phone,waLinked})
 }
 return payload
}

const sameMedia=(a,b)=>JSON.stringify(a.mediaIds??[])===JSON.stringify(b.mediaIds??[])
const unit=256*1024
function receiveBinary(req,res,payload,resolve,reject){
 const fail=()=>reject(new Error('站点附件校验未通过'))
 const buffers=[]
 let bytes=0
 res.on('error',fail);res.on('aborted',fail)
 res.on('data',b=>{
  bytes+=b.length
  if(bytes>unit||!Buffer.isBuffer(b)){fail();req.destroy();return}
  buffers.push(b)
 })
 res.on('end',()=>{
  const h=res.headers,raw=Buffer.concat(buffers)
  const kind=h['x-zcz-kind'],mime=h['x-zcz-mime'],size=Number(h['x-zcz-size']),total=Number(h['x-zcz-total']),part=payload.part
  const cap=kind==='image'&&['image/jpeg','image/png','image/webp'].includes(mime)?10:
   kind==='video'&&['video/mp4','video/quicktime'].includes(mime)?32:0
  if(h['content-type']!=='application/octet-stream'||h['x-zcz-part']!==String(part)||!Number.isSafeInteger(size)||
     size<1||size>cap*1048576||Math.ceil(size/unit)!==total||part>=total||
     bytes!==Math.min(unit,size-part*unit)||h['x-zcz-digest']!==sha(raw))return fail()
  resolve({params:{uploadId:payload.mediaId,kind,mime,size,part,total},data:raw.toString('base64')})
 })
}
function requireCurrent(current){
 if(!current())abort('没有验证查看权限')
}
async function downloadMedia(items,request,ownerHash,token,run,current){
 for(const t of items){
  const b=t?.body,ids=b?.mediaIds
  if(ids===undefined)continue
  let sum=0
  for(const mediaId of ids){
   const partAt=async part=>{
    requireCurrent(current)
    const {receipt}=await post(request,'media',ownerHash,token,{id:t.id,mediaId,part})
    receipt.params.key=b.key
    return receipt
   }
   const first=await partAt(0),m=first.params
   sum+=m.size
   if(sum>48*1048576||(m.kind==='video'&&ids.length!==1))abort('站点附件大小或组合错误')
   for(let start=0;start<m.total;){
    const batch=start===0?[first]:await Promise.all(Array.from({length:Math.min(4,m.total-start)},(_,n)=>partAt(start+n)))
    requireCurrent(current)
    if(batch.some(({params:p})=>p.kind!==m.kind||p.mime!==m.mime||p.size!==m.size||p.total!==m.total))abort('站点附件发生变化')
    const ack=local(run,['reply_media.py','receive'],{batch})
    if(ack?.ok!==true||!Array.isArray(ack.parts)||ack.parts.length!==batch.length||
     ack.parts.some((r,n)=>r?.ok!==true||r.mediaId!==mediaId||r.part!==start+n||r.total!==m.total))abort('本机附件回执不符')
    start+=batch.length
   }
  }
 }
}
async function post(request,route,ownerHash,token,payload,operators=[]){
 // 分工与实际授权分开。仅按已核准成员的身份排序传输岗位。
 const deskMap=operators.length?JSON.parse(readFileSync(new URL('./资料/销售首页.json',import.meta.url),'utf8')):{}
 const desks=operators.map(id=>deskMap[id]||'unset').join(',')
 const body=Buffer.from(JSON.stringify(payload)),digest=sha(body)
 let deadline
 const receipt=await new Promise((resolve,reject)=>{
  const req=request(url+'/internal/'+route,{method:'POST',headers:{
   'Content-Type':'application/json','Content-Length':String(body.length),
   'X-Zcz-Owner':ownerHash,...(operators.length?{'X-Zcz-Operators':operators.join(','),'X-Zcz-Desks':desks}:{}),
   'X-Zcz-Digest':digest,'X-Zcz-Format':'zcz-view-1',
   'OAI-Sites-Authorization':'Bearer '+token
  }},res=>{
   if(res.statusCode!==200){
    reject(new Error((route==='pull'||route==='media'?'站点读取':'站点写入')+'未确认 HTTP '+res.statusCode))
    res.on('error',()=>{})
    req.destroy()
    return
   }
   if(route==='media')return receiveBinary(req,res,payload,resolve,reject)
   // 待办可能包含多条对话，不能沿用仅 4 KB 的发布回执缓冲。
   let s='',size=0
   res.setEncoding('utf8')
   res.on('error',()=>reject(new Error('未获得站点回执')))
   res.on('aborted',()=>reject(new Error('未获得站点回执')))
   res.on('data',part=>{
    size+=Buffer.byteLength(part)
    if(size>(route==='pull'?16*1024*1024:65536)){reject(new Error('站点回执过大'));req.destroy();return}
    s+=part
   })
   res.on('end',()=>{
     try{resolve(JSON.parse(s))}catch{reject(new Error('未获得站点回执'))}
   })
  })
  // 除了空闲超时，持续少量传输也必须有结束时间。
  const timeout=()=>{reject(new Error('同步超时'));req.destroy()}
  deadline=setTimeout(timeout,25000)
  req.setTimeout(25000,timeout)
  req.on('error',e=>reject(new Error('连接失败 '+(/^[A-Z_]+$/.test(e.code)?e.code:'请重试'))))
  req.end(body)
 }).finally(()=>clearTimeout(deadline))
 return {receipt,digest}
}

// 历史附件按客户、文件摘要隔离。只记本轮已核实的上传，不缓存对话或二进制数据。
const uploaded=new Set()
async function uploadHistory(payload,request,ownerHash,token,run,current){
 let missing=0
 const failed=new Set()
 for(const r of [...payload.rows,...(payload.directRows||[])])for(const msg of r.dialog){
  if(!msg.media?.length)continue
  const ready=[]
  for(const m of msg.media){
   const cache=[ownerHash,r.key,m.id,m.mime,m.size,m.kind].join('/')
   try{
    if(failed.has(cache)||!r.waLinked||!/^[a-f0-9]{64}$/.test(m.id)||
       !Number.isSafeInteger(m.size)||m.size<1||m.size>32*1024*1024)abort('本机原件待核')
    if(!uploaded.has(cache)){
     const hash=createHash('sha256'),pieces=[],total=Math.ceil(m.size/unit)
     for(let part=0;part<total;part++){
      const q={key:r.key,id:m.id,part},b=local(run,['history_media.py','part'],q)
      if(b?.key!==r.key||b.id!==m.id||b.kind!==m.kind||b.mime!==m.mime||b.size!==m.size||
         b.total!==total||b.part!==part||typeof b.data!=='string')abort('本机原件与客户不符')
      const bytes=Buffer.from(b.data,'base64')
      if(bytes.length!==Math.min(unit,m.size-part*unit)||bytes.toString('base64')!==b.data)abort('本机附件不完整')
      hash.update(bytes)
      pieces.push({...q,kind:m.kind,mime:m.mime,size:m.size,total,data:b.data})
     }
     if(hash.digest('hex')!==m.id)abort('本机原件摘要不符')
     for(let i=0;i<pieces.length;i+=4)await Promise.all(pieces.slice(i,i+4).map(async b=>{
      requireCurrent(current)
      const {receipt}=await post(request,'history-media',ownerHash,token,b)
      if(receipt?.ok!==true||receipt.id!==m.id||receipt.part!==b.part)abort('站点附件回执不符')
     }))
     requireCurrent(current)
     uploaded.add(cache)
    }
    ready.push(m)
   }catch(e){
    requireCurrent(current)
    if(/HTTP (401|403|429)|没有验证/.test(e.message))throw e
    failed.add(cache)
    missing++
    msg.mediaMissing=m.kind
   }
  }
  if(ready.length)msg.media=ready
  else delete msg.media
 }
 return missing
}
export async function synchronize(auth,{dry=false,onlyChanges=false,run=execFileSync,request=https.request,api=null,current=()=>true}={}){
 const {site,live,owner,access,token,members=[]}=auth||{}
 if(!Array.isArray(members)||members.length>2||members.some(v=>typeof v!=='string'||!/^\S+@\S+$/.test(v)))abort('没有验证访问权限')
 const operators=[...new Set(members.map(v=>sha('zcz-view-1/'+v.toLowerCase().trim())))].sort()
 if(site!==project||live!==url||access!==(operators.length?'owner-and-operators':'owner-only')||typeof owner!=='string'||!owner.trim()
    ||typeof token!=='string'||!token.trim()||/[\r\n]/.test(token))abort('没有验证本人私有访问权限')
 const ownerHash=sha('zcz-view-1/'+owner.trim().toLowerCase())
 if(operators.length!==members.length||operators.includes(ownerHash))abort('没有验证查看权限')
 requireCurrent(current)
 const items=dry?[]:pendingItems((await post(request,'pull',ownerHash,token,{})).receipt)
 requireCurrent(current)
 if(!dry&&onlyChanges&&!items.length)return {ok:true,unchanged:true}
 if(items.length)await downloadMedia(items,request,ownerHash,token,run,current)
 requireCurrent(current)
 const results=processPending(run,items)
 requireCurrent(current)
 const payload=snapshot(run,results)
 const count=payload.rows.length,entries=payload.rows.reduce((c,r)=>c+r.dialog.length,0)
 if(dry)return {dry:true,count,entries}
 if(api&&payload.syncState){
  const {checkedAt,lastEventAt,testAt,testMs}=api
  if(![checkedAt,lastEventAt,testAt,testMs].every(Number.isSafeInteger))abort('本机接口状态无效')
  payload.syncState.api={checkedAt,lastEventAt,testAt,testMs}
 }
 const mediaPending=await uploadHistory(payload,request,ownerHash,token,run,current)
 requireCurrent(current)
 const {receipt,digest}=await post(request,'publish',ownerHash,token,payload,operators)
 requireCurrent(current)
 if((receipt?.operators||0)!==operators.length||receipt?.ok!==true||receipt.digest!==digest||receipt.count!==count||receipt.entries!==entries||
   receipt.generated!==payload.generated||receipt.accepted!==results.length)abort('回读与本地档案不一致')
 return {ok:true,count,entries,...(payload.syncState?.api?{api:payload.syncState.api}:{}),generated:receipt.generated,accepted:receipt.accepted,...(mediaPending?{mediaPending}:{}),...(payload.syncState?.checked?{checked:payload.syncState.checked}:{})}
}
// A short-lived, foreground bridge. Never persist access credentials, conversations, or files here.
const holder=here+'.同步运行号', progress=here+'.同步回执.json'
function inbox(){
 try {
  if(readFileSync(here+'.正式收件','utf8').trim()===here.slice(0,-1))
    return homedir()+'/Library/Application Support/ZCZ Example/WhatsApp Receiver/'
 } catch {}
 return here
}
export function progressReceipt(last,ok){
 const state={last,poll:new Date().toISOString(),ok}
 writeFileSync(progress,JSON.stringify(state),{mode:0o600})
 const dir=inbox()
 if(dir===here)return
 // The background receiver gets only a timestamp, never a credential or CRM payload.
 try{
  const path=dir+'.同步回执.json',tmp=path+'.'+process.pid
  writeFileSync(tmp,JSON.stringify({ok,last:{ok:last?.ok===true,published:last?.published}}),{mode:0o600,flag:'wx'})
  renameSync(tmp,path)
 }catch{}
}
export function signature(){
 const target=inbox()
 const day=new Date().toISOString().slice(0,10).replaceAll('-','')
 return ['本机记录.sqlite3','本机记录.sqlite3-wal','私有推送/收件.sqlite3','私有推送/收件.sqlite3-wal',
 '资料/会话补录.json','资料/手机团队授权.json','资料/全号检索启用','私有附件/历史媒体.sqlite3','私有附件/历史媒体.sqlite3-wal',...['同步日志','日志'].map(x=>'../WhatsApp翻译/三国值班/'+x+'/'+day)]
 .map(p=>{try{const s=statSync((p.startsWith('私有推送/')?target:here)+p);return s.mtimeMs+'-'+s.size}catch{return ''}}).join('|')
}
async function watch(auth){
 const expires=Date.now()+355000,id=String(process.pid)
 const original=readFileSync(here+'资料/手机团队授权.json','utf8')
 const stillCurrent=()=>readFileSync(holder,'utf8')===id&&readFileSync(here+'资料/手机团队授权.json','utf8')===original
 writeFileSync(holder,id,{mode:0o600})
 let since='',last,attempts=0
 while(Date.now()<expires&&stillCurrent()){
  const mark=signature()
  try{
   const r=await synchronize(auth,{onlyChanges:mark===since,current:stillCurrent})
   if(!stillCurrent())break
   if(!r.unchanged){
    last={...r,published:new Date().toISOString()}
    if(!since)console.log(JSON.stringify(last))
   }
   since=mark
   progressReceipt(last,true)
   attempts=0
  }catch(error){
   if(!stillCurrent())break
   progressReceipt(last,false)
   if(!since||/HTTP (401|403|429)/.test(error.message)||++attempts>=3)throw error
  }
  for(let n=0;n<8&&Date.now()<expires&&stillCurrent();n++){
   await new Promise(done=>setTimeout(done,1000))
   if(!attempts&&signature()!==since)break
  }
 }
}
async function main(){
 const auth=await hidden()
 if(!process.argv.includes('--dry')){
  const {start,share}=await import('./实时桥.mjs')
  if(process.argv.includes('--continuous'))return console.log(JSON.stringify(await start(auth)))
  const last=await share(auth,process.argv.includes('--fast'))
  if(last)return console.log(JSON.stringify(last))
 }
 if(process.argv.includes('--fast')&&!process.argv.includes('--dry'))return watch(auth)
 const result=await synchronize(auth,{dry:process.argv.includes('--dry')})
 if(result.dry)console.log('仅预检',result.count,result.entries)
 else console.log(JSON.stringify(result))
}
if(process.argv[1]&&pathToFileURL(process.argv[1]).href===import.meta.url)
 main().then(()=>process.exit(0)).catch(e=>{console.error(/^(站点|未获得|回读|连接|没有验证|当前档案|同步超时|本机)/.test(e.message)?e.message:'未完成本次同步');process.exit(1)})
