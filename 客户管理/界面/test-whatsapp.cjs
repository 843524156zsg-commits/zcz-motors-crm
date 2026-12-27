// Synthetic records only. No connection to CRM, WhatsApp, browser, or actual contacts.
const assert=require('node:assert/strict')
const fs=require('node:fs'),vm=require('node:vm')
const ui=new Map()
function element(selector){
 if(!ui.has(selector))ui.set(selector,{value:'',checked:false,disabled:false,textContent:'',innerHTML:'',
  addEventListener(type,f){this['on'+type]=f},replaceChildren(){this.innerHTML=''}})
 return ui.get(selector)
}
const ed={querySelector:element,open:false,showModal(){this.open=true},addEventListener(){},removeEventListener(){}}
const ctx=vm.createContext({document:{addEventListener(){}},D:{},OFFLINE:false,ed,all:[],dirty:false,busy:false,loading:false,
 ico:()=>'',E:s=>s,searchFields:r=>r.key,render(){},confirm:()=>true})
vm.runInContext(fs.readFileSync(__dirname+'/whatsapp.js','utf8'),ctx)
const plan=ctx.waContactPlan
const row=(tail,extra={})=>({code:'976',tail,key:'976-'+tail,dialog:[],...extra})
const num=(t,p='8050')=>'+976'+p+t
const first='Please show the blue pickup beside the white one.'
const proof={side:'in',original:first,kind:'对照译文'}
const same=row('4123',{dialog:[proof]})
const input=num('4123')+'\t12:31\t'+first
const m=(rows,raw,n)=>plan(rows,raw,{full:true,expected:n})
assert.equal(plan([same],num('4123')).matches.length,0)
assert.equal(plan([same],input).matches[0].proof,true)
assert.equal(m([same],num('4123'),1).matches[0].proof,false)
assert.equal(m([same],num('4123')+'\tHi\n'+input,1).total,1)
assert.equal(m([same],num('4123')+'\tHi\n'+input,1).matches[0].proof,true)
assert.equal(m([same],num('4123')+'\tHi\n'+input,2).matches.length,0)
assert.equal(m([same],input+'\nMissing number',1).matches.length,0)
assert.equal(m([same],num('4123','150'),1).matches.length,0)
assert.equal(m([same],num('4123')+'\n'+num('4123','8060'),2).matches.length,0)
assert.equal(m([same,row('4123B')],input,1).matches.length,0)
assert.equal(m([row('4123B')],input,1).matches.length,0)
assert.equal(m([row('4123B',{dialog:[proof]})],input,1).matches.length,1)
assert.equal(m([row('4123',{alias:'Named contact'})],input,1).matches.length,0)
assert.equal(m([row('4123B',{dialog:[proof]}),row('4125',{dialog:[proof]})],input,1).matches.length,0)
assert.equal(m([row('4123',{phone:num('4123','8010')})],input,1).matches.length,0)
assert.equal(m([row('4123',{phone:num('4123'),waLinked:true})],input,1).matches.length,0)
assert.equal(m([same,row('4124',{phone:num('4123')})],input,1).matches.length,0)
for(const state of ['未发','草稿','待核','发送失败']){
 assert.equal(plan([row('4123',{dialog:[{...proof,state}]})],input).matches.length,0)
}
const group=m([same,row('4124',{phone:num('4124'),waLinked:true}),row('4125'),row('4126B')],input+'\n'+num('4126')+'\n'+num('4124')+'\n'+num('4127'),4)
assert.deepEqual(Object.values(group.groups).map(g=>g.length),[1,1,1,1,1])
const report=ctx.waContactReport(group)
assert.doesNotMatch(report,/\+\d+|8050|Please|pickup/)
for(const marker of ['已核对','已关联','待核','只有 WhatsApp','仅 CRM','976-4123','976-4124','976-4125','976-4126B','976-4127'])assert.ok(report.includes(marker))
const manualPlan=ctx.waManualPlan
const mA=row('4123A',{model:'Model A',need:'Caller +976 8050 4123 requested the blue pickup',alias:'SensitiveAlias'})
const mB=row('4123B',{model:'Model B',need:'Passenger van'})
const manualA='976-4123A\t'+num('4123')+'\tSensitiveAlias +976 8050 4123 · 报价的蓝色皮卡 · user@example.test'
const manualB='976-4123B\t'+num('4123','8060')+'\t复核依据为前天的客车询盘'
const manualText=manualA+'\n'+manualB
const manual=manualPlan([mA,mB],manualText)
assert.equal(manual.matches.length,2)
assert.equal(manual.matches[1].key,'976-4123B')
assert.equal(manual.matches[1].phone,num('4123','8060'))
assert.match(manual.groups.verified[0].evidence,/蓝色皮卡/)
assert.match(manual.groups.verified[0].summary,/Model A/)
assert.doesNotMatch(JSON.stringify(manual.groups),/\+976|8050|8060|SensitiveAlias|user@example/)
assert.doesNotMatch(ctx.waContactReport(manual),/蓝色皮卡|Model A|8050|8060/)
assert.equal(plan([mA,mB],manualText).matches.length,0)
assert.equal(manualPlan([mA,mB],manualA+'\n'+manualA).matches.length,0)
assert.equal(manualPlan([mA,mB],manualText.replace('8060','8050')).matches.length,0)
assert.equal(manualPlan([mA,mB],manualText.replace('4123B','4123A')).matches.length,0)
assert.equal(manualPlan([mA,mA],manualA).matches.length,0)
assert.equal(manualPlan([mA,mB],manualA.replace('4123A','4123')).matches.length,0)
assert.equal(manualPlan([mA,mB],manualA.replace('+976','+992')).matches.length,0)
assert.equal(manualPlan([mA,mB],manualA.replace('80504123','80504232')).matches.length,0)
assert.equal(manualPlan([mA,mB],manualA.replace('80504123','804123')).matches.length,0)
assert.equal(manualPlan([mA,mB],manualA.split('\t').slice(0,2).join('\t')).matches.length,0)
assert.equal(manualPlan([mA,mB],manualA.split('\t').slice(0,2).join('\t')+'\t已核对').matches.length,0)
assert.equal(manualPlan([{...mA,phone:num('4123','8000')}],manualA).matches.length,0)
assert.equal(manualPlan([mA,{...mB,phone:num('4123')}],manualA).matches.length,0)
assert.equal(manualPlan([{...mA,phone:num('4123'),waLinked:true}],manualA).groups.linked.length,1)
async function exercise(){
 const all=[same,row('4124',{phone:num('4124'),waLinked:true}),row('4125'),row('4126')]
 ctx.all=all
 const calls=[]
 ctx.fetch=async(path,options)=>{
  assert.equal(path,'/phone')
  const body=JSON.parse(options.body)
  calls.push(body)
  return {ok:true,json:async()=>({ok:true,waLinked:true,...body})}
 }
 ctx.waReviewContacts()
 element('textarea').value=input+'\n'+num('4124')+'\n'+num('4125')+'\n'+num('4126')
 element('#waFull').checked=true; element('#waExpected').value='4'
 element('#waPreview').onclick()
 assert.doesNotMatch(element('#waHits').innerHTML,/\+\d+|8050|Please|pickup/)
 assert.match(element('#waHits').innerHTML,/发送前须核对原会话/)
 all[3].phone=num('4126','9001') // Concurrent binding appeared after preview.
 await element('#waCommit').onclick()
 assert.deepEqual(calls,[{key:'976-4123',phone:num('4123'),previous:''},{key:'976-4125',phone:num('4125'),previous:''}])
 assert.equal(all[1].phone,num('4124'))
 assert.equal(all[3].phone,num('4126','9001'))
 await element('#waCommit').onclick()
 assert.equal(calls.length,2)
 ctx.all=[mA,mB]
 const userMode=element('#waManual'),button=element('#waCommit'),preview=element('#waPreview'),area=element('textarea')
 userMode.checked=true;userMode.onchange()
 assert.equal(element('#waFull').checked,false)
 area.value=manualText
 preview.onclick()
 assert.equal(button.disabled,false)
 assert.equal(area.value,'')
 assert.match(element('#waHits').innerHTML,/蓝色皮卡/)
 assert.match(element('#waHits').innerHTML,/Model A/)
 assert.doesNotMatch(element('#waHits').innerHTML,/\+976|8050|8060|SensitiveAlias|user@example/)
 userMode.checked=false
 await button.onclick()
 assert.equal(calls.length,2)
 userMode.checked=true;userMode.onchange()
 preview.onclick()
 await button.onclick()
 assert.deepEqual(calls.slice(2),[{key:'976-4123A',phone:num('4123'),previous:''},{key:'976-4123B',phone:num('4123','8060'),previous:''}])
 assert.equal(userMode.checked,false)
 assert.equal(button.disabled,true)
 console.log('Manual exact-key review, separate opt-in, redaction and no-overwrite checks passed')
 console.log('Synthetic WhatsApp review, collision handling, masking, no-overwrite and submit checks passed')
}
exercise().catch(err=>{console.error(err);process.exitCode=1})
