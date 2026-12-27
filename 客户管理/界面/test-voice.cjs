// 仅模拟本机 WK 回调和 HTTP 回执。无麦克风、网络或客户资料。
'use strict'
const assert=require('node:assert/strict')
const fs=require('node:fs'),path=require('node:path'),vm=require('node:vm')
const src=['whatsapp.js','assistant.js'].map(n=>fs.readFileSync(path.join(__dirname,n),'utf8')).join('\n')
const key='976-0001B'
const settle=()=>new Promise(resolve=>setImmediate(resolve))
function fixture(){
 const nodes=new Map(),events={},posts=[],requests=[],uploads=[]
 const el=name=>{
  if(!nodes.has(name))nodes.set(name,{id:name.slice(1),dataset:{},querySelector:el,querySelectorAll:()=>[],
   textContent:'',value:'',classList:{toggle(){}},append(){},addEventListener(){}})
  return nodes.get(name)
 }
 const listen=(type,handler)=>(events[type]??=[]).push(handler)
 const emit=(name,ev)=>{for(const cb of events[name]||[])cb(ev)}
 const r={key,phone:'+97600000001',waLinked:true,code:'976',tail:'0001B',ver:4,revision:'a'.repeat(18),replyAccess:'once',dialog:[]}
 el('#aqPane').dataset={mode:'reply',client:key}
 const window={addEventListener:listen,location:{origin:'http://127.0.0.1:28761',pathname:'/'},
  webkit:{messageHandlers:{zczVoice:{postMessage:event=>posts.push(event)}}}}
 window.top=window
 const env=vm.createContext({window,$:el,document:{hidden:false,hasFocus:()=>true,createElement:()=>({}),addEventListener:listen},
  MutationObserver:class{observe(){} disconnect(){}},OFFLINE:null,tab:'assistant',selected:key,r,rowNow:()=>r,all:[r],
  D:{viewerOwner:'test'},ed:{open:false},loading:false,isPhone:()=>false,E:String,ic:()=>'',toast(){},
  AbortSignal,crypto,URLSearchParams,setTimeout:()=>0,clearTimeout(){},emit,
  fetch:async(url,opt)=>{
    if(url.startsWith('/media?')){
      const args=Object.fromEntries(new URLSearchParams(url.split('?')[1]))
      uploads.push(args)
      if(env.cancelUpload)emit('blur')
      return Response.json({ok:true,mediaId:args.uploadId,part:+args.part,total:+args.total})
    }
    assert.equal(url,'/assistant')
    const body=JSON.parse(opt.body)
    requests.push(body)
    return Response.json({ok:true,item:{...body,id:'aq_'+'2'.repeat(20),state:'queued'},nonce:body.nonce})
  }})
 const run=code=>vm.runInContext(code,env)
 run(src)
 run("loadAssistant=()=>{};assistantRepaint=()=>{};aqSwitch=()=>{};aqState.loaded=true;aqDraft(r,'reply');assistantButtons()")
 const action=aq=>run('assistantAction('+JSON.stringify({aq})+')')
 const event=(phase,text='',more={})=>window.zczVoiceEvent({...posts[0],phase,text,...more})
 return {el,env,run,posts,event,action,emit,requests,uploads}
}
async function main(){
 for(const type of ['none','image/png','video/mp4']){
  const f=fixture(),{el,run,action,event,posts,requests,uploads}=f
  if(type!=='none'){
   const input=el('#aqMedia')
   input.closest=()=>null
   f.emit('click',{target:input})
   assert.equal(run('aqState.writing.size'),1)
   f.emit('cancel',{target:input})
   assert.equal(run('aqState.writing.size'),0)
   f.emit('click',{target:input})
   windowCleanup(f)
   f.emit('click',{target:input})
   input.files=[new Blob(['x'],{type})]
   f.emit('change',{target:input})
   assert.equal(run('aqState.writing.size'),0)
   assert.equal(el('#aqMediaBox').outerHTML,undefined)
  }
  await action('speak')
  assert.equal(run('aqState.writing.size'),1)
  assert.equal(posts.length,1)
  assert.equal(posts[0].action,'start')
  assert.equal(event('listening'),true)
  if(type!=='none')assert.match(el('[data-aq="endVoice"]').textContent,/含 1 (张照片|条视频)/)
  event('preview','报价 500 美元')
  assert.equal(el('#aqText').value,'')
  assert.equal(requests.length,0)
  assert.equal(event('result','无需提交'),false)
  assert.equal(event('result','其他客户',{key:'976-0001'}),false)
  await action('endVoice')
  await action('endVoice')
  assert.equal(posts.filter(p=>p.action==='stop').length,1)
  assert.equal(event('result','运费 500 美元。'),true)
  assert.equal(event('result','运费 500 美元。'),false)
  await settle()
  assert.equal(run('aqState.writing.size'),0)
  assert.equal(requests.length,1)
  assert.equal(requests[0].key,key)
  assert.equal(requests[0].text,'运费 500 美元。')
  assert.equal(requests[0].reviewOnce,true)
  assert.equal(requests[0].mode,'reply')
  assert.equal(uploads.length,type==='none'?0:1)
  assert.equal(requests[0].mediaIds?.[0],uploads[0]?.uploadId)
  assert.equal(el('#aqFeedback').className,'success')
 }
 for(const fail of [
    "emit('blur')","emit('pagehide')","emit('beforeunload')","document.hidden=true","ed.open=true","loading=true",
    "r.ver++","r.phone='+97600010001'","selected='976-0001'","r.dialog.push({original:'new'})","r.waLinked=false","r.replyAccess='blocked'",
    "aqState.drafts.clear()","$('#aqText').value='新草稿'","aqDraft(r,'reply').media=[{file:{type:'image/png'}}]",
    "D.viewerOwner='changed'","live.error=true","aqState.items=[{key:r.key,mode:'reply',state:'queued'}]",
    "window.top={}","window.location.pathname='/list'","window.location.origin='https://elsewhere.invalid'",
    "aqCancelVoice()","$('#aqPane').dataset.mode='draft'"]){
  const f=fixture()
  await f.action('speak')
  f.event('listening')
  await f.action('endVoice')
  f.run(fail)
  assert.equal(f.event('result','测试'),false,fail)
  await settle()
  assert.equal(f.requests.length,0,fail)
 }
 for(const [phase,text] of [['error','麦克风未获允许'],['result',''],['result','。'],['result','请群发'],['result','字'.repeat(2401)]]){
  const f=fixture()
  await f.action('speak')
  f.event('listening')
  await f.action('endVoice')
  f.event(phase,text)
  await settle()
  assert.equal(f.requests.length,0)
  assert.equal(f.run('aqVoice'),null)
 }
 for(const fail of ["$('#aqText').value='已有文字'","r.waLinked=false","r.phone='+97600000002'","window.top={}","window.webkit=null","OFFLINE=true","r.category='stop'"]){
  const f=fixture()
  f.run(fail)
  await f.action('speak')
  assert.equal(f.posts.length,0)
 }
 const f=fixture()
 f.env.cancelUpload=true
 f.el('#aqMedia').files=[new Blob(['test'],{type:'image/png'})]
 f.run("aqChooseFiles($('#aqMedia'))")
 await f.action('speak')
 f.event('listening')
 await f.action('endVoice')
 f.event('result','照片。')
 await settle()
 assert.equal(f.uploads.length,1)
 assert.equal(f.requests.length,0)
 console.log('通过 · 语音单次提交、附件、静音、授权、变更、取消、失焦和上传中断')
}
function windowCleanup(f){
 f.env.window.zczPickerCancelled()
 assert.equal(f.run('aqState.writing.size'),0)
}
main().catch(e=>{console.error(e);process.exitCode=1})
