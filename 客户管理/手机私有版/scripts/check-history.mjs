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
import vm from 'node:vm'
import {readFileSync} from 'node:fs'
const png=Buffer.from('89504e470d0a1a0a0000000d494844520000000100000001','hex')
const mp4=Buffer.concat([Buffer.from('000000186674797069736f6d','hex'),Buffer.alloc(262144,7)])
const asset=(data,kind,mime)=>({id:sha(data),kind,mime,size:data.length})
const img=asset(png,'image','image/png'),film=asset(mp4,'video','video/mp4')
const line=(side,entry)=>({side,kind:'对照译文',original:'test',zh:'合成说明',...entry})
const row={key:'11-0000',code:'11',tail:'0000',salesVisible:true,ver:1,revision:'a'.repeat(18),replyAccess:'open',
  model:'测试车',need:'需求',next:'复查',phone:'',waLinked:false,edits:[],dialog:[line('in',{media:[img]})]}
const direct={...row,key:'22-0000',code:'22',directOnly:true,salesVisible:false,replyAccess:'once',dialog:[]}
const lookup={...direct,key:'33-0000B',code:'33',tail:'0000B',lookupOnly:true,replyAccess:'blocked',
 dialog:[line('out',{media:[film]}),line('in',{mediaMissing:'image'})]}
