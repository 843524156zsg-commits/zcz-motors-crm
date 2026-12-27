// node --test test_api_phone.mjs
// 只复制程序。临时目录内自建完整号码绑定、签名事件库和手机端收件记录。
import {test} from 'node:test'
import assert from 'node:assert/strict'
import {createHash,createHmac} from 'node:crypto'
import {execFileSync} from 'node:child_process'
import {EventEmitter} from 'node:events'
import {copyFileSync,existsSync,mkdirSync,mkdtempSync,rmSync,writeFileSync} from 'node:fs'
import {tmpdir} from 'node:os'
import {join} from 'node:path'
import {pathToFileURL} from 'node:url'

const auth={site:'appgprj_00000000000000000000000000000000',
 live:'https://crm.example.invalid',
 access:'owner-only',owner:'offline@example.invalid',token:'offline-fixture-only'}
const own='+12025550100',peer='+12025550101',other='+13125550101',key='1-0101B'
const secret='offline-fixture-signature'
const start=Date.parse('2026-12-28T03:00:00Z')/1000
const iso=s=>new Date(s*1000).toISOString()
const digest=buf=>createHash('sha256').update(buf).digest('hex')
const ask='Is the HOWO dump truck still available?'
const more='Can I see the cab?'

// 签名与通知均在 Node 构造，Python 入口须核验实际输入字节。
function event(mid,offset,text,kind='in',phone=peer){
 const inbound=kind==='in',at=start+offset
 const msg={id:'provider-'+mid,wamid:'wamid.'+mid,wabaId:'101',phoneNumberId:'202',
  from:inbound?phone:own,to:inbound?own:phone,type:'text',text:{body:text},sendTime:iso(at)}
 if(kind==='echo')msg.status='sent'
 if(kind==='read')Object.assign(msg,{status:'read',readTime:iso(at)})
 return {id:'event-'+kind+'-'+mid,apiVersion:'v2',createTime:iso(at),
  type:{in:'whatsapp.inbound_message.received',echo:'whatsapp.smb.message.echoes',
    read:'whatsapp.message.updated'}[kind],
  [inbound?'whatsappInboundMessage':'whatsappMessage']:msg}
}

async function isolated(t){
 const tmp=mkdtempSync(join(tmpdir(),'api-phone-'))
 t.after(()=>rmSync(tmp,{recursive:true,force:true}))
 const root=join(tmp,'客户管理'),data=join(root,'资料'),wa=join(tmp,'WhatsApp翻译'),shift=join(wa,'三国值班')
 for(const dir of [data,join(root,'销售助手'),shift])mkdirSync(dir,{recursive:true,mode:0o700})
 for(const name of [
  '手机同步.mjs','ycloud_crm.py','whatsapp_events.py','销售助手/ycloud_in.py','销售助手/whatsapp_events.py',
  'crm.py','archive.py','mobile_actions.py','first_ad.py','last_turn.py','handoff.py','sync_state.py','sales_gate.py',
  'sales.py','demands.py','inquiries.py','assistant_queue.py','history_sources.py','history_media.py',
  'reply_media.py','首接.py','回访.py','首接话术.py','../WhatsApp翻译/三国值班/复联.py','../WhatsApp翻译/三国值班/shift.py'
 ])copyFileSync(new URL(name,import.meta.url),join(root,name))
 writeFileSync(join(data,'核查基线.json'),'{}')
 writeFileSync(join(data,'video.json'),'[]')
 writeFileSync(join(data,'逐客复核.json'),JSON.stringify({[key]:{category:'waiting'}}))
 writeFileSync(join(wa,'跟进表.md'),'')
 const {synchronize,signature}=await import(pathToFileURL(join(root,'手机同步.mjs')))
 const prelude=`
import sys, pathlib, json
root=pathlib.Path.cwd().resolve()
def offline(event,args):
    if event.startswith('socket.') or event in ('subprocess.Popen','os.system'):
        raise AssertionError('No external calls')
sys.addaudithook(offline)
sys.path.insert(0,str(root))
import crm, first_ad, mobile_actions, whatsapp_events
assert crm.ROOT == crm.DB.parent == whatsapp_events.inbox_root(root) == root
crm.plan.load=lambda: {}  # 空的历史值班索引，不伪造任何对话或回执。
first_ad.VERIFIED={}
`
 function python(code,input){
  return execFileSync('/usr/bin/python3',['-I','-B','-c',prelude+code],{
   cwd:root,input,encoding:'utf8',env:{HOME:tmp,TMPDIR:tmp,LANG:'en_US.UTF-8'},stdio:'pipe'})
 }
 const greeting=python(`
from 首接话术 import compose
assert crm.bind_phone(dict(key='${key}',phone='${peer}',previous=''))['waLinked']
print(compose('en','Which model year are you looking for?'))
`).trim()
 function post(obj,bad=false){
  const body=JSON.stringify(obj),now=Date.parse(obj.createTime)/1000
  const sig=createHmac('sha256',secret).update(now+'.'+body).digest('hex')
  return JSON.parse(python(`
import ycloud_crm
p=json.load(sys.stdin)
try:
    result=ycloud_crm.receive(p['body'].encode(),p['headers'],secret=p['secret'].encode(),
        own='${own}',waba_id='101',phone_number_id='202',root=root,now=p['now'])
except PermissionError:
    result={'rejected':True}
print(json.dumps(result))
`,JSON.stringify({body:bad?body+' ':body,now,secret,
    headers:{'Content-Type':'application/json','YCloud-Signature':'t='+now+',s='+sig}})))
 }
 // 让 synchronize 自己给出快照命令与导出参数。只切换工作目录和历史基线。
 let localError
 function run(file,args,opts){
  try{
   assert.equal(file,'/usr/bin/python3')
   assert.equal(args[0],'-B')
   if(args[1]==='-c')return python(args[2],opts.input)
   assert.deepEqual(args.slice(1),['mobile_actions.py','export'])
   return python('sys.exit(mobile_actions.main(["export"]))',opts.input)
  }catch(e){localError=e;throw e}
 }
 const calls=[]
 function request(url,{method,headers},onResponse){
  assert.equal(method,'POST')
  const route=url.split('/').at(-1)
  assert.ok(['pull','publish'].includes(route))
  assert.equal(url,auth.live+'/internal/'+route)
  const req=new EventEmitter()
  req.setTimeout=()=>{}
  req.end=body=>{
   const data=JSON.parse(body)
   assert.equal(headers['X-Zcz-Digest'],digest(body))
   calls.push({route,data})
   const receipt=route==='pull'?{ok:true,items:[]}:{ok:true,digest:digest(body),generated:data.generated,
    count:data.rows.length,entries:data.rows.reduce((n,r)=>n+r.dialog.length,0),accepted:data.mobileResults.length}
   const res=new EventEmitter()
   res.statusCode=200
   res.setEncoding=()=>{}
   onResponse(res)
   res.emit('data',JSON.stringify(receipt))
   res.emit('end')
  }
  return req
 }
 async function sync(){
  const before=calls.length
  const result=await synchronize(auth,{run,request}).catch(e=>{throw localError||e})
  assert.deepEqual(calls.slice(before).map(c=>c.route),['pull','publish'])
  const d=calls.at(-1).data
  assert.equal(result.ok,true)
  assert.equal(result.count,d.rows.length)
  assert.equal(result.entries,d.rows.reduce((n,r)=>n+r.dialog.length,0))
  assert.equal(d.index,d.rows.length)
  assert.equal(d.tracked,d.rows.length)
  assert.deepEqual(d.mobileItems,[])
  assert.deepEqual(d.directRows,[])
  assert.equal(d.syncState.checked,'')
  for(const dir of ['日志','同步日志'])assert.equal(existsSync(join(shift,dir)),false)
  return d.rows
 }
 return {post,sync,signature,greeting}
}

