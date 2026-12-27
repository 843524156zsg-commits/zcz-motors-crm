// node --test test_mobile_sync.mjs. All HTTP is simulated and all CRM writes are temporary.
import {test} from 'node:test'
import assert from 'node:assert/strict'
import {execFileSync} from 'node:child_process'
import {createHash,randomUUID} from 'node:crypto'
import {EventEmitter} from 'node:events'
import {mkdtempSync,mkdirSync,rmSync,writeFileSync} from 'node:fs'
import {join} from 'node:path'
import {tmpdir} from 'node:os'
import {synchronize} from './手机同步.mjs'

const auth={site:'appgprj_00000000000000000000000000000000',
 live:'https://crm.example.invalid',
 access:'owner-only',owner:' TEST@Example.Invalid ',token:'offline-test'}
const sha=s=>createHash('sha256').update(s).digest('hex')
const key='992-1234',phone='+992123451234'
const version={ver:0,revision:'a'.repeat(18)}
const row={key,salesVisible:true,ver:0,stamp:'private',mobileRevision:version.revision,edits:[{phone}],acts:[{}],
 dialog:[{original:'Call '+phone,zh:'联系 +992 (12) 345-1234 / 992123451234，本地 12 345-1234，2026-12-25'}]}
const meta={key,...version,phone,waLinked:true,replyAccess:'open'}
const action={id:randomUUID(),op:'save',body:{key,create:true,category:'progress',priority:'B',
 owner:'采购',model:'测试车',need:'请核实',next:'核价',note:'测试客户',phone}}
const task={id:'aq_'+'f'.repeat(20),key,mode:'ask',state:'queued',text:'测试 '+phone,
 answer:'测试 +93 700 001 234',firstAdModel:'待核',_binding:'本机私有',nonce:'本机私有'}
function fake({results=[{id:action.id,key,ok:true}],rows=[row],extras=[meta],jobs=[task]}={}){
 return (_,args,{input})=>{
  if(args[1]==='-c')return JSON.stringify({handoffFilter:1,rows,generated:'2026-12-25T10:23:44+13:00'})
  assert.equal(args[1],'mobile_actions.py')
  if(args[2]==='export')return JSON.stringify({rows:extras,items:jobs})
  assert.ok(JSON.parse(input).items.length)
  return JSON.stringify({results})
 }
}
function transport(items,override={}){
 const calls=[]
 function request(url,{headers,method},reply){
  const req=new EventEmitter()
  req.destroy=error=>{if(error)req.emit('error',error)}
  req.setTimeout=(_,cb)=>req.timeout=cb
  req.end=body=>{
   assert.equal(method,'POST')
   const route=url.split('/').at(-1)
   assert.equal(url,auth.live+'/internal/'+route)
   assert.equal(headers['X-Zcz-Owner'],sha('zcz-view-1/test@example.invalid'))
   assert.equal(headers['X-Zcz-Format'],'zcz-view-1')
   assert.equal(headers['X-Zcz-Digest'],sha(body))
   assert.equal(headers['Content-Length'],String(body.length))
   assert.equal(headers['Content-Type'],'application/json')
   assert.equal(headers['OAI-Sites-Authorization'],'Bearer '+auth.token)
   const data=JSON.parse(body)
   calls.push({route,data})
   let result
   if(route==='pull'){
    assert.deepEqual(data,{})
    result={ok:true,items}
   }else if(route==='history-media'){
    result={ok:true,id:data.id,part:data.part}
   }else{
    assert.equal(route,'publish')
    result={ok:true,digest:sha(body),generated:data.generated,count:data.rows.length,
     entries:data.rows.reduce((n,r)=>n+r.dialog.length,0),accepted:data.mobileResults.length}
   }
   if(override.timeout===route){req.timeout();return}
   const res=new EventEmitter()
   res.statusCode=override.status||200
   res.setEncoding=()=>{}
   reply(res)
   const str=JSON.stringify({...result,...override[route]})
   for(let i=0;i<str.length;i+=180)res.emit('data',str.slice(i,i+180))
   res.emit('end')
  }
  return req
 }
 return {request,calls}
}

