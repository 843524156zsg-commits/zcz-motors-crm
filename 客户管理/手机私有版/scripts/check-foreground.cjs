// 独立的内存页面及合成记录，禁止调用真实 /list、WhatsApp 或数据库。
const fs=require('node:fs'),vm=require('node:vm'),assert=require('node:assert/strict')
const path=require('node:path')
const names=['markets','insights','whatsapp','desk','assistant','phone','messages','app']
const scripts=names.map(name=>fs.readFileSync(path.join(__dirname,'../ui/workbench',name+'.js'),'utf8')).join('\n')
const key='992-1234',at='2026-12-25T10:12:30+13:00'
function sample(){
 const r={salesVisible:true,code:'992',tail:'1234',key,market:'塔吉克',model:'极氪 9X',category:'reply',priority:'A',
  owner:'值班',kind:'询价',need:'预算',next:'核实需求',latest:at,rank:1,ver:1,revision:'A',
  edits:[],dialog:[{at,side:'in',original:'Hello',zh:'你好',kind:'对照译文'}]}
 return {handoffFilter:1,generated:at,updatedFile:'2026-12-25T09:55',rows:[r],roles:['值班'],
  syncState:{checked:at,partial:false,changes:1,matched:1,expected:1,unmatchedKeys:[]}}
}
function page(){
 const nodes=new Map(),events={},timers=[],requests=[]
 const on=(name,fn)=>(events[name]??=[]).push(fn)
 const emit=async name=>{
  await Promise.all((events[name]||[]).map(f=>f({})))
  await new Promise(resolve=>setImmediate(resolve))
 }
 const classes=()=>({toggle(){},add(){},remove(){},contains(){return false}})
 function node(s){
  if(!nodes.has(s))nodes.set(s,{id:s.replace('#',''),classList:classes(),dataset:{},
   textContent:'',value:'',scrollTop:0,scrollHeight:350,clientHeight:100,
   innerHTML:'',addEventListener:on,setAttribute(name,v){this[name]=v},
   replaceWith(el){nodes.set(s,el)},querySelectorAll(){return []},querySelector:node,
   focus(){doc.activeElement=this},contains(el){return el?.inside===this.id},
   setSelectionRange(a,b,c){this.selectionStart=a;this.selectionEnd=b;this.selectionDirection=c},
   getBoundingClientRect(){return {top:0}},append(){}})
  return nodes.get(s)
 }
 const doc={activeElement:null,hidden:false,body:node('body'),addEventListener:on,
   querySelector:s=>nodes.get(s)||null,getElementById:id=>nodes.get('#'+id),
   querySelectorAll:s=>s==='[data-op="syncReport"]'?[node('#sync')]:[],createElement:()=>node('button')}
 ;['#sync','#refresh','#editor','#nav','#main','#q','#mag','#menu','#new','#toast','#detail',
   '#stream','#chatStats','#chatq','#mSheet','#mCheck','#mTasks','#mReload','#mDone','#mList'].forEach(node)
 const env=vm.createContext({document:doc,addEventListener:on,location:{hash:'#client='+key,
    search:'',pathname:'/'},history:{replaceState(){}},OFFLINE:null,URLSearchParams,AbortSignal,
   window:{scrollX:0,scrollY:280,scrollTo(x,y){this.scrollX=x;this.scrollY=y}},
   setTimeout(){},clearTimeout(){},setInterval(fn,delay){timers.push({fn,delay})}})
 const run=s=>vm.runInContext(s,env)
 const split=scripts.indexOf("$('#mag').innerHTML")
 run(scripts.slice(0,split))
 const data=sample()
 env.fetch=async(url,opts)=>{
  assert.equal(url,'/list')
  assert.equal(opts.cache,'no-store')
  requests.push(opts)
  return Response.json(data,{headers:{'X-Zcz-Revision':'a'.repeat(64)}})
 }
 run(`loadAssistant=()=>{};startAssistantPolling=()=>{};let paints=0;const realRender=render;
       render=(...args)=>{paints++;realRender(...args)}`)
 return {data,node,run,env,doc,emit,requests,timers,boot:()=>run(scripts.slice(split))}
}
async function checkMessagePage(){
 const {data,run,node,env,doc,requests}=page()
 env.location.hash=''
 const first=data.rows[0]
 Object.assign(first,{lastCheck:'reply',lastSide:'in',lastAt:'2026-12-25T10:12',lastIn:'2026-12-25T10:12'})
 const record=first.dialog[0]
 first.dialog.push(
  {...record,at:'2026-12-24T21:12:30Z',original:'<second>',zh:'第二条'},
  {...record,at:'2026-12-25T10:09',original:'no translation',zh:''},
  {...record,at:'2026-12-25T10:06',original:'reply 1',zh:'已复',side:'out',state:'已送达'},
  {...record,at:'2026-12-25T10:35',original:'draft',zh:'不能显示',side:'out',state:'草稿'},
  {...record,at:'2026-12-25T10:34',original:'summary',zh:'不能显示',kind:'原文与摘要'},
  {...record,at:'2026-12-25T10:33',original:'note',zh:'不能显示',side:'note'},
  {...record,at:'2026-12-25T10:32',original:'receipt',zh:'不能显示',kind:'回执',side:'out'},
  {...record,at:'2026-12-25T10:31',original:'auto',zh:'不能显示',kind:'自动问候译文',side:'out'})
 data.rows.push({...first,key:'992-1234B',tail:'1234B',dialog:[],lastAt:'2026-12-25T10:13',lastIn:'2026-12-25T10:13',lastProtected:true,guard:'人工接手'})
 const home=node('#main'),times=node('#fmRead')
 await run('refresh()')
 assert.equal(run('live.error'),false)
 assert.equal(run("deskUrl()"),'/?view=messages')
 assert.match(home.innerHTML,/最新消息[\s\S]+992-1234B[\s\S]+受保护 · 人工接手[\s\S]+仅有收发索引[\s\S]+未见后续回复[\s\S]+第二条[\s\S]+&lt;second&gt;[\s\S]+Hello[\s\S]+中文译文待补/)
 assert.match(times.textContent,/手机读取 .*Mac 归档 12-25 10:12/)
 assert.doesNotMatch(home.innerHTML,/<second>|不能显示|reply 1/)
 run("go('messages',{messages:'both'})")
 assert.match(home.innerHTML,/reply 1/)
 assert.doesNotMatch(home.innerHTML,/不能显示/)
 assert.equal(run("restoreDesk(new URLSearchParams(deskUrl().split('?')[1])).messages"),'both')
 run("go('messages',{messages:'reply'})")
 assert.equal(run("messageEntries('reply').length"),1)
 assert.match(home.innerHTML,/第二条/)
 assert.doesNotMatch(home.innerHTML,/992-1234B|Hello/)
 run("openMessage('992-1234',1)")
 assert.equal(run('wide'),true)
 assert.match(node('#detail').innerHTML,/返回消息/)
 assert.match(node('#stream').innerHTML,/&lt;second&gt;/)
 assert.match(node('#stream').innerHTML,/客户 · 10:12[\s\S]+&lt;second&gt;/)
 assert.equal(run("messageTime('2026-02-30T12:20')"),'')
 assert.equal(run("messageTime('2026-12-24T24:00')"),'')
 run('hide()')
 assert.equal(run('S.messages'),'reply')
 run("go('messages')")
 run("openMessage('992-1234',2)")
 assert.match(node('#stream').innerHTML,/中文待补[\s\S]+no translation/)
 // 完整对话可含明确标注的自动问候，摘要、草稿和内部手记仍不得作为原话。
 assert.match(node('#stream').innerHTML,/自动问候/)
 assert.doesNotMatch(node('#stream').innerHTML,/>summary<|>draft<|>note<|>receipt</)
 run("hide()")
 const visible={dataset:{message:run("messageEntries('in')[1].id")},getBoundingClientRect:()=>({top:120,bottom:220})}
 const query=doc.querySelectorAll
 doc.querySelectorAll=s=>s==='[data-message]'?[visible]:query(s)
 env.window.scrollBy=(_x,y)=>{env.window.scrollY+=y}
 const realScroll=env.window.scrollTo
 env.window.scrollTo=function(x,y){realScroll.call(this,x,y);visible.getBoundingClientRect=()=>({top:290,bottom:390})}
 first.dialog.push({...record,at:'2026-12-25T10:14',zh:'更新到达'})
 first.lastAt=first.lastIn='2026-12-25T10:14'
 env.window.scrollY=280
 await run('refresh()')
 assert.equal(run('live.error'),false)
 assert.match(home.innerHTML,/更新到达/)
 assert.equal(env.window.scrollY,450)
 assert.equal(requests.length,2)
 assert.equal(run("restoreDesk(new URLSearchParams('view=home')).view"),'home')
 assert.equal(run("restoreDesk(new URLSearchParams('view=clients')).view"),'clients')
 console.log('通过 · 最新消息、收发排序、同分钟、待回、保护、原文转义、缺译文、点进及返回、刷新定位')
}
async function main(){
 await checkMessagePage()
 const {data,node,run,env,doc,emit,requests,timers,boot}=page()
 await run('refresh()')
 assert.equal(run('live.error'),false)
 assert.equal(run('selected'),key)
 assert.equal(run('wide'),true)
 assert.match(node('#detail').innerHTML,/data-compact="1"/)
 const start=Date.parse(at)
 assert.equal(run('syncStatus('+start+').warn'),false)
 assert.equal(run('syncStatus('+(start+600000)+').warn'),false)
 assert.match(run('syncStatus('+(start+610000)+').text'),/滞后 10 分钟/)
 assert.match(run('syncStatus('+(start+2220000)+').compact'),/滞后 37 分钟/)
 assert.match(run('syncDetails()'),/WhatsApp 实查.*10:12:30/)
 assert.match(run('syncDetails()'),/Mac 资料生成.*10:12:30/)
 assert.match(run('syncDetails()'),/手机成功读取.*\d{2}:\d{2}:\d{2}/)
 data.syncState.partial=true
 data.generated='2026-12-25T10:15:00+13:00'
 await run('refresh()')
 assert.equal(run('paints'),1)
 assert.equal(run('D.generated'),data.generated)
 assert.match(node('#sync').textContent,/部分检查/)
 assert.match(node('#sync').title,/10:12:30.*\n.*10:15:00/)
 data.rows[0].dialog.push({...data.rows[0].dialog[0],at:'2026-12-25T10:14',zh:'请报价'})
 const field=node('#chatq')
 Object.assign(field,{value:' 价 ',inside:'main',selectionStart:1,selectionEnd:2})
 field.focus()
 node('#stream').scrollTop=100
 run("cq='价';cs='pair'")
 await run('refresh()')
 assert.equal(run('paints'),2)
 assert.equal(node('#stream').scrollTop,100)
 assert.match(node('#stream').innerHTML,/请<mark>价|请报<mark>价/)
 assert.equal(field.selectionEnd,2)
 assert.equal(field.value,' 价 ')
 assert.equal(doc.activeElement,field)
 node('#stream').scrollTop=250
 data.rows[0].dialog.push({...data.rows[0].dialog[0],zh:'另一个报价'})
 await run('refresh()')
 assert.equal(node('#stream').scrollTop,350)
 assert.equal(run('wide'),true)
 const ed=node('#editor'),n=requests.length
 ed.open=true
 await run('refresh()')
 assert.equal(requests.length,n)
 ed.open=false
 const original=env.fetch
 env.fetch=async(url,opts)=>{
   assert.equal(opts.headers['X-Zcz-Revision'],'a'.repeat(64))
   return new Response(null,{status:204})
 }
 run("live.last='old'")
 await run('refresh()')
 assert.notEqual(run("live.last"),'old')
 assert.equal(run("D.syncState.checked"),at)
 assert.equal(run("paints"),3)
 const oldStamp=run('live.last')
  env.fetch=async()=>{throw Error('offline')}
 await run('refresh()')
 assert.match(node('#sync').textContent,/读取失败/)
 assert.equal(run('live.last'),oldStamp)
 env.fetch=async()=>Response.json({rows:null,generated:at},{headers:{'X-Zcz-Revision':'b'.repeat(64)}})
 await run('refresh()')
 assert.equal(run('live.error'),true)
 assert.equal(run('mobileDigest'),'a'.repeat(64))
 assert.equal(run('live.last'),oldStamp)
 env.fetch=async()=>{ed.open=true;return Response.json(data,{headers:{'X-Zcz-Revision':'c'.repeat(64)}})}
 await run('refresh()')
 assert.equal(run('mobileDigest'),'a'.repeat(64))
 ed.open=false
 assert.equal(run('all[0].dialog.length'),3)
 env.fetch=original
 await run('refresh()')
 assert.doesNotMatch(node('#sync').textContent,/读取失败/)
 const pane=node('#aqPane'),text=node('#aqText')
 pane.dataset={client:key,mode:'reply'}
 for(const s of ['#aqBlocked','#aqFeedback'])node(s)
 run("cq=cs='';tab='assistant';aqState.loaded=true;detail('reply')")
 Object.assign(text,{inside:'main',value:'请核对报价',selectionStart:2,selectionEnd:2})
 text.focus()
 run("assistantInput($('#aqText'))")
 data.rows.push({...data.rows[0],key:'992-4321',tail:'4321',dialog:[]})
 await run('refresh()')
 assert.equal(run('live.error'),false)
 assert.doesNotMatch(node('#detail').innerHTML,/aqConfirm/)
 assert.equal(node('#aqText').value,'请核对报价')
 assert.equal(node('#aqText').selectionStart,2)
 assert.equal(doc.activeElement,node('#aqText'))
 data.rows[0].category='waiting'
 data.rows[0].dialog.push({...data.rows[0].dialog[0],zh:'新需求'})
 await run('refresh()')
 assert.equal(run('selected'),key)
 assert.equal(run('tab'),'assistant')
 assert.match(node('#detail').innerHTML,/已移出当前名单/)
 assert.match(node('#detail').innerHTML,/data-mode="reply"/)
 assert.doesNotMatch(node('#detail').innerHTML,/aqConfirm/)
 assert.match(node('#aqBlocked').textContent,/档案已变动/)
 assert.equal(node('#aqText').value,'请核对报价')
 boot()
 await new Promise(resolve=>setImmediate(resolve))
 assert.equal(timers[0].delay,10000)
 const before=requests.length
 doc.hidden=true
 timers[0].fn()
 assert.equal(requests.length,before)
 doc.hidden=false
 for(const name of ['pageshow','visibilitychange','focus','online','close'])await emit(name)
 assert.equal(requests.length,before+5)
 await emit('compositionstart')
 await emit('focus')
 assert.equal(requests.length,before+5)
 await emit('compositionend')
 assert.equal(requests.length,before+6)
 env.fetch=async()=>new Response(null,{status:403})
 await run('refresh()')
 assert.equal(run('D'),null)
 assert.equal(run('all.length'),0)
 assert.equal(run('live.signature'),null)
 assert.equal(run('live.last'),'')
 assert.equal(run('mobileDigest'),'')
 assert.equal(run('aqState.drafts.size'),0)
 console.log('通过 · 手机条件刷新、三个时间、实查滞后、故障恢复、客户位置、草稿与输入法、角色撤回')
}
main().catch(e=>{console.error(e);process.exitCode=1})
