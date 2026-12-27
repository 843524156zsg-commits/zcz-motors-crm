// Offline wire compatibility only. All keys, messages, routes and the DB are synthetic.
import test from 'node:test'
import assert from 'node:assert/strict'
import {createDecipheriv, createHmac} from 'node:crypto'
import worker from './专用接收/worker/index.js'

const NOW=1800000000000, ROUTE_KEY='35'.repeat(32), HOOK='3a'.repeat(18)
const target='https://mock-bridge.trycloudflare.com'
const path='/hooks/ycloud/'+HOOK
const payload=Buffer.from(' {\r\n "type": "whatsapp.inbound_message.received", "text":"你好！  Салом ☃", "n":1.00 }\n')
const digest=(key,body)=>createHmac('sha256',key).update(body).digest('hex')
const auth=body=>digest(Buffer.from(ROUTE_KEY,'hex'),body)
const provider=(body,ts=NOW/1000)=>'t='+ts+',s='+digest('test-yc-only',Buffer.concat([Buffer.from(ts+'.'),body]))

class FakeDB {
  route=null
  writes=[]
  success=true
  prepare(sql){
    if(/^SELECT target, ts FROM bridge WHERE slot=1/.test(sql)){
      return {first:async()=>this.route}
    }
    if(!sql.startsWith('INSERT INTO bridge')||!sql.includes('WHERE excluded.ts>bridge.ts'))throw Error()
    return {bind:(next,ts)=>({run:async()=>{
      const changed=this.success&&(!this.route||ts>this.route.ts)
      if(changed){
        this.writes.push([next,ts])
        this.route={target:next,ts}
      }
      return {success:this.success,meta:{changes:Number(changed)}}
    }})}
  }
}

// Local Mac stub uses node:crypto rather than the worker's Web Crypto implementation.
function unpack(url,opts){
  const headers=new Headers(opts.headers)
  const kind=headers.get('x-kind'), ts=headers.get('x-now'), nonce=headers.get('x-nonce')
  const proof=headers.get('x-proof')==='-'?'':headers.get('x-proof')
  const aad=[kind,ts,nonce,proof].join('\n')
  const cipher=Buffer.from(opts.body)
  const dec=createDecipheriv('aes-256-gcm',Buffer.from(auth('delivery-v1'),'hex'),Buffer.from(nonce,'hex'))
  dec.setAAD(Buffer.from(aad))
  dec.setAuthTag(cipher.subarray(-16))
  const plain=Buffer.concat([dec.update(cipher.subarray(0,-16)),dec.final()])
  return {url,opts,kind,ts,nonce,proof,cipher,plain,ack:auth('ok\n'+aad)}
}

function fixture(t){
  const db=new FakeDB(),env={DB:db,ROUTE_KEY,HOOK}, deliveries=[]
  const control={fault:null,attempts:0}
  t.mock.method(Date,'now',()=>NOW)
  t.mock.method(globalThis,'fetch',async(url,opts)=>{
    control.attempts++
    const msg=unpack(url,opts)
    deliveries.push(msg)
    if(control.fault)return control.fault(msg)
    if(msg.kind==='event'&&msg.proof!==provider(msg.plain))return new Response(null,{status:403})
    return new Response(null,{headers:{'x-zcz-ack':msg.ack}})
  })
  const post=(route,body,headers={},scope=env)=>worker.fetch(new Request('https://unit.invalid'+route,{
    method:'POST',headers:{'content-type':'application/json; charset=utf-8',...headers},body
  }),scope)
  const setup=(route,obj,signAs=route)=>{
    const raw=JSON.stringify(obj)
    return post(route,raw,{'x-zcz-auth':auth(signAs+'\n'+raw)})
  }
  const register=(ts=NOW,url=target)=>setup('/gate',{target:url,ts})
  const event=(proof=provider(payload))=>post(path,payload,{'ycloud-signature':proof})
  return {post,setup,register,event,db,env,control,deliveries}
}

test('only a newer authenticated route may register or receive an acknowledgement',async t=>{
  const {register,db,control}=fixture(t)
  const res=await register()
  assert.equal(res.status,200)
  assert.equal(await res.text(),auth('registered\n'+JSON.stringify({target,ts:NOW})))
  assert.equal(res.headers.get('cache-control'),'no-store')
  const next='https://another-bridge.trycloudflare.com'
  assert.equal((await register()).ok,false)
  assert.equal((await register(NOW-10,next)).ok,false)
  assert.equal((await register(NOW+1,next)).status,200)
  db.success=false
  assert.equal((await register(NOW+2)).status,503)
  assert.deepEqual(db.writes,[[target,NOW],[next,NOW+1]])
  assert.equal(control.attempts,0)
})

