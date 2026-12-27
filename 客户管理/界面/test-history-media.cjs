// 不联网。合成双向长对话、附件及分块 HTTP 响应。
'use strict'
const assert=require('node:assert/strict'),vm=require('node:vm')
const {readFileSync}=require('node:fs'),{join}=require('node:path'),{createHash,webcrypto}=require('node:crypto')
const hash=x=>createHash('sha256').update(x).digest('hex')
const key='976-0001B',unit=256*1024
const raw=Buffer.alloc(unit+7,0x35)
const file={id:hash(raw),size:raw.length,kind:'video',mime:'video/mp4'}
const line=(side,at,original,zh,change={})=>({side,at,original,zh,kind:'对照译文',source:'合成',state:side==='out'?'已读':'',...change})
const start='2026-12-27T15:00'
const items=[
 line('out','2026-12-27T16:20','last','末句'),
 line('in',start,'opening','首句'),
 line('in','2026-12-27T15:01','original <test>','不能充当译文',{kind:'平台来信视频配文原文待译',media:[file]}),
 line('out','2026-12-27T15:02','Photo.','照片配文',{media:[{...file,mime:'image/jpeg',kind:'image'}]}),
 line('in','2026-12-27T15:03','','图片待核',{kind:'媒体来信',mediaMissing:'image'}),
 line('out','2026-12-27T15:04','','视频待核',{kind:'平台 App 外发媒体',mediaMissing:'video'}),
 line('in','2026-12-27T15:05','ABC','绝不能冒充原文',{kind:'原文与摘要'}),
 line('out','2026-12-27T15:06','internal','内部摘要',{kind:'沟通摘要'}),
 line('out','2026-12-27T15:07','skip','草稿绝不显示',{state:'待发',media:[file]}),
 line('in','2026-12-27T02:08:50Z','time','跨时区'),
 ...Array.from({length:250},(_,n)=>line(n%2?'in':'out','2026-12-27T15:45','Raw '+n,'对话行 '+n))
]
const row={dialog:items,key}
const responses=[]
const context=vm.createContext({OFFLINE:null,row,document:{querySelector(){return {addEventListener(){}}},addEventListener(){}},
 addEventListener(){},location:{pathname:'/'},URLSearchParams,crypto:webcrypto,Blob,AbortController,file,
 async fetch(url,options){
  assert.equal(options.mode,'same-origin')
  const u=new URL(url,'http://127.0.0.1:28761')
  assert.equal(u.pathname,'/history-media')
  const q=Object.fromEntries(u.searchParams)
  assert.equal(q.key,key)
  const n=+q.part
  responses.push(n)
  let part=raw.subarray(n*unit,(n+1)*unit)
  if(context.short)part=part.subarray(1)
  return new Response(part,{headers:{'X-Zcz-Digest':context.corrupt?'a'.repeat(64):hash(part)}})
 }})
const js=['personal','latest','markets','insights','whatsapp','desk','assistant','app']
 .map(n=>readFileSync(join(__dirname,n+'.js'),'utf8')).join('\n')
