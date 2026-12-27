// Run against the assembled worker only. No credentials, network or local CRM.
import app from '../worker/index.js'
import assert from 'node:assert/strict'
import {createHash,randomUUID} from 'node:crypto'
const base='https://example.invalid', store=new Map()
const sha=s=>createHash('sha256').update(s).digest('hex')
const who=name=>({'oai-authenticated-user-email':name+'@example.invalid','oai-authenticated-user-id':name})
const me=who('demo'),other=who('other')
let serial=0,conflict=false
const env={BUCKET:{
  head:async k=>store.get(k),
  get:async k=>{
    const r=store.get(k)
    if(!r)return null
    const res=new Response(r.bytes)
    return {...r,body:res.body,json:()=>res.json(),arrayBuffer:()=>res.arrayBuffer()}
  },
  put:async(k,bytes,{onlyIf,customMetadata})=>{
    const old=store.get(k)
    if(old?onlyIf.etagMatches!==old.etag:onlyIf.etagDoesNotMatch!=='*')return null
    if(conflict){conflict=false;return null}
    const row={bytes,customMetadata,etag:String(++serial)}
    store.set(k,row)
    return row
  }
}}
const call=(path,headers,body)=>app.fetch(new Request(base+path,{headers,method:body?'POST':'GET',body}),env)
const internal=(op,data={},extra={})=>{
  const body=JSON.stringify(data)
  return call('/internal/'+op,{'content-type':'application/json','x-zcz-format':'zcz-view-1',
    'x-zcz-owner':sha('zcz-view-1/demo@example.invalid'),'x-zcz-digest':sha(body),...extra},body)
}
const submit=(data,headers={})=>call('/mobile',{...me,origin:base,'content-type':'application/json',
  'x-zcz-action':'owner-v1',...headers},JSON.stringify(data))
async function expect(request,status=200){
  const res=await request
  assert.equal(res.status,status,await res.clone().text())
  assert.match(res.headers.get('cache-control'),/no-store/)
  return res.json()
}
const key='11-0000',id=randomUUID(),rev={key,ver:1,revision:'a'.repeat(18)}
const row={...rev,salesVisible:true,tail:'0000',code:'11',model:'样例',need:'测试',next:'待确认',edits:[],dialog:[],
  replyAccess:'once',phone:'',waLinked:false}
const seed={handoffFilter:1,generated:'2026-12-25T00:00:00Z',rows:[row],mobileItems:[],mobileResults:[]}
assert.equal((await expect(internal('publish',seed))).accepted,0)
await expect(call('/mobile',{}),403)
await expect(call('/mobile',other),403)
await expect(internal('pull',{},me),403)
await expect(internal('pull',{}, {'x-zcz-owner':sha('other')}),403)
const body={...rev,mode:'reply',text:'只供离线测试',nonce:id,reviewOnce:true}
const action={id,op:'assistant',body,approved:true}
await expect(submit(action,other),403)
await expect(submit(action,{origin:'https://other.invalid'}),403)
const nativeEntry=await call('/native',me)
assert.equal(nativeEntry.status,200)
assert.equal(nativeEntry.headers.get('referrer-policy'),'same-origin')
const opaque={origin:'null','sec-fetch-site':'same-origin','sec-fetch-mode':'same-origin'}
assert.equal((await expect(submit(action,opaque),422)).code,'origin_rejected')
await expect(submit(action,{...opaque,...other}),403)
await expect(submit(action,{...opaque,'sec-fetch-site':'cross-site'}),403)
await expect(submit(action,{origin:'null'}),403)
await expect(submit(action,{...opaque,'x-zcz-action':'missing'}),403)
await expect(call('/mobile',me))
await expect(submit({...action,approved:false}),422)
await expect(submit({...action,body:{...body,reviewOnce:false}}),422)
await expect(submit({...action,body:{...body,ver:0}}),422)
assert.deepEqual((await expect(internal('pull'))).items,[])
conflict=true // exercise an R2 conditional-write retry
assert.equal((await expect(submit(action))).items[0].state,'queued')
assert.equal(conflict,false)
assert.equal((await expect(submit(action))).duplicate,true)
await expect(submit({...action,body:{...body,text:'同号不同内容'}}),422)
const second=randomUUID()
await expect(submit({...action,id:second,body:{...body,nonce:second}}),422)
const pulled=await expect(internal('pull'))
assert.deepEqual(pulled.items,[{id,op:'assistant',body}])
assert.deepEqual(await expect(internal('pull')),pulled)
await expect(submit({id:randomUUID(),op:'withdraw',body:{key,id}}),422)
const item={id:'aq_'+'a'.repeat(20),key,mode:'reply',text:body.text,state:'queued',reviewOnce:true,
  created:'2026-12-25T13:00',updated:'2026-12-25T13:00',answer:'',foreign:''}
