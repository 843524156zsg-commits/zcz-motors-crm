// 展示和搜索只采用当前档案已核实的完整绑定。代号、历史文本和档案尾号均不能补齐号码。
function waNumber(r){
 const n=r?.phone
 return !OFFLINE&&D&&r?.waLinked===true&&typeof n==='string'&&/^\+[1-9]\d{6,14}$/.test(n)&&
  /^[1-9]\d{0,3}-\d{4}[A-Z]?$/.test(r.key)&&r.key===r.code+'-'+r.tail&&
  n.startsWith('+'+r.code)&&n.endsWith(String(r.tail).slice(0,4))?n.slice(1):''
}
function waTitle(r){
 const n=waNumber(r)
 return n?'+'+n+' · '+r.key:r.key+(OFFLINE?'':' · 号码待核')
}
function waIdentity(r){
 const n=waNumber(r)
 return '<bdi class="contactNumber" dir="ltr">'+E(n?'+'+n:r.key)+'</bdi>'+
  (n?'<small class="contactCode">'+E(r.key)+'</small>':OFFLINE?'':'<small class="contactCode">号码待核</small>')
}
function waQuery(value){
 const s=String(value||'').normalize('NFKC').trim()
 if(!s||/^[1-9]\d{0,3}-\d{4}[A-Z]?$/i.test(s))return ''
 const n=s.replace(/[\s.()\-\u200e\u200f\u202a-\u202e\u2066-\u2069]/g,'').replace(/^(?:\+|00)/,'')
 return /^[1-9]\d{6,14}$/.test(n)?n:''
}
const waGuard=r=>!!(r.locked||['stop','hold','manual','done'].includes(r.category)||r.guard||isPhone(r))
function waLink(r,attr=''){
 if(r.lookupOnly)return ''
 const n=waNumber(r)
 if(!n)return ''
 return `<a class="waDirect" href="whatsapp://send?phone=${n}" rel="noopener noreferrer" referrerpolicy="no-referrer" ${attr}>${ic('chat')}WhatsApp ${ic('expand')}</a><a class="waDirect" href="https://web.whatsapp.com/send?phone=${n}" title="使用已登录的 WhatsApp 网页" target="_blank" rel="noopener noreferrer" referrerpolicy="no-referrer">网页版</a>`
}
function contactBtn(r){
 if(OFFLINE||r.lookupOnly)return ''
 if(waNumber(r)&&!waGuard(r))return waLink(r,'title="在 WhatsApp 打开此客户，不发送消息"')
 return `<button class="waLookup" data-op="wa" title="核对会话或关联完整号码">${ic('chat')}WhatsApp${waNumber(r)?'':' 查找'}</button>`
}
function waEditor(){
 if(OFFLINE||ed.open||!rowNow()||rowNow().lookupOnly)return
 const r=rowNow(),tail=r.tail.slice(0,4),same=r.sameTail,number=waNumber(r)
 const recent=[...r.dialog].filter(m=>m.original&&m.side!=='note').sort((a,b)=>(b.at||'').localeCompare(a.at||'')).slice(0,3)
 const notice=waGuard(r)?`<div class="callout">${E([r.locked||r.guard||label[r.category],r.next].filter(Boolean).join(' · '))}</div>`:''
 const duplicate=same.length?`<div class="callout">同尾号还有 ${E(same.join('、'))}，须核对完整号码和对话内容。</div>`:''
 const search=`<div class="waActions"><button data-op="waCopy" type="button">${ic('copy')}复制尾号 ${tail}</button><a href="whatsapp://">打开 WhatsApp 应用</a>
 <a href="https://web.whatsapp.com/" target="_blank" rel="noopener noreferrer" id="waOpen">${ic('expand')}打开 WhatsApp Web</a></div>`
 const hint=`<div class="waHint" id="waHint" role="status">可在已登录的 WhatsApp 搜索 ${tail}，再核对 +${r.code}、车型和原话。</div>`
 ed.innerHTML=`<form id="form" data-type="wa" autocomplete="off">
  <div class="bar cap"><h2>WhatsApp · ${E(waTitle(r))}</h2>${ico('cancel','cross','关闭号码核对')}</div>
  <div class="inside waInside">
  <strong>${flag(r.code)} ${E(countryName(r.code))} · ${E(r.model)}</strong>
  ${notice}${duplicate}
  ${number?`<div class="waActions">${r.category==='stop'?'':waLink(r)}<small>已关联本机号码 · 尾号 ${tail}</small></div>`:search+hint}
  <div class="proof"><small>最近留存的原文 · 用于核对联系人</small>
  ${recent.map(m=>`<p><span>${side[m.side]} · ${E(when(m.at))}</span><bdi dir="auto">${E(m.original)}</bdi></p>`).join('')||`<p>暂无原话 · ${E(r.need)}</p>`}</div>
  <button id="waImport" type="button">核对多位联系人</button><label>WhatsApp 完整号码<input required name="phone" aria-label="WhatsApp 完整号码" type="tel" maxlength="32" value="${E(r.phone)}" placeholder="粘贴带 +${r.code} 的完整号码"></label>
  <small>绑定后，本机和本人手机私有工作台会显示该号码。离线快照不含绑定号码。关联不会发消息、拨号或改变跟进状态。</small>
  <label class="checkWa"><input type="checkbox" name="verified" required>已核对这个号码与此客户的会话相符</label>
  </div><footer>${r.phone?'<button type="button" data-op="unlink">解除关联</button>':''}<span class="error" role="alert"></span><button type="button" data-op="cancel">取消</button><button type="submit" class="primary">${r.phone?'保存号码':'关联号码'}</button></footer>
 </form>`
 ed._row=r;dirty=false;ed.showModal()
}
async function copyTail(){
 const tail=ed._row.tail.slice(0,4)
 try{await navigator.clipboard.writeText(tail);$('#waHint').textContent='已复制 '+tail+'。在 WhatsApp 左上角搜索框粘贴，并核对区号与原话。'}
 catch{$('#waHint').textContent='请在 WhatsApp 手动搜索 '+tail+'，并核对区号与原话。'}
}
async function bindWa(unlink=false){
 if(OFFLINE||busy||loading||ed._row?.lookupOnly||!ed.open||ed.querySelector('#form')?.dataset.type!=='wa')return
 const old=ed._row,form=ed.querySelector('#form'),error=form.querySelector('.error')
 if(!unlink&&!form.reportValidity())return
 if(unlink&&!confirm('解除 '+old.key+' 的号码关联？对话和跟进记录都会保留。'))return
 const phone=unlink?'':form.elements.phone.value.trim()
 if(!unlink&&!phone){error.textContent='请填入完整的国际号码';return}
 busy=true;form.querySelector('[type=submit]').disabled=true
 try{
  const res=await fetch('/phone',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({key:old.key,previous:old.phone||'',phone})})
  const a=await res.json()
  if(!res.ok||!a.ok||a.key!==old.key)throw Error(a.error||'本机号码服务暂不可用，请刷新重试')
  old.phone=a.phone;old.waLinked=a.waLinked;old.search=searchFields(old)
  dirty=false;ed.close();render()
  toast(a.waLinked?'已关联 WhatsApp · '+a.key:'已解除关联 · '+a.key)
 }catch(ex){error.textContent=ex.message}
 finally{busy=false;form.querySelector('[type=submit]').disabled=false}
}


