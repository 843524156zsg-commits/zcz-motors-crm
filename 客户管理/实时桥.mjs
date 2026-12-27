// Session-only transport. No schedule, no credentials in argv, environment, logs or files.
import {status,changed} from './接口状态.mjs'
import {fork} from 'node:child_process'
import {fileURLToPath} from 'node:url'
import {readFileSync,writeFileSync,renameSync} from 'node:fs'
import {createHash,randomUUID} from 'node:crypto'
const dir=fileURLToPath(new URL('.',import.meta.url)), saved=dir+'.实时桥回执.json'
const ownerFile=dir+'.同步运行号'
const wake=dir+'.实时刷新'
const schema=3
function trigger(){
 try{return readFileSync(wake,'utf8').slice(0,36)}catch{return ''}
}
const wait=ms=>new Promise(resolve=>setTimeout(resolve,ms))
const sha=s=>createHash('sha256').update(s).digest('hex')
export function identity(auth){
 const group=auth.members.map(a=>a.trim().toLowerCase()).sort()
 return sha(JSON.stringify([auth.site,auth.live,auth.owner.trim().toLowerCase(),group,auth.access]))
}
function roles(){return ['手机团队授权.json','销售首页.json'].map(n=>readFileSync(dir+'资料/'+n,'utf8')).join('\n')}
function isLive(id){
 if(!Number.isSafeInteger(id)||id<2)return false
 try{process.kill(id,0);return true}catch{return false}
}
function session(auth){
 try{
  const s=JSON.parse(readFileSync(saved,'utf8'))
  if(s.schema===schema&&s.audience===identity(auth)&&s.roles===sha(roles())&&
    isLive(s.pid)&&readFileSync(ownerFile,'utf8')===String(s.pid))return s
 }catch{}
 return null
}
export function existing(auth){
 const s=session(auth),age=Date.now()-s?.beat
 return s?.ok&&s.last?.ok&&age>=0&&age<30000?s.last:null
}
// A legacy manual refresh must never race a newer inbound publication, even during retry.
export async function share(auth,fast){
 const s=session(auth)
 if(!s)return null
 if(fast&&existing(auth))return s.last
 const id=randomUUID(),tmp=wake+'.'+id
 writeFileSync(tmp,id,{mode:0o600,flag:'wx'})
 renameSync(tmp,wake)
 for(let n=0;n<180;n++){
  await wait(250)
  const e=session(auth)
  if(!e||e.pid!==s.pid)break
  if(e.ok&&e.last?.ok&&e.completed>=(s.started||0)+1&&e.trigger!==s.trigger&&
    (e.trigger===id||e.trigger===trigger()))return e.last
 }
 throw Error('未获得实时同步回执')
}
export function inputs(auth){
 const allowed=JSON.parse(readFileSync(dir+'资料/手机团队授权.json','utf8'))
 if(!auth||!Array.isArray(auth.members)||auth.members.length!==2||auth.members.some(m=>typeof m!=='string')||
    new Set(auth.members.map(m=>m.toLowerCase().trim())).size!==2||
    !Array.isArray(allowed)||allowed.length!==2||!auth.members.every(m=>allowed.includes(m.toLowerCase().trim())))throw Error('没有验证查看权限')
}
export async function observe({current,signature,sync,progress,sleep=wait}){
 let mark=null,last,errors=0,mediaFailures=0,retryIn=0
 while(current()){
  const before=signature()
  try{
   const light=before===mark&&!(mediaFailures&&retryIn===0)
   const r=await sync(light)
   if(!current())return
   if(r?.ok!==true||(r.unchanged&&(!last||!light)))throw Error('未获得回读')
   if(!r.unchanged){
    last={...r,published:new Date().toISOString()}
    // 即使对话没有变化，历史附件仍会补传。一直失败时降低频率，期间照常接收新消息。
    mediaFailures=r.mediaPending>0?Math.min(4,mediaFailures+1):0
    retryIn=mediaFailures?2**(mediaFailures-1)-1:0
   }else if(retryIn)retryIn--
   progress(last,true)
   errors=0
   mark=before
  }catch(e){
   if(!current())return
   progress(last,false)
   if(/HTTP (401|403|429)|没有验证|查看权限/.test(e.message))return
   mark=null
   errors++
  }
  // An inbound commit wakes the next round even between mobile requests.
  const steps=errors?Math.min(120,4*2**Math.min(errors,5)):16
  for(let n=0;n<steps&&current();n++){
   await sleep(250)
   if(!errors&&signature()!==mark)break
  }
 }
}
export async function start(auth){
 inputs(auth)
 const last=existing(auth)
 if(last)return last
 return new Promise((resolve,reject)=>{
  const env={PATH:'/usr/bin:/bin:/usr/sbin:/sbin'}
  for(const k of ['HOME','USER','TMPDIR','LANG','LOGNAME'])if(process.env[k])env[k]=process.env[k]
  const child=fork(fileURLToPath(import.meta.url),['--session'],{cwd:dir,execArgv:[],env,detached:true,stdio:['ignore','ignore','ignore','ipc']})
  let done=false
  const finish=r=>{
   if(done)return
   done=true
   clearTimeout(timer)
   if(child.connected)child.disconnect()
   child.unref()
   if(r?.ok)resolve(r)
   else reject(new Error('未获得实时同步回执'))
  }
  const timer=setTimeout(()=>finish(null),50000)
  child.once('message',finish)
  child.once('error',()=>finish(null))
  child.once('exit',()=>finish(null))
  child.send(auth)
 })
}
async function attach(auth){
 inputs(auth)
 const {synchronize,progressReceipt,signature}=await import('./手机同步.mjs')
 const original=roles(),pid=process.pid,audience=identity(auth),began=Date.now()
 const current=()=>readFileSync(ownerFile,'utf8')===String(pid)&&roles()===original
 writeFileSync(ownerFile,String(pid),{mode:0o600})
 let initial=true,turns=0,updates=0,started=0,completed=0,seen='',timing={}
 try{const old=JSON.parse(readFileSync(saved,'utf8'));if(old.audience===audience)timing=timings({},old.timing)}catch{}
 function progress(last,ok){
  if(!current())return
  if(ok&&last?.published!==progress.last){
   updates++
   timing=timings(last,timing,Math.floor(began/1000))
  }
  progress.last=last?.published
  progressReceipt(last,ok)
  const record={schema,ok,last,beat:Date.now(),pid,audience,began,roles:sha(original),turns:++turns,updates,
    started,completed,trigger:seen,timing}
  const tmp=saved+'.'+pid
  writeFileSync(tmp,JSON.stringify(record),{mode:0o600})
  renameSync(tmp,saved)
  if(initial&&process.connected){initial=false;process.send(ok?last:{ok:false})}
 }
 let previous=null
 await observe({current,signature:()=>signature()+'|'+trigger(),sync:async onlyChanges=>{
  const tag=trigger()
  started++
  const api=await status()
  if(!current())throw new Error('同步已移交')
  const r=await synchronize(auth,{api,onlyChanges:onlyChanges&&tag===seen&&!changed(previous,api),current})
  if(r.ok&&!r.unchanged){previous=api;seen=tag;completed=started}
  return r
 },progress})
}
// Preserve the first confirmed upload per timestamp, never reset it on later idle checks.
export function timings(last,prior={},since=0){
 const out={}
 for(const key of ['testAt','lastEventAt']){
  const old=prior?.[key],at=last?.api?.[key],ms=Date.parse(last?.published)
  if(Number.isSafeInteger(old?.at)&&old.at>0&&Number.isSafeInteger(old?.ack)&&old.ack>=old.at*1000)
   out[key]={at:old.at,ack:old.ack}
  if(Number.isSafeInteger(at)&&at>=since&&at>(out[key]?.at||0)&&ms>=at*1000)out[key]={at,ack:ms}
 }
 return out
}
if(process.argv[1]===fileURLToPath(import.meta.url)&&process.argv[2]==='--session'&&process.send){
 process.umask(0o077)
 process.once('message',auth=>attach(auth).then(()=>process.exit(0),()=>process.exit(1)))
}