test('reject unsigned, cross-signed, expired and non-tunnel registrations',async t=>{
  const {post,setup,register,db,control}=fixture(t)
  const obj={target,ts:NOW}
  assert.equal((await post('/gate',JSON.stringify(obj))).status,403)
  assert.equal((await setup('/gate',obj,'/probe')).status,403)
  for(const ts of [NOW-45001,NOW+45001,String(NOW)])assert.equal((await register(ts)).status,403)
  for(const bad of [target+'/extra',target+':1234',target+'.invalid',target+'@unit.invalid',
    target+'?other', 'http://localhost','https://unit.invalid','https://a.b.trycloudflare.com']){
    assert.equal((await register(NOW,bad)).status,403)
  }
  assert.deepEqual(db.writes,[])
  assert.equal(control.attempts,0)
})

test('block unconfigured, wrong route, MIME, oversized body or invalid provider headers',async t=>{
  const {post,event,register,env,control}=fixture(t)
  await register()
  const hdr={'ycloud-signature':provider(payload)}
  for(const field of ['HOOK','ROUTE_KEY','DB']){
    assert.equal((await post(path,payload,hdr,{...env,[field]:null})).status,404)
  }
  for(const bad of [path+'?debug=yes',path+'x','/receive','/hooks/ycloud']){
    assert.equal((await post(bad,payload,hdr)).status,404)
  }
  assert.equal((await post(path,payload,{...hdr,'content-type':'text/plain'})).status,415)
  assert.equal((await post(path,Buffer.alloc(3145729),hdr)).ok,false)
  for(const proof of ['', 'invalid', provider(payload,NOW/1000-301),provider(payload,NOW/1000+301)]){
    assert.equal((await event(proof)).status,403)
  }
  assert.equal(control.attempts,0)
})

test('no forwarding with missing, expired, future or invalid stored route',async t=>{
  const {event,db,control}=fixture(t)
  for(const route of [null,{target,ts:NOW-300001},{target,ts:NOW+45001},{target:'https://unit.invalid',ts:NOW}]){
    db.route=route
    assert.equal((await event()).status,503)
  }
  assert.equal(control.attempts,0)
})

test('original bytes and provider signature reach only the Mac stub, no payload in DB or response',async t=>{
  const {register,event,db,deliveries}=fixture(t)
  await register()
  const res=await event()
  assert.equal(res.status,200)
  assert.equal(await res.text(),'ok')
  assert.equal(deliveries.length,1)
  const msg=deliveries[0]
  assert.equal(msg.url,target+'/receive')
  assert.equal(msg.opts.method,'POST')
  assert.equal(msg.opts.redirect,'manual')
  assert.equal(msg.opts.headers['content-type'],'application/octet-stream')
  assert.equal(msg.kind,'event')
  assert.equal(msg.ts,String(NOW))
  assert.equal(msg.proof,provider(payload))
  assert.match(msg.nonce,/^[a-f0-9]{24}$/)
  assert.deepEqual(msg.plain,payload)
  assert.equal(msg.cipher.includes(payload),false)
  assert.deepEqual(db.writes,[[target,NOW]])
  // Correct header shape is not proof of origin. The Mac must reject the wrong provider signature.
  assert.equal((await event(provider(Buffer.from('not this body')))).ok,false)
  assert.deepEqual(db.writes,[[target,NOW]])
})

test('no acknowledgement on redirect, timeout, invalid proof or replayed Mac receipt',async t=>{
  const {register,event,deliveries,control}=fixture(t)
  await register()
  assert.equal((await event()).status,200)
  const first=deliveries[0]
  for(const fault of [
    m=>new Response(null,{status:302,headers:{'x-zcz-ack':m.ack}}),
    m=>new Response(null,{status:403,headers:{'x-zcz-ack':m.ack}}),
    ()=>{throw Error('synthetic network failure')},
    ()=>new Response(null),
    ()=>new Response(null,{headers:{'x-zcz-ack':'0'.repeat(64)}}),
    ()=>new Response(null,{headers:{'x-zcz-ack':first.ack}})
  ]){
    control.fault=fault
    const res=await event()
    assert.equal(res.status,503)
    assert.equal(await res.text(),'')
  }
  assert.equal(new Set(deliveries.map(msg=>msg.nonce)).size,7)
})

test('probe must authenticate and verify a dedicated encrypted Mac challenge',async t=>{
  const {register,setup,control,deliveries}=fixture(t)
  await register()
  const challenge='fa'.repeat(16),probe={challenge,ts:NOW}
  assert.equal((await setup('/probe',probe,'/gate')).status,403)
  assert.equal((await setup('/probe',{...probe,challenge:'invalid'})).status,400)
  assert.equal(control.attempts,0)
  const res=await setup('/probe',probe)
  assert.equal(res.status,200)
  assert.equal(await res.text(),auth('verified\n'+challenge))
  assert.equal(deliveries[0].kind,'check')
  assert.equal(deliveries[0].plain.toString(),challenge)
  assert.equal(deliveries[0].proof,'')
  control.fault=()=>new Response(null)
  assert.equal((await setup('/probe',probe)).status,503)
})