const run=s=>vm.runInContext(s,context)
run(js.slice(0,js.indexOf("$('#mag').innerHTML")))
run("D={}; S.view='clients'; cs='pair';cq='';const lines=chatLines(row)")
assert.equal(run('lines.length'),items.length-2)
const html=run('threadHTML(lines,row,lines)')
assert.match(html,/首句[\s\S]*配文原文[\s\S]*original &lt;test&gt;[\s\S]*照片配文[\s\S]*未保存原图，请在 WhatsApp 原对话查看[\s\S]*未保存原视频[\s\S]*原文摘录[\s\S]*跨时区[\s\S]*对话行 249[\s\S]*末句/)
assert.doesNotMatch(html,/绝不能冒充原文|不能充当译文|内部摘要|草稿绝不显示|original <test>/)
assert.equal((html.match(/class="historyFile"/g)||[]).length,2)
assert.equal((html.match(/class="msg /g)||[]).length,items.length-2)
assert.match(run("historyHTML({media:[{...file,id:'bad'}]},0)"),/待核/)
assert.equal(run("historyHTML({kind:'对照译文',zh:'请发照片'},0)"),'')
assert.match(run("historyHTML({kind:'媒体来信',zh:'图片待核'},0)"),/未保存原图/)
assert.match(run("historyHTML({kind:'平台来信图片配文原文待译'},0)"),/WhatsApp 原对话查看/)
assert.doesNotMatch(run("historyHTML({mediaMissing:'image'},0)"),/<a |<button|href=|src=/)
assert.doesNotMatch(run("OFFLINE=true;historyHTML({media:[file]},0)"),/<button/)
run("OFFLINE=null;cs='out'")
assert.equal(run('lines.filter(chatMatches).every(m=>m.side==="out")'),true)
const photo={...file,mime:'image/jpeg',kind:'image'}
const mixed={...items[4],media:[photo],mediaMissing:'image'}
context.client={key,tail:'0001B',code:'976',model:'测试车',salesOwner:'Frank',salesCategory:'二手车',
 category:'reply',lastSide:'in',lastIn:mixed.at,lastAt:mixed.at,dialog:[items[1],mixed],need:'旧需求',sameTail:[]}
run("all=[client];selected=client.key;cs='';const photoLine=client.dialog[1]")
assert.match(run('historyHTML(photoLine,0)'),/class="historyFile".*未保存原图/)
assert.equal(run('personalIncoming(client).line===photoLine'),true)
assert.equal(run('latestData(all)[0].m===photoLine'),true)
assert.doesNotMatch(run('chatCoverage(client,[photoLine]).join()'),/缺逐句译文/)
for(const snippet of ["personalCard({r:client,needs:[],...personalIncoming(client)})","latestRow(latestData(all)[0],0)","assistantHTML(client,'reply')"]){
 const content=run(snippet)
 assert.match(content,/照片 · 部分缺失/)
 assert.doesNotMatch(content,/未留逐字原文|中文待补|原文未留存/)
}
assert.match(run("assistantHTML(client,'reply')"),/data-op="lastMedia"/)
assert.equal(run("latestLine({...photoLine,kind:'内部备注'})||personalLine({...photoLine,state:'待发'})"),false)
async function preview(){
 let modal,revoked=0,created=0
 const node=tag=>({tag,isConnected:true,children:[],dataset:{},setAttribute(){},append(el){this.children.push(el)},
   cloneNode(){return {...this}},replaceChildren(el){this.children=[el]},showModal(){this.open=true},remove(){this.open=false},
   close(){this.onclose()},querySelector(){return this.children[0]}})
 const control=node('button'),card=node('div')
 card.dataset={line:'0',file:'0'};card.append(control)
 context.box={isConnected:true,querySelectorAll:()=>[card],querySelector:()=>card,contains:e=>e===card}
 context.document.createElement=node
 context.document.body={append(el){modal=el}}
 context.URL={createObjectURL(){return 'blob:mock'+(++created)},revokeObjectURL(){revoked++}}
 async function until(ok){
  for(let n=0;n<100&&!ok();n++)await new Promise(resolve=>setTimeout(resolve,2))
  assert.ok(ok())
 }
 // 缺少懒加载支持也自动显示。单块损坏不保留错误图，重试后可放大。
 context.corrupt=true
 run('historyMount(box,client,[photoLine])')
 await until(()=>control.textContent.includes('重试'))
 assert.equal(created,0);assert.equal(control.disabled,false)
 context.corrupt=false
 await control.onclick()
 const photoButton=card.children[0]
 assert.equal(photoButton.children[0].tag,'img')
 photoButton.onclick()
 assert.equal(modal.open,true)
 assert.equal(modal.children[0].src,'blob:mock1')
 run("selected='976-0002';historyMount(box,{key:selected},[])")
 assert.equal(revoked,1);assert.equal(modal.open,false)
 photoButton.onclick()
 assert.equal(modal.open,false)
 // 收到分块时已切客，旧请求不能再创建图片或显示在新客户的对话里。
 card.replaceChildren(control)
 run("selected=client.key;historyMount(box,client,[photoLine]);selected='976-0002';historyMount(box,{key:selected},[])")
 await new Promise(resolve=>setTimeout(resolve,20))
 assert.equal(created,1);assert.equal(card.children[0],control)
}
async function main(){
 const call=()=>run('historyBlob(row.key,file,()=>true,new AbortController().signal)')
 const blob=await call()
 assert.deepEqual(responses,[0,1])
 assert.equal(blob.type,file.mime)
 assert.deepEqual(Buffer.from(await blob.arrayBuffer()),raw)
 context.short=true
 await assert.rejects(call)
 context.short=false;context.corrupt=true
 await assert.rejects(call)
 context.corrupt=false
 await assert.rejects(run("historyBlob(row.key,{...file,id:'e'.repeat(64)},()=>true)"))
 await assert.rejects(run("historyBlob(row.key,{...file,kind:'image'},()=>true)"))
 await assert.rejects(run("historyBlob(row.key,{...file,size:32*1048576+1},()=>true)"))
 await assert.rejects(run("historyBlob(row.key,file,()=>false)"))
 await preview()
 console.log('通过 · 首页和最新消息、助手定位、缺图、部分附件、预览放大、重试、分块、整件核验、离线和切客保护')
}
main().catch(e=>{console.error(e);process.exitCode=1})
