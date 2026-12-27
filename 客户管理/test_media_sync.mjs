// node --test test_media_sync.mjs. Both the private transport and Python CLI are memory-only.
import {test} from 'node:test'
import assert from 'node:assert/strict'
import {createHash,randomUUID} from 'node:crypto'
import {EventEmitter} from 'node:events'
import {synchronize} from './手机同步.mjs'

const auth={site:'appgprj_00000000000000000000000000000000',
 live:'https://crm.example.invalid',
 access:'owner-only',owner:'media@example.invalid',token:'offline-media-test'}
const sha=s=>createHash('sha256').update(s).digest('hex')
const unit=256*1024,key='992-1234',version={ver:3,revision:'a'.repeat(18)}
// Include an all-digit final UUID segment. Phone redaction must preserve attachment IDs.
const photos=[
 {id:'aaaaabcd-efab-4abc-8abc-123456789012',mime:'image/jpeg',signature:'ffd8ff',size:unit+27},
 {id:'bbbbabcd-efab-4abc-8abc-bbbbbbbbbbbb',mime:'image/png',signature:'89504e470d0a1a0a',size:97}]
const movie={id:'ccccabcd-efab-4abc-8abc-cccccccccccc',mime:'video/mp4',signature:'000000186674797069736f6d',size:2*unit+51}

function setup({files=photos,caption='',changeResponse,receive=true,changeBatch,changeAck,changeExport,changePull}={}){
 const id=randomUUID(),ids=files.map(f=>f.id)
 const body={key,...version,mode:'reply',text:caption,nonce:id,reviewOnce:true,mediaIds:ids}
 const action={id,op:'assistant',body}
 const job={key,id:'aq_'+'d'.repeat(20),mode:'reply',state:'queued',text:caption,reviewOnce:true,mediaIds:ids}
 const row={key,salesVisible:true,ver:version.ver,mobileRevision:version.revision,dialog:[],edits:[]}
 const meta={key,...version,phone:'',waLinked:false,replyAccess:'once'}
 const parts=files.flatMap(({mime,size,id:uploadId,signature},i)=>{
  const raw=Buffer.alloc(size,0xfd-i)
  Buffer.from(signature,'hex').copy(raw)
  const total=Math.ceil(size/unit)
  return Array.from({length:total},(_,part)=>({
   params:{key,uploadId,kind:mime.split('/')[0],mime,size,part,total},
   bytes:raw.subarray(part*unit,(part+1)*unit)
  }))
 })
 const log={downloads:[],cached:[],submitted:[],published:[]}
 const run=(program,args,{input})=>{
  assert.equal(program,'/usr/bin/python3')
  assert.equal(args[0],'-B')
  if(args[1]==='-c')return JSON.stringify({handoffFilter:1,rows:[row],generated:'2026-12-25T10:23:44+13:00'})
  if(args[1]==='reply_media.py'){
   assert.deepEqual(args.slice(2),['receive'])
   const {batch}=JSON.parse(input)
   assert.ok(batch.length)
   const receipts=batch.map(({params,data})=>{
    const expected=parts[log.cached.length]
    const info={...params,size:Number(params.size),part:Number(params.part),total:Number(params.total)}
    assert.deepEqual(info,expected.params)
    assert.equal(sha(data),sha(expected.bytes.toString('base64')))
    log.cached.push(info)
    return {ok:true,mediaId:info.uploadId,part:info.part,total:info.total}
   })
   return JSON.stringify({ok:receive,parts:changeBatch?changeBatch(receipts):receipts})
  }
  assert.equal(args[1],'mobile_actions.py')
  if(args[2]==='export')return JSON.stringify({rows:[meta],items:[changeExport?changeExport(job):job]})
  assert.equal(log.cached.length,parts.length)
  log.submitted.push(JSON.parse(input))
  return JSON.stringify({results:[{id,key,ok:true,item:changeAck?changeAck(job):job}]})
 }
 function request(url,{headers,method},reply){
  const req=new EventEmitter()
  req.destroy=e=>{req.destroyed=true;if(e)req.emit('error',e)}
  req.setTimeout=(_,cb)=>{req.timeout=cb}
  req.end=body=>{
   const route=url.split('/').at(-1),data=JSON.parse(body)
   assert.equal(method,'POST')
   assert.equal(url,auth.live+'/internal/'+route)
   assert.equal(headers['X-Zcz-Owner'],sha('zcz-view-1/'+auth.owner))
   assert.equal(headers['X-Zcz-Digest'],sha(body))
   assert.equal(headers['X-Zcz-Format'],'zcz-view-1')
   assert.equal(headers['OAI-Sites-Authorization'],'Bearer '+auth.token)
   assert.equal(headers['Content-Type'],'application/json')
   assert.equal(headers['Content-Length'],String(body.length))
   const res=Object.assign(new EventEmitter(),{headers:{},statusCode:200,setEncoding(){},destroy(){req.destroy()},resume(){}})
   let bytes
   if(route==='pull'){
    assert.deepEqual(data,{})
    const pulled={ok:true,items:[action]}
    bytes=JSON.stringify(changePull?.(pulled)??pulled)
   }else if(route==='media'){
    const {params,bytes:chunk}=parts[log.downloads.length]
    const {mime,kind,size,part,total,uploadId}=params
    assert.deepEqual(data,{id,mediaId:uploadId,part})
    log.downloads.push(data)
    res.headers={'content-type':'application/octet-stream','content-length':String(chunk.length),
      'x-zcz-mime':mime,'x-zcz-kind':kind,'x-zcz-size':String(size),'x-zcz-part':String(part),
      'x-zcz-total':String(total),'x-zcz-digest':sha(chunk)}
    bytes=changeResponse?.(res,chunk,log.downloads.length-1)??chunk
   }else{
    assert.equal(route,'publish')
    log.published.push(data)
    bytes=JSON.stringify({ok:true,count:data.rows.length,entries:0,generated:data.generated,
      accepted:data.mobileResults.length,digest:sha(body)})
   }
   reply(res)
   if(!req.destroyed){
    for(let i=0;i<bytes.length;i+=16017)res.emit('data',bytes.slice(i,i+16017))
    res.emit('end')
   }
  }
  return req
 }
 return {start:(current)=>synchronize(auth,{request,run,current}),log,action,job,parts}
}

