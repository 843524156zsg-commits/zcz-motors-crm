'use strict'
// 仅使用模拟页面和合成对话。无网络、外发或磁盘写入。
// 可通过标准输入提供只读数据，在内存中检查全表。不会输出客户原文。
const {readFileSync}=require('node:fs')
const {join}=require('node:path')
const vm=require('node:vm')
const assert=require('node:assert/strict')
const panels=new Map()
function element(selector){
 if(!panels.has(selector))panels.set(selector,{
  innerHTML:'',dataset:{},addEventListener(){},setAttribute(){},focus(){this.focused=true},
  querySelectorAll(){return []},querySelector:element
 })
 return panels.get(selector)
}
const env=vm.createContext({
 document:{querySelector:element,addEventListener(){}},OFFLINE:null,
 addEventListener(){},fetch(){throw Error('测试不允许调用服务')}
})
const call=code=>vm.runInContext(code,env)
const phone=process.argv.includes('--phone')
const source=phone?join(__dirname,'../手机私有版/ui/workbench'):__dirname
const scripts=['markets.js','insights.js','whatsapp.js','desk.js','assistant.js','app.js'].map(name=>readFileSync(join(source,name),'utf8')).join('\n')
call(scripts.slice(0,scripts.indexOf("$('#mag').innerHTML")))
call('D={};loadAssistant=()=>{};detailNavigator=()=>"";aqState.loaded=true')
function prepare(r){
 env.r=r
 panels.clear()
 call("selected=r.key;all=[r];tab='chat';cq=cs='';detail()")
}
const line={side:'in',at:'2026-12-25T15:35',original:'Hello!',zh:'您好！',kind:'摘录译文',source:'记录 · 原记录：隐藏摘要'}
const r={key:'992-1234',tail:'1234',code:'992',category:'progress',model:'意向车',sameTail:[],
  next:'内部跟进',need:'需求摘要',lastOut:'2026-12-25T15:46',dialog:[
  {...line,at:'2026-12-25T15:46',side:'out',kind:'沟通摘要',zh:'交车摘要'},
  {...line,at:'2026-12-25T15:44',side:'out',kind:'对照译文',original:'Welcome!',zh:'欢迎！',state:'已送达'},
  {...line,at:'2026-12-25T15:38',side:'note',zh:'内部说明'},
  {...line,at:'2026-12-25T15:37',side:'out',state:'待发',zh:'未发内容'},
  {...line,at:'2026-12-25T15:36',kind:'语音听译',original:'',zh:'多少价？'},
  {...line,at:'2026-12-25T15:32',kind:'来信译文',original:'',zh:'只见贴图标记'},
  line]}
