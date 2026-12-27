import {readFileSync} from 'node:fs'
import vm from 'node:vm'
import assert from 'node:assert/strict'
const html=readFileSync('./worker/ui.html','utf-8'),script=html.match(/<script>([\s\S]+)<\/script>/)[1]
const elements=new Map(),listeners={}
const noop=()=>{}, qs=k=>{
 if(k==='.quick .active')return null
 if(!elements.has(k))elements.set(k,{scrollTop:0,clientHeight:50,scrollHeight:1000,querySelectorAll:()=>[],setAttribute:noop,focus:noop,blur:noop,replaceChildren(){this.innerHTML=''},close(){this.open=false},showModal(){this.open=true},classList:{toggle:noop,add:noop,remove:noop,contains:()=>false}})
 return elements.get(k)
}
const row={salesVisible:true,code:'976',tail:'0011',key:'976-0011',model:'RAV4',need:'意向',next:'联系',category:'reply',owner:'Frank',dialog:[{at:'2026-12-25T17:00',zh:'你好',original:'Hello',kind:'对照译文',side:'in'}],edits:[]}
row.dialog.push(
 {at:'2026-12-25T17:01',zh:'可以看车吗？',original:'Can I see it?',kind:'对照译文',side:'in',source:'实查 · 原记录：不要泄漏摘要'},
 {at:'2026-12-25T17:02',zh:'您想看哪一辆？',original:'Which car?',kind:'对照译文',side:'out'},
 {at:'2026-12-25T17:03',zh:'用户已咨询预算',original:'Summary text',kind:'原文与摘要',side:'in'},
 {at:'2026-12-25T17:04',zh:'待跟进要点',original:'',kind:'内部手记',side:'note'},
 {at:'2026-12-25T17:06',zh:'3 秒语音，已复听',original:'',kind:'语音听译',side:'in'},
 {at:'2026-12-25T17:05',zh:'今天有空吗？',original:'',kind:'语音听译',side:'in'},
 {at:'2026-12-25T17:07',zh:'价格是多少？',original:'Price?',kind:'摘录译文',side:'in'},
 {at:'2026-12-25T17:08',zh:'',original:'Untranslated',kind:'对照译文',side:'out'},
 {at:'2026-12-25T17:09',zh:'未实际发出的回复',original:'Draft',kind:'对照译文',side:'out',state:'草稿'},
 {at:'2026-12-25T17:10',zh:'手工备注',original:'Note',kind:'摘录译文',side:'note'}
)
Object.assign(row,{waLinked:true,phone:'+97676540011'})
let data={handoffFilter:1,rows:[row],generated:'2026-12-25T17:40:00+13:00'}
let code=200,headers={}
const context={document:{querySelector:qs,querySelectorAll:k=>k==='#sync,.syncTime'?[qs('#sync')]:[],body:qs('body'),addEventListener:(k,fn)=>listeners[k]=fn},navigator:{},location:{hash:'',pathname:'/',search:''},history:{replaceState:noop},matchMedia:()=>({matches:false}),scrollTo:noop,addEventListener:noop,setInterval:noop,setTimeout:noop,clearTimeout:noop,URLSearchParams,AbortController,console,fetch:async(p,o)=>{assert.equal(p,'/list');assert.equal(o.method,'GET');headers=o.headers;return new Response(code===200?JSON.stringify(data):null,{status:code,headers:{'content-type':'application/json','x-zcz-revision':'a'.repeat(64)}})}}
context.window=context
vm.createContext(context)
const run=s=>vm.runInContext(s,context)
run(script)
await new Promise(resolve=>setImmediate(resolve))
assert.match(qs('#dock').innerHTML,/待办/)
assert.match(qs('#sync').textContent,/17:40/)
assert.match(qs('#main').innerHTML,/蒙古国/)
assert.ok(qs('#main').innerHTML.includes(row.phone))
assert.equal(run("go('search',{query:'+976 (7654) 0011'});shown.length"),1)
assert.equal(run("go('search',{query:'+976 0000 0011'});shown.length"),0)
run("go('clients',{code:'976'});access('976-0011')")
assert.ok(qs('#detail').innerHTML.includes(row.phone))
assert.doesNotMatch(qs('#stream').innerHTML,/Hello|Which car|Summary text|摘要|手工备注|跟进要点|已咨询预算|已复听|未实际发出/)
assert.match(qs('#stream').innerHTML,/你好[\s\S]*可以看车吗[\s\S]*您想看哪一辆/)
assert.match(qs('#stream').innerHTML,/语音缺逐字原文/)
assert.match(qs('#stream').innerHTML,/缺中文译文/)
assert.match(qs('#stream').innerHTML,/Untranslated/)
assert.match(qs('#stream').innerHTML,/仅有摘录/)
assert.match(qs('#chatStats').textContent,/已归档 6 条/)
assert.match(qs('#detail').innerHTML,/完整对话[\s\S]+客户摘要/)
const tap=dataset=>listeners.click({target:{closest:()=>({dataset})}})
tap({lang:'both'})
assert.match(qs('#stream').innerHTML,/Hello|Which car/)
assert.doesNotMatch(qs('#stream').innerHTML,/不要泄漏摘要|Summary text|Draft|Note/)
tap({tab:'summary'})
assert.match(qs('#detail').innerHTML,/待跟进要点/)
assert.match(qs('#detail').innerHTML,/已咨询预算/)
assert.doesNotMatch(qs('#detail').innerHTML,/Which car/)
tap({tab:'chat'})
assert.match(qs('#stream').innerHTML,/Hello/)
assert.match(qs('#stream').innerHTML,/你好/)
assert.equal(qs('#stream').scrollTop,1000)
code=204
await run("refresh()")
assert.equal(headers['X-Zcz-Revision'],'a'.repeat(64))
assert.match(qs('#stream').innerHTML,/Hello/)
code=200
data.rows[0].dialog.push({...row.dialog[0],zh:'新消息'})
data.rows[0].category='waiting'
run("go('home');access('976-0011')")
await run("refresh()")
assert.equal(run('selected'),'976-0011')
assert.match(qs('#stream').innerHTML,/新消息/)
code=200
data.rows[0].dialog=data.rows[0].dialog.filter(m=>['原文与摘要','内部手记'].includes(m.kind))
await run("refresh()")
assert.match(qs('#stream').innerHTML,/尚无可核实的逐句对话/)
assert.doesNotMatch(qs('#stream').innerHTML,/Hello|已咨询预算|待跟进要点/)
tap({tab:'summary'})
assert.match(qs('#detail').innerHTML,/待跟进要点/)
assert.match(qs('#detail').innerHTML,/已咨询预算/)
tap({tab:'chat'})
data.rows[0].waLinked=false
await run("refresh()")
assert.ok(!qs('#detail').innerHTML.includes(row.phone))
assert.match(qs('#detail').innerHTML,/号码待核/)
assert.equal(run("go('search',{query:'+97676540011'});shown.length"),0)
const ref={id:'a'.repeat(64),kind:'image',size:100,mime:'image/jpeg'}
const record={...row,directOnly:true,salesVisible:false,lookupOnly:true,replyAccess:'blocked',waLinked:true,
 key:'976-0011B',tail:'0011B',phone:'+97666660011',dialog:[
 {at:'2026-12-25T18:00',zh:'说明配文',original:'photo',kind:'对照译文',side:'in',media:[ref]},
 {at:'2026-12-25T18:01',zh:'',original:'',kind:'对照译文',side:'out',mediaMissing:'video'}]}
data.directRows=[record]
await run('refresh()')
assert.equal(run('all.length'),1)
assert.equal(run("go('search',{query:'零零幺一'});shown.length"),2)
assert.equal(run('selected'),'')
assert.match(qs('#main').innerHTML,/核对完整号码/)
assert.ok(qs('#main').innerHTML.includes(record.phone))
run("access('976-0011B')")
assert.match(qs('#detail').innerHTML,/仅供查阅/)
assert.match(qs('#stream').innerHTML,/查看图片/)
assert.match(qs('#stream').innerHTML,/说明配文/)
assert.match(qs('#stream').innerHTML,/视频待补/)
assert.match(qs('#chatStats').textContent,/历史未核全/)
assert.equal(run("go('search',{query:'+976 6666 0011'});rowNow().key"),record.key)
data.directRows=[]
await run('refresh()')
assert.equal(run('shown.length'),0)
code=403
await run("refresh()")
assert.equal(run('all.length'),0)
assert.match(qs('#main').innerHTML,/仅限受邀成员/)
assert.equal(qs('#dock').innerHTML,'')
console.log('Mocked read-only UI, separate summaries, bilingual chat, queue change, refresh and owner re-login passed')