const done={...seed,generated:'2026-12-25T00:01:00Z',mobileItems:[item],mobileResults:[{id,key,ok:true,item}]}
// No malformed acknowledgement may advance either the visible snapshot or the queue.
for(const bad of [
  {mobileItems:[]},
  {mobileItems:[item,item]},
  {mobileResults:[{id,key,ok:true}]},
  {mobileResults:[...done.mobileResults,...done.mobileResults]},
  {mobileResults:[{id:randomUUID(),key,ok:true,item}]},
  {mobileResults:[{id,key,ok:true,item:{...item,key:'11-0001'}}]},
  {mobileResults:[{id,key,ok:true,item:{...item,id:'aq_'+'b'.repeat(20)}}]},
  {mobileResults:[{id,key,ok:true,item:{...item,mode:'draft'}}]},
]){
  const response=await internal('publish',{...done,...bad})
  assert.ok([409,422].includes(response.status), 'bad receipt was accepted')
  assert.deepEqual(await expect(call('/list',me)),seed)
  assert.deepEqual(await expect(internal('pull')),pulled)
}
for(let i=0;i<2;i++)assert.equal((await expect(internal('publish',done))).accepted,1)
assert.equal((await expect(submit(action))).duplicate,true)
await expect(internal('publish',seed),409)
assert.deepEqual((await expect(internal('pull'))).items,[])
const view=await expect(call('/mobile',me))
assert.deepEqual(view.items,[item])
assert.equal(view.history.length,1)
assert.equal(view.history[0].stage,'ok')
assert.equal(view.history[0].jobId,item.id)
assert.ok(!('action' in view.history[0]))
const cancel={id:randomUUID(),op:'cancel',body:{key,id:item.id}}
await expect(submit(cancel))
assert.deepEqual((await expect(internal('pull'))).items,[cancel])
const cancelAck={...done,mobileResults:[{id:cancel.id,key,ok:true,item}]}
await expect(internal('publish',cancelAck),409)
assert.deepEqual(await expect(call('/list',me)),done)
assert.deepEqual((await expect(internal('pull'))).items,[cancel])
const cancelled={...item,state:'cancelled'}
await expect(internal('publish',{...cancelAck,mobileItems:[cancelled],mobileResults:[
  {id:cancel.id,key,ok:true,item:cancelled}
]}))
assert.deepEqual((await expect(internal('pull'))).items,[])
assert.deepEqual((await expect(call('/mobile',me))).items,[cancelled])
const save={id:randomUUID(),op:'save',body:{...rev,need:'测试需求',model:'样车',next:'确认资料'}}
await expect(submit(save))
await expect(submit({...save,id:randomUUID()}),422)
assert.deepEqual((await expect(internal('pull'))).items,[save])
const error='本机档案已更新，请核对'
await expect(internal('publish',{...done,generated:'2026-12-25T00:02:00Z',mobileResults:[
  {id:save.id,key,ok:false,error}
]}))
const failed=(await expect(call('/mobile',me))).history.find(t=>t.id===save.id)
assert.equal(failed.stage,'error')
assert.equal(failed.error,error)
assert.deepEqual((await expect(internal('pull'))).items,[])
console.log('PASS: synthetic owner queue, CAS retry, stale edit, permission checks, pulls and duplicate receipts')
const team={...seed,generated:'2026-12-25T01:00:00Z',rows:[{...row,phone:'+1112340000',waLinked:true,replyAccess:'open'}]}
const hashes=['other','third'].map(n=>sha('zcz-view-1/'+n+'@example.invalid')).join(',')
const access={'x-zcz-operators':hashes}
await expect(internal('publish',team,{'x-zcz-operators':Array(2).fill(hashes.split(',')[0]).join(',')}),403)
assert.equal((await expect(internal('publish',team,access))).operators,2)
assert.equal((await expect(call('/list',other))).rows[0].phone,team.rows[0].phone)
assert.equal((await expect(call('/list',who('third')))).rows.length,1)
await expect(call('/list',who('fourth')),403)
await expect(call('/mobile',who('fourth')),403)
const shared=randomUUID()
const request={op:'assistant',id:shared,approved:true,body:{...body,nonce:shared}}
await expect(submit(request,other))
assert.equal((await expect(call('/mobile',me))).items.some(x=>x.id===shared),true)
const dupe=randomUUID()
await expect(submit({...request,id:dupe,body:{...request.body,nonce:dupe}},who('third')),422)
await expect(submit({...save,id:randomUUID()},who('fourth')),403)
await expect(internal('publish',team,{'x-zcz-operators':hashes+','+sha('other')}),403)
await expect(internal('publish',team))
await expect(call('/list',other),403)
await expect(call('/mobile',other),403)
console.log('PASS: two accepted team members, shared replies, duplicate block, removal, unknown member denial')

