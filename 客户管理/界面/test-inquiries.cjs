// 只用合成客户，分别加载两端工作台的源脚本。无需登录、联网或数据库。
const vm=require('node:vm')
const assert=require('node:assert/strict')
const {readFileSync}=require('node:fs')
const {join}=require('node:path')
for(const dir of [__dirname,join(__dirname,'../手机私有版/ui/workbench')]){
 const listeners={},els=new Map()
 function el(k){
   if(!els.has(k))els.set(k,{value:'',open:false,addEventListener(){},showModal(){this.open=true},close(){this.open=false},
     classList:{remove(){},toggle(){}},focus(){},reportValidity(){return true}})
   return els.get(k)
 }
 const env=vm.createContext({OFFLINE:{generated:'2026-12-25T20:00:00+13:00'},URLSearchParams,
    location:{pathname:'/'},addEventListener(){},window:{},document:{querySelector:el,
     addEventListener(n,cb){listeners[n]=cb},body:el('body')}})
 const script=['markets','insights','whatsapp','desk','assistant','app'].map(n=>readFileSync(join(dir,n+'.js'),'utf8')).join('\n')
 const run=s=>vm.runInContext(s,env)
 run(script.slice(0,script.indexOf("$('#mag').innerHTML")))
 run(`D={roles:['值班']};tree=[{code:'976'}]
   all=['A','B','C','D','D','C'].map((g,i)=>({priority:g,key:'id'+i,code:i===4?'992':'976',tail:'000'+i,
     groups:['Camry','Other'],specs:{},category:i===0?'reply':'waiting',latest:'2026-12-25T22:10',rank:1,search:'camry'+i,
     firstInquiryStatus:i===5?'excluded':i===2?'unknown':'dated',
     firstInquiry:i===2||i===5?'':i===0?'2026-12-24':'2026-12-25'}))
   render=()=>{shown=getRows().filter(r=>check(r,S.queue))};render()`)
 const click=dataset=>listeners.click({target:{closest(){return {dataset}}}})
 assert.equal(run('shown.length'),1)
 assert.equal(run('inquiryCounts(all).get(today())'),3)
 assert.equal(run('inquiryCounts(all).get("unknown")'),1)
 assert.equal(run('inquiryCounts(all).get("excluded")'),1)
 assert.match(run('gradeToolbar()'),/今日新增 <b>3<\/b>/)
 assert.match(run('filterHTML()'),/D · 一般/)
 click({grade:'D'})
 assert.equal(run('shown.length'),2)
 assert.equal(run('S.queue'),'all')
 click({op:'inquiries'})
 assert.match(el('#editor').innerHTML,/今天 · 2026-12-25<\/span><b>2 人/)
 el('#inquiryDate').value='2026-12-25'
 click({op:'inquiryFind'})
 assert.equal(run('shown.length'),2)
 click({region:'976'})
 assert.equal(run('shown.length'),1)
 run("searchDesk('camry3')")
 assert.equal(run('shown[0].key'),'id3')
 assert.equal(run('S.priority'),'D')
 assert.equal(run('S.inquiry'),'2026-12-25')
 assert.equal(run("deskUrl().includes('camry3')"),false)
 run("searchDesk('camry4')")
 assert.equal(run('shown.length'),0)
 click({op:'clear'})
 assert.equal(run('shown.length'),5)
 click({inquiry:'unknown'})
 assert.equal(run('shown[0].key'),'id2')
 click({inquiry:'excluded'})
 assert.equal(run('shown[0].key'),'id5')
 click({inquiry:'2026-02-30'})
 assert.equal(run('S.inquiry'),'excluded')
 click({inquiry:'2026-12-23'})
 assert.equal(run('shown.length'),0)
 click({inquiry:''})
 assert.equal(run('shown.length'),5)
 assert.equal(run("priority({...all[3],gradeReason:'<script>'}).includes('<script>')"),false)
 assert.equal(run("all.map(r=>r.priority).includes('D')"),true)
}
console.log('电脑及手机 ABCD 等级、日期去重、日期待核、非询盘、跨条件搜索、清除测试通过')