test('history attachments stay with the right phone, lookup-only never gets work or reply rights',async()=>{
 const raw=Buffer.alloc(262146,73)
 const f={id:sha(raw),size:raw.length,kind:'image',mime:'image/jpeg'}
 const t={...row,lookupOnly:true,directOnly:true,salesVisible:false,dialog:[{side:'in',media:[f]}]}
 for(const fail of ['wrong key','wrong hash','']){
  const {calls,request}=transport([])
  const run=(cmd,args,opts)=>{
   if(args[1]==='-c')return JSON.stringify({handoffFilter:1,rows:[],directRows:[t],generated:'2026-12-25T10:23:44+13:00'})
   if(args[1]!=='history_media.py')return fake()(cmd,args,opts)
   const q=JSON.parse(opts.input)
   assert.equal(q.key,key)
   const b=Buffer.from(raw.subarray(q.part*262144,(q.part+1)*262144))
   if(fail==='wrong hash')b[0]++
   return JSON.stringify({...f,...q,key:fail==='wrong key'?'93-0000':key,total:2,data:b.toString('base64')})
  }
  const info=await synchronize(auth,{run,request})
  const p=calls.at(-1).data
  assert.equal(p.directRows[0].replyAccess,'blocked')
  assert.equal(p.mobileItems.length,0)
  assert.equal(calls.filter(x=>x.route==='history-media').length,fail?0:2)
  assert.equal(info.mediaPending,fail?1:undefined)
  const line=p.directRows[0].dialog[0]
  if(fail){assert.equal(line.mediaMissing,'image');assert.equal(line.media,undefined)}
  else assert.deepEqual(line.media,[f])
 }
})

test('owner-only and exact target checks precede every operation, dry-run never pulls',async()=>{
 const blocked=()=>assert.fail('no real network or local CRM')
 for(const field of [{site:'wrong'},{live:'wrong'},{owner:' '},{access:'public'},{token:null}]){
  await assert.rejects(synchronize({...auth,...field},{run:blocked,request:blocked}),/本人私有/)
 }
 for(const members of [['test@example.invalid'],['first@example.invalid','FIRST@example.invalid']]){
  await assert.rejects(synchronize({...auth,members,access:'owner-and-operators'},
   {run:blocked,request:blocked}),/查看权限/)
 }
 const result=await synchronize(auth,{dry:true,request:blocked,run:fake()})
 assert.deepEqual(result,{dry:true,count:1,entries:1})
})

test('pull before publish, headers, large responses, private verified phone only',async()=>{
 const a={id:randomUUID(),op:'assistant',body:{key,...version,text:'长'.repeat(3600),mode:'ask'}}
 const t=transport([{...a,created:'ignored'}])
 const run=fake({results:[{id:a.id,key,ok:true,item:task}]})
 const result=await synchronize(auth,{...t,run:(p,args,opts)=>{
  if(opts.input)assert.deepEqual(JSON.parse(opts.input),{items:[a]})
  return run(p,args,opts)
 }})
 assert.equal(result.accepted,1)
 assert.deepEqual(t.calls.map(c=>c.route),['pull','publish'])
 const d=t.calls[1].data,r=d.rows[0]
 for(const [field,value] of Object.entries(meta))assert.equal(r[field],value)
 for(const field of ['acts','mobileRevision','stamp'])assert.equal(field in r,false)
 assert.equal(r.edits[0].phone,'')
 assert.match(r.dialog[0].zh,/2026-12-25/)
 assert.equal(d.mobileResults[0].id,a.id)
 assert.deepEqual(d.mobileResults[0].item,d.mobileItems[0])
 assert.equal(d.mobileItems[0].id,task.id)
 delete r.phone
 for(const secret of [phone,'992123451234','12 345-1234','+93 700','本机私有',auth.token,auth.owner])
  assert.ok(!JSON.stringify(d).includes(secret))
})

test('bad pull or incomplete local receipts never publish',async()=>{
 for(const [items,run] of [[[action,action],fake()],[[action],fake({results:[]})],
    [[action],fake({results:[{id:action.id,key:'93-1234',ok:true}]})],
    [[action],fake({results:[{id:action.id,key,ok:false,error:'本机暂时无法确认，请保留原操作编号重试'}]})],
    [[],fake({extras:[{...meta,revision:'b'.repeat(18)}]})],
    [[],fake({extras:[{...meta,phone:'+97600001234'}]})],
    [[],fake({extras:[{...meta,waLinked:false}]})]]){
  const t=transport(items)
  await assert.rejects(synchronize(auth,{...t,run}))
  assert.deepEqual(t.calls.map(c=>c.route),['pull'])
 }
 for(const override of [{pull:{ok:false}},{status:403},{timeout:'pull'}]){
  const t=transport([action],override)
  await assert.rejects(synchronize(auth,{...t,run:()=>assert.fail('invalid pull')}))
  assert.equal(t.calls.length,1)
 }
})

test('validation errors return to owner, every publish receipt must match accepted and old fields',async()=>{
 const run=fake({results:[{id:action.id,key,ok:false,error:'请核对'}]})
 const t=transport([action])
 assert.equal((await synchronize(auth,{...t,run})).accepted,1)
 assert.equal(t.calls[1].data.mobileResults[0].error,'请核对')
 for(const publish of [{ok:false},{digest:'bad'},{count:0},{entries:0},{generated:'bad'},{accepted:0},{accepted:'1'}]){
  await assert.rejects(synchronize(auth,{...transport([action],{publish}),run}),/回读/)
 }
 const empty=transport([])
 assert.equal((await synchronize(auth,{...empty,run:fake()})).accepted,0)
 assert.deepEqual(empty.calls[1].data.mobileResults,[])
})