// Alternate the three authenticated users. Complete all checks with in-memory storage only.
const desks={...access,'x-zcz-desks':'Henry,Derek'}
const staff=[['Frank',me],['Henry',other],['Derek',who('third')]]
const quote='交车价 21,350 美元。\n  运费 650 美元，合计 22,000 美元。'
const priceRows=Array.from({length:10},(_,j)=>({...row,key:'11-100'+j,tail:'100'+j,replyAccess:'open',
  salesOwner:'Derek',category:'reply',...[
    {}, {guard:'待核',category:'hold',lastSide:'unknown',lastProtected:true,pendingReceipt:true,receipt:'已发送'}, {}, {category:'stop'}, {category:'manual'}, {kind:'身份待核'}, {locked:'明确暂停'},
    {replyAccess:'once',guard:'待核',category:'hold',lastCheck:'protected',lastSide:'unknown',pendingReceipt:true,receipt:'已发送'}, {replyAccess:'blocked'}
  ][j]}))
const data3={...seed,rows:priceRows,generated:'2026-12-25T02:00:00Z'}
await expect(internal('publish',data3,desks))
function order(i,mode='reply'){
 const id=randomUUID(),{key,ver,revision}=priceRows[i]
 return {id,op:'assistant',approved:mode==='reply',body:{key,ver,revision,mode,text:quote,nonce:id}}
}
const getVersion=async actor=>{
 const response=await call('/mobile',actor)
 assert.equal(response.status,200)
 const version=response.headers.get('x-zcz-revision')
 assert.match(version,/^[0-9a-f]{64}$/)
 return version
}
const checkVersion=(actor,version)=>call('/mobile',{...actor,'x-zcz-revision':version})
let version=await getVersion(me)
assert.equal((await checkVersion(me,version)).status,204)
assert.equal((await checkVersion(other,version)).status,200)
assert.equal((await checkVersion(who('fourth'),version)).status,403)
const added=[]
for(const [i,[name,actor]] of staff.entries()){
 const action=order(i)
 assert.equal((await expect(call('/mobile',actor))).viewerOwner,name)
 await expect(submit({...action,approved:false},actor),422)
 const once=await expect(submit(action,actor))
 assert.equal(once.items.find(t=>t.id===action.id).text,quote)
 assert.equal(once.history.find(t=>t.id===action.id).actorTag,name)
 assert.ok((await expect(submit(action,actor))).duplicate)
 await expect(submit(order(i),staff[(i+1)%3][1]),422)
 added.push(action)
}
assert.equal((await checkVersion(me,version)).status,200)
version=await getVersion(other)
assert.equal((await checkVersion(other,version)).status,204)
for(const i of [3,4,5,6,7,8])await expect(submit(order(i),other),422)
const once=order(7)
once.body.reviewOnce=true
await expect(submit(once,who('third')))
added.push(once)
for(const mode of ['draft','ask']){
 const internalOnly=order(3,mode)
 await expect(submit({...internalOnly,approved:true},other),422)
 const v=await expect(submit(internalOnly,other))
 assert.equal(v.items.find(t=>t.id===internalOnly.id).mode,mode)
 added.push(internalOnly)
 const invalid={...item,mode,state:'sent'}
 await expect(internal('publish',{...data3,mobileItems:[invalid]},desks),422)
}
for(const field of ['recipient','attachments','actor','approved']){
 const invalid=order(9)
 invalid.body[field]='not allowed'
 await expect(submit(invalid,me),422)
}
const batch=(await expect(internal('pull'))).items
for(const {id,op,body} of added){
 assert.deepEqual(batch.filter(k=>k.id===id),[{id,op,body}])
}
await expect(internal('publish',data3))
assert.equal((await checkVersion(other,version)).status,403)
console.log('PASS: Frank, Henry and Derek literal single-customer quote, protected rows, internal-only modes, conditional queue reads')

