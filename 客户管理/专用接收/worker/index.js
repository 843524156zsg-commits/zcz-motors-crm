// Only a short-lived route is kept. Event bodies pass through memory. A 2xx needs a signed Mac acknowledgement.
const enc = new TextEncoder()
const bytes = s => enc.encode(s)
const hex = a => [...new Uint8Array(a)].map(b=>b.toString(16).padStart(2,'0')).join('')
const bin = s=>Uint8Array.from(s.match(/../g), b=>parseInt(b,16))
const key = async s => crypto.subtle.importKey('raw',bin(s),{name:'HMAC',hash:'SHA-256'},false,['sign','verify'])
const mac = async (k,s) => hex(await crypto.subtle.sign('HMAC',k,bytes(s)))
const valid = async (k,s,sig) => typeof sig==='string' && /^[a-f0-9]{64}$/.test(sig) && crypto.subtle.verify('HMAC',k,bin(sig),bytes(s))
const baseHeaders = {'cache-control':'no-store','content-security-policy':"default-src 'none'; frame-ancestors 'none'",'referrer-policy':'no-referrer','x-content-type-options':'nosniff'}
const reply = (status,body=null) => new Response(body,{status,headers:baseHeaders})
const targetOK = s=>typeof s==='string' && /^https:\/\/[a-z0-9][a-z0-9-]{1,61}[a-z0-9]\.trycloudflare\.com$/.test(s)
async function read(req,max) {
  if (!req.body || Number(req.headers.get('content-length'))>max) throw Error()
  const reader=req.body.getReader(), chunks=[]
  let total=0
  while(true){
    const {done,value}=await reader.read()
    if(done)break
    if((total+=value.length)>max){await reader.cancel();throw Error()}
    chunks.push(value)
  }
  if(!total)throw Error()
  const out=new Uint8Array(total)
  let i=0
  for (const ch of chunks){out.set(ch,i);i+=ch.length}
  return out
}
async function main(r,env){
  const {pathname:p,search}=new URL(r.url)
  if(p==='/' && r.method==='GET')return reply(200,'ZCZ Motors | Private notification gateway')
  if(search||r.method!=='POST'||!env.DB||!env.ROUTE_KEY||!env.HOOK)return reply(404)
  const callback=p==='/hooks/ycloud/'+env.HOOK
  const setup=p==='/gate'||p==='/probe'
  if(!callback&&!setup)return reply(404)
  if(r.headers.get('content-type')?.split(';')[0].trim().toLowerCase()!=='application/json')return reply(415)
  const k=await key(env.ROUTE_KEY), now=Date.now()
  let proof='',data,kind='event'
  if(setup){
    const raw=new TextDecoder().decode(await read(r,1024))
    if(!await valid(k,p+'\n'+raw,r.headers.get('x-zcz-auth')))return reply(403)
    const obj=JSON.parse(raw)
    if(!Number.isSafeInteger(obj.ts)||Math.abs(now-obj.ts)>45000)return reply(403)
    if(p==='/gate'){
      if(!targetOK(obj.target))return reply(403)
      const upd=await env.DB.prepare('INSERT INTO bridge(slot,target,ts) VALUES(1,?,?) ON CONFLICT(slot) DO UPDATE SET target=excluded.target,ts=excluded.ts WHERE excluded.ts>bridge.ts').bind(obj.target,obj.ts).run()
      return upd.success && upd.meta?.changes===1 ? reply(200,await mac(k,'registered\n'+raw)):reply(503)
    }
    if(!/^[a-f0-9]{32}$/.test(obj.challenge))return reply(400)
    data=bytes(obj.challenge)
    kind='check'
  }else{
    proof=r.headers.get('ycloud-signature')||''
    const match=proof.match(/(?:^|,)\s*t=([0-9]{1,12})(?:,|$)/g)
    if(proof.length>4096||match?.length!==1 || !/(?:^|,)\s*s=[a-fA-F0-9]{64}(?:,|$)/.test(proof) || Math.abs(now/1000-Number(match[0].match(/[0-9]+/)[0]))>300)return reply(403)
    data=await read(r,3145728)
  }
  const route=await env.DB.prepare('SELECT target, ts FROM bridge WHERE slot=1').first()
  if(!route||route.ts<now-300000||route.ts>now+45000||!targetOK(route.target))return reply(503)
  const iv=crypto.getRandomValues(new Uint8Array(12))
  const aad=[kind,String(now),hex(iv),proof].join('\n')
  const akey=await crypto.subtle.importKey('raw',bin(await mac(k,'delivery-v1')),'AES-GCM',false,['encrypt'])
  const encrypted=await crypto.subtle.encrypt({name:'AES-GCM',iv,additionalData:bytes(aad)},akey,data)
  const res=await fetch(route.target+'/receive',{method:'POST',redirect:'manual',body:encrypted,signal:AbortSignal.timeout(6500),
    headers:{'content-type':'application/octet-stream','x-kind':kind,'x-now':String(now),'x-nonce':hex(iv),'x-proof':proof||'-'}})
  if(res.status!==200||!await valid(k,'ok\n'+aad,res.headers.get('x-zcz-ack')))return reply(503)
  return setup?reply(200,await mac(k,'verified\n'+new TextDecoder().decode(data))):reply(200,'ok')
}
export default {async fetch(r,env){try{return await main(r,env)}catch{return reply(503)}}}