test('check the entire envelope before fetching even the first photo',async()=>{
 for(const changePull of [p=>({...p,ok:'false'}),p=>({...p,items:[...p.items,...p.items]}),
    p=>({...p,items:[...p.items,{...p.items[0],id:randomUUID(),body:{key,mediaIds:['bad']}}]})]){
  const {start,log}=setup({changePull})
  await assert.rejects(start())
  assert.deepEqual(log,{downloads:[],cached:[],submitted:[],published:[]})
 }
})

test('logout during a video transfer never writes further parts or submits the task',async()=>{
 for(const cutoff of [0,1,2]){
  let active=true
  const {start,log}=setup({files:[movie],changePull(){if(!cutoff)active=false},
    changeResponse(res,data,i){if(i+1===cutoff)active=false}})
  await assert.rejects(start(()=>active),/没有验证/)
  assert.equal(log.cached.length,cutoff>1?1:0)
  if(!cutoff)assert.equal(log.downloads.length,0)
  assert.equal(log.submitted.length+log.published.length,0)
 }
})

test('status of an oversized 403 response is preserved',async()=>{
 const {start,log}=setup({changeResponse(res){res.statusCode=403;return Buffer.alloc(unit+1)}})
 await assert.rejects(start(),/HTTP 403/)
 assert.equal(log.cached.length,0)
})

for(const [name,files,caption] of [['multiple photos without caption',photos,''],['multipart video with caption',[movie],'只按本句直译']]){
 test(name+' preserves ordered IDs from pull through both receipts',async()=>{
  const {start,log,action,job,parts}=setup({files,caption})
  assert.equal((await start()).accepted,1)
  assert.equal(log.downloads.length,parts.length)
  assert.deepEqual(log.cached,parts.map(p=>p.params))
  assert.deepEqual(log.submitted,[{items:[action]}])
  assert.equal(log.published.length,1)
  const [sent]=log.published
  assert.deepEqual(sent.mobileItems,[job])
  assert.deepEqual(sent.mobileResults,[{id:action.id,key,ok:true,item:job}])
  assert.ok(!JSON.stringify(sent).includes(parts[0].bytes.toString('base64').slice(0,40)))
 })
}

test('download or batch failures never hand off a partial reply or publish success',async()=>{
 for(const options of [
  {changeResponse:r=>{r.statusCode=403}},
  {changeResponse:r=>{r.headers['x-zcz-digest']='0'.repeat(64)}},
  {changeResponse:r=>{r.headers['x-zcz-part']='1'}},
  {changeResponse:(r,b)=>{const cut=b.subarray(1);r.headers['x-zcz-digest']=sha(cut);return cut}},
  {changeResponse:(r,b,n)=>{if(n===1)r.headers['x-zcz-mime']='image/png'}},
  {changeResponse:r=>{r.headers['x-zcz-total']='7'}},
  {changeResponse:r=>{r.headers['content-type']='text/html'}},
  {changeResponse:r=>{r.headers['x-zcz-mime']='video/mp4'}},
  {changeResponse:r=>{r.headers['x-zcz-size']=String(11*1024*1024);r.headers['x-zcz-total']='44'}},
  {files:[movie,photos[0]]},
  {receive:false},
  {changeBatch:()=>[]},
  {changeBatch:parts=>parts.map(p=>({...p,mediaId:movie.id}))},
  {changeBatch:parts=>parts.map(p=>({...p,part:p.part+1}))},
  {changeBatch:parts=>parts.map(p=>({...p,total:p.total+1}))},
  {changeBatch:parts=>parts.map(p=>({...p,ok:false}))}
 ]){
  const {start,log}=setup(options)
  await assert.rejects(start())
  assert.ok(log.downloads.length>0)
  assert.deepEqual(log.submitted,[])
  assert.deepEqual(log.published,[])
 }
})

test('invalid attachment lists and internal-only actions never begin downloading',async()=>{
 for(const patch of [{mode:'ask'},{mode:'draft'},{mediaIds:[]},{mediaIds:[photos[0].id,photos[0].id]},
  {mediaIds:['wrong-id']},{mediaIds:Array.from({length:7},()=>randomUUID())}]){
  const {start,log,action}=setup()
  Object.assign(action.body,patch)
  await assert.rejects(start())
  assert.deepEqual(log.downloads,[])
  assert.deepEqual(log.submitted,[])
  assert.deepEqual(log.published,[])
 }
})

test('attachment loss, replacement, duplication or reordering in either local receipt stops publication',async()=>{
 for(const stage of ['changeAck','changeExport'])for(const mediaIds of [
  undefined,[photos[0].id],[photos[0].id,movie.id],[photos[0].id,photos[0].id],photos.map(f=>f.id).reverse()
 ]){
  const {start,log}=setup({[stage]:job=>({...job,mediaIds})})
  await assert.rejects(start())
  assert.equal(log.submitted.length,1)
  assert.deepEqual(log.published,[])
 }
})