// Simulate an installed legacy snapshot and in-flight requests in private storage.
const legacy='management/latest.json',oldVersion=store.get(legacy)
const extra=Array.from({length:485},(_,i)=>({...row,key:'11-'+String(i).padStart(4,'0'),tail:String(i).padStart(4,'0'),salesVisible:undefined}))
const oldBody=JSON.stringify({...seed,handoffFilter:undefined,rows:extra})
store.set(legacy,{...oldVersion,bytes:oldBody,customMetadata:{...oldVersion.customMetadata,count:'485',digest:sha(oldBody),handoffFilter:undefined}})
const before=(await expect(call('/list',{...me,'X-Zcz-Revision':sha(oldBody)})))
assert.equal(before.handoffFilter,1)
assert.equal(before.rows.length,0)
assert.equal((await expect(call('/mobile',me))).history.length,0)
assert.deepEqual((await expect(internal('pull'))).items,[])
const smaller={...data3,generated:'2026-12-26T00:00:00Z',rows:[priceRows[0]]}
for(const bad of [{handoffFilter:undefined},{handoffFilter:0},{rows:[{...priceRows[0],salesVisible:false}]},
 {mobileItems:[item]}, {syncState:{unmatchedKeys:[key]}}])await expect(internal('publish',{...smaller,...bad}),422)
