// No remote connections. Use random, short-lived keys and an in-memory database.
import assert from 'node:assert/strict'
import {createHmac,randomBytes} from 'node:crypto'
import gateway from '../dist/server/index.js'
const key=randomBytes(32)
const sign=s=>createHmac('sha256',key).update(s).digest('hex')
let route=null, forwarded=0
const env={HOOK:randomBytes(32).toString('hex'),ROUTE_KEY:key.toString('hex'),DB:{
  prepare:sql=>sql.startsWith('SELECT')?{first:()=>route}:{
    bind:(target,ts)=>({run:()=>{route={target,ts};return {success:true,meta:{changes:1}}}})
  }
}}
const request=(path,data,headers={})=>gateway.fetch(new Request('https://example.invalid'+path,{
  method:'POST',headers:{'content-type':'application/json',...headers},body:data
}),env)
const register=(path,data)=>{
  const raw=JSON.stringify(data)
  return request(path,raw,{'x-zcz-auth':sign(path+'\n'+raw)})
}
const originalFetch=globalThis.fetch
let allow=false
try {
  globalThis.fetch=async(url,init)=>{
    forwarded++
    assert.equal(url,route.target+'/receive')
    assert.equal(init.redirect,'manual')
    const h=init.headers
    const aad=['x-kind','x-now','x-nonce','x-proof'].map(k=>h[k]==='-'?'':h[k]).join('\n')
    return new Response('ok',{headers:{'x-zcz-ack':allow?sign('ok\n'+aad):'invalid'}})
  }
  assert.equal((await request('/gate','{}')).status,403)
  assert.equal((await register('/gate',{target:'https://example.invalid',ts:Date.now()})).status,403)
  assert.equal((await register('/gate',{target:'https://synthetic-only.trycloudflare.com',ts:Date.now()})).status,200)
  const path='/hooks/ycloud/'+env.HOOK
  const headers={'ycloud-signature':'t='+Math.floor(Date.now()/1000)+',s='+randomBytes(32).toString('hex')}
  assert.equal((await request(path,'{}')).status,403)
  assert.equal(forwarded,0)
  assert.equal((await request(path,'{}',headers)).status,503)
  allow=true
  assert.equal((await request(path,'{}',headers)).status,200)
  assert.equal((await register('/probe',{ts:Date.now(),challenge:randomBytes(16).toString('hex')})).status,200)
  route.ts=Date.now()-310000
  assert.equal((await request(path,'{}',headers)).status,503)
  assert.equal(forwarded,3)
  console.log('PASS: registration, expiry, callback, acknowledgement and probe with mocked transport')
} finally {
  globalThis.fetch=originalFetch
}
