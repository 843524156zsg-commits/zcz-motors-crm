// 独立的内存页面及合成记录，禁止调用真实 /list、WhatsApp 或数据库。
const fs=require('node:fs'),vm=require('node:vm'),assert=require('node:assert/strict')
const path=require('node:path')
const names=['markets','insights','whatsapp','desk','assistant','latest','app']
const scripts=names.map(name=>fs.readFileSync(path.join(__dirname,name+'.js'),'utf8')).join('\n')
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
   '#stream','#chatStats','#chatq'].forEach(node)
 const env=vm.createContext({document:doc,addEventListener:on,location:{hash:'#client='+key,
    search:'',pathname:'/'},history:{replaceState(){}},OFFLINE:null,URLSearchParams,AbortController,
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
  return {ok:true,json:async()=>structuredClone(data)}
 }
 run(`loadAssistant=()=>{};startAssistantPolling=()=>{};let paints=0;const realRender=render;
       render=(...args)=>{paints++;realRender(...args)}`)
 return {data,node,run,env,doc,emit,requests,timers,boot:()=>run(scripts.slice(split))}
}
async function main(){
 const {data,node,run,env,doc,emit,requests,timers,boot}=page()
 await run('refresh()')
 assert.equal(run('live.error'),false)
 assert.equal(run('selected'),key)
 assert.equal(run('wide'),true)
 const start=Date.parse(at)
 assert.equal(run('syncStatus('+start+').warn'),false)
 assert.equal(run('syncStatus('+(start+600000)+').warn'),false)
 assert.match(run('syncStatus('+(start+610000)+').text'),/上次实查距今/)
 assert.match(run('syncDetails()'),/跟进表修改.*09:55/)
 data.syncState.partial=true
 data.generated='2026-12-25T10:15:00+13:00'
 await run('refresh()')
 assert.equal(run('paints'),1)
 assert.equal(run('live.changed'),'')
 assert.equal(run('D.generated'),data.generated)
 assert.match(node('#sync').textContent,/部分覆盖/)
 assert.match(node('#sync').title,/10:12:30.*\n.*10:15:00/)
 data.rows[0].dialog.push({...data.rows[0].dialog[0],at:'2026-12-25T10:14',zh:'请报价'})
 const field=node('#chatq')
 Object.assign(field,{value:' 价 ',inside:'main',selectionStart:1,selectionEnd:2})
 field.focus()
 node('#stream').scrollTop=100
 run("cq='价';cs='pair'")
 await run('refresh()')
 assert.equal(run('paints'),2)
 assert.equal(run('live.changed'),data.generated)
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
 env.fetch=async()=>{throw Error('offline')}
 await run('refresh()')
 assert.match(node('#sync').textContent,/读取中断/)
 assert.equal(run('all[0].dialog.length'),3)
 env.fetch=original
 await run('refresh()')
 assert.doesNotMatch(node('#sync').textContent,/读取中断/)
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
 console.log('自动读取、时间与覆盖、网络恢复、详情位置、草稿保护与输入法测试通过')
}
main().catch(e=>{console.error(e);process.exitCode=1})