const seed={handoffFilter:1,generated:'2026-12-25T00:00:00Z',rows:[row],directRows:[direct,lookup],mobileItems:[],mobileResults:[]}
const grants={'x-zcz-operators':sha('zcz-view-1/other@example.invalid'),'x-zcz-desks':'Derek'}
const publish=(d=seed,g=grants)=>internal('publish',d,g)
const blob=(key,item,data,part=0)=>({key,...item,total:Math.ceil(item.size/262144),part,data:data.subarray(262144*part,262144*(part+1)).toString('base64')})
const put=(payload,headers)=>internal('history-media',payload,headers)
const get=(key,item,part=0,headers=me)=>call('/history-media?'+new URLSearchParams({key,id:item.id,part}),headers)
const photo=blob(row.key,img,png),first=blob(lookup.key,film,mp4),last=blob(lookup.key,film,mp4,1)
await expect(put(photo),403)
assert.equal((await expect(publish())).count,1)
for(const bad of [{...lookup,replyAccess:'open'},{...lookup,lookupOnly:'true'},{...lookup,lookupOnly:false},
   {...lookup,directOnly:false},{...lookup,salesVisible:true},{...lookup,key:direct.key,code:direct.code,tail:direct.tail}]){
 await expect(publish({...seed,directRows:[direct,bad]}),422)
}
await expect(publish({...seed,rows:[{...row,lookupOnly:true}]}),422)
await expect(publish({...seed,mobileItems:[{key:lookup.key}]}),422)
const large=Array.from({length:1001},(_,i)=>({...lookup,key:'33-'+(1000+i),tail:String(1000+i),dialog:[]}))
await expect(publish({...seed,directRows:large}),422)
await expect(publish({...seed,directRows:large.slice(0,1000)}))
for(const bad of [{...img,id:img.id.toUpperCase()},{...img,mime:'image/svg+xml'},{...img,size:10485761},{...film,size:33554433},{...img,url:'external'}]){
 await expect(publish({...seed,rows:[{...row,dialog:[line('in',{media:[bad]})]}]}),422)
}
await expect(publish())
await expect(put(photo,me),403)
await expect(put(photo,{'x-zcz-owner':sha('incorrect')}),403)
await expect(put(photo,{'x-zcz-digest':sha('incorrect')}),422)
for(const change of [{id:'a'.repeat(64)},{key:'0000'},{size:0},{part:-1},{total:2},{mime:'image/jpeg'},{data:'bad'}]){
 await expect(put({...photo,...change}),422)
}
await expect(get(row.key,img),404)
for(const b of [photo,first,last,first,photo])assert.deepEqual(await expect(put(b)),{ok:true,id:b.id,part:b.part})
await expect(put({...last,data:Buffer.alloc(12).toString('base64')}),409)
for(const k of [direct.key,lookup.key])await expect(get(k,img),404)
await expect(put({...photo,key:lookup.key}))
await expect(get(lookup.key,img),404)
for(const h of [{},who('other2'),{...me,'sec-fetch-site':'cross-site'},{...me,'sec-fetch-dest':'image'},{...me,origin:'https://cross.invalid'}]){
 await expect(get(row.key,img,0,h),403)
}
for(const p of ['00','-1','1'])await expect(get(row.key,img,p),404)
for(const [data,actor] of [[photo,other],[first,me],[last,other]]){
 const r=await get(data.key,data,data.part,actor)
 assert.equal(r.status,200)
 const bytes=Buffer.from(await r.arrayBuffer())
 assert.equal(bytes.toString('base64'),data.data)
 assert.equal(r.headers.get('content-type'),'application/octet-stream')
 assert.equal(r.headers.get('x-zcz-digest'),sha(bytes))
 assert.equal(r.headers.get('x-zcz-viewer-key'),sha('zcz-view-1/'+actor['oai-authenticated-user-email']).slice(0,16))
 assert.match(r.headers.get('cache-control'),/no-store/)
}
for(const op of ['assistant','save','cancel','withdraw','transcript','phone','create']){
 const b={...lookup,mode:'ask',id:randomUUID(),create:op==='create'}
 const response=await expect(submit({id:randomUUID(),op:op==='create'?'save':op,body:b}),422)
 assert.match(response.error,/仅供查询/)
}
const uploadURL='/media?'+new URLSearchParams({...img,key:lookup.key,uploadId:randomUUID(),part:0,total:1})
await expect(call(uploadURL,{...me,origin:base,'content-type':'application/octet-stream','x-zcz-action':'owner-v1'},png),422)
assert.equal((await expect(internal('pull'))).items.length,0)
const list=await expect(call('/list',{...me,'user-agent':'ZCZCRM/1.0.14'}))
assert.deepEqual(list.directRows,[direct,lookup])
const queue=await expect(call('/mobile',other))
assert.deepEqual(queue.history,[])
assert.deepEqual(queue.items,[])
console.log('PASS: exact read-only lookup, direct row limit, no writes or uploads, per-client private media, access checks, chunk retries and digest')
const dlg={showModal(){this.open=true},close(){this.open=false}},stage={append(n){this.child=n}},status={}
const ctx=vm.createContext({
 D:{...seed,viewerKey:grants['x-zcz-operators'].slice(0,16)},rowNow:()=>lookup,tab:'chat',E:x=>x,
 $:selector=>({'#historyPreview':dlg,'#historyStage':stage,'#historyStatus':status})[selector],
 addEventListener(){},document:{hidden:false,addEventListener(){},createElement(tag){return {tag,removeAttribute(){},setAttribute(){}}}},
 unconfirmedMessage:()=>false,URL,URLSearchParams,Blob,crypto,AbortController,setTimeout,clearTimeout,
 fetch:async(path,opts)=>{assert.equal(opts.cache,'no-store');return call(path,other)},signedOut:false,
 clearTeamSession(){ctx.signedOut=true}
})
const run=s=>vm.runInContext(s,ctx)
run(readFileSync(new URL('../ui/workbench/history.js',import.meta.url),'utf8'))
assert.match(run('historyButtons(rowNow().dialog[1])'),/图片待补/)
// The inline preview must use the same customer, viewer and verified bytes as the modal.
const originalRow=ctx.rowNow
ctx.rowNow=()=>row
ctx.mockButton={isConnected:true,dataset:{historyMedia:img.id},prepend(x){this.image=x;x.remove=()=>{delete this.image}}}
ctx.mockView={key:row.key,viewer:ctx.D.viewerKey,ids:[img.id],box:{contains:()=>true},loads:new Set(),urls:new Map()}
await run('loadThumb(thumbView=mockView,mockButton)')
assert.equal(ctx.mockButton.image.tag,'img')
const inlineUrl=ctx.mockButton.image.src
assert.equal(sha(new Uint8Array(await (await fetch(inlineUrl)).arrayBuffer())),img.id)
run('reconcileHistory({...D,rows:[]})')
assert.equal(ctx.mockButton.image,undefined)
await assert.rejects(fetch(inlineUrl))
const savedFetch=ctx.fetch
ctx.fetch=async(...args)=>{const r=await savedFetch(...args);ctx.rowNow=originalRow;return r}
await run('loadThumb(thumbView=mockView,mockButton)')
assert.equal(ctx.mockButton.image,undefined)
run('dropThumbs()')
ctx.fetch=savedFetch
ctx.rowNow=originalRow
console.log('PASS: verified inline photo, revoke and late result during customer switch')
const open=()=>run('openHistory(rowNow().dialog[0].media[0].id)')
await open()
assert.equal(stage.child?.tag,'video',status.textContent)
assert.ok(stage.child.controls&&stage.child.playsInline)
const url=stage.child.src
assert.match(url,/^blob:/)
assert.equal((await (await fetch(url)).arrayBuffer()).byteLength,mp4.length)
run('reconcileHistory({...D,directRows:[]})')
assert.equal(dlg.open,false)
assert.equal(run('historyPreview'),null)
await assert.rejects(fetch(url))
const normal=ctx.fetch
ctx.fetch=async path=>{const r=await call(path,other);r.headers.set('x-zcz-digest','0'.repeat(64));return r}
await open()
assert.match(status.textContent,/校验失败/)
run('closeHistory()')
ctx.fetch=async path=>{
 const r=await call(path,other),bytes=Buffer.from(await r.arrayBuffer())
 bytes[0]^=1
 r.headers.set('x-zcz-digest',sha(bytes))
 return new Response(bytes,{headers:r.headers})
}
await open()
assert.match(status.textContent,/校验失败/)
run('closeHistory()')
ctx.fetch=normal
await expect(publish({...seed,directRows:[direct]}))
await expect(get(lookup.key,film),404)
await open()
assert.match(status.textContent,/视频待补/)
run('closeHistory()')
await expect(publish(seed,{}))
await expect(get(lookup.key,film,0,other),403)
await open()
assert.equal(ctx.signedOut,true)
assert.equal(run('historyPreview'),null)
assert.equal(dlg.open,false)
assert.equal(dlg.innerHTML,'')
await expect(publish({...seed,rows:[],directRows:[]}))
await expect(get(row.key,img),404)
await expect(get(lookup.key,film),404)
console.log('PASS: temporary blob, playback, mismatch and whole-file checks, loss of scope, absent media and immediate revocation')