// 仅在 Mac 本机批量核对。核对文本不随绑定同步，保留已有号码。
// 只接受完整国际号码。每个实际号码算一位，可提供多条原话作为相互独立的线索。
// 位数与 crm.py normalize_phone 一致。历史上有重号或转写的档案不靠编号单独推断。
const waLengths={'992':9,'976':8,'93':9,'7':10,'92':10,'966':9,'971':9}
const waHistoricCollisions=new Set()
const waCrossCode=new Set()
const waDigits=value=>String(value||'').normalize('NFKC').replace(/[\s()\-\u200b-\u200f\u202a-\u202e\u2066-\u2069\ufeff]/gu,'')
const waNormalized=value=>String(value||'').normalize('NFKC').toLowerCase().replace(/[^\p{L}\p{N}]/gu,'')
const waIndex=(map,key,value)=>{if(!map.has(key))map.set(key,[]);map.get(key).push(value)}
function waParseContacts(text){
 const byNumber=new Map(),bad=[]
 String(text||'').split(/\r\n?|\n/).forEach((line,i)=>{
  if(!line.trim())return
  const [raw,...fields]=line.split('\t'),phone=waDigits(raw)
  if(!/^\+[1-9]\d{6,14}$/.test(phone)){bad.push(i+1);return}
  if(!byNumber.has(phone))byNumber.set(phone,new Set())
  // 可选时间单独占一列，避免时间数字被算作原文证据。
  if(fields.length>1&&/^(?:\d{4}[-/]\d{1,2}[-/]\d{1,2}[ T]?)?(?:\d{1,2}:\d{2}(?::\d{2})?(?:[+-]\d{2}:\d{2})?)?$/.test(fields[0].trim()))fields.shift()
  const msg=waNormalized(fields.join(' '))
  if(msg.length>=12&&/\p{L}/u.test(msg))byNumber.get(phone).add(msg)
 })
 return {byNumber,bad}
}
function waContactPlan(rows,text,{full=false,expected=0}={}){
 const {byNumber,bad}=waParseContacts(text)
 const groups={verified:[],linked:[],review:[],waOnly:[],crmOnly:[]},matches=[]
 const block=full&&(bad.length||!Number.isSafeInteger(Number(expected))||Number(expected)!==byNumber.size||!byNumber.size)
 const byId=new Map(),owners=new Map(),byWa=new Map(),tailRows=new Map(),tailWa=new Map()
 const refIndex=new Map(),refs=new Map(),waIndexOfText=new Map()
 const codes=new Set(Object.keys(waLengths))
 const item=(key,reason)=>({key,reason})
 const masked=r=>/^[1-9]\d{0,3}-\d{4}[A-Z]?$/.test(r.key)?r.key:'编号待核'
 const linked=r=>!!(r.phone||r.waLinked)
 const keyOf=r=>String(r.code)+'-'+String(r.tail).slice(0,4)
 const mark=(r,why)=>groups.review.push(item(masked(r),why))
 for(const r of rows){
  if(/^[1-9]\d{0,3}$/.test(r.code))codes.add(String(r.code))
  waIndex(byId,keyOf(r),r);waIndex(tailRows,String(r.tail).slice(0,4),r)
  if(linked(r)){
   waIndex(owners,waDigits(r.phone),r)
   groups.linked.push(item(masked(r),r.waLinked?'已有绑定，保留':'已有号码待核，保留'))
  }
  const list=[]
  for(const m of r.dialog||[]){
   if(!['in','out'].includes(m.side)||!m.original||/草稿|待发|未发|待核|失败|未确认|撤回|摘要|台账|手记|记录|备注|预填|自动问候/.test([m.kind,m.state].join(' ')))continue
   const ref=waNormalized(m.original)
   if(ref.length<12||!/\p{L}/u.test(ref))continue
   list.push(ref)
   if(!refIndex.has(ref))refIndex.set(ref,new Set())
   refIndex.get(ref).add(r.key)
  }
  refs.set(r,list)
 }
 for(const [phone,words] of byNumber){
  const tail=phone.slice(-4),prefix=[...codes].filter(code=>phone.startsWith('+'+code))
  // 没有相应档案时，只提取国家区号和尾号。未知区号绝不从本地号段猜测。
  if(!prefix.length&&typeof countryName==='function'){
   for(let k=1;k<=3;k++){
    const code=phone.slice(1,k+1)
    if(!countryName(code).startsWith('+')){prefix.push(code);break}
   }
  }
  const id=(prefix.length===1?prefix[0]:'区号待核')+'-'+tail
  waIndex(byWa,id,phone);waIndex(tailWa,tail,phone)
  for(const msg of words)waIndex(waIndexOfText,msg,phone)
 }
 for(const [id,numbers] of byWa){
  if(!byId.has(id)){
   const n=numbers.filter(num=>!owners.has(num)).length
   if(n)groups.waOnly.push(item(id,n===1?'未找到同编号档案':n+' 个号码，未找到同编号档案'))
  }
 }
 for(const [id,candidates] of byId){
  const numbers=byWa.get(id)||[],unbound=candidates.filter(r=>!linked(r))
  if(!unbound.length){
   if(numbers.some(phone=>!owners.has(phone)))groups.review.push(item(id,'已有绑定与清单号码不符，不覆盖'))
   continue
  }
  if(!numbers.length){
   for(const r of unbound)groups.crmOnly.push(item(masked(r),'本次清单无同编号号码'))
   continue
  }
  const [code,tail]=id.split('-'),[phone]=numbers,[r]=candidates
  if(numbers.length!==1||candidates.length!==1){
   for(const x of unbound)mark(x,'同编号有 '+numbers.length+' 个号码、'+candidates.length+' 份档案，须单独核对')
   continue
  }
  if(owners.has(phone)||linked(r)){mark(r,'号码已有归属，不覆盖');continue}
  if(masked(r)==='编号待核'||r.key!==String(r.code)+'-'+r.tail||waCrossCode.has(id)){
   mark(r,'有跨区改号或编号异常，须单独核对');continue
  }
  const length=phone.length-1-code.length
  if(length<6||(waLengths[code]&&waLengths[code]!==length)){mark(r,'国际号码位数不符');continue}
  const collision=waHistoricCollisions.has(tail)||/[A-Z]$/.test(r.key)||String(r.alias||'').trim()||
    /重号|同号|别名|身份待核/.test(r.guard||'')||r.sameTail?.length||tailRows.get(tail).length>1||tailWa.get(tail).length>1
  const proof=[...byNumber.get(phone)].some(msg=>refs.get(r).some(ref=>
   collision ? msg===ref&&refIndex.get(ref).size===1&&waIndexOfText.get(msg).length===1 :
   msg===ref||(Math.min(msg.length,ref.length)>=18&&(msg.includes(ref)||ref.includes(msg)))))
  if(collision&&!proof){mark(r,'重号或别名，须独立原话或人工核对');continue}
  if(!proof&&(!full||block)){mark(r,'缺少可核对原话');continue}
  if(block){mark(r,'本次全量清单未核准');continue}
  matches.push({r,phone,proof,key:r.key})
  groups.verified.push(item(masked(r),proof?'原话匹配':'唯一编号匹配，发送前须核对原会话'))
 }
 return {groups,matches,total:byNumber.size,bad,block:!!block}
}
// 逐人复核时只采纳操作者明确指定的档案编号（含原后缀），绝不按尾号补全。
// 只把复核说明和档案摘录放进本机预览。它们不会进入复制的清单或写入请求。
function waReviewExcerpt(value,row){
 let s=String(value||'').normalize('NFKC').replace(/[\u200b-\u200f\u202a-\u202e\u2066-\u2069\ufeff]/gu,'')
 for(const name of [row?.alias,row?.company]){
  if(!name||!name.trim())continue
  s=s.split(name.normalize('NFKC').trim()).join('〔称呼已隐去〕')
 }
 return s.replace(/(?:https?:\/\/|www\.|wa\.me\/)\S+|\S*@[^\s，。]+/giu,'〔联系方式已隐去〕')
   .replace(/\+?(?:\p{Nd}[\s.()\-_/]*){5,}/gu,'〔号码已隐去〕')
   .replace(/\s+/gu,' ').trim().slice(0,220)
}
function waManualPlan(rows,text){
 const keyed=new Map(),used=new Map(),keys=new Map(),numbers=new Map(),entries=[]
 const groups={verified:[],linked:[],review:[],waOnly:[],crmOnly:[]},matches=[]
 for(const r of rows){
  waIndex(keyed,r.key,r)
  if(r.phone)waIndex(used,waDigits(r.phone),r)
 }
 String(text||'').split(/\r\n?|\n/).forEach((raw,i)=>{
  if(!raw.trim())return
  const fields=raw.split('\t'),key=fields[0].trim(),phone=waDigits(fields[1]),evidence=(fields[2]||'').trim()
  entries.push({line:i+1,key,phone,evidence,cols:fields.length})
  if(key)waIndex(keys,key,i)
  if(phone)waIndex(numbers,phone,i)
 })
 for(const {line,key,phone,evidence,cols} of entries){
  const validKey=/^[1-9]\d{0,3}-\d{4}[A-Z]?$/.test(key)
  const candidates=keyed.get(key)||[],r=candidates.length===1?candidates[0]:null
  const item={key:validKey?key:'编号待核',line,
    evidence:cols===3?waReviewExcerpt(evidence,r):'',
    summary:r?waReviewExcerpt([r.model,r.need].filter(Boolean).join(' · '),r):''}
  const reject=reason=>groups.review.push({...item,reason:'第 '+line+' 行 · '+reason})
  if(!validKey||cols!==3){reject('请按三列格式填写完整编号、国际号码和复核证据');continue}
  if(keys.get(key).length!==1){reject('本次编号重复，全部同编号行暂不保存');continue}
  if(!/^\+[1-9]\d{6,14}$/.test(phone)){reject('完整国际号码格式不符');continue}
  if(numbers.get(phone).length!==1){reject('本次号码重复，全部同号码行暂不保存');continue}
  if(!r||key!==String(r.code)+'-'+r.tail){reject('没有唯一对应档案，须核对区号、尾号和字母后缀');continue}
  if(!phone.startsWith('+'+r.code)||!phone.endsWith(String(r.tail).slice(0,4))){reject('区号或尾号不一致');continue}
  const length=phone.length-1-String(r.code).length
  if(length<6||(waLengths[r.code]&&waLengths[r.code]!==length)){reject('国际号码位数不符');continue}
  const owners=used.get(phone)||[]
  if(owners.some(owner=>owner!==r)){reject('号码已有其他档案使用，保留原绑定');continue}
  if(r.phone||r.waLinked){
   if(r.waLinked&&r.phone===phone)groups.linked.push({...item,reason:'已有一致绑定，跳过'})
   else reject('档案已有其他号码或绑定待核，不覆盖')
   continue
  }
  if(!item.evidence||!/\p{L}/u.test(evidence)||/^(?:待核|未核|待定|不确定|未知|无|确认|已核对|已复核|ok|n\/a)$/iu.test(evidence)){
   reject('请写明核对过的时间、原话或可辨认的上下文');continue
  }
  matches.push({r,key,phone,manual:true})
  groups.verified.push({...item,reason:'逐人复核 · 第 '+line+' 行'})
 }
 return {manual:true,groups,matches,total:entries.length,block:!entries.length,bad:[]}
}
const waGroupTitles={verified:'已核对',linked:'已关联',review:'待核',waOnly:'只有 WhatsApp',crmOnly:'仅 CRM'}
function waContactReport(plan){
 return Object.entries(waGroupTitles).map(([id,title])=>{
  const lines=plan.groups[id].map(({key,reason})=>key+' · '+reason)
  return [title+'（'+lines.length+'）',...lines].join('\n')
 }).join('\n\n')
}
function waReviewContacts(){
 if(OFFLINE||busy||loading||!D)return
 if(ed.open&&dirty&&!confirm('要放弃当前尚未保存的改动吗？'))return
 if(ed.open)ed.close()
 dirty=false
 ed.innerHTML=`<div class="cap bar"><h2>核对 WhatsApp 联系人</h2>${ico('cancel','cross','关闭核对')}</div>
 <div class="inside waInside"><p id="waNormalIntro">每行填完整国际号码、制表符、原话。可在中间加入时间列，同一号码的多行消息会合并核对。已有号码不覆盖，全程不发送消息。</p>
 <label class="checkWa"><input type="checkbox" id="waManual">逐人复核 · 我已逐个核实以下编号、完整号码和原会话的对应关系</label>
 <p id="waManualIntro" hidden>每人一行，用两个制表符分隔三列。第一列填准确档案编号（如 992-6161A），第二列填带 + 的国际号码，第三列填核对依据。请勿写姓名或联系方式。只保存明确指定且校验通过的对应关系，不推断，不覆盖。</p>
 <label>本机会话清单<textarea aria-label="本机会话清单" rows="3" autocomplete="off" spellcheck="false" style="width:100%"></textarea></label>
 <label class="checkWa" id="waFullLabel"><input type="checkbox" id="waFull">已逐项核对本次 WhatsApp 全量清单，允许双方唯一的区号和尾号匹配</label>
 <label id="waCountLabel" hidden>清单中不同的完整号码总数<input id="waExpected" type="number" inputmode="numeric" min="1" step="1" style="width:95px;margin-left:10px"></label>
 <small id="waNormalHelp">普通模式须有相符原话。全量模式下的唯一编号匹配，发送前仍须核对原会话。重号或别名须独立原话，多候选和冲突须逐人核对。</small>
 <div class="bar"><button id="waPreview" type="button">预览匹配</button><button id="waCopyReport" disabled type="button">复制脱敏清单</button></div><div id="waResult" role="status"></div>
 <div id="waHits" style="max-height:29vh;overflow:auto"></div></div><footer><button data-op="cancel">关闭</button><button class="primary" disabled id="waCommit">保存已核对关联</button></footer>`
 const el=s=>ed.querySelector(s)
 const input=el('textarea'),status=el('#waResult'),hits=el('#waHits'),save=el('#waCommit'),preview=el('#waPreview')
 const manual=el('#waManual'),full=el('#waFull'),expected=el('#waExpected'),copy=el('#waCopyReport')
 let plan=null,source=''
 const reset=()=>{save.disabled=copy.disabled=true;plan=null;status.textContent='';hits.replaceChildren();copy.textContent='复制脱敏清单';save.textContent='保存已核对关联'}
 const clean=()=>{source='';input.placeholder='';reset()}
 input.addEventListener('input',clean)
 function syncMode(){
  if(manual.checked){full.checked=false;expected.value=''}
  el('#waCountLabel').hidden=!full.checked
  for(const name of ['#waNormalHelp','#waNormalIntro','#waFullLabel'])el(name).hidden=manual.checked
  el('#waManualIntro').hidden=!manual.checked
  reset()
 }
 full.onchange=manual.onchange=syncMode
 expected.addEventListener('input',reset)
 function dispose(){
  // 从单人窗口切换到本窗口时，前一个窗口的 close 事件有可能稍后才到。
  if(ed.open&&ed.querySelector('textarea')===input)return
  input.value='';clean();ed.removeEventListener('close',dispose)
 }
 ed.addEventListener('close',dispose)
 function display(){
  const {matches,total,groups,bad,block}=plan
  const evidence=matches.filter(x=>x.proof).length
  status.textContent=`${total} 个号码 · 原话匹配 ${evidence} · 唯一编号匹配 ${matches.length-evidence} · 保留已有 ${groups.linked.length} 位。`
  if(plan.manual)status.textContent=`指定 ${total} 行 · 可新增 ${matches.length} 位 · 已关联 ${groups.linked.length} 位 · 待核 ${groups.review.length} 行。复核依据只在本机预览，待核行不保存。`
  if(bad.length)status.textContent+=' 第 '+bad.join('、')+' 行号码格式有误。'
  if(block)status.textContent+=' 请修正格式并核实不同号码总数，再预览。'
  hits.innerHTML=Object.entries(waGroupTitles).map(([id,title])=>{
   const items=groups[id]
   if(plan.manual&&!items.length)return ''
   const rows=items.map(x=>plan.manual?
    `<div class="record"><strong>${E(x.key)} · ${E(x.reason)}</strong><p>复核依据　<bdi dir="auto">${E(x.evidence||'未提供')}</bdi></p><p>档案摘要　<bdi dir="auto">${E(x.summary||'暂无可核摘要')}</bdi></p></div>`:
    '<p>'+E(x.key)+' · '+E(x.reason)+'</p>').join('')
   return `<details ${items.length&&(id==='review'||(plan.manual&&id==='verified'))?'open':''}><summary style="cursor:pointer;padding:6px 0">${title} · ${items.length}</summary>${rows}</details>`
  }).join('')
  save.disabled=!matches.length||block
  save.textContent='保存已核对关联'+(matches.length?'（'+matches.length+'）':'')
  copy.disabled=false
 }
 preview.onclick=()=>{
  if(busy)return
  reset()
  if(input.value)source=input.value
  if(!source.trim()){status.textContent='请先粘贴本机会话清单。';return}
  plan=manual.checked?waManualPlan(all,source):waContactPlan(all,source,{full:full.checked,expected:expected.value})
  if(!plan.bad.length){input.value='';input.placeholder=plan.manual?'已读取 '+plan.total+' 行逐人复核资料，重新粘贴将替换清单。':'已读取 '+plan.total+' 个不同号码，可切换模式后再次预览，重新粘贴将替换清单。'}
  dirty=false
  display()
 }
 copy.onclick=async()=>{
  if(!plan)return
  try{await navigator.clipboard.writeText(waContactReport(plan));copy.textContent='已复制脱敏清单'}
  catch{copy.textContent='复制失败，可展开逐组查看'}
 }
 save.onclick=async()=>{
  if(!plan?.matches.length||plan.block||busy||loading||save.disabled)return
  const {matches}=plan
  if(!!plan.manual!==manual.checked||input.value&&input.value!==source||(manual.checked&&full.checked)){
   reset();status.textContent='核对模式或清单已变更，请重新预览。';return
  }
  if(!plan.manual&&matches.some(x=>!x.proof)&&(!full.checked||Number(expected.value)!==plan.total)){
   reset();status.textContent='全量确认已变更，请重新预览。';return
  }
  save.disabled=manual.disabled=preview.disabled=copy.disabled=input.disabled=full.disabled=expected.disabled=busy=true
  let success=0
  const failed=[]
  try{
   for(const {r,phone,key} of matches){
    try{
     if(!all.includes(r)||all.filter(x=>x.key===key).length!==1||r.key!==key||key!==String(r.code)+'-'+r.tail||r.phone||r.waLinked||all.some(x=>waDigits(x.phone)===phone))throw Error('已变更')
     const res=await fetch('/phone',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({key,phone,previous:''})})
     const result=await res.json()
     if(!res.ok||!result.ok||!result.waLinked||result.key!==key||result.phone!==phone)throw Error('需复核')
     r.phone=phone;r.waLinked=true;r.search=searchFields(r);success++
    }catch{failed.push(key)}
    status.textContent='已保存 '+success+' 位，待核 '+failed.length+' 位，共 '+matches.length+' 位。'
   }
   for(const x of plan.groups.verified){
    if(failed.includes(x.key))plan.groups.review.push({key:x.key,reason:'未确认保存，请刷新后单独核对'})
    else plan.groups.linked.push(x)
   }
   source='';plan.matches=[];plan.groups.verified=[];input.placeholder='再次核对请粘贴新清单。'
   full.checked=manual.checked=false;expected.value='';el('#waCountLabel').hidden=el('#waManualIntro').hidden=true
   for(const name of ['#waNormalHelp','#waNormalIntro','#waFullLabel'])el(name).hidden=false
   dirty=false;display();copy.textContent='复制脱敏清单'
   status.textContent='本次已保存 '+success+' 位，待核 '+plan.groups.review.length+' 条（含保存待核 '+failed.length+' 位）。未覆盖已有绑定。'
   render()
  }finally{busy=manual.disabled=preview.disabled=input.disabled=full.disabled=expected.disabled=false}
 }
 ed.showModal()
}
document.addEventListener('click',ev=>{if(ev.target.closest('#waImport'))waReviewContacts()})
