// 历史附件和待发任务分开。每个分片都要重新检查登录账号和最新名单。
const historyHash=id=>typeof id==='string'&&/^[a-f0-9]{64}$/.test(id)
const historyPart=(owner,key,id,part)=>'management/history-media-v1/'+owner+'/'+key+'/'+id+'/'+part
function historyMeta(item){
 if(!item||!historyHash(item.id)||!Number.isSafeInteger(item.size)||item.size<1)return false
 return item.kind==='image'&&imageTypes.includes(item.mime)&&item.size<=10*MiB||
        item.kind==='video'&&videoTypes.includes(item.mime)&&item.size<=32*MiB
}
function historyMessage(m){
 if(m.mediaMissing&&!['image','video'].includes(m.mediaMissing))return false
 if(m.media!==undefined&&(!Array.isArray(m.media)||!m.media.every(x=>historyMeta(x)&&
   Object.keys(x).every(k=>['id','kind','size','mime'].includes(k)))))return false
 if(!m.mediaMissing&&!m.media?.length)return true
 return ['in','out'].includes(m.side)&&!/草稿|待发|待核发送|未发|发送待核|发送中|发送失败|定时|未确认|撤销|排队|处理中/.test([m.kind,m.state].join(' '))
}
const sameHistory=(a,b)=>!!a&&a.id===b.id&&a.kind===b.kind&&a.mime===b.mime&&Number(a.size)===b.size
const historyUnavailable=()=>json({ok:false,error:'原件待补或当前档案已更新，请重新读取。'},404)
async function storeHistory(bucket,owner,data){
 const current=await bucket.head(file)
 if(!current||current.customMetadata?.owner!==owner)return forbidden()
 const invalid=()=>json({ok:false,error:'请核实归档附件的类型、分片和摘要。'},422)
 if(!historyMeta(data)||typeof data.key!=='string'||!keyPattern.test(data.key)||
    Object.keys(data).some(k=>!['key','id','kind','mime','size','part','total','data'].includes(k)))return invalid()
 const {key,id,kind,mime,part,total,size}=data
 if(!Number.isInteger(part)||part<0||part>=total||total!==Math.ceil(size/chunkSize))return invalid()
 const length=Math.min(chunkSize,size-part*chunkSize)
 if(typeof data.data!=='string'||data.data.length!==4*Math.ceil(length/3))return invalid()
 let binary
 try{binary=atob(data.data)}catch{return invalid()}
 if(binary.length!==length||btoa(binary)!==data.data)return invalid()
 const bytes=new Uint8Array(length)
 for(let i=0;i<length;i++)bytes[i]=binary.charCodeAt(i)
 if(!part&&!mediaMagic(bytes,mime))return invalid()
 const digest=await hash(bytes)
 if(total===1&&id!==digest)return invalid()
 const path=historyPart(owner,key,id,part)
 const metadata={owner,key,id,kind,mime,size:String(size),part:String(part),digest}
 // 同一个客户和内容摘要只能重试相同字节。不同批次可并行上传，互不覆盖。
 const prior=await bucket.head(path)
 if(!prior)await bucket.put(path,bytes.buffer,{onlyIf:{etagDoesNotMatch:'*'},customMetadata:metadata,
   httpMetadata:{contentType:'application/octet-stream'}})
 const got=(prior||await bucket.head(path))?.customMetadata
 if(!got||Object.keys(metadata).some(k=>got[k]!==metadata[k]))return json({ok:false,error:'分片已变化，请重新核对。'},409)
 return json({ok:true,id,part})
}
// 仅缓存同一快照的编号和附件描述，不缓存账号权限、对话或媒体内容。
let historyIndex=null
async function findHistory(bucket,meta,key,id){
 if(!handoffReady(meta)||!historyHash(meta.digest))return
 if(historyIndex?.owner!==meta.owner||historyIndex.digest!==meta.digest){
   const record=await bucket.get(file)
   if(!record||record.customMetadata?.owner!==meta.owner||record.customMetadata.digest!==meta.digest||
      !handoffReady(record.customMetadata))return
   const rows=new Map()
   for(const row of readableRows(await record.json())){
    for(const msg of row.dialog)if(msg.media?.length&&historyMessage(msg))
      for(const entry of msg.media)rows.set(row.key+'/'+entry.id,entry)
   }
   historyIndex={owner:meta.owner,digest:meta.digest,rows}
 }
 return historyIndex.rows.get(key+'/'+id)
}
async function readHistory(req,bucket,actor){
 const url=new URL(req.url),q=url.searchParams,h=req.headers
 if(req.method!=='GET'||!['','empty'].includes(h.get('sec-fetch-dest')||'')||
    h.has('origin')&&h.get('origin')!==url.origin)return forbidden()
 const key=q.get('key'),id=q.get('id'),n=q.get('part')
 if(!keyPattern.test(key||'')||!historyHash(id)||!/^(0|[1-9]\d{0,2})$/.test(n||'')||
   [...q.keys()].length!==3)return historyUnavailable()
 const meta=(await bucket.head(file))?.customMetadata
 if(!authorized(meta,actor))return forbidden()
 const entry=await findHistory(bucket,meta,key,id),part=Number(n)
 if(!entry||part>=Math.ceil(entry.size/chunkSize))return historyUnavailable()
 const object=await bucket.get(historyPart(meta.owner,key,id,part)),md=object?.customMetadata
 if(!sameHistory(md,entry)||md.owner!==meta.owner||md.key!==key||md.part!==n)return historyUnavailable()
 const bytes=await object.arrayBuffer()
 if(bytes.byteLength!==Math.min(chunkSize,entry.size-part*chunkSize)||await hash(bytes)!==md.digest)return historyUnavailable()
 const last=(await bucket.head(file))?.customMetadata
 if(last?.owner!==meta.owner||!authorized(last,actor))return forbidden()
 if(!handoffReady(last)||last.digest!==meta.digest&&!sameHistory(await findHistory(bucket,last,key,id),entry))return historyUnavailable()
 return new Response(bytes,{headers:{...baseHeaders,'Content-Type':'application/octet-stream','Content-Disposition':'attachment',
    'Cross-Origin-Resource-Policy':'same-origin','X-Zcz-Viewer-Key':viewer(last,actor).viewerKey,'X-Zcz-Digest':md.digest,'X-Zcz-Part':n,'X-Zcz-Size':md.size,
    'X-Zcz-Total':String(Math.ceil(entry.size/chunkSize)),'X-Zcz-Kind':md.kind,'X-Zcz-Mime':md.mime}})
}
