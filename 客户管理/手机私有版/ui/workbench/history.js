// 私有浏览器仅为当前打开的附件保留一个临时对象，切换客户、关闭或撤权立即释放。
let historyPreview=null
const historyID=id=>typeof id==='string'&&/^[0-9a-f]{64}$/.test(id)
function safeAsset(a){
 return a&&historyID(a.id)&&Number.isSafeInteger(a.size)&&a.size>0&&
   (a.kind==='image'&&['image/jpeg','image/png','image/webp'].includes(a.mime)&&a.size<=10485760||
    a.kind==='video'&&['video/mp4','video/quicktime'].includes(a.mime)&&a.size<=33554432)
}
function storedMedia(m){
 return !!(m&&['in','out'].includes(m.side)&&!unconfirmedMessage(m)&&
  (['image','video'].includes(m.mediaMissing)||Array.isArray(m.media)&&m.media.some(safeAsset)))
}
const assetLabel=kind=>kind==='video'?'视频':'图片'
function historyButtons(m){
 const files=(m.media||[]).filter(safeAsset)
 const items=files.map((a,i)=>{
   const video=a.kind==='video'
   const size=a.size<1048576?Math.ceil(a.size/1024)+' KB':(a.size/1048576).toFixed(1)+' MB'
   return '<button type="button" class="historyOpen" data-history-media="'+a.id+'">'+
    (video?'播放视频':'查看图片')+(files.length>1?' '+(i+1):'')+'<small>'+size+'</small></button>'
 }).join('')
 const missing=m.mediaMissing?'<span class="historyMissing">'+assetLabel(m.mediaMissing)+'待补，请在 WhatsApp 原对话查看</span>':''
 return '<div class="historyFiles">'+items+missing+'</div>'
}
function historyEntry(r,id){
 if(!r||!historyID(id))return null
 for(const m of r.dialog||[])if(storedMedia(m)){
   const a=m.media?.find(a=>safeAsset(a)&&a.id===id)
   if(a)return a
 }
 return null
}
function closeHistory(){
 const p=historyPreview
 if(!p)return
 historyPreview=null
 p.abort.abort()
 if(p.player){
   p.player.pause?.()
   p.player.removeAttribute('src')
   p.player.load?.()
 }
 if(p.url)URL.revokeObjectURL(p.url)
 p.dialog.onclose=null
 if(p.dialog.open)p.dialog.close()
 p.dialog.innerHTML=''
}
function reconcileHistory(data){
 if(thumbView){
  const r=[...(data?.rows||[]),...(data?.directRows||[])].find(x=>x.key===thumbView.key)
  if(!r||thumbView.viewer!==data.viewerKey||!thumbView.ids.every(id=>historyEntry(r,id)))dropThumbs()
 }
 const p=historyPreview
 if(!p)return
 const row=data?.rows?.find(r=>r.key===p.key)||data?.directRows?.find(r=>r.key===p.key)
 const a=historyEntry(row,p.item.id)
 if(!a||p.viewer!==(data?.viewerKey||'')||a.mime!==p.item.mime||a.size!==p.item.size)closeHistory()
}
async function historySHA(bytes){
 const digest=await crypto.subtle.digest('SHA-256',bytes)
 return Array.from(new Uint8Array(digest),b=>b.toString(16).padStart(2,'0')).join('')
}
async function loadHistoryPart(p,part){
 const query=new URLSearchParams({key:p.key,id:p.item.id,part:String(part)})
 const timer=setTimeout(()=>p.abort.abort(),30000)
 try{
   const res=await fetch('/history-media?'+query,{method:'GET',credentials:'same-origin',cache:'no-store',
      redirect:'manual',mode:'same-origin',referrerPolicy:'no-referrer',signal:p.abort.signal})
   if(p.view ? !thumbLive(p) : historyPreview!==p)throw Error('closed')
   const type=res.headers.get('content-type')?.split(';')[0]
   if(res.status===401||res.status===403||res.status===200&&p.viewer!==res.headers.get('x-zcz-viewer-key')||res.type==='opaqueredirect'||res.redirected||type==='text/html'){
     closeHistory()
     if(typeof clearTeamSession==='function')clearTeamSession()
     else resetReaderSession()
     throw Error('expired')
   }
   if(res.status!==200||type!=='application/octet-stream')throw Error(res.status===404?'missing':'invalid')
   const digest=res.headers.get('x-zcz-digest')
   const bytes=await res.arrayBuffer()
   if(bytes.byteLength!==Math.min(262144,p.item.size-part*262144)||
      !historyID(digest)||await historySHA(bytes)!==digest)throw Error('invalid')
   return new Uint8Array(bytes)
 }finally{clearTimeout(timer)}
}
async function openHistory(id){
 const row=rowNow(),item=historyEntry(row,id)
 if(!D||tab!=='chat'||!item||document.hidden)return
 closeHistory()
 const dialog=$('#historyPreview')
 const p=historyPreview={item,key:row.key,viewer:D.viewerKey||'',dialog,abort:new AbortController()}
 const title=assetLabel(item.kind)
 dialog.innerHTML='<div class="historyTop"><strong>'+title+' · '+E(row.key)+'</strong><button type="button" data-op="closeHistory">关闭</button></div>'+
   '<div class="historyStage" id="historyStage"></div><p role="status" id="historyStatus">正在核对归档原件…</p>'
 dialog.onclose=()=>{if(historyPreview===p)closeHistory()}
 dialog.showModal()
 const stage=$('#historyStage'),status=$('#historyStatus')
 try{
   const bytes=new Uint8Array(item.size),total=Math.ceil(item.size/262144)
   let next=0,done=0
   async function load(){
    while(next<total&&historyPreview===p&&!p.abort.signal.aborted){
     const part=next++,chunk=await loadHistoryPart(p,part)
     if(historyPreview!==p||p.abort.signal.aborted)return
     bytes.set(chunk,part*262144)
     status.textContent='正在读取'+title+' · '+Math.round(100*++done/total)+'%'
    }
   }
   await Promise.all(Array.from({length:Math.min(4,total)},load))
   if(historyPreview!==p)return
   if(done!==total||await historySHA(bytes)!==item.id)throw Error('invalid')
   if(historyPreview!==p)return
   if(!D||rowNow()?.key!==p.key||!historyEntry(rowNow(),id)||tab!=='chat'||document.hidden){closeHistory();return}
   p.url=URL.createObjectURL(new Blob([bytes],{type:item.mime}))
   const node=p.player=document.createElement(item.kind==='video'?'video':'img')
   if(item.kind==='video'){
    node.controls=true;node.playsInline=true;node.disablePictureInPicture=true
    node.setAttribute('controlslist','nodownload noremoteplayback')
   }else node.alt='已归档图片'
   node.onerror=()=>{if(historyPreview===p)status.textContent='当前设备无法打开此'+title+'，请核查格式或原件。'}
   status.textContent=''
   node.src=p.url;stage.append(node)
 }catch(err){
   if(historyPreview!==p)return
   p.abort.abort()
   status.textContent=err.message==='missing'?title+'待补，或该附件已不在当前档案中。':'读取或校验失败，请关闭后重试。'
 }
}
document.addEventListener('visibilitychange',()=>{if(document.hidden)closeHistory()})
addEventListener('pagehide',closeHistory)