prepare(r)
const stream=()=>element('#stream').innerHTML
const detail=()=>element('#detail').innerHTML
assert.match(detail(),/完整对话.*客户摘要/)
assert.match(detail(),/用中文回复/)
assert.doesNotMatch(detail(),/内部跟进|需求摘要/)
assert.match(stream(),/您好！[\s\S]*多少价？[\s\S]*欢迎！/)
assert.match(stream(),/我方回复缺逐句译文/)
assert.match(stream(),/未留逐字稿/)
assert.doesNotMatch(stream(),/交车摘要|Hello|Welcome|隐藏摘要|内部说明|未发内容|只见贴图标记/)
call("cs='pair';chatUpdate()")
assert.match(stream(),/Hello!/)
assert.match(stream(),/Welcome!/)
assert.doesNotMatch(stream(),/交车摘要|隐藏摘要|内部说明/)
call("cs='pairout';chatUpdate()")
assert.match(stream(),/Welcome!/)
assert.doesNotMatch(stream(),/Hello!/)
call("tab='summary';detail()")
assert.match(detail(),/交车摘要/)
assert.match(detail(),/内部跟进/)
assert.match(detail(),/需求摘要/)
prepare({...r,dialog:[r.dialog[0]]})
assert.match(stream(),/暂无逐句译文/)
assert.doesNotMatch(stream(),/交车摘要|Hello!/)
for(const [guard,locked] of [['待核',true],['人工',true],['',false]]){
 prepare({...r,guard})
 element('#aqPane').dataset={client:r.key,mode:'reply'}
 call('openChineseReply()')
 assert.match(detail(),/data-mode="reply"/)
 assert.match(detail(),locked?/可切换到「提问」或「只拟稿」/:/点击即授权.*可含报价.*WhatsApp/)
 assert.equal(element('#aqText').focused,true)
 call("aqDraft(r,'reply').text='已填中文内容';assistantButtons()")
 assert.doesNotMatch(detail(),/aqConfirm|仅授权本次/)
 assert.equal(element('[data-aq="submit"]').disabled,locked)
}
// 权限须与原有判断一致。所有场景仅操作内存控件。
function replyPanel(flags){
 call('aqState.items=[];aqState.drafts.clear()')
 prepare({...r,...flags})
 element('#aqPane').dataset={client:r.key,mode:'reply'}
 call("openChineseReply();aqDraft(r,'reply').text='模拟输入';assistantButtons()")
}
const submitDisabled=()=>element('[data-aq="submit"]').disabled
const blockedHint=()=>element('#aqBlocked').textContent
for(const [flags,why] of [
 [{category:'manual'},/人工接手.*负责人/],
 [{category:'manual',replyAccess:'once'},/人工接手.*负责人/],
 [{guard:'身份不明',replyAccess:'once'},/身份待核/],
 [{guard:'已拒绝',replyAccess:'once'},/不再联系/],
 [{replyAccess:'once',phone:'+99200001234',waLinked:false},/未核实关联/],
 [{replyAccess:'open',stage:'身份待核'},/身份待核/],
 [{category:'stop'},/停止跟进.*不再联系/],
 [{category:'done'},/跟进已完成/],
 [{guard:'暂停',lastSide:'out'},/暂停.*跟进提醒/],
 [{guard:'待核'},/待核.*收发记录/],
 [{guard:'重号待核'},/重号待核.*完整号码/],
 [{guard:'旧价'},/旧价.*现价/],
 [{lastProtected:true},/档案限制代回/],
 [{locked:'明确暂停',replyAccess:'once'},/明确暂停.*等待/],
 [{kind:'正文未同步'},/来信内容待核.*手机 WhatsApp/],
 [{kind:'核我方发送'},/我方消息状态待核.*实发时间/],
 [{lastCheck:'protected',lastWhy:'我方消息待核发送，仅供核对，勿重复发送'},/我方消息状态待核/],
 [{replyAccess:'blocked',phone:'+99200001234',waLinked:false},/未核实关联.*客户资料/],
 [{replyAccess:'blocked',pendingReceipt:true},/回执待核/],
 [{replyAccess:'blocked',need:'人工接手'},/档案限制代回.*跟进提醒/]
]){
 replyPanel(flags)
 assert.match(blockedHint(),why)
 assert.doesNotMatch(blockedHint(),/99200001234|可推进/)
 assert.equal(detail().split(blockedHint()).length,2)
 assert.doesNotMatch(detail(),/点击即授权/)
 assert.equal(submitDisabled(),true)
 for(const mode of ['ask','draft']){
  element('#aqPane').dataset.mode=mode
  env.mode=mode
  call("aqDraft(r,mode).text='模拟内部任务';assistantButtons()")
  assert.equal(submitDisabled(),false)
 }
}
for(const replyAccess of ['once','open']){
 const tick={category:'hold',guard:'待核',lastSide:'unknown',lastCheck:'protected',lastProtected:true,
    pendingReceipt:true,receipt:'已发送',replyAccess}
 replyPanel(tick)
 assert.equal(submitDisabled(),false)
 assert.equal(blockedHint(),'')
 assert.match(detail(),/上一条已发送（单勾），暂未确认送达。可发送新内容/)
 assert.doesNotMatch(detail(),/先查看 WhatsApp|已核对新记录|终审|勾选本次/)
 for(const extra of [{category:'stop'},{category:'manual'},{guard:'错号'},{stage:'待发送'},{kind:'身份待核'},{locked:'明确暂停'}]){
  replyPanel({...tick,...extra})
  assert.equal(submitDisabled(),true)
 }
}
for(const lastSide of ['in','out']){
 replyPanel({category:'hold',guard:'表内暂停',lastCheck:'protected',replyAccess:'once',
  lastSide,lastIn:lastSide==='in'?'2026-12-25T15:48':'2026-12-25T15:35'})
 assert.equal(submitDisabled(),false)
 assert.match(detail(),/自动跟进仍暂停.*单独交办一条回复或补充消息/)
 assert.doesNotMatch(detail(),/未回复的新来信|交办这条来信/)
}
for(const [state,status] of [['queued','排队中'],['claimed','处理中'],['uncertain','发送待核']]){
 env.state=state
 call("aqState.items=[{key:r.key,mode:'reply',state}];assistantButtons()")
 assert.equal(submitDisabled(),true)
 assert.match(blockedHint(),new RegExp(status))
 assert.equal(element('.aqOnce').hidden,true)
 assert.match(element('#aqSendHelp').textContent,/只拟稿/)
}
if(phone){
 call("aqState.items=[{key:r.key,mode:'reply',state:'queued',phoneStage:'waiting'}];assistantButtons()")
 assert.match(blockedHint(),/待同步到 Mac/)
}
call("aqState.items=[{key:r.key+'B',mode:'reply',state:'claimed'}];assistantButtons()")
assert.equal(submitDisabled(),false)
assert.equal(element('.aqOnce').hidden,false)
assert.match(element('#aqSendHelp').textContent,/点击即授权/)
assert.equal(blockedHint(),'')
call('OFFLINE={generated:"2026-12-25"}')
prepare({...r,waLinked:true,phone:'+99255551234',edits:[],groups:[],specs:{}})
assert.doesNotMatch(detail(),/用中文回复|中文助手|99255551234/)
assert.equal(call('waNumber(r)'),'')
assert.doesNotMatch(call('waIdentity(r)+searchFields(r)+profile(r)'),/99255551234/)
console.log(phone?'手机网页':'电脑网页','中文对话、摘要隔离、双语、代回提示、一次授权、交办状态及离线检查通过')
if(process.argv.includes('--stdin')){
 call('OFFLINE=null')
 const data=JSON.parse(readFileSync(0,'utf8'))
 env.data=data;call("marketTree(data);prepareDesk(data)")
 let n=0,summaryOnly=0
 for(const item of data){
  prepare(item)
  const count=call('chatLines(r).length')
  if((stream().match(/class="msg /g)||[]).length!==count)throw Error('译文计数不一致')
  if(stream().includes('class="foreign"')||stream().includes('原记录：'))throw Error('中文视图包含外语或摘要')
  if(!count)summaryOnly++
  n+=count
  call("cs='pair';chatUpdate();tab='summary';detail()")
 }
 console.log({total:data.length,translated:n,withoutDialogue:summaryOnly})
}
