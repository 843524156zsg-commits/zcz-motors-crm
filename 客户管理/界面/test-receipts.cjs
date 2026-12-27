// 两端均使用合成回执，不访问任何服务，不操作实际联系人或数据库。
'use strict'
const assert=require('node:assert/strict')
const vm=require('node:vm'),fs=require('node:fs'),path=require('node:path')
const key='976-0001B',other='976-0001',id=crypto.randomUUID(),jobId='aq_'+'a'.repeat(20)
const cmd={key,nonce:id,text:'核对 报价',mode:'reply',revision:'4'.repeat(18),ver:1}
const item={key,id:jobId,mode:'reply',text:cmd.text,state:'queued',revision:cmd.revision,ver:cmd.ver}
function page(phone){
 const nodes=new Map()
 const el=s=>{
  if(!nodes.has(s))nodes.set(s,{value:'',textContent:'',className:'',dataset:{},classList:{toggle(){}},
   querySelector:el,querySelectorAll:()=>[],addEventListener(){},setAttribute(){}})
  return nodes.get(s)
 }
 const dir=phone?path.join(__dirname,'../手机私有版/ui/workbench'):__dirname
 const names=['markets','insights','whatsapp','desk','assistant',...(phone?['phone','messages']:['latest']),'app']
 const src=names.map(n=>fs.readFileSync(path.join(dir,n+'.js'),'utf8')).join('\n')
 let answer
 const uploads=[]
 const env=vm.createContext({OFFLINE:null,addEventListener(){},AbortSignal,URLSearchParams,crypto,cmd,job:item,
  fetch:async(url,options)=>{
   if(url.startsWith('/media?')){
     const args=Object.fromEntries(new URLSearchParams(url.split('?')[1]))
     assert.equal(options.method,'POST')
     assert.equal(options.headers['Content-Type'],'application/octet-stream')
     assert.equal(options.headers['X-Zcz-Action'],'owner-v1')
     uploads.push({...args,bytes:options.body.size})
     return Response.json({ok:true,mediaId:args.uploadId,part:Number(args.part),total:Number(args.total)})
   }
   assert.equal(url,phone?'/mobile':'/assistant')
   assert.equal(options.method,'POST')
   return Response.json(answer(JSON.parse(options.body)))
  },
  document:{querySelector:el,getElementById:id=>el('#'+id),addEventListener(){}}})
 const run=s=>vm.runInContext(s,env)
 run(src.slice(0,src.indexOf("$('#mag').innerHTML")))
 run(`D={};selected=cmd.key;tab='assistant';const row={...cmd,dialog:[],sameTail:[]};all=[row];
      assistantRepaint=()=>{};loadAssistant=()=>{};aqSwitch=()=>{};toast=()=>{}
      aqState.loaded=true;Object.assign(aqDraft(row,'reply'),{text:cmd.text,nonce:cmd.nonce})`)
 el('#aqPane').dataset={client:key,mode:'reply'};el('#aqText').value=cmd.text
 return {run,respond:f=>answer=f,el,uploads}
}
// 使用合成卡车档案复现「上条已实发、单勾、软待核、方向未知」。
// 校验从实际输入、连续两次点击到提交载荷与回执，保留分行、币种和金额。
async function singleTick(phone){
 const quote='喀布尔交车 12,300 美元。\n  运费  800 美元。'
 for(const replyAccess of ['once','open'])for(const mode of ['reply','draft','ask']){
  const {run,respond,el}=page(phone)
  const key='93-0001',submission=[]
  run(`Object.assign(row,{key:'93-0001',tail:'0001',code:'93',category:'hold',guard:'待核',
    receipt:'已发送',pendingReceipt:true,replyAccess:'${replyAccess}',lastSide:'unknown',lastCheck:'protected',
    lastProtected:true,dialog:[{at:'2026-12-27T12:30',side:'out',state:'已发送',kind:'对照译文',zh:'上一条',original:'Earlier'}]})
    selected=row.key;aqState.drafts.clear();aqState.items=[{id:'aq_'+'3'.repeat(20),key:row.key,state:'sent',mode:'reply'}]`)
  el('#aqPane').dataset={client:key,mode}
  const markup=run("assistantHTML(row,'"+mode+"')")
  if(mode==='reply'){
   assert.match(markup,/data-aq="submit" disabled>代我回复<\/button>/)
   assert.match(markup,/单勾.*可发送新内容/)
   assert.doesNotMatch(markup,/终审|暂不能代回|先查看 WhatsApp|aqConfirm/)
  }else assert.match(markup,/仅供内部查看，不会发给客户/)
  el('#aqText').value=quote
  run("assistantInput($('#aqText'))")
  assert.equal(el('[data-aq="submit"]').disabled,false)
  respond(p=>{
   submission.push(p)
   const b=phone?p.body:p
   const item={...b,id:phone?p.id:jobId,state:'queued'}
   return phone?{ok:true,items:[{...item,phoneStage:'waiting'}],history:[{id:p.id,key,op:'assistant',stage:'waiting',at:'2026-12-27T12:31'}]}:
     {ok:true,item,nonce:b.nonce}
  })
  const click="assistantAction({aq:'submit'})"
  await Promise.all([run(click),run(click)])
  assert.equal(submission.length,1)
  const payload=submission[0],b=phone?payload.body:payload
  assert.equal(b.key,key)
  assert.equal(b.text,quote)
  assert.equal(b.mode,mode)
  assert.equal(b.reviewOnce,mode==='reply'&&replyAccess==='once'?true:undefined)
  if(phone)assert.equal(payload.approved,mode==='reply')
  assert.equal(el('#aqFeedback').className,'success')
 }
}
async function mediaFlow(phone){
 const {run,respond,el,uploads}=page(phone),text=el('#aqText')
 const input=el('#aqMedia'),send=el('[data-aq="submit"]')
 run("Object.assign(row,{code:'976',tail:'0001B',replyAccess:'open'});aqState.drafts.clear()")
 const image=new Blob([Buffer.alloc(256*1024+3)],{type:'image/jpeg'})
 const video=new Blob([Buffer.alloc(400)],{type:'video/mp4'})
 for(const mode of ['ask','draft','reply']){
  el('#aqPane').dataset.mode=mode
  assert.equal(run("assistantHTML(row,'"+mode+"')").includes('id="aqMedia"'),mode==='reply')
 }
 text.value=''
 input.files=[image,video];run("aqChooseFiles($('#aqMedia'))")
 assert.match(el('#aqFeedback').textContent,/单独发送/)
 input.files=[image];run("aqChooseFiles($('#aqMedia'))")
 assert.equal(uploads.length,0)
 assert.equal(send.disabled,false)
 assert.equal(run('assistantUnsaved()'),true)
 assert.equal(run("!!aqDraft(row,'ask').media"),false)
 assert.equal(run("!!aqDraft(row,'draft').media"),false)
 const submitted=[]
 respond(payload=>{
  const b=phone?payload.body:payload
  submitted.push(b)
  const item={...b,id:phone?payload.id:jobId,state:'queued'}
  return phone?{ok:true,items:[{...item,phoneStage:'waiting'}],history:[{id:payload.id,key,op:'assistant',stage:'waiting',at:'2026-12-27T12:31'}]}:
    {ok:true,item,nonce:b.nonce}
 })
 await run("assistantAction({aq:'submit'})")
 assert.equal(uploads.length,2)
 assert.equal(uploads[0].bytes,256*1024)
 assert.equal(uploads[1].bytes,3)
 assert.equal(uploads[1].uploadId,uploads[0].uploadId)
 assert.equal(uploads[0].key,key)
 assert.equal(submitted[0].text,'')
 assert.deepEqual(submitted[0].mediaIds,[uploads[0].uploadId])
 assert.equal(el('#aqFeedback').className,'success')
 run("aqState.items=[]")
 input.files=[video];run("aqChooseFiles($('#aqMedia'))")
 text.value='视频配文。'
 run("assistantInput($('#aqText'))")
 await run("assistantAction({aq:'submit'})")
 assert.equal(uploads[2].kind,'video')
 assert.equal(submitted[1].text,text.value)
 assert.deepEqual(submitted[1].mediaIds,[uploads[2].uploadId])
 assert.notEqual(uploads[0].uploadId,uploads[2].uploadId)
 assert.equal(el('#aqFeedback').className,'success')
}
async function main(){
 for(const phone of [false,true]){
  await singleTick(phone)
  await mediaFlow(phone)
  const {run,respond,el}=page(phone)
  const ack={id,key,op:'assistant',stage:'waiting',at:'2026-12-26T10:00'}
  const queued={...item,id,phoneStage:'waiting'}
  const ok={ok:true,history:[ack],items:[queued]}
  const bad=phone?[{...ok,history:[]},{...ok,history:[ack,ack]},{...ok,history:null},
   ...[{key:other},{id:crypto.randomUUID()},{op:'save'},{stage:'done'},{stage:'error'},{stage:'cancelled'}]
    .map(fields=>({...ok,history:[{...ack,...fields}]})),
   ...[{mode:'ask'},{key:other},{text:'其他要求'},{state:'sent'},{id:jobId}]
    .map(fields=>({...ok,items:[{...queued,...fields}]}))]:
   [{ok:true,nonce:'mismatch',item},...[{mode:'draft'},{key:other},{ver:2},{id:'wrong'},{text:'其他要求'},
    {revision:'旧版'},{state:'sent'},{reviewOnce:true}].map(fields=>({ok:true,item:{...item,...fields}}))]
  for(const response of bad){
   respond(()=>response)
   await run("aqWrite(row,cmd,'reply')")
   assert.match(el('#aqFeedback').textContent,/核对|待核|未写入|已撤销/)
   assert.notEqual(el('#aqFeedback').className,'success')
   assert.equal(run("aqDraft(row,'reply').text"),cmd.text)
   assert.equal(run("aqDraft(row,'reply').nonce"),id)
   assert.equal(run('aqState.items.length'),0)
  }
  respond(()=>phone?ok:{ok:true,item,nonce:id})
  await run("aqWrite(row,cmd,'reply')")
  assert.equal(el('#aqFeedback').className,'success')
  assert.equal(run("aqDraft(row,'reply').text"),'')
  if(!phone){
   assert.equal(run("matchingAssistantReceipt({ok:true,duplicate:true,item:{...job,text:'核对   报价',state:'read'}},cmd,'reply')"),true)
   for(const [fields,accept] of [[{},false],[{state:'cancelled'},true],[{state:'cancelled',key:other},false],[{state:'cancelled',id:'aq_'+'b'.repeat(20)},false]]){
    respond(()=>({ok:true,item:{...item,...fields}}))
    await run("aqWrite(row,{op:'cancel',key:cmd.key,id:job.id},'reply')")
    assert.equal(el('#aqFeedback').className==='success',accept)
   }
   continue
  }
  const mac={...ok,duplicate:true,history:[{...ack,stage:'ok',jobId}],items:[item]}
  respond(()=>mac)
  assert.equal((await run("mobilePost('assistant',cmd,true)")).item.id,jobId)
  respond(()=>({...mac,history:[{...ack,stage:'ok'}]}))
  await assert.rejects(run("mobilePost('assistant',cmd,true)"),/待核/)
  const withdrawn={...ok,history:[{...ack,stage:'cancelled'}],items:[{...queued,phoneStage:'cancelled',state:'cancelled'}]}
  respond(()=>withdrawn)
  for(const op of ['cancel','withdraw']){
   assert.equal((await run("mobilePost('"+op+"',{key:cmd.key,id:cmd.nonce})")).receipt.stage,'cancelled')
  }
  respond(()=>ok)
  await assert.rejects(run("mobilePost('withdraw',{key:cmd.key,id:cmd.nonce})"),/待核/)
  const pending=p=>({ok:true,history:[{...ack,id:p.id,op:'cancel'}],items:[{...item,cancelRequested:true}]})
  respond(p=>({...pending(p),history:[{...ack,id:p.id,op:'cancel',key:other}]}))
  const cancel="mobilePost('cancel',{key:cmd.key,id:job.id})"
  await assert.rejects(run(cancel),/待核/)
  respond(pending)
  assert.equal((await run(cancel)).item.cancelRequested,true)
  respond(p=>({ok:true,history:[{...ack,op:'cancel',id:p.id,stage:'ok',jobId}],items:[{...item,state:'cancelled'}]}))
  assert.equal((await run(cancel)).item.state,'cancelled')
  for(const op of ['phone','transcript','save']){
   let first
   const post="mobilePost('"+op+"',{key:cmd.key})"
   respond(p=>{first=p.id;return {ok:true,items:[],history:[]}})
   await assert.rejects(run(post),/待核/)
   respond(p=>({ok:true,duplicate:true,items:[],history:[{...ack,id:p.id,op,stage:'taken'}]}))
   assert.equal((await run(post)).receipt.id,first)
  }
 }
 console.log('通过 · 手机和电脑回执匹配、无效回执保留草稿、原编号重试、Mac 编号关联、撤销与申请撤销')
}
main().catch(err=>{console.error(err);process.exitCode=1})