test('missing, malformed or mismatched jobs stop publication before the Mac acknowledges them',async()=>{
 const a={id:randomUUID(),op:'assistant',body:{key,...version,text:'核对',mode:'ask'}}
 const cancel={id:randomUUID(),op:'cancel',body:{key,id:task.id}}
 const cancelled={...task,state:'cancelled'}
 for(const [item,receipt,jobs] of [
  [a,task,[]],[a,task,[task,task]],[a,task,[{...task,key:'992-0001'}]],
  [a,task,[{...task,mode:'reply'}]],[a,task,[{...task,state:'unknown'}]],
  [cancel,task,[task]],[cancel,cancelled,[task]]
 ]){
  const t=transport([item])
  const run=fake({results:[{id:item.id,key,ok:true,item:receipt}],jobs})
  await assert.rejects(synchronize(auth,{...t,run}),/交办回执/)
  assert.deepEqual(t.calls.map(c=>c.route),['pull'])
 }
 const run=fake({results:[{id:a.id,key,ok:true,item:task}],jobs:[{...task,state:'answered'}]})
 const t=transport([a])
 assert.equal((await synchronize(auth,{...t,run})).accepted,1)
 assert.equal(t.calls[1].data.mobileResults[0].item.state,'answered')
})

test('temporary CRM and real local CLI, retry after lost publish receipt is idempotent',async t=>{
 const dir=mkdtempSync(join(tmpdir(),'zcz-sync-'))
 t.after(()=>rmSync(dir,{recursive:true,force:true}))
 writeFileSync(join(dir,'核查基线.json'),'{}')
 writeFileSync(join(dir,'跟进表.md'),'')
 mkdirSync(join(dir,'资料'))
 writeFileSync(join(dir,'资料','逐句对照.json'),JSON.stringify({[key]:['in','out','in'].map((side,n)=>({
  side,at:'2026-12-23T10:0'+n,original:'example '+n,zh:'测试'+n,state:side==='in'?'':'已送达',kind:'对照译文',source:'测试'}))}))
 function run(file,args,opts){
  const prelude=[
   'import sys, pathlib, crm, archive, mobile_actions, first_ad',
   'temp=pathlib.Path(sys.argv[1])',
   'crm.DB=temp/"tmp.sqlite3"',
   'crm.SRC=crm.RUN=crm.DATA=temp',
   'crm.SEED=crm.VIDEO=first_ad.VERIFIED={}',
   'crm.plan.load=lambda: {}',
   'archive.history_sources.collect=lambda snapshot: {}',
   'assert crm.DB.parent==temp and temp!=crm.ROOT'
  ]
  const code=args[1]==='-c'?args[2]:'sys.exit(mobile_actions.main('+JSON.stringify(args.slice(2))+'))'
  return execFileSync(file,['-B','-c',[...prelude,code].join('\n'),dir],opts)
 }
 const lost=transport([action],{timeout:'publish'})
 await assert.rejects(synchronize(auth,{...lost,run}),/同步超时/)
 const retried=transport([action])
 const answer=await synchronize(auth,{...retried,run})
 assert.equal(answer.accepted,1)
 const d=retried.calls[1].data
 assert.equal(d.rows[0].edits.length,1)
 assert.equal(d.rows[0].phone,phone)
 assert.deepEqual(lost.calls[1].data.mobileResults,d.mobileResults)
 const {ver,revision}=d.rows[0]
 const ask={id:randomUUID(),op:'assistant',body:{key,mode:'ask',text:'请核对',ver,revision}}
 const jobs=transport([ask])
 await synchronize(auth,{...jobs,run})
 const payload=jobs.calls[1].data
 assert.equal(payload.mobileItems.length,1)
 assert.equal(payload.mobileItems[0].state,'queued')
 assert.deepEqual(payload.mobileResults[0].item,payload.mobileItems[0])
})

test('revoked sync cannot pull jobs, claim an empty success or accept a late publish',async()=>{
 for(const [limit,light] of [[0,false],[1,true],[2,false]]){
  const t=transport([])
  await assert.rejects(synchronize(auth,{...t,run:fake(),onlyChanges:light,current:()=>t.calls.length<limit}),/没有验证/)
  assert.equal(t.calls.length,limit)
 }
 const t=transport([],{pull:{ok:'false'}})
 await assert.rejects(synchronize(auth,{...t,onlyChanges:true,run:fake()}),/未获得站点待办/)
})
