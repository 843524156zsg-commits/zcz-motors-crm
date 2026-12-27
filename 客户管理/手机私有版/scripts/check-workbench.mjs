import app from '../worker/index.js'
import vm from 'node:vm'
import assert from 'node:assert/strict'
const script=(await (await app.fetch(new Request('https://example.invalid/'),{})).text()).match(/<script>([\s\S]*)<\/script>/)[1]
const noop=()=>{},els=new Map()
function element(k){
 if(!els.has(k))els.set(k,{innerHTML:'',style:{},value:'',dataset:{},matches:()=>false,addEventListener:noop,scrollTop:0,querySelectorAll:()=>[],querySelector:element,setAttribute:noop,focus:noop,blur:noop,replaceChildren:noop,close(){this.open=false},showModal(){this.open=true},classList:{toggle:noop,contains:()=>false,add:noop,remove:noop}})
 return els.get(k)
}
const sample={salesVisible:true,key:'976-0011',code:'976',tail:'0011',model:'Camry',category:'reply',owner:'Frank',need:'了解价格',next:'核对',dialog:[{at:'2026-12-25T11:04',side:'in',original:'Price?',zh:'价格？',kind:'对照译文'}],lastSide:'in',lastIn:'2026-12-25T11:04',lastAt:'2026-12-25T11:04',lastCheck:'reply',edits:[],priority:'A',ver:1,revision:'xx',specs:{},groups:[],sameTail:[],phone:'+97612340011',waLinked:true,replyAccess:'open',tags:''}
let posted
const ctx={crypto,URLSearchParams,AbortSignal,console,addEventListener:noop,matchMedia:()=>({matches:false}),location:{pathname:'/',hash:'',search:''},history:{replaceState:noop},scrollTo:noop,setInterval:noop,setTimeout:noop,clearTimeout:noop,navigator:{},document:{activeElement:element('body'),querySelector:element,querySelectorAll:()=>[],getElementById:id=>element('#'+id),addEventListener:noop,body:element('body')},fetch:async(path,o)=>{
 if(path==='/list')return Response.json({handoffFilter:1,generated:'2026-12-25T12:30:00+13:00',rows:[sample],roles:['Frank']})
 assert.equal(path,'/mobile')
 if(o.method==='POST'){posted=JSON.parse(o.body);assert.equal(o.headers['X-Zcz-Action'],'owner-v1')}
 const items=posted?[{key:sample.key,id:posted.id,mode:posted.body.mode,text:posted.body.text,state:'queued',phoneStage:'waiting'}]:[]
 return Response.json({ok:true,handoffFilter:1,items,history:posted?[{key:sample.key,at:'2026-12-25T12:45',id:posted.id,op:posted.op,stage:'waiting'}]:[]})
}}
ctx.window=ctx
vm.createContext(ctx)
const run=src=>vm.runInContext(src,ctx)
run(script)
await new Promise(r=>setImmediate(r))
if(!element('#main').innerHTML.includes('蒙古国'))throw Error(element('#main').innerHTML.slice(0,155))
assert.equal(run('waNumber(all[0])'),'97612340011')
assert.ok(element('#main').innerHTML.includes(sample.phone))
assert.ok(run("assistantHTML(all[0],'reply')").includes(sample.phone))
assert.match(run("assistantHTML(all[0],'reply')"),/代我回复/)
assert.doesNotMatch(run("assistantHTML(all[0],'reply')"),/aqConfirm|仅授权本次/)
assert.equal(posted,undefined)
await run("mobilePost('assistant',{key:all[0].key,nonce:crypto.randomUUID(),mode:'reply',text:'核对'},true)")
assert.equal(posted.approved,true)
assert.equal(posted.id,posted.body.nonce)
assert.match(element('#mTasks').textContent,/待同步 1/)
run("renderMobileQueue()")
assert.match(element('#mList').innerHTML,/等待 Mac 接收/)
assert.ok(element('#mList').innerHTML.includes(sample.phone))
console.log('PASS: private workbench startup, customer details, assistant and pending badge')

const buttons=element('#teamTabs')
assert.equal(buttons.hidden,false)
for(const label of ['消息','客户','每日新增','跟进','交办','同步']) assert.match(buttons.innerHTML,new RegExp('>'+label+'<'))
assert.equal((buttons.innerHTML.match(/<button /g)||[]).length,6)
run("go('plan')")
assert.match(buttons.innerHTML,/data-view="plan" aria-current="page"/)
run("go('clients')")
assert.match(buttons.innerHTML,/data-view="clients" aria-current="page"/)
run("inquiryPicker()")
assert.match(element('#editor').innerHTML,/每日新增询盘/)
run("ed.close();showAssistantOverview()")
assert.match(element('#editor').innerHTML,/我的交办/)
run("ed.close();document.getElementById('mTasks').onclick()")
assert.equal(element('#mSheet').open,true)
run("mSheet.close();navigator.onLine=false;paintTeamBar()")
assert.equal(element('#teamConnection').hidden,false)
await assert.rejects(run("mobilePost('save',{key:all[0].key})"),/连接中断/)
assert.equal(posted.op,'assistant')
run("navigator.onLine=true;live.error=true;paintTeamBar();all[0].ver=44")
await assert.rejects(run("mobilePost('save',{key:all[0].key})"),/客户记录已变动/)
assert.equal(posted.op,'assistant')
run("live.error=false;paintTeamBar()")
assert.equal(element('#teamConnection').hidden,true)
run("D=null;paintTeamBar()")
assert.equal(buttons.hidden,true)
console.log('PASS: 6 shortcuts, status, offline and stale form, revoked access')