// Only a visible conversation gets inline images. Videos are fetched on request.
let thumbView=null
function dropThumbs(){
 const v=thumbView
 if(!v)return
 thumbView=null
 v.watch?.disconnect()
 v.lazy?.disconnect()
 for(const controller of v.loads)controller.abort()
 for(const [img,url] of v.urls){img.remove();URL.revokeObjectURL(url)}
 v.urls.clear()
}
function thumbLive(p){
 return thumbView===p.view&&!document.hidden&&p.button.isConnected&&p.view.box.contains(p.button)&&
  D&&p.viewer===D.viewerKey&&tab==='chat'&&rowNow()?.key===p.key&&!!historyEntry(rowNow(),p.item.id)
}
async function loadThumb(v,button){
 const item=historyEntry(rowNow(),button.dataset.historyMedia)
 if(!item||item.kind!=='image'||item.size>2097152)return
 const p={item,key:v.key,viewer:v.viewer,view:v,button,abort:new AbortController()}
 if(!thumbLive(p))return
 v.loads.add(p.abort)
 try{
  const bytes=new Uint8Array(item.size)
  for(let n=0;n*262144<item.size;n++){
   const chunk=await loadHistoryPart(p,n)
   if(!thumbLive(p))return
   bytes.set(chunk,n*262144)
  }
  if(await historySHA(bytes)!==item.id||!thumbLive(p))return
  const img=document.createElement('img')
  const url=URL.createObjectURL(new Blob([bytes],{type:item.mime}))
  img.alt='';img.decoding='async'
  img.onerror=()=>{img.remove();if(v.urls.delete(img))URL.revokeObjectURL(url)}
  v.urls.set(img,url)
  button.prepend(img)
  img.src=url
 }catch{ /* The original Open button stays available for a manual retry. */ }
 finally{v.loads.delete(p.abort)}
}
function mountThumbs(box){
 dropThumbs()
 if(typeof MutationObserver==='undefined'||!box?.querySelectorAll||!D?.viewerKey||
     tab!=='chat'||!rowNow()||document.hidden)return
 const targets=Array.from(box.querySelectorAll('.historyOpen[data-history-media]')).filter(b=>{
  const item=historyEntry(rowNow(),b.dataset.historyMedia)
  return item?.kind==='image'&&item.size<=2097152
 })
 if(!targets.length)return
 const v=thumbView={key:rowNow().key,viewer:D.viewerKey,box,ids:targets.map(b=>b.dataset.historyMedia),loads:new Set(),urls:new Map()}
 const waiting=[]
 let running=0
 const drain=()=>{
  while(v===thumbView&&running<3&&waiting.length){
   running++
   loadThumb(v,waiting.shift()).finally(()=>{running--;drain()})
  }
 }
 v.watch=new MutationObserver(()=>{
  if(v===thumbView&&(!box.isConnected||!box.contains(targets[0])))dropThumbs()
 })
 v.watch.observe(document.body,{subtree:true,childList:true})
 if(typeof IntersectionObserver==='function'){
  v.lazy=new IntersectionObserver(entries=>{
   for(const e of entries)if(e.isIntersecting){v.lazy.unobserve(e.target);waiting.push(e.target)}
   drain()
  },{root:box,rootMargin:'140px'})
  for(const target of targets)v.lazy.observe(target)
 }else{waiting.push(...targets.slice(-12));drain()}
}
document.addEventListener('visibilitychange',()=>{if(document.hidden)dropThumbs();else mountThumbs($('#stream'))})
addEventListener('pagehide',dropThumbs)
