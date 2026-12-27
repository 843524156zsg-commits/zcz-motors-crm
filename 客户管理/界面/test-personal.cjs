// 前端回归只用合成资料和本机模拟请求，验证电脑和可选的团队工作台，不发消息。
const {readFileSync}=require('node:fs')
const {join}=require('node:path')
const assert=require('node:assert/strict'),vm=require('node:vm')
const stamp='2026-12-27T12:30:00+13:00',alice='d'.repeat(16),bob='b'.repeat(16)
const line=(at,patch={})=>({side:'in',kind:'对照译文',at,original:'Здравствуйте',zh:'您好',...patch})
const sample=(tail,salesOwner,salesStage,overrides={})=>{
 const at='2026-12-27T09:00'
 return {salesVisible:true,key:'976-'+tail,code:'976',tail,model:'测试车',market:'蒙古国',priority:'A',owner:'值班',category:'reply',
  salesOwner,salesStage,salesCategory:({Frank:'二手车',Henry:'新车',Derek:'卡车'})[salesOwner]||'待分配',
  handoff:salesStage==='待人工回复',replyAccess:'open',dialog:[line(at)],lastSide:'in',lastAt:at,lastIn:at,
  revision:'v1',ver:1,edits:[],demands:[],...overrides}
}
const rows=[
 sample('0100','Frank','待人工回复'),
 sample('0200','Derek','待人工回复',{lastIn:'2026-12-27T10:00',lastAt:'2026-12-27T10:00',translationMissing:1,
  dialog:[line('2026-12-27T09:59'),line('2026-12-26T21:00:10Z',{original:'<new>',zh:'新的问题'}),
   line('2026-12-27T10:02',{kind:'原文与摘要',zh:'不能显示',original:'private'}),
   line('2026-12-27T10:03',{side:'note',zh:'不能显示'}),line('2026-12-27T10:05',{state:'待发送',zh:'不能显示'})],
  demandAction:'找车',demands:[{kind:'source',text:'双驱动 <示例>',at:'2026-12-27T09:59'}]}),
 sample('0200B','Derek','待人工回复',{dialog:[line('2026-12-27T09:00',{zh:'旧译文'})],lastIn:'2026-12-27T09:50'}),
 sample('0201','Derek','待核对',{dialog:[line('2026-12-27T10:30',{kind:'待译',zh:'不能显示',original:'سلام'})]}),
 sample('6103','Derek','待首接'),sample('0203','Derek','已停联',{category:'stop',locked:'停止跟进',handoff:true}),
 sample('0300','Henry','等客户',{demands:[{kind:'order',text:'3 辆'}],demandAction:'核实订单'}),
 sample('6107','Henry','等客户'),
 sample('0400','','待分配'),sample('0500','','待人工回复')
]
function page(dir,store=new Map()){
 const mobile=dir!==__dirname
 const ui=n=>readFileSync(join(dir,n),'utf8')
 const html=ui('shell.html').replace(/\/\*([\w.-]+\.(?:js|css))\*\//g,(_,file)=>ui(file))
 const script=html.match(/<script>([\s\S]*)<\/script>/)[1]
 const els=new Map(),events={},no=()=>{},timers=[]
 function node(id){
  if(!els.has(id))els.set(id,{id,dataset:{},style:{},value:'',innerHTML:'',scrollTop:0,scrollHeight:280,clientHeight:100,open:false,
   querySelector:node,querySelectorAll:()=>[],setAttribute:no,contains:()=>false,addEventListener:no,focus:no,blur:no,close(){this.open=false},
   showModal(){this.open=true},replaceWith:no,append:no,classList:{toggle:no,remove:no,add:no,contains:()=>false},getBoundingClientRect:()=>({top:0,bottom:10})})
  return els.get(id)
 }
 const src={list:structuredClone(rows),viewer:'Derek',key:alice,revision:'d'.repeat(64),requests:0,posts:0,assistants:0}
 const env=vm.createContext({URLSearchParams,AbortController,AbortSignal,Response,crypto,
  location:{pathname:'/',search:'',hash:''},history:{replaceState:no},navigator:{onLine:true},
  window:{scrollX:0,scrollY:0,scrollTo:no,scrollBy:no},addEventListener:no,setTimeout:no,clearTimeout:no,
  localStorage:{getItem:k=>store.get(k),setItem:(k,v)=>store.set(k,v)},setInterval:(f,d)=>timers.push(f),
  document:{querySelector:id=>id==='.listrow.active'?null:node(id),querySelectorAll:()=>[],getElementById:id=>node('#'+id),
    createElement:node,body:node('body'),addEventListener(name,f){(events[name]??=[]).push(f)}},
  fetch:async (url,o={})=>{
   if(o.method==='POST'){src.posts++;throw Error('不允许外发')}
   if(url==='/list'){
    src.requests++
    if(src.denied)return new Response(null,{status:403})
    const headers={'X-Zcz-Viewer-Key':src.key,'X-Zcz-Viewer':src.viewer,'X-Zcz-Revision':src.revision}
    if(src.noChange){assert.equal(o.headers['X-Zcz-Revision'],src.revision);return new Response(null,{status:204,headers})}
    return Response.json({handoffFilter:1,generated:stamp,roles:['Frank','Derek','Henry','值班','待分配'],rows:src.list,directRows:src.directRows},{headers})
   }
   assert.equal(url,mobile?'/mobile':'/assistant');src.assistants++
   return Response.json({ok:true,handoffFilter:1,items:[],history:[],...(src.viewerFallback||{})})
  }})
 const run=c=>vm.runInContext(c,env)
 const click=dataset=>events.click.forEach(f=>f({target:{closest:q=>q==="button,[data-op]"?{dataset}:null}}))
 const inputEvent=(name,el)=>events[name].forEach(f=>f({target:el,preventDefault(){throw Error('不应拦截选图')}}))
 const content=()=>node('#main').innerHTML
 const shown=()=>run("shown.map(r=>r.tail).join(',')")
 const split=script.indexOf("$('#mag').innerHTML")
 run(script.slice(0,split))
 const boot=async()=>{run(script.slice(split));await new Promise(resolve=>setImmediate(resolve))}
 return {run,click,inputEvent,src,node,shown,content,boot,env,timers}
}
async function contactAndPicker(dir){
 const mobile=dir!==__dirname,p=page(dir)
 const current='+97600010200',changed='+97600020200',other='+97600030200'
 Object.assign(p.src.list[1],{phone:current,waLinked:true})
 Object.assign(p.src.list[2],{phone:other,waLinked:false,history:'旧绑定 '+current})
 Object.assign(p.src.list[3],{phone:'+97600040202',waLinked:true}) // 尾号不一致
 p.src.directRows=[sample('0800B','Frank','待核对',{phone:'+97600050800',waLinked:true,directOnly:true,salesVisible:false})]
 await p.boot()
 assert.ok(p.content().includes(current)&&p.content().includes('976-0200'))
 assert.ok(p.content().includes('号码待核'))
 assert.ok(!p.content().includes(other)&&!p.content().includes('+97600040202'))
 for(const view of ['clients','board','demands',mobile?'messages':'latest']){
  p.click({view})
  assert.ok(p.content().includes(current),view)
 }
 for(const q of ['+976 (0001) 0200','976-0001-0200','0097600010200','＋９７６０００１０２００']){
  p.run("searchDesk('"+q+"')")
  assert.equal(p.shown(),'0200')
  assert.doesNotMatch(p.run('deskUrl()'),/0001/)
 }
 p.run("searchDesk('+97600030200')")
 assert.equal(p.shown(),'')
 p.run("searchDesk('+97600050800')")
 assert.equal(p.shown(),'0800B')
 assert.equal(p.run('all.length'),rows.length)
 p.run("searchDesk('+97600010200')")
 p.click({op:'replyChinese'})
 assert.ok(p.node('#detail').innerHTML.includes(current))
 assert.ok(p.run("assistantHTML(rowNow(),'reply')").includes(current))
 p.run("aqState.items=[{id:'sample',key:selected,mode:'draft',text:'draft',state:'queued',updated:'2026-12-25T12:00'}];showAssistantOverview(true)")
 assert.ok(p.node('#aqOverview').innerHTML.includes(current))
 const pane=p.node('#aqPane'),input=p.node('#aqMedia')
 pane.dataset={mode:'reply',client:'976-0200'}
 Object.assign(input,{id:'aqMedia',closest:()=>null})
 const before=p.src.requests
 p.inputEvent('click',input)
 p.src.list[1].next='新待办'
 await p.run('refresh()')
 await p.run('refresh(true)')
 assert.equal(p.src.requests,before)
 assert.equal(p.run('live.deferred'),true)
 assert.equal(p.run('!!aqPicker'),true)
 input.files=[{size:40,type:'image/png'}]
 p.inputEvent('change',input)
 assert.equal(p.run('!!aqPicker'),false)
 assert.equal(p.run("aqDraft(rowNow(),'reply').media.length"),1)
 assert.ok(p.node('#aqFiles').innerHTML.includes('照片 1'))
 assert.equal(p.node('#aqMediaBox').outerHTML,undefined)
 await p.run('refresh()')
 assert.equal(p.run("aqDraft(rowNow(),'reply').media.length"),1)
 p.inputEvent('click',input)
 p.inputEvent('cancel',input)
 assert.equal(p.run('aqState.writing.size'),0)
 p.src.list[1].phone=changed
 await p.run('refresh()')
 p.run("searchDesk('+97600010200')")
 assert.equal(p.shown(),'')
 p.run("searchDesk('+97600020200')")
 assert.equal(p.shown(),'0200')
 assert.ok(p.content().includes(changed))
 assert.ok(!p.content().includes(current))
 assert.equal(p.src.posts,0)
 if(mobile){
  p.src.denied=true
  await p.run('refresh(true)')
  assert.equal(p.run('all.length'),0)
  assert.ok(!p.content().includes(changed))
 }
 console.log((mobile?'团队':'本机')+' · 全号检索、旧号失效、未绑定、手查、选图和取消均通过')
}
async function test(dir){
 await contactAndPicker(dir)
 const mobile=dir!==__dirname,store=new Map()
 const {run,click,src,shown,content,node,boot,timers}=page(dir,store)
 await boot()
 assert.equal(run('live.error'),false)
 assert.equal(run('S.view'),'personal')
 assert.equal(shown(),'0200,0200B,0201,6103')
 assert.match(content(),/Derek 的工作台/)
 assert.match(content(),/重号/)
 assert.match(content(),/新的问题[\s\S]+&lt;new&gt;[\s\S]+双驱动 &lt;示例&gt;/)
 assert.match(content(),/中文待补[\s\S]+سلام/)
 assert.match(content(),/来信内容待核/)
 assert.match(content(),/待译 1 条/)
 assert.doesNotMatch(content(),/<new>|不能显示|旧译文|private|选择我的首页/)
 assert.match(content(),/data-sales="unassigned"[^>]*>待分配<span>2/)
 assert.equal(run("personalIncoming(all[1]).at"),'2026-12-27T10:00:10')
 if(mobile)assert.match(node('#teamTabs').innerHTML,/data-view="personal" aria-current="page"/)
 click({work:'reply'})
 assert.equal(shown(),'0200,0200B')
 click({sales:'Henry'})
 assert.equal(shown(),'0300')
 click({work:'all'})
 assert.equal(shown(),'0300,6107')
 assert.equal(run("deskUrl()"),'/?view=personal&sales=Henry&work=all')
 assert.equal(run("restoreDesk(new URLSearchParams(deskUrl().slice(2))).sales"),'Henry')
 assert.equal(run("restoreDesk(new URLSearchParams('view=personal&sales=constructor&work=invalid')).sales"),'')
 click({sales:'unassigned'})
 assert.equal(shown(),'0500,0400')
 click({key:'976-0400'})
 assert.equal(run("selected"),'976-0400')
 assert.match(node('#stream').innerHTML,/您好[\s\S]*Здравствуйте/)
 assert.match(node('#detail').innerHTML,/返回工作台/)
 click({op:'edit'})
 assert.match(node('#editor').innerHTML,/当前销售分工 · 待分配/)
 assert.match(node('#editor').innerHTML,/name="owner"><option value="" selected>保持原分工/)
 assert.equal(run("const mixed={owner:'Frank',salesOwner:'Derek'};const transfer=(owner,old=mixed,type='edit')=>{const obj={owner};setSalesTransfer(obj,old,type);return obj.transferSales};transfer('Frank')"),true)
 assert.equal(run("transfer('')"),undefined)
 assert.equal(run("transfer('Frank',{...mixed,locked:'人工接手'})"),undefined)
 assert.equal(run("transfer('Frank',{owner:'Frank'})"),undefined)
 assert.equal(run("transfer('Frank',mixed,'msg')"),undefined)
 assert.equal(run("transfer('值班')"),undefined)
 if(mobile)assert.doesNotMatch(content(),/仅在本机记住/)
 for(const name of ['Frank','Derek','Henry'])assert.ok(node('#editor').innerHTML.includes('value="'+name+'"'))
 node('#editor').close()
 click({op:'hide'})
 click({sales:'team'})
 click({work:'all'})
 assert.equal(run('shown.length'),rows.length)
 click({sales:'Derek'})
 click({work:'reply'})
 click({key:'976-0200'})
 click({op:'replyChinese'})
 assert.match(node('#detail').innerHTML,/逐句直译.*不润色.*不增删.*不加问候、问题或条件/)
 assert.doesNotMatch(node('#detail').innerHTML,/填入喀布尔报价|改为先问收车地点|终审|交办本次回复/)
 assert.equal(run('aqBlocked(all[5]).length>0'),true)
 click({op:'hide'})
 await new Promise(resolve=>setImmediate(resolve))
 src.noChange=true
 const assistantCount=src.assistants
 for(let i=0;i<130;i++)await run('refresh()')
 assert.equal(run('live.error'),false)
 assert.equal(src.requests,131)
 if(!mobile){
  for(const f of timers)await f()
  await new Promise(resolve=>setImmediate(resolve))
  assert.ok(src.assistants>assistantCount)
 }
 src.noChange=false
 src.list[1].salesOwner='Henry'
 await run('refresh()')
 assert.equal(shown(),'0200B')
 src.viewer='Henry';src.key=bob
 await run('refresh()')
 assert.equal(run('personalDefault()'),'Henry')
 assert.equal(shown(),'0200,0300')
 assert.equal(src.posts,0)
 assert.equal(store.size,0)
 const unknown=page(dir,store)
 unknown.src.viewer=''
 await unknown.boot()
 assert.match(unknown.content(),/选择我的首页/)
 unknown.click({viewer:'Henry'})
 assert.equal(unknown.run('personalDefault()'),'Henry')
 assert.equal(store.size,mobile?0:1)
 if(!mobile)assert.equal([...store.values()][0],'Henry')
 const again=page(dir,store)
 again.src.viewer=''
 await again.boot()
 assert.match(again.content(),mobile?/选择我的首页/:/Henry 的工作台/)
 const other=page(dir,store)
 other.src.viewer='';other.src.key=bob
 await other.boot()
 assert.match(other.content(),/选择我的首页/)
 const old=page(dir)
 old.src.list=[{...old.src.list[0],salesOwner:undefined}]
 await old.boot()
 assert.equal(old.run('S.view'),mobile?'messages':'latest')
 // A former selection and job disappear immediately. Local unsent text survives only in memory.
 const limited=page(dir)
 await limited.boot()
 const oldKey=limited.src.list[1].key
 limited.click({key:oldKey})
 limited.run("aqDraft(rowNow(),'reply').text='未提交中文';aqState.items=[{key:selected,mode:'reply',id:'old',state:'queued'}]")
 limited.src.list[1].salesVisible=false
 limited.src.list[2].salesVisible=undefined
 await limited.run('refresh()')
 assert.equal(limited.run('all.length'),rows.length-2)
 assert.equal(limited.run('aqState.items.length'),0)
 assert.equal(limited.run("aqState.drafts.get('"+oldKey+"|reply').text"),'未提交中文')
 assert.equal(limited.run("aqState.drafts.get('"+oldKey+"|reply').context"),null)
 assert.equal(limited.run('selected'),"")
 assert.equal(limited.run('all.some(r=>r.sameTail.length)'),false)
 for(const view of ['clients','plan','analysis','demands',mobile?'messages':'latest','board']){
   limited.click({view})
   assert.doesNotMatch(limited.content(),/新的问题|976-0200|旧译文/)
 }
 limited.src.list=[]
 await limited.run('refresh()')
 assert.equal(limited.run('all.length+tree.length+shown.length'),0)
 assert.equal(limited.run('live.error'),false)
 const privateCase=page(dir)
 privateCase.src.directRows=[sample('4400B','Derek','待核对',{directOnly:true,salesVisible:false,model:'手动特例',
   kind:'待核',stage:'待核',guard:'',lastCheck:'verify',timeState:'未入索引',waLinked:true,replyAccess:'once',history:'旧记录无法展开'})]
 await privateCase.boot()
 assert.equal(privateCase.run('all.length'),rows.length)
 assert.doesNotMatch(privateCase.content(),/手动特例/)
 for(const q of ['4400','4400B','四四零零']){
   privateCase.run("searchDesk('"+q+"')")
   assert.equal(privateCase.shown(),'4400B')
 }
 for(const q of ['手动特例','976-4400']){
   privateCase.run("searchDesk('"+q+"')")
   assert.equal(privateCase.shown(),'')
 }
 // 仅生成时间变化时保留手查档案的车型和同尾号标记，搜索和代回仍可用。
 await privateCase.run('refresh(true)')
 privateCase.run("searchDesk('976-4400B')")
 assert.equal(privateCase.shown(),'4400B')
 assert.equal(privateCase.run('rowNow().directOnly'),true)
 assert.equal(privateCase.run('aqOnce(rowNow())&&!aqBlocked(rowNow())'),true)
 assert.equal(privateCase.run('Array.isArray(rowNow().sameTail)'),true)
 assert.doesNotMatch(privateCase.run('deskUrl()'),/4400/)
 privateCase.click({op:'replyChinese'})
 assert.match(privateCase.node('#detail').innerHTML,/代我回复/)
 privateCase.src.directRows=[]
 await privateCase.run("refresh()")
 assert.equal(privateCase.shown(),'')
 assert.doesNotMatch(privateCase.content(),/手动特例/)
 const lookup=page(dir)
 const image={id:'e'.repeat(64),kind:'image',size:19,mime:'image/jpeg'}
 const historyOnly={directOnly:true,salesVisible:false,lookupOnly:true,replyAccess:'blocked',waLinked:true}
 lookup.src.list.push(sample('6175','Henry','待人工回复',{phone:'+97655556175',waLinked:true}))
 lookup.src.directRows=[
  sample('6175B','Frank','待核对',{...historyOnly,model:'查阅档甲',phone:'+97644446175',
   dialog:[line('2026-12-27T09:01',{side:'out',media:[image],zh:'配文示范'}),line('2026-12-27T09:02',{original:'',zh:'',mediaMissing:'video'})]}),
  sample('6175','Derek','等客户',{...historyOnly,code:'93',key:'93-6175',model:'查阅档乙',phone:'+93755556175'})]
 await lookup.boot()
 const total=lookup.run('all.length')
 assert.equal(total,rows.length+1)
 assert.doesNotMatch(lookup.content(),/查阅档|44446175/)
 lookup.run("go('clients',{code:'992',owner:'Derek',priority:'C'})")
 for(const q of ['6175','六一七五','六 一 七 五','尾号６１７５']){
  lookup.run("searchDesk('"+q+"')")
  assert.equal(lookup.run("shown.map(r=>r.key).join(',')"),'93-6175,976-6175,976-6175B')
  assert.equal(lookup.run('selected'),'')
  assert.match(lookup.content(),/核对完整号码/)
  for(const phone of ['+97655556175','+97644446175','+93755556175'])assert.ok(lookup.content().includes(phone))
  assert.equal(lookup.run('all.length'),total)
 }
 lookup.click({key:'976-6175B'})
 assert.equal(lookup.run('rowNow().model'),'查阅档甲')
 assert.match(lookup.node('#detail').innerHTML,/仅供查阅/)
 assert.doesNotMatch(lookup.node('#detail').innerHTML,/记录跟进|用中文回复|中文助手|补录对话|data-op="star"/)
 assert.equal(lookup.run('aqAllowed(rowNow())'),false)
 if(dir!==__dirname){
  assert.match(lookup.node('#stream').innerHTML,/查看图片/)
  assert.match(lookup.node('#stream').innerHTML,/视频待补/)
  assert.match(lookup.node('#stream').innerHTML,/配文示范/)
  assert.match(lookup.node('#chatStats').textContent,/历史未核全/)
 }
 for(const op of ['edit','star','wa','replyChinese','addmsg'])lookup.click({op})
 assert.equal(lookup.run("tab==='chat'&&!ed.open&&!stars.has(selected)"),true)
 assert.equal(lookup.src.posts,0)
 lookup.run("searchDesk('+976 4444 6175')")
 assert.equal(lookup.shown(),'6175B')
 lookup.run("searchDesk('六一七五B')")
 assert.equal(lookup.shown(),'6175B')
 lookup.run("searchDesk('查阅档甲')")
 assert.equal(lookup.shown(),'')
 lookup.run("searchDesk('93-6175')")
 assert.equal(lookup.run('rowNow().model'),'查阅档乙')
 lookup.src.directRows[1].replyAccess='open'
 await lookup.run('refresh(true)')
 assert.equal(lookup.shown(),'')
 assert.equal(lookup.run('all.length'),total)
 assert.equal(lookup.src.posts,0)
 console.log(dir===__dirname?'本机':'团队','· 四位尾号、中文数字、跨部门重号、查阅限制和撤权通过')
 const empty=page(dir)
 empty.src.list=[]
 await empty.boot()
 assert.match(empty.content(),/暂时没有客户档案/)
 if(mobile){
  const mismatch=page(dir)
  mismatch.src.viewerFallback={viewerKey:bob,viewerOwner:'Henry'}
  await mismatch.boot()
  assert.equal(mismatch.src.assistants,1)
  assert.equal(mismatch.src.requests,2)
  assert.equal(mismatch.run('aqState.loaded'),false)
  mismatch.src.viewerFallback={viewerKey:alice,viewerOwner:'Derek'}
  await mismatch.run('loadAssistant()')
  assert.equal(mismatch.run('aqState.loaded'),true)
  const alt=page(dir)
  alt.src.viewer='';alt.src.key=''
  alt.src.viewerFallback={viewerKey:alice,viewerOwner:'Frank'}
  await alt.boot()
  assert.match(alt.content(),/Frank 的工作台/)
  alt.src.denied=true
  await alt.run('refresh()')
  assert.equal(alt.run('D'),null)
  assert.equal(alt.run('all.length'),0)
  assert.doesNotMatch(alt.content(),/工作台.*待人工回复|Здравствуйте/)
 }
 console.log((mobile?'团队':'本机')+' · 首页、账号、切换、转派、双语、保护、旧版、空档案、连续 130 次刷新通过')
}
;(async()=>{await test(__dirname);if(process.argv[2])await test(process.argv[2])})().catch(err=>{console.error(err);process.exitCode=1})
