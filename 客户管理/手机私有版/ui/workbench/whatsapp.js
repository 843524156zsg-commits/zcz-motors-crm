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
  ${number?`<div class="waActions">${r.category==='stop'?'':waLink(r)}<small>已关联号码 · 尾号 ${tail}</small></div>`:search+hint}
  <div class="proof"><small>最近留存的原文 · 用于核对联系人</small>
  ${recent.map(m=>`<p><span>${side[m.side]} · ${E(when(m.at))}</span><bdi dir="auto">${E(m.original)}</bdi></p>`).join('')||`<p>暂无原话 · ${E(r.need)}</p>`}</div>
  <label>WhatsApp 完整号码<input required name="phone" aria-label="WhatsApp 完整号码" type="tel" maxlength="32" value="${E(r.phone)}" placeholder="粘贴带 +${r.code} 的完整号码"></label>
  <small>仅授权团队工作台可查看已关联号码。换号和解绑经 Mac 复核现有号码后生效。不会发送、拨号或更改跟进状态。</small>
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
 if(busy||loading||ed._row?.lookupOnly||!ed.open)return
 const r=ed._row,f=ed.querySelector('form')
 if(!unlink&&!f.reportValidity())return
 if(unlink&&!confirm('确定解除 '+r.key+' 的 WhatsApp 关联？已存对话保留。'))return
 busy=true
 try{
  const ans=await mobilePost('phone',{key:r.key,ver:r.ver,revision:r.revision,previous:r.phone||'',phone:unlink?'':f.elements.phone.value.replace(/[\s()-]/g,''),verified:unlink||f.elements.verified.checked})
  dirty=false;ed.close();toast((unlink?'解除关联':'关联号码')+' · '+mLabels[ans.receipt.stage])
 }catch(e){f.querySelector('.error').textContent=e.message}finally{busy=false}
}