assert.equal((await expect(internal('publish',smaller))).count,1)
const picked=await expect(internal('pull'))
assert(picked.items.every(t=>t.body.key===priceRows[0].key))
const current=await expect(call('/mobile',me))
assert.equal(current.handoffFilter,1)
assert(current.history.every(a=>a.key===priceRows[0].key))
assert(current.items.every(a=>a.key===priceRows[0].key))
await expect(submit(added[1]),422)
const oldMobile=await getVersion(me)
const empty={...smaller,generated:'2026-12-26T01:00:00Z',rows:[]}
assert.equal((await expect(internal('publish',empty))).count,0)
assert.equal((await expect(checkVersion(me,oldMobile))).items.length,0)
assert.equal((await expect(call('/mobile',me))).history.length,0)
assert.equal((await expect(call('/list',me))).rows.length,0)
assert.deepEqual((await expect(internal('pull'))).items,[])
const create={id:randomUUID(),op:'save',body:{key:'11-6534',model:'测试',need:'内部新增',next:'等回信',create:true}}
assert.equal((await expect(submit(create))).history[0].id,create.id)
assert.deepEqual((await expect(internal('pull'))).items,[create])
assert.equal((await expect(call('/mobile',me))).history.length,0)
await expect(internal('publish',{...smaller,generated:'2026-12-26T02:00:00Z',mobileResults:[{id:create.id,key:create.body.key,ok:false,error:'不应显示'}]}))
assert.equal((await expect(call('/list',me))).mobileResults.length,0)
assert.deepEqual((await expect(internal('pull'))).items,[])
await expect(submit(added[0]),422)
console.log('PASS: legacy isolation, 485 to one to zero, hidden receipts, internal creation, no replay')

// All bytes and customers in this section are synthetic. The worker does not perform
// the Mac's full image/video validation, plate masking or WhatsApp send.
env.BUCKET.delete=async keys=>{for(const key of [keys].flat())store.delete(key)}
const mediaSeed={...data3,generated:'2026-12-27T00:00:00Z'}
await expect(internal('publish',mediaSeed,desks))
const partBytes=256*1024,photo=Buffer.alloc(partBytes+16,1),video=Buffer.alloc(112,8)
photo.set([255,216,255,224]);video.write('ftypisom',4)
function upload(binary=photo,options={}){
 const {i=0,actor=me,extra={},uploadId=randomUUID(),part=0,kind='image',mime='image/jpeg',size=binary.length}=options
 const total=Math.ceil(size/partBytes)
 const params=new URLSearchParams({key:priceRows[i].key,uploadId,kind,mime,size,part,total})
 return call('/media?'+params,{...actor,origin:base,'content-type':'application/octet-stream','x-zcz-action':'owner-v1',...extra},
   binary.subarray(part*partBytes,(part+1)*partBytes))
}
const image=randomUUID(),movie=randomUUID(),image2=randomUUID()
await expect(upload(photo,{uploadId:image,part:1}),422)
await expect(upload(photo,{uploadId:image,i:3}),422)
await expect(upload(photo,{extra:{origin:'https://invalid.invalid'}}),403)
await expect(upload(photo,{actor:who('fourth')}),403)
await expect(upload(photo,{size:12*1024*1024}),422)
await expect(upload(Buffer.alloc(32)),422)
await expect(upload(video),422)
await expect(upload(video,{kind:'video',mime:'video/mp4',uploadId:movie}))
for(let i=0;i<2;i++){
 const result=await expect(upload(photo,{uploadId:image}))
 assert.deepEqual(result,{ok:true,mediaId:image,part:0,total:2})
}
const makeMedia=(i,ids,mode='reply')=>{
 const request=order(i,mode)
 request.body.text='';request.body.mediaIds=ids
 return request
}
const send=makeMedia(0,[image])
await expect(submit(send),422)
const changed=Buffer.from(photo);changed[10]=5
await expect(upload(changed,{uploadId:image}),422)
await expect(upload(photo,{part:1,uploadId:image,actor:other}),422)
await expect(upload(photo,{part:1,uploadId:image,i:1}),422)
await expect(upload(photo,{part:1,uploadId:image}))
await expect(upload(changed,{uploadId:image2}))
await expect(upload(changed,{uploadId:image2,part:1}))
for(const bad of [makeMedia(1,[image]),makeMedia(0,[image],'ask'),makeMedia(0,[image],'draft'),
 makeMedia(0,[image,image]),makeMedia(0,[image,movie]),makeMedia(0,[randomUUID()]),makeMedia(0,[])])await expect(submit(bad),422)