test('签名 API → 事件库 → 已绑定 CRM → 手机。未回首答不入列，回流后实时投影，重投不重复',async t=>{
 const {post,sync,signature,greeting}=await isolated(t)
 const first=event('ask',1,ask)
 assert.equal(post(first,true).rejected,true)
 const empty=signature()
 assert.equal(post(first).messages,1)
 assert.notEqual(signature(),empty)
 assert.deepEqual(await sync(),[])
 assert.equal(post(event('answer',4,greeting,'echo')).messages,1)
 assert.equal(post(event('answer',7,greeting,'read')).receipts,1)
 assert.equal(post(event('other',8,'Same suffix only','in',other)).messages,1)
 assert.deepEqual(await sync(),[])

 const reply=event('reply',12,'2020 or newer, please.')
 assert.equal(post(reply).messages,1)
 const rows=await sync()
 assert.equal(rows.length,1)
 const r=rows[0]
 assert.equal(r.key,key)
 assert.equal(r.phone,peer)
 assert.equal(r.waLinked,true)
 assert.equal(r.salesVisible,true)
 assert.equal(r.handoff,true)
 assert.equal(r.salesStage,'待人工回复')
 assert.equal(r.salesOwner,'Derek')
 assert.deepEqual(r.dialog.map(m=>m.side),['in','out','in'])
 assert.deepEqual(r.dialog.map(m=>m.original),[ask,greeting,reply.whatsappInboundMessage.text.body])
 assert.equal(r.dialog[1].state,'已读')
 assert.equal(r.lastSide,'in')
 assert.equal(r.lastExcerpt,reply.whatsappInboundMessage.text.body)
 assert.ok(!JSON.stringify(rows).includes(other))

 const old=signature(),latest=event('more',65,more)
 assert.equal(post(latest).messages,1)
 assert.notEqual(signature(),old,'仅事件库变化也应触发手机同步')
 const next=await sync()
 assert.equal(next.length,1)
 const updated=next[0]
 assert.equal(updated.handoff,true)
 assert.equal(updated.key,key)
 assert.equal(updated.salesOwner,r.salesOwner)
 assert.equal(updated.qualifiedAt,r.qualifiedAt)
 assert.notEqual(updated.revision,r.revision)
 assert.ok(updated.lastAt>r.lastAt)
 assert.equal(updated.lastSide,'in')
 assert.equal(updated.lastExcerpt,more)
 assert.deepEqual(updated.dialog.slice(0,-1),r.dialog)
 assert.equal(updated.dialog.at(-1).original,more)
 assert.equal(updated.dialog.at(-1).side,'in')
 for(const msg of [reply,latest,{...latest,id:'provider-retry-new-event'}]){
  const again=post(msg)
  assert.equal(again.duplicates,1)
  assert.equal(again.messages,0)
 }
 const retry=await sync()
 assert.equal(retry.length,1)
 assert.equal(retry[0].revision,updated.revision)
 assert.deepEqual(retry[0].dialog,updated.dialog)
})
