// Private staging only. No file names, public object URLs or client download route.
// The trusted Mac is the sole consumer, while it holds a matching queue item.
const chunkSize=256*1024,MiB=1024*1024,mediaTTL=24*60*60*1000
const imageTypes=['image/jpeg','image/png','image/webp'],videoTypes=['video/mp4','video/quicktime']
const mediaPrefix='management/reply-media-v1/'
const manifestPath=id=>mediaPrefix+'index/'+id
const partPath=(id,n)=>mediaPrefix+'parts/'+id+'/'+n
const mediaUUID=id=>typeof id==='string'&&uuidPattern.test(id)&&!/^[0-]+$/.test(id)
const validMediaList=ids=>Array.isArray(ids)&&ids.length>0&&ids.length<=6&&ids.every(mediaUUID)&&new Set(ids).size===ids.length
const mediaProblem=(reason='附件不完整或已过期，请重新选择')=>queueProblem(reason,422)
function mediaMagic(data,mime){
 const b=new Uint8Array(data),ascii=(off,n)=>String.fromCharCode(...b.subarray(off,off+n))
 if(mime==='image/jpeg')return b[0]===255&&b[1]===216&&b[2]===255
 if(mime==='image/png')return ascii(0,8)==='\x89PNG\r\n\x1a\n'
 if(mime==='image/webp')return ascii(0,4)==='RIFF'&&ascii(8,4)==='WEBP'
 // These are only container signatures. The Mac checks the full file before use.
 return b.length>=12&&(ascii(4,4)==='ftyp'&&!/^(?:avif|avis|mif1|msf1|heic|heix|hevc|hevx)$/.test(ascii(8,4))||
   mime==='video/quicktime'&&['moov','mdat','wide'].includes(ascii(4,4)))
}
async function readChunk(req,size){
 if(!req.body||req.headers.has('content-length')&&Number(req.headers.get('content-length'))!==size)return null
 const reader=req.body.getReader(),bytes=new Uint8Array(size)
 let offset=0
 while(true){
  const {done,value}=await reader.read()
  if(done)break
  if(offset+value.length>size){await reader.cancel();return null}
  bytes.set(value,offset);offset+=value.length
 }
 return offset===size?bytes.buffer:null
}
async function writeManifest(bucket,m,etag){
 return bucket.put(manifestPath(m.id),JSON.stringify(m),{
  onlyIf:etag?{etagMatches:etag}:{etagDoesNotMatch:'*'},
  customMetadata:{owner:m.owner,expires:String(m.expires),total:String(m.total)},
  httpMetadata:{contentType:'application/json'}})
}
async function mediaUpload(req,bucket,actor){
 const h=req.headers,url=new URL(req.url),p=url.searchParams
 if(req.method!=='POST'||h.get('x-zcz-action')!=='owner-v1'||h.get('content-type')!=='application/octet-stream')return forbidden()
 if(h.get('origin')==='null'&&h.get('sec-fetch-site')==='same-origin'&&h.get('sec-fetch-mode')==='same-origin')
  return mediaProblem('附件未提交。请保留输入并重新打开工作台')
 if(h.get('origin')!==url.origin)return forbidden()
 const snapshot=await bucket.head(file),meta=snapshot?.customMetadata
 if(!meta||!authorized(meta,actor))return forbidden()
 if(!handoffReady(meta))return mediaProblem('正在更新工作台，请稍后刷新')
 const id=p.get('uploadId'),key=p.get('key'),kind=p.get('kind'),mime=p.get('mime')
 const number=k=>/^(?:0|[1-9]\d{0,9})$/.test(p.get(k)||'')?Number(p.get(k)):-1
 const part=number('part'),total=number('total'),size=number('size')
 const cap=kind==='image'&&imageTypes.includes(mime)?10*MiB:kind==='video'&&videoTypes.includes(mime)?32*MiB:0
 if(!keyPattern.test(key||'')||!mediaUUID(id)||size<1||size>cap||total!==Math.ceil(size/chunkSize)||part<0||part>=total)
  return mediaProblem('请检查客户编号、附件格式、大小和分片')
 const owner=meta.owner,index=manifestPath(id)
 let old=await bucket.get(index),m=old?await old.json():null
 if(m&&(m.owner!==owner||m.actor!==actor||m.key!==key||m.kind!==kind||m.mime!==mime||m.size!==size||
   m.total!==total||m.expires<=Date.now()))return mediaProblem()
 if(part>(m?.hashes.length||0))return mediaProblem('请按顺序重传附件')
 if(!m||m.snapshot!==meta.digest){
  const current=await bucket.get(file)
  if(!current||!authorized(current.customMetadata,actor)||current.customMetadata.digest!==meta.digest)return mediaProblem('名单更新中，请重试')
  const row=readableRows(await current.json()).find(r=>r.key===key)
  if(!row||replyProtected(row))return mediaProblem('当前客户不允许代回，附件未提交')
 }
 const bytes=await readChunk(req,Math.min(chunkSize,size-part*chunkSize))
 if(!bytes||part===0&&!mediaMagic(bytes,mime))return mediaProblem('文件格式与内容不一致，未提交')
 const digest=await hash(bytes)
 if(!m){
  m={id,key,owner,actor,kind,mime,size,total,snapshot:meta.digest,expires:Date.now()+mediaTTL,hashes:[]}
  old=await writeManifest(bucket,m)
  if(!old)return mediaProblem('附件编号已使用，请核实')
 }
 if(!m.hashes[part]){
  const object=partPath(id,part)
  const put=await bucket.put(object,bytes,{onlyIf:{etagDoesNotMatch:'*'},customMetadata:{digest,owner},
   httpMetadata:{contentType:'application/octet-stream'}})
  if(!put&&(await bucket.head(object))?.customMetadata?.digest!==digest)return mediaProblem()
  m.snapshot=meta.digest;m.hashes.push(digest)
  if(!await writeManifest(bucket,m,old.etag))return mediaProblem('正在同步此附件，请重试')
 }else if(m.hashes[part]!==digest)return mediaProblem('附件内容已变化，请重新选择')
 return json({ok:true,mediaId:id,part,total})
}
async function bindMedia(bucket,ids,owner,actor,key,claim){
 if(!validMediaList(ids))return false
 const checked=[]
 let sum=0
 for(const id of ids){
  const old=await bucket.get(manifestPath(id))
  if(!old)return false
  const m=await old.json()
  if(m.id!==id||m.owner!==owner||m.actor!==actor||m.key!==key||m.expires<=Date.now()||
     m.total!==m.hashes.length||m.claimed&&m.claimed!==claim||m.kind==='video'&&ids.length!==1||
     checked.some(x=>x.m.hashes.join()===m.hashes.join()))return false
  sum+=m.size
  checked.push({old,m})
 }
 if(sum>48*MiB)return false
 for(const {old,m} of checked)if(!m.claimed){
  m.claimed=claim
  if(!await writeManifest(bucket,m,old.etag))return false
 }
 return true
}
async function mediaDownload(bucket,owner,{id,mediaId,part}={}){
 if(!mediaUUID(id)||!mediaUUID(mediaId)||!Number.isSafeInteger(part)||part<0)return forbidden()
 const meta=(await bucket.head(file))?.customMetadata
 if(meta?.owner!==owner||!handoffReady(meta))return forbidden()
 const queue=await bucket.get(queueFile)
 if(!queue||queue.customMetadata?.owner!==owner)return forbidden()
 const state=await queue.json(),t=state.actions.find(a=>a.id===id)
 if(!t||t.retired||t.op!=='assistant'||t.stage!=='taken'||t.action?.body?.mode!=='reply'||
    !t.action.body.mediaIds?.includes(mediaId)||!authorized(meta,t.actor)||!(await queueScope(bucket,meta,state)).has(t.key))return forbidden()
 const idx=await bucket.get(manifestPath(mediaId))
 if(!idx)return mediaProblem()
 const m=await idx.json()
 if(m.claimed!==id||m.owner!==owner||t.actor!==m.actor||t.key!==m.key||part>=m.total||m.id!==mediaId)return forbidden()
 if(m.expires<=Date.now())return mediaProblem()
 const object=await bucket.get(partPath(mediaId,part))
 if(!object||object.customMetadata?.owner!==owner||object.customMetadata.digest!==m.hashes[part])return mediaProblem()
 const bytes=await object.arrayBuffer()
 if(await hash(bytes)!==m.hashes[part])return mediaProblem()
 return new Response(bytes,{headers:{...baseHeaders,'Content-Type':'application/octet-stream',
  'X-Zcz-Total':String(m.total),'X-Zcz-Size':String(m.size),'X-Zcz-Kind':m.kind,
  'X-Zcz-Mime':m.mime,'X-Zcz-Part':String(part),'X-Zcz-Digest':m.hashes[part]}})
}
// Best effort cleanup. Delete part data first. A failed delete leaves the index for expiry cleanup.
async function purgeMedia(bucket,ids,owner,claim){
 if(!bucket.delete)return
 for(const id of ids){
  try{
   const rec=await bucket.get(manifestPath(id))
   if(!rec||rec.customMetadata?.owner!==owner)continue
   const m=await rec.json()
   if(claim?m.claimed!==claim:m.expires>Date.now())continue
   await bucket.delete(Array.from({length:m.total},(_,i)=>partPath(id,i)))
   await bucket.delete(manifestPath(id))
  }catch{}
 }
}
async function sweepMedia(bucket,owner){
 if(!bucket.list||!bucket.delete)return
 try{
  const list=await bucket.list({prefix:mediaPrefix+'index/',limit:100,include:['customMetadata']})
  const ids=list.objects.filter(o=>o.customMetadata?.owner===owner&&Number(o.customMetadata.expires)<=Date.now())
   .slice(0,4).map(o=>o.key.slice((mediaPrefix+'index/').length)).filter(mediaUUID)
  await purgeMedia(bucket,ids,owner)
 }catch{}
}