await expect(submit(send,other),422)
send.body.mediaIds=[image,image2]
const accepted=await expect(submit(send))
assert.deepEqual(accepted.items.find(item=>item.id===send.id).mediaIds,[image,image2])
assert((await expect(submit(send))).duplicate)
await expect(upload(photo,{uploadId:image,part:1}))
const accessMedia={id:send.id,mediaId:image,part:0}
await expect(internal('media',accessMedia),403)
await expect(internal('media',accessMedia,me),403)
await expect(call('/media',me),403)
assert.equal((await call('/management/reply-media-v1/index/'+image,me)).status,404)
const mediaPull=(await expect(internal('pull'))).items
assert.deepEqual(mediaPull.find(t=>t.id===send.id).body.mediaIds,[image,image2])
for(const args of [{mediaId:movie},{part:2},{id:randomUUID()}])await expect(internal('media',{...accessMedia,...args}),403)
for(const part of [0,1]){
 const bytes=photo.subarray(part*partBytes,(part+1)*partBytes)
 const download=await internal('media',{...accessMedia,part})
 assert.equal(download.status,200)
 assert.equal(download.headers.get('X-Zcz-Kind'),'image')
 assert.equal(download.headers.get('X-Zcz-Mime'),'image/jpeg')
 assert.equal(download.headers.get('X-Zcz-Digest'),sha(bytes))
 assert.equal(download.headers.get('X-Zcz-Size'),String(photo.length))
 assert.equal(download.headers.get('X-Zcz-Part'),String(part))
 assert.equal(download.headers.get('X-Zcz-Total'),'2')
 assert.deepEqual(Buffer.from(await download.arrayBuffer()),bytes)
}
const mediaJob={...item,key:send.body.key,text:'',mediaIds:[image,image2],state:'sent'}
const withPhotos={...mediaSeed,generated:'2026-12-27T00:01:00Z',mobileItems:[mediaJob],
  mobileResults:[{id:send.id,key:send.body.key,ok:true,item:mediaJob}]}
await expect(internal('publish',{...withPhotos,mobileItems:[{...mediaJob,mediaIds:[image]}]},desks),409)
await expect(internal('publish',withPhotos,desks))
assert(![...store.keys()].some(k=>k.includes(image)||k.includes(image2)))
await expect(internal('media',accessMedia),403)
const clip=makeMedia(0,[movie]);clip.body.text='已确认的视频'
await expect(submit(clip))
await expect(submit({id:randomUUID(),op:'withdraw',body:{id:clip.id,key:clip.body.key}}))
assert(![...store.keys()].some(k=>k.includes(movie)))
assert.deepEqual((await expect(internal('pull'))).items,[])
console.log('PASS: isolated private chunks, images and video, no pre-claim access, hash, retry, withdrawal and cleanup')

// Explicit direct entry is searchable by full code only and must not raise dashboard totals.
const only={...priceRows[1],salesVisible:false,directOnly:true}
const oneOff={...empty,generated:'2026-12-27T00:03:00Z',directRows:[only]}
for(const directRows of [[{...only,salesVisible:true}],[{...only,directOnly:false}],[only,only]])
 await expect(internal('publish',{...oneOff,directRows},desks),422)
const scoped=await expect(internal('publish',oneOff,desks))
assert.equal(scoped.count,0)
assert.equal(scoped.entries,0)
const listOne=await expect(call('/list',other))
assert.equal(listOne.rows.length,0)
assert.deepEqual(listOne.directRows,[only])
const exact=order(1)
await expect(submit(exact,other))
assert.equal((await expect(internal('pull'))).items[0].id,exact.id)
await expect(internal('publish',{...oneOff,generated:'2026-12-27T00:04:00Z',directRows:[]},desks))
assert.deepEqual((await expect(internal('pull'))).items,[])
assert.equal((await expect(call('/mobile',other))).items.length,0)
console.log('PASS: manual exception, unchanged totals and automatic withdrawal of visibility')
