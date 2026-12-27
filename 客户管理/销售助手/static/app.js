
'use strict';

const $ = s => document.querySelector(s);
const esc = value => String(value ?? '').replace(/[&<>"']/g, c => ({
  '&':'&amp;', '<':'&lt;', '>':'&gt;', '"':'&quot;', "'":'&#39;'
})[c]);
const icons = {
 desk:'M3 4h18v16H3z M3 9h18 M9 9v11',
 car:'M3 17v-5l3-7h12l3 7v5H3ZM4 11h16M7 14h1m8 0h1M5 17v2m14-2v2',
 quote:'M6 3h9l4 4v14H5V3z M14 3v5h5M9 12h6M9 16h4',
 admin:'M4 20V9m8 11V4m8 16v-7M2 20h20',
 mic:'M9 5a3 3 0 0 1 6 0v7a3 3 0 0 1-6 0zM5 11a7 7 0 0 0 14 0M12 18v4M9 22h6',
 plus:'M12 5v14M5 12h14', x:'M6 6l12 12M6 18L18 6',
 search:'M18 10a7 7 0 1 1-14 0 7 7 0 0 1 14 0ZM16 15l5 5',
 user:'M16 8a4 4 0 1 1-8 0 4 4 0 0 1 8 0ZM4 21a8 7 0 0 1 16 0',
 left:'M15 5l-7 7 7 7', pause:'M8 6v12M16 6v12', ok:'M5 12l5 5L20 7',
 inbox:'M3 13l4-9h10l4 9v7H3zM3 13h5l2 3h4l2-3h5',
 target:'M21 12a9 9 0 1 1-18 0 9 9 0 1 1 18 0 M16 12a4 4 0 1 1-8 0 4 4 0 1 1 8 0'
};
const icon = (key,size=17) => `<svg aria-hidden="true" viewBox="0 0 24 24" width="${size}" height="${size}" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="${icons[key]}"/></svg>`;
const btn = (key,label,cls='',value='',title='') => `<button type="button" data-do="${key}" data-value="${esc(value)}" class="${cls}" ${title?`aria-label="${esc(title)}" title="${esc(title)}"`:''}>${label}</button>`;
const option = (v,label,current) => `<option value="${esc(v)}" ${String(v)===String(current)?'selected':''}>${esc(label)}</option>`;
const options = (arr,current) => arr.map(v=>option(v,v,current)).join('');
const empty = (label,sub='') => `<div class="empty">${icon('inbox',34)}<strong>${esc(label)}</strong>${sub}</div>`;
const fields = data => `<dl class="fields">${Object.entries(data).map(([k,v])=>`<dt>${esc(k)}</dt><dd>${esc(v == null || v===''?'待核实':v)}</dd>`).join('')}</dl>`;
const date = (t,kind='all') => !Number(t) ? '待核实' : new Date(t*1000).toLocaleString('zh-CN',{
  timeZone:'Pacific/Auckland', hourCycle:'h23',
  ...(kind==='time'?{}:{month:'2-digit',day:'2-digit'}), ...(kind==='day'?{}:{hour:'2-digit',minute:'2-digit'})
});
const pages = {desk:'工作台',car:'车源库',quote:'报价单',admin:'管理与费用'};
const modes = {manual:'人工接管',translate:'仅翻译',draft:'草稿',auto:'自动（仅草稿）'};
const roles = ['管理员','Frank','Henry','Derek','访客'];
const roleNames = {admin:'管理员',sales:'销售',viewer:'只读'};
const languages = {en:'英语',es:'西班牙语',zh:'中文',mn:'蒙古语',ru:'俄语',tg:'塔吉克语',fa:'达里语 / 波斯语',ps:'普什图语',unknown:'待人工识别'};
const labels = {brand:'品牌',model:'车型',body_type:'车身类型',trim:'配置',year:'年份',port:'目的港',condition:'新旧程度',mileage:'里程上限',steering:'舵位',fuel:'燃料',quantity:'数量',budget:'客户预算',currency:'币种',timeframe:'采购时间',alternatives:'可替代车型',terms:'贸易条款'};
const pageKey = () => Object.hasOwn(pages,location.hash.slice(1)) ? location.hash.slice(1) : 'desk';
let state, skew=0, selection='', opened=false, tab='待办', priority='', search='', stockQuery='', toastTimer;
let stopped=false;
let busy=false, refreshQueued=false, refreshId=0, socket, online=false;
const inputs = new Map();
const visibleTimes={original:[],zh:[]};
const measured=new Set();
const openedAt=Date.now();
function recordRender() {
  // Only newly received simulation events in this page's visible conversation.
  const c=selected();
  if(!c||c.batch||document.hidden||pageKey()!=='desk'||modal.open||drawer.open) return;
  const log=$('.chat-log');
  if(!log||!log.clientHeight)return;
  const bottom=log.getBoundingClientRect().bottom;
  const top=log.getBoundingClientRect().top;
  const rows=[...log.querySelectorAll('.message')];
  rows.forEach((el,i)=>{
    const m=c.messages[i];
    if(!m||m.side!=='in'||m.at*1000<openedAt||m.source!=='live')return;
    for(const key of ['original','zh']){
      if(!m[key]||measured.has(m.id+key))continue;
      const text=el.querySelector(key==='zh'?'.translation':'.original');
      if(!text)continue;
      const rect=text.getBoundingClientRect();
      if(rect.bottom<=top||rect.top>=bottom||!rect.width)continue;
      const dt=Date.now()-m.at*1000;
      if(dt<0)continue;
      measured.add(m.id+key);
      visibleTimes[key].push(Math.round(dt));
    }
  });
}
function showTime(key){
  const times=visibleTimes[key],limit=key==='zh'?5000:1000;
  if(!times.length)return '等待在对话页模拟新来信';
  return times.length+' 条 · 最慢 '+Math.max(...times)+' 毫秒 · 超时 '+times.filter(t=>t>limit).length+' 条';
}
const selected = () => state.chats.find(c=>String(c.id)===String(selection));
const isAdmin = () => state.user.role==='admin';
const isViewer = () => state.user.role==='viewer';
const isSales = () => state.user.role==='sales';
const canEdit = c => isSales() && !c.batch && (!openTask(c) || !c.task.assignee || c.task.assignee===state.user.name);
const canDraft = c => canEdit(c)&&!c.optout&&!c.processing&&c.mode!=='translate'&&(!openTask(c)||(c.task.priority!=='P0'&&c.task.assignee===state.user.name));
const changeRole = name => btn('role',`切换为 ${esc(name)}`,'soft compact',name);
const modal = $('#sheet');
const drawer = $('#drawer');
const now = () => Math.floor(Date.now()/1000)+skew;

function toast(text,err=false) {
  const t=$('#toast');
  t.textContent=text; t.className=err?'error':''; t.hidden=false;
  clearTimeout(toastTimer);
  toastTimer=setTimeout(()=>{t.hidden=true},err?6000:3200);
}
function formError(error) {
  const box=$('#form-error');
  if (modal.open && box) {
    box.textContent=error.message; box.hidden=false; box.scrollIntoView({block:'nearest'});
  } else toast(error.message,true);
}
function sheet(title,body,submit='',onSubmit=null) {
  if (drawer.open) drawer.close();
  modal.innerHTML=`<div class="sheet-head between"><h2 id="sheet-title">${esc(title)}</h2>${btn('close',icon('x'),'icon','','关闭')}</div>
    <form id="sheet-form"><div class="sheet-body">${body}</div><div hidden id="form-error" role="alert" class="notice critical"></div>
    ${submit?`<div class="sheet-foot">${btn('close','取消')}<button class="primary" type="submit">${esc(submit)}</button></div>`:''}</form>`;
  $('#sheet-form').onsubmit=e=>{
    e.preventDefault();
    if(onSubmit) run(()=>onSubmit(Object.fromEntries(new FormData(e.target))));
  };
  if(!modal.open) modal.showModal();
  modal.scrollTop=0;
}
function connection(text='') {
  $('#offline').hidden=!text;
  $('#offline').textContent=text;
}
async function refresh() {
  if(stopped)return;
  if(busy) {refreshQueued=true; return}
  const id=++refreshId;
  try {
    const r=await fetch('/api/state',{cache:'no-store'});
    if(!r.ok) throw Error('无法读取工作台');
    const next=await r.json();
    if(id!==refreshId || busy) {refreshQueued=true;return}
    if(state && (state.user.name!==next.user.name || state.user.epoch!==next.user.epoch)) {
      visibleTimes.original.length=0;visibleTimes.zh.length=0;
      inputs.clear();search='';priority='';
      const keep=next.chats.find(c=>c.id===selection);
      if(keep) tab=openTask(keep)?'待办':'客户';
      else {selection='';opened=false;tab='待办'}
      modal.close(); drawer.close();
    }
    const changed=!state || JSON.stringify({...state,now:0})!==JSON.stringify({...next,now:0});
    state=next;
    checkComposer();
    skew=Math.round(state.now-Date.now()/1000)||0;
    if(changed) {render();requestAnimationFrame(recordRender)}
    if(pendingPreview) {
      const target=state.chats.find(c=>c.id===pendingPreview);
      pendingPreview='';
      if(target?.draft) preview(target);
      else toast('对话已变更，请核对最新版本。',true);
    } else if(modal.open && $('#sheet [data-draft]')) {
      const id=$('#sheet [data-draft]').dataset.draft;
      if(!state.chats.some(c=>c.draft?.id===id) && $('#sheet [data-do="edit"]')) {
        modal.close(); toast('对话或车源已更新，原草稿失效。',true);
      }
    }
    if(!socket) connect();
    if(online) connection();
  } catch (err) {
    window.ZCZVoice?.cancel();
    connection('本机服务暂时不可用，正在重试。请先核实上次操作。');
    if(!state) setTimeout(refresh,4000);
  }
}
function connect() {
  const url=new URL('/ws',location.href);
  url.protocol=location.protocol==='https:'?'wss:':'ws:';
  url.searchParams.set('cursor',state.cursor);
  socket=new WebSocket(url);
  socket.onopen=()=>{online=true;connection();refresh()};
  socket.onmessage=e=>{if(JSON.parse(e.data).cursor>state.cursor) refresh()};
  socket.onclose=()=>{
    if(stopped)return;
    online=false; connection('实时连接中断，已切换到定时刷新。');
    setTimeout(()=>{socket=null;refresh()},3000);
  };
}
async function post(action,data={}) {
  let r, result;
  try {
    r=await fetch('/api/action',{method:'POST',headers:{'Content-Type':'application/json','X-Desk-Actor':state.user.actor,'X-Desk-Epoch':String(state.user.epoch||0)},body:JSON.stringify({action,...data})});
    result=await r.json();
  } catch {
    throw Error('操作结果未知，请先刷新查看记录，勿重复提交。');
  }
  if(!r.ok||result.error||result.ok===false) throw Error(result.error||'操作未完成，请重新核实。');
  refreshQueued=true;
  return result;
}
async function run(fn) {
  if(busy) return;
  busy=true;
  const submit=$('#sheet-form button[type=submit]');
  if(submit) submit.disabled=true;
  try {await fn()} catch(error) {formError(error)}
  finally {
    busy=false;
    if(submit) submit.disabled=false;
    if(refreshQueued) {refreshQueued=false;await refresh()}
  }
}
function timers() {
  for(const el of document.querySelectorAll('[data-due]')) {
    const delta=Math.ceil(Number(el.dataset.due)-now()), t=Math.abs(delta);
    const minutes=Math.floor(t/60), hours=Math.floor(minutes/60);
    const value=hours?`${hours}小时${minutes%60}分`:`${minutes}分${String(t%60).padStart(2,'0')}秒`;
    el.textContent=(delta>0?'剩余 ':'已超时 ')+value;
    el.classList.toggle('late',delta<=0);
  }
}
const timer = t => t.status==='未认领'&&t.due?`<span class="timer" data-due="${esc(t.due)}"></span>`:`<span class="sub">${esc(t.status)}</span>`;
const badge = p => `<span class="priority" data-p="${esc(p)}">${esc(p)}</span>`;
const openTask = c => c.task && c.task.status!=='已解决';
function rows() {
  const q=search.trim().toLowerCase();
  return state.chats.filter(c=> {
    if(tab==='待办'&&!openTask(c) || tab==='已解决'&&c.task?.status!=='已解决') return false;
    if(tab==='待办'&&priority&&priority!==c.task.priority) return false;
    if(['等待报价','谁在等报价'].includes(q))return openTask(c)&&/报价|价格/.test(c.task.reason+' '+c.task.next);
    if(['今天超时','今天哪些p1已超时','今日p1超时'].includes(q.replace(/\s/g,'')))return openTask(c)&&c.task.status==='未认领'&&c.task.due<=now()&&date(c.task.due,'day')===date(now(),'day')&&(q==='今天超时'||c.task.priority==='P1');
    if(q.replace(/\s/g,'')==='右舵suv')return [...(c.demands||[]),c.needs].some(n=>n?.steering==='右舵'&&n.body_type==='SUV');
    const number=q.replace(/[零〇一二两三四五六七八九]/g,n=>({'零':0,'〇':0,'一':1,'二':2,'两':2,'三':3,'四':4,'五':5,'六':6,'七':7,'八':8,'九':9})[n]).replace(/[+ ()-]/g,'');
    if(/^\d{4,15}$/.test(number)&&c.name.replace(/\D/g,'').endsWith(number))return true;
    return !q || [c.name,c.id,c.owner,c.lang,languages[c.lang],c.task?.reason,JSON.stringify(c.needs),JSON.stringify(c.demands),...c.messages.flatMap(m=>[m.original,m.zh])].join(' ').toLowerCase().includes(q);
  }).sort((a,b)=>tab==='待办'?a.task.priority.localeCompare(b.task.priority)||a.task.due-b.task.due:b.updated-a.updated);
}
function queueItems() {
  $('#items').innerHTML=rows().map(c=>{
    const t=c.task, last=c.messages.at(-1);
    return `<button class="item ${c===selected()?'active':''}" data-do="select" data-value="${esc(c.id)}">
      <span class="row">${t?badge(t.priority):''}<span class="grow truncate title">${esc(c.name)}</span>${t?timer(t):`<small>${date(c.updated)}</small>`}</span>
      <span class="truncate summary">${esc(tab==='客户'?(last?.zh||last?.original||'暂无消息'):(t?.reason||'待核实'))}</span>
      <span class="between sub"><span class="truncate">${esc(t?.assignee||c.owner||'未分配')} · ${esc(languages[c.lang]||c.lang||'待识别')}</span><span class="truncate">${esc(c.optout?'已退订':c.batch?'历史只读':t?.status==='未认领'?'未认领':modes[c.mode])}</span></span>
    </button>`;
  }).join('')||empty(search?'没有符合条件的客户':'暂无记录',search?btn('clear','清空搜索','link'):btn('tab','查看全部会话','link','客户'));
  timers();
}
function queue() {
  const counts={'待办':state.chats.filter(openTask).length,'客户':state.chats.length,'已解决':state.chats.filter(c=>c.task?.status==='已解决').length};
  return `<aside class="queue">
    <div class="queue-head"><div class="between"><h2>销售工作台</h2>${isAdmin()?btn('mock',icon('plus',15)+'模拟来信','soft compact'):isSales()&&selected()&&!selected().batch?btn('incoming','模拟当前会话','soft compact',selection):''}</div>
    <label class="search">${icon('search')}<input id="search" type="search" aria-label="搜索客户" placeholder="搜索姓名、车型、消息或「等待报价」" value="${esc(search)}"></label></div>
    <div class="tabs">${Object.entries(counts).map(([key,n])=>btn('tab',`${key==='客户'?'会话':key}<span>${n}</span>`,tab===key?'active':'',key)).join('')}</div>
    ${tab==='待办'?`<div class="filters">${['','P0','P1','P2','P3'].map(p=>`<button data-do="priority" data-p="${p}" data-value="${p}" class="${p===priority?'active':''}">${p||'全部'}</button>`).join('')}</div>`:''}
    <div id="items"></div></aside>`;
}


function taskCard(c) {
  const t=c.task;
  if(!t) return '';
  const status=t.status, action={'未认领':['claim','认领待办'],'已认领':['progress','开始处理'],'处理中':['resolve','标记解决']}[status];
  const owner=t.assignee||c.owner||'未分配';
  const controls=action && (isSales() && canEdit(c)?btn(action[0],action[1],'primary'):isAdmin()?(roles.includes(owner)?changeRole(owner):btn('roles','切换销售','soft compact')):'');
  return `<div class="alert-card" data-p="${esc(t.priority)}">
    <div class="between"><div class="grow stack tight">
      <div class="actions">${badge(t.priority)}<h3>${esc(t.reason)}</h3></div>
      <div class="actions sub"><span>${esc(owner)} ${t.shared?'· 三人共享':''} ${status==='未认领'?'· 未认领':''}</span>${timer(t)}${t.escalated&&status!=='未认领'&&status!=='已解决'?'<span class="danger">已超时</span>':''}</div>
    </div>${controls||''}</div>
    ${openTask(c)&&t.priority==='P0'?'<p class="danger">已冻结自动回复 · 仅站内提醒，未通知外部人员</p>':''}
    ${openTask(c)?`<p>下一步　${esc(t.next)}</p>`:''}
    <details id="evidence"><summary>查看原文依据与认领期限</summary>
      <p class="pre" dir="auto">${esc(t.evidence)}</p><p>${esc(t.summary)}</p>
      <p>内部认领目标　${date(t.due)}（奥克兰）</p>
      ${t.updated?`<p>最近处理　${date(t.updated)}</p>`:''}
      ${openTask(c)&&canEdit(c)&&t.priority!=='P0'?btn('raise','调高优先级','compact',c.id):''}
    </details></div>`;
}
function messages(c) {
  let day='';
  return c.messages.map(m=>{
    const d=date(m.at,'day'),out=m.side==='out';
    const divider=d!==day?`<div class="day">${d} · 奥克兰时间</div>`:'';
    day=d;
    return `${divider}<div class="message ${out?'out':''}">
      <div class="row meta">${esc(out?'我方':c.name)} · ${date(m.at,'time')} ${m.source==='history'?'· 历史导入':m.source==='phone'?'· 手机回传':''} ${esc(m.status)}</div>
      <div class="bubble"><p dir="auto" class="pre original">${esc(m.original)}</p>
        ${m.zh?`<p class="pre translation"><small>中文</small>${esc(m.zh)}</p>`:`<div class="translation">待核实译文 ${!isViewer()&&!c.batch&&['翻译失败','待人工核实'].includes(m.status)?btn('retry','重试翻译','link',m.id):''}</div>`}
      </div></div>`;
  }).join('')||empty('还没有对话');
}
function draftCard(c,d) {
  const edit=canDraft(c)&&d.id===c.draft?.id;
  return `<div class="card" data-draft="${esc(d.id)}">
    <div class="actions"><h3>${esc(c.name)}</h3><span class="chip">${d.quote?'报价':'回复'} v${esc(d.version)}</span><span class="chip ${d.approved?'ok':'warning'}">${esc(d.status||(d.approved?'已审批':d.quote?'待审批':'草稿'))}</span></div>
    <p class="pre" dir="auto">${esc(d.foreign||'译文待核实')}</p><p class="pre muted">${esc(d.zh)}</p>
    ${d.actual?`<p class="notice ok pre">模拟已发内容　${esc(d.actual)}</p>`:''}
    ${d.quote?fields({'车源编号':d.sku,'币种':d.currency,'费用范围':d.scope,'贸易条款':d.terms,'有效期':date(d.valid),'审批人':d.approver||'尚未审批'}):''}
    ${edit?`<div class="actions">${btn('edit','修改并另存','',c.id)}
      ${!d.approved?btn('approve','批准此版本','soft',c.id):''}
      ${!state.paused&&d.approved&&d.approver===state.user.name?btn('send','存入模拟发件箱','primary',c.id):''}</div>
      ${state.paused?'<small>模拟发件已暂停，管理员可在「管理与费用」恢复模拟。</small>':''}`:''}
  </div>`;
}
function composer(c) {
  if(c.batch) return '<div class="composer muted">历史导入，仅供查阅。</div>';
  if(c.optout) return '<div class="composer danger">客户已退订，已停止联系。</div>';
  if(!canEdit(c)) return `<div class="composer between"><span class="sub">${isAdmin()?'使用销售身份认领待办、拟回复和审批报价。':'当前会话仅供查阅。'}</span>${isAdmin()&&!openTask(c)?(roles.includes(c.owner)?changeRole(c.owner):btn('roles','切换身份','soft compact')):''}</div>`;
  if(openTask(c)&&c.task.priority==='P0') return '<div class="composer danger">资金风险已冻结回复，请先由人工核实并解决。</div>';
  if(openTask(c)&&!c.task.assignee) return '<div class="composer muted">请先认领待办，再处理回复。</div>';
  if(c.processing) return '<div class="composer muted">正在合并来信，先保留原文。处理完成即可预览回复。</div>';
  if(c.mode==='translate') return '<div class="composer muted">当前仅翻译，接管后可拟回复。</div>';
  return `<div class="composer">
    ${c.draft?`<div class="between draft"><span class="truncate">已保存${c.draft.quote?'报价':'草稿'} · ${esc(c.draft.zh)}</span>${btn('preview','查看预览','soft compact')}</div>`:''}
    <textarea aria-label="中文回复" id="write" rows="2" placeholder="输入本次中文回复，预览后再确认…">${esc(inputs.get(c.id)||'')}</textarea>
    <div id="compose-tools" class="between compose-tools" aria-live="polite">${composeTools()}</div>
  </div>`;
}
function conversation(c) {
  if(!c) return empty('选择一位客户','在左侧打开待办或对话。');
  return `<div class="chat-head">
    ${btn('back',icon('left',22),'icon mobile','','返回客户列表')}
    <span class="avatar">${esc(c.name[0])}</span>
    <div class="grow"><h2 class="truncate">${esc(c.name)}</h2><span class="sub truncate">${esc(c.batch?'历史导入':c.channel||'模拟')} · ${esc(languages[c.lang]||c.lang)}</span></div>
    ${canEdit(c)?`<select id="mode" aria-label="会话模式">${Object.entries(modes).map(([v,k])=>option(v,k,c.mode)).join('')}</select>
    ${c.mode!=='manual'?btn('take','接管','primary'):''}`:`<span class="chip">${esc(modes[c.mode])}</span>`}
    ${btn('drawer',icon('user',20),'icon narrow','','客户详情')}
  </div>${taskCard(c)}<div class="chat-log">${messages(c)}</div>${composer(c)}`;
}
function profile(c) {
  if(!c) return '';
  const demands=c.demands?.length?c.demands.map(d=>d.fields||d.needs||d):[c.needs||{}];
  const same=(x,y)=>String(x).trim().toLowerCase()===String(y).trim().toLowerCase();
  const cars=state.stock.filter(car=>car.status==='在售'&&demands.some(n=>n.model&&same(n.model,car.model)&&(!n.brand||same(n.brand,car.brand))&&(!n.year||same(n.year,car.year))&&(!n.steering||same(n.steering,car.steering)))).slice(0,3);
  return `<section class="section">
    <div class="between"><h3 class="row">${icon('user')}客户资料</h3><span class="chip ${c.optout?'critical':'ok'}">${c.optout?'退订':esc(c.intent||'意向待核实')}</span></div>
    ${fields({'负责人':c.owner||'未分配','语言':languages[c.lang]||c.lang,'最新消息':date(c.updated),'会话模式':modes[c.mode]})}
    ${c.intent_evidence?`<p class="sub">${esc(c.intent_evidence)}</p>`:''}
    ${isViewer()||c.batch?'':btn('incoming','模拟来信或手机回传','compact',c.id)}
  </section>
  <section class="section"><h3 class="row">${icon('target')}购车需求</h3>
    ${demands.map(n=>{
      const values=Object.entries(labels).filter(([key])=>n[key]!=null&&n[key]!=='').map(([key,v])=>[v,n[key]]);
      return values.length?fields(Object.fromEntries(values)):'<p class="sub">暂无明确需求</p>';
    }).join('<div class="rule"></div>')}
    <small>预算来自客户，车价另行核实。</small>
    ${c.changes?.length?`<details><summary>查看需求变更与来源</summary>${[...c.changes].reverse().map(v=>`<p><b>${esc(labels[v.k]||v.k)}　${esc(v.v)}</b><small>${date(v.at)} · ${v.confirmed?'已核实':'待核实'}</small><small dir="auto">${esc(c.messages.find(m=>m.id===v.mid)?.original||'')}</small></p>`).join('')}</details>`:''}
  </section>
  <section class="section"><div class="between"><h3 class="row">${icon('car')}同款在售车源</h3><a href="#car">车源库</a></div>
    ${cars.map(v=>`<div class="card"><strong>${esc(v.brand)} ${esc(v.model)} ${esc(v.year)}</strong><small>${esc(v.sku)} · ${esc(v.location||'地点待核实')}</small>${btn('car-info','核对详情','link',v.sku)}</div>`).join('')||'<p class="sub">未找到同款在售记录，请销售核实。</p>'}
  </section>
  <section class="section"><div class="between"><h3 class="row">${icon('quote')}报价记录</h3>${canDraft(c)?btn('quote','新建','soft compact'):''}</div>
    ${quotesFor(c).map(d=>`<div class="row"><span class="grow truncate">v${esc(d.version)} · ${esc(d.zh)}</span>${btn('detail','查看','link',d.id)}</div>`).join('')||'<span class="sub">暂无报价</span>'}
  </section>`;
}
function quotesFor(c) {
  const entries=[...(c.quotes||[])];
  if(c.draft?.quote&&!entries.some(d=>d.id===c.draft.id)) entries.unshift(c.draft);
  return entries;
}
function render() {
  if(stopped||!state) return;
  const page=pageKey(), id=document.activeElement?.id, caret=document.activeElement?.selectionStart;
  const log=$('.chat-log'),same=$('.desk')?.dataset.cid===String(selection);
  const restore=same&&log&&log.scrollHeight-log.scrollTop-log.clientHeight>70?log.scrollTop:null;
  const queueTop=$('#items')?.scrollTop||0,profileTop=$('.profile')?.scrollTop||0,details=same&&$('#evidence')?.open;
  $('#nav').innerHTML=Object.entries(pages).map(([k,name])=>`<a href="#${k}" ${k===page?'aria-current="page"':''}>${icon(k,19)}${name}</a>`).join('');
  const user=state.user;
  $('#controls').innerHTML=`<span class="sandbox">模拟 · 无外发</span>
    ${isAdmin()||isSales()&&!state.paused?btn('pause',state.paused?'恢复模拟':icon('pause',15)+'全局停发',state.paused?'':'halt'):state.paused?'<small class="sandbox desktop">已暂停</small>':''}
    ${btn('roles',`<span class="avatar">${esc(user.name[0])}</span><span class="medium">${esc(user.name)}</span>`,'me','','切换模拟身份')}`;
  if(page==='desk') {
    if(!selected()&&!selection&&tab==='待办'&&!priority&&!search&&!rows().length&&state.chats.length) tab='客户';
    if(!selected()) selection=rows()[0]?.id||'';
    const c=selected();
    $('#app').innerHTML=`<div class="desk ${opened&&c?'open':''}" data-cid="${esc(selection)}">${queue()}<section class="chat">${conversation(c)}</section><aside class="profile">${profile(c)}</aside></div>`;
    queueItems();
    $('#items').scrollTop=queueTop;
    $('.profile').scrollTop=same?profileTop:0;
    if($('.chat-log')) $('.chat-log').scrollTop=restore??$('.chat-log').scrollHeight;
    if($('#evidence')) $('#evidence').open=!!details;
    if(drawer.open) $('#drawer-body').innerHTML=profile(c);
  } else {
    drawer.close();
    $('#app').innerHTML=page==='car'?inventory():page==='quote'?quotes():admin();
    if(page==='car') stockList();
  }
  if(['write','search','stock-search'].includes(id)&&document.getElementById(id)) {
    const input=document.getElementById(id);
    input.focus({preventScroll:true}); input.setSelectionRange(caret,caret);
  }
}


const field=(title,content)=>`<label class="field">${title}${content}</label>`;
const input=(title,name,value='',attrs='')=>field(title,`<input name="${name}" value="${esc(value)}" ${attrs}>`);
const select=(title,name,items,v)=>field(title,`<select name="${name}">${options(items,v)}</select>`);
const area=(title,name,value='',attrs='')=>field(title,`<textarea name="${name}" ${attrs}>${esc(value)}</textarea>`);
function inventory() {
  return `<section class="page"><div class="page-head"><div><h1>车源库</h1><p>共 ${state.stock.length} 条模拟车源，由 Frank 维护。</p></div>
    <div class="actions"><a href="/库存模板.csv" download>下载 CSV 模板</a>
    ${state.user.name==='Frank'?btn('upload-stock','导入 CSV')+btn('new-car',icon('plus')+'录入车源','primary'):changeRole('Frank')}</div></div>
    <div class="panel stack"><label class="search">${icon('search')}<input type="search" id="stock-search" aria-label="搜索车源" placeholder="编号、品牌车型或库存状态" value="${esc(stockQuery)}"></label><div id="stock-list"></div></div></section>`;
}
function stockList() {
  const cars=state.stock.filter(v=>Object.values(v).join(' ').toLowerCase().includes(stockQuery.trim().toLowerCase()));
  $('#stock-list').innerHTML=cars.length?`<div class="table"><table><thead><tr><th>品牌车型 / 编号</th><th>状态</th><th>年份 / 里程</th><th>舵位</th><th>所在地</th><th>最近核验</th><th>操作</th></tr></thead><tbody>
    ${cars.map(v=>`<tr><td><strong>${esc(v.brand)} ${esc(v.model)}</strong><br><small>${esc(v.sku)}</small></td><td><span class="chip ${v.status==='在售'?'ok':''}">${esc(v.status)}</span></td>
      <td>${esc(v.year||'未知')} · ${v.km==null||v.km===''?'未知':esc(v.km)+' '+esc(v.unit)}</td><td>${esc(v.steering)}</td><td>${esc(v.location||'待核')}</td><td>${esc(v.verified||'未核验')}</td>
      <td>${btn('car-info',state.user.name==='Frank'?'查看与编辑':'查看详情','link',v.sku)}</td></tr>`).join('')}</tbody></table></div>`:empty('没有对应的车源记录','客户询问库存时，请先向销售核实。');
}
function carForm(sku) {
  const v=state.stock.find(a=>a.sku===sku)||{};
  const keys={sku:'内部编号',brand:'品牌',model:'车型',year:'年份',trim:'配置',km:'里程',unit:'里程单位',steering:'舵位',condition:'车况依据',location:'所在地',status:'库存状态',verified:'最近核验',visible:'授权展示字段'};
  if(state.user.name!=='Frank') return sheet('车源详情',fields(Object.fromEntries(Object.keys(keys).map(k=>[keys[k],v[k]]))));
  const formInput=(k,a)=>input(keys[k],k,v[k],a), choice=(k,arr)=>select(keys[k],k,arr,v[k]);
  sheet(sku?'编辑车源':'录入虚构车源',`<div class="two">
    ${formInput('sku',sku?'readonly':'required')}${choice('status',['待核实','在售','预订','已售'])}
    ${formInput('brand','required')}${formInput('model','required')}
    ${formInput('year','type="number"')}${formInput('trim')}
    ${formInput('km','type="number" min="0"')}${choice('unit',['km','mi'])}
    ${choice('steering',['未知','左舵','右舵'])}${formInput('location')}</div>
    ${formInput('verified','placeholder="YYYY-MM-DD"')}${area('车况依据','condition',v.condition)}
    ${formInput('visible','placeholder="brand,model,year"')}
    <small>可填 brand, model, year, trim, km, unit, steering, location。留空不授权展示。</small>`,
    '保存车源',async item=>{
      if(!sku&&state.stock.some(a=>a.sku===item.sku.trim())) throw Error('编号已存在，请打开原车源编辑。');
      await post('stock',{item});modal.close();toast('车源已保存');
    });
}
function quotes() {
  const cards=state.chats.flatMap(c=>quotesFor(c).map(d=>draftCard(c,d))).join('');
  return `<section class="page"><div class="page-head"><div><h1>报价单</h1><p>每个版本单独审批。修改金额、车型或正文后需重新核对。</p></div><a href="#desk">返回客户会话</a></div>
    ${cards?`<div class="two">${cards}</div>`:empty('暂无报价单','切换到销售角色，在客户对话中选择「拟报价」。')}</section>`;
}
function admin() {
  const k=state.costs, a=state.alerts||[];
  return `<section class="page">
    <div class="page-head"><div><h1>管理与费用</h1><p>Mac mini 本机试用 · 虚构资料 · 外部 AI、真实渠道及付费调用均未启用</p></div>
    <div class="actions">${btn('roles','切换模拟身份')}${isAdmin()?'<span class="preview-progress" role="status">交接版已停用外部接入</span>'+btn('history','历史导入与回滚','primary')+btn('shutdown','停止本机试用'):''}</div></div>
    ${a.map(t=>`<div class="notice critical">${esc(t)}</div>`).join('')}
    <div class="metrics">${Object.entries({'今日处理':k.today,'本月处理':k.month,'缓存命中':k.hits,'新增费用':'$0'}).map(([key,v])=>`<div class="panel"><small>${key}</small><strong>${esc(v??'—')}</strong></div>`).join('')}</div>
    <div class="two">
      <section class="panel stack"><h2>服务状态</h2>
      ${fields({'模拟发件箱':state.paused?'已暂停':'已开启，仅本机','真实外发':'始终关闭','翻译':'来信与回复可在本机试译，存疑需人工核对','手机回传':'仅模拟，请先在工作台接管','紧急提醒':'工作台置顶，无外部通知','当前身份':`${state.user.name} · ${roleNames[state.user.role]}`})}
      ${isAdmin()?btn('pause',state.paused?'恢复模拟发件':'全局停发','soft'):''}</section>
      <section class="panel stack"><h2>费用明细</h2>${fields({'输入 Token':k.input,'输出 Token':k.output,'翻译与回复':'本机运行，费用为零','每客户成本':'本机运行，费用为零','渠道模板':'未启用','模型单价':k.price??'待配置','付费预算上限':k.budget??0})}</section>
      <section class="panel stack"><h2>模拟角色与分工</h2>${fields({'Frank':'二手车与车源维护','Henry':'新车','Derek':'卡车','管理员':'配置与历史导入','访客':'只读查阅'})}<small>付款异常、投诉及超时由三位销售共享。切换角色仅用于试用，未连接真实员工账号。</small></section>
      <section class="panel stack"><h2>内部认领目标</h2>${fields({'P0 紧急':'5 分钟 · 资金风险','P1 高':'15 分钟 · 报价或人工要求','P2 普通':'2 小时 · 库存与配置核实','P3 低':'1 个工作日 · 资料整理'})}<small>P0 按自然时间。其余按试用班次计算，时间显示为奥克兰当地时间。</small></section>
      <section class="panel stack"><h2>本机显示用时</h2>${fields({'原文 · 目标 1 秒':showTime('original'),'中文 · 目标 5 秒':showTime('zh')})}<small>本页打开后，从模拟来信登记到前台会话可见区域的首次绘制。切换身份或刷新清零，不代表 WhatsApp 送达速度。</small></section>
      <section class="panel stack"><h2>快捷查找</h2><p>在工作台搜索「等待报价」「右舵 SUV」或「今日 P1 超时」。按当前身份过滤，历史仅显示已达标会话。</p><small>本页显示的即时询盘、任务与费用都是虚构演练，不计入正式 CRM。</small></section>
    </div></section>`;
}
function importReport(r) {
  return `<p class="notice neutral">成功 ${esc(r.success)}　重复 ${esc(r.duplicates)}　缺失 ${esc(r.missing)}　失败 ${esc(r.failed)}</p>
    ${(r.errors||[]).map(e=>`<p class="danger">${esc(typeof e==='string'?e:JSON.stringify(e))}</p>`).join('')}`;
}
async function historyBatch(csv,offset,op='preview') {
  const r=await post('history',{op,csv,offset});
  const preview=op==='preview';
  sheet(preview?'预览历史记录':'导入结果',`
    <p>第 ${offset+1} 至 ${esc(r.next_offset)} 条，共 ${esc(r.total)} 条 · 费用为零</p>
    ${importReport(r)}<small>仅联系方式 ${esc(r.contacts_only)} 条 · 尚无译文 ${esc(r.untranslated)} 条</small>
    <small>${preview?'预览尚未写入，确认后仅保存至本机。':`批次 ${esc(r.batch||'无新增')}`}</small>`,
    preview?'确认导入此批':!r.done?'预览下一批':'完成',
    ()=>preview?historyBatch(csv,offset,'import'):!r.done?historyBatch(csv,r.next_offset):modal.close());
}
async function upload(history) {
  const batches=history?(await post('history',{op:'list'})).batches:[];
  sheet(history?'导入历史记录':'导入车源',`
    <p class="notice">仅使用虚构 CSV，禁止上传真实资料。${history?'导入记录不触发回复和提醒。':'相同编号的车源将被整条更新。'}</p>
    <a href="/${history?'历史示例':'库存模板'}.csv" download>下载${history?'历史示例':'库存模板'} CSV</a>
    ${field('选择 UTF-8 CSV 文件','<input name="file" type="file" accept=".csv,text/csv" required>')}
    ${history?input('跳过已处理行数','offset',0,'type="number" min="0" required'):''}
    ${batches.length?'<h3>历史批次</h3>':''}
    ${batches.map(b=>`<div class="between"><p>${date(b.created_at)} · ${esc(b.success)} 条 · 进度 ${esc(b.next_offset)}/${esc(b.total)}<br><small>${esc(b.batch)}</small></p>${b.rolled_back?'已回滚':btn('rollback','回滚','warn',b.batch)}</div>`).join('')}`,
    history?'预览导入':'导入并更新',async data=>{
      const csv=await data.file.text();
      if(history) return historyBatch(csv,Number(data.offset));
      const result=await post('stock',{csv});sheet('车源导入结果',importReport(result));
    });
}


function incoming(c) {
  sheet(c?`模拟消息 · ${c.name}`:'模拟新客户',`<p class="notice">仅限虚构文字。手机回传会立即接管会话，取消排队回复。</p>
    ${c?field('模拟事件','<select name="side"><option value="in">客户来信</option><option value="out">手机人工发信回传</option></select>'):
    input('虚构称呼','name','','required maxlength="80"')+field('客户语言',`<select name="lang"><option value="">自动识别</option>${Object.entries(languages).map(([k,v])=>option(k,v)).join('')}</select>`)}
    ${field('消息类型','<select name="kind"><option value="text">文字</option><option value="image">图片说明</option><option value="audio">语音说明</option><option value="video">视频说明</option><option value="file">文件说明</option></select>')}
    ${area('原文或附件说明','text','','required maxlength="3000" dir="auto" placeholder="例如 My budget is USD 18,000, not 80,000"')}`,
    '模拟记录',async data=>{
      const result=await post('incoming',{cid:c?.id||'',lang:c?.lang||'',side:'in',...data});
      modal.close();openContact(result.cid||c?.id);
      toast('已记录模拟消息');
    });
}
function samples() {
  const names={spanish:'西语连续 5 条',payment:'付款账户异常',quote:'CIF 正式报价',budget:'预算更正',stock:'查询库存',stop:'客户退订',truck:'俄语货车',mongolia:'蒙古语询盘',pickup:'塔吉克语问候',kabul:'达里语询价'};
  sheet('模拟来信',`<p class="notice neutral">选择场景可建立虚构对话。所有数据仅在本机处理，不会发给客户。</p>
    <div class="two">${Object.entries(names).map(([k,v])=>btn('scenario',v,'',k)).join('')}</div>
    ${btn('incoming','自填新客户消息','primary')}${selected()&&!selected().batch?btn('incoming',`在当前会话模拟来信或手机回传`,'soft',selection):''}`);
}
function openContact(cid) {
  if(!cid) return;
  selection=cid;opened=true;tab='客户';search='';priority='';
}
let recording=null, editor=null;
function composeTools() {
  const phase=window.ZCZVoice?.state||'idle';
  if(phase==='idle') return `<div class="actions">${btn('voice',icon('mic',16)+'说中文','soft compact')}${btn('phrases','常用短句','link compact')}</div>
    <div class="actions">${btn('quote','拟报价','compact')}${btn('draft','翻译预览','primary compact')}</div>`;
  const status={starting:'正在准备录音',recording:'听写中 · 最长 60 秒',processing:'正在听写和翻译'}[phase];
  return `<span class="voice-live">${status}</span><div class="actions">${btn('voice-cancel','取消','compact')}
    ${phase==='recording'?btn('voice-stop','结束并预览','compact record-end'):''}</div>`;
}
function bindTarget(c) {
  return {cid:c.id,version:c.version,lang:c.lang,actor:state.user.actor,epoch:state.user.epoch,draft:c.draft?.id};
}
function validTarget(t) {
  const c=state.chats.find(item=>item.id===t.cid);
  return c && t.actor===state.user.actor && t.epoch===state.user.epoch && c.version===t.version && c.lang===t.lang &&
    t.draft===c.draft?.id && canDraft(c);
}
function stillRecording(t) {
  return t===recording && !document.hidden && pageKey()==='desk' && selection===t.cid &&
    !modal.open && !drawer.open && validTarget(t) && $('#write')?.value===t.text &&
    (inputs.get(t.cid)||'')===t.text;
}
function checkComposer() {
  if(recording&&!stillRecording(recording)) window.ZCZVoice.cancel();
  if(editor&&!validTarget(editor)) {
    editor.request?.abort();
    editor=null;
    modal.close();
    toast('会话或负责人已变化，已关闭旧预览。',true);
  }
}
async function localPreview(t,zh,signal,audio) {
  const {cid,version,lang,actor}=t;
  let result, response;
  try {
    response=await fetch('/api/action',{method:'POST',signal,cache:'no-store',
      headers:{'Content-Type':'application/json','X-Desk-Actor':actor,'X-Desk-Epoch':String(t.epoch||0)},
      body:JSON.stringify({action:'compose',cid,version,lang,zh,audio})});
    result=await response.json();
  } catch {throw Error('本机试译中断，未保存。可手动核对译文。')}
  if(!response.ok||!result.ok) throw Error(result.error||'未能生成试译，请核对当前会话。');
  if(signal.aborted || !validTarget(t) || result.cid!==cid || result.version!==version ||
     result.lang!==lang || (!audio && result.zh!==zh.trim())) throw Error('对话已更新，请重新核对。');
  return result;
}
function startListening(c) {
  if(!window.ZCZVoice) throw Error('语音组件暂不可用，请直接输入中文。');
  if(!c || !canDraft(c) || !languages[c.lang] || c.lang==='unknown') throw Error('请先认领会话并核对客户语言。');
  const text=$('#write').value;
  if(text || inputs.get(c.id)) throw Error('请先处理已输入的中文，再开始录音。');
  if(recording || window.ZCZVoice.state!=='idle') return;
  const target=recording={...bindTarget(c),text};
  // Do not hold the UI action lock through a permission prompt or local ASR.
  window.ZCZVoice.start({
    onError:message=>toast(message,true),
    onState:phase=>{
      if(phase==='idle' && recording===target) recording=null;
      if($('#compose-tools')) $('#compose-tools').innerHTML=composeTools();
    },
    onReady:async (audio,signal)=>{
      if(!stillRecording(target)) return;
      const result=await localPreview(target,text,signal,audio);
      if(signal.aborted || !stillRecording(target)) return;
      recording=null;
      draftForm(selected(),result.quote,null,result);
    }
  });
}
function showTranslation(form,result) {
  const note=form.querySelector('#translation-note');
  form.elements.foreign.value=result.foreign;
  note.className='notice '+(result.issue||result.warnings.length?'':'ok');
  note.textContent=[result.engine, ...result.warnings, result.issue,
    result.back?'中文回译（仅供核对）　'+result.back:'',
    !result.issue?'请逐项核对原文与译文后保存。':'请修正中文后重新试译，或手动填写译文。'].filter(Boolean).join('\n');
}
function previewText() {
  const target=editor;
  if(!target || !validTarget(target)) return;
  const form=target.form;
  const text=form.elements.zh.value, previous=form.elements.foreign.value;
  if(!text.trim()) throw Error('请先输入要翻译的中文。');
  if(previous.trim()) throw Error('已有译文，请先核对或清空后再试译。');
  if(target.request) return;
  const controller=target.request=new AbortController();
  const note=form.querySelector('#translation-note');
  note.textContent='正在本机试译…';
  const fresh=()=>target===editor && modal.open && target.request===controller &&
    !controller.signal.aborted && text===form.elements.zh.value && previous===form.elements.foreign.value;
  localPreview(target,text,controller.signal).then(result=>{
    if(fresh()) showTranslation(form,result);
  }).catch(error=>{
    if(fresh()) note.textContent=error.message;
  }).finally(()=>{if(target.request===controller) target.request=null});
}
modal.addEventListener('close',()=>{
  if(modal.open) return;
  editor?.request?.abort();editor=null;
});
function draftForm(c,quote=false,old=null,result=null) {
  if(!c||!canDraft(c)) throw Error('请先认领待办并解除回复限制。');
  const text=result?.zh||old?.zh||inputs.get(c.id)||'';
  const valid=old?.valid?new Date(old.valid*1000):null;
  const when=valid?new Date(+valid-valid.getTimezoneOffset()*60000).toISOString().slice(0,16):'';
  const target=bindTarget(c);
  sheet(`${quote?'拟报价':'中文回复'} · ${c.name}`,`
    <p class="notice neutral">${result?`听写 ${result.seconds.toFixed(1)} 秒，录音不保存。请先核对识别出的中文。`:'仅保存本机草稿。'}${quote?'价格与交付范围须由销售填写，每次改动重新审批。':' 记录和译文均不外发。'}</p>
    ${area(result?'听写原文 · 可修改':'中文原话','zh',text,`required maxlength="3000" placeholder="${quote?'例如 这辆车的价格是 18,000 美元。':'例如 您需要几辆车？'}"`)}
    <div class="between">${btn('try-local','本机试译','compact soft')}<small>只试译当前这段中文</small></div>
    <div id="translation-note" class="notice neutral" role="status">修改中文会清空旧译文，便于重新核对。</div>
    ${area('客户语言 · '+esc(languages[c.lang]||c.lang),'foreign',old?.foreign||'','dir="auto" maxlength="3000" placeholder="可手动填写，留空只匹配本机短语"')}
    ${quote?`<div class="two">
      ${field('车源编号',`<select name="sku" required><option value="">请选择车源</option>${state.stock.filter(v=>v.status==='在售').map(v=>option(v.sku,`${v.sku} · ${v.model}`,old?.sku)).join('')}</select>`)}
      ${input('币种','currency',old?.currency,'placeholder="USD" required maxlength="3"')}
      ${input('贸易条款','terms',old?.terms,'required placeholder="CIF"')}
      ${input('有效期 · 设备当地时间','valid',when,'type="datetime-local" required')}
      </div>${input('费用范围与交付地点','scope',old?.scope,'required')}
      ${state.stock.some(v=>v.status==='在售')?'':'<small>暂无在售车源，请先切换 Frank 角色添加。</small>'}`:''}`,
    '生成预览',async data=>{
      if(target!==editor || !validTarget(target)) throw Error('会话已变化，请重新核对。');
      if(target.request) throw Error('仍在本机试译，请稍候。');
      await post('draft',{...data,cid:c.id,version:c.version,lang:c.lang,quote,valid:quote?Date.parse(data.valid)/1000:0});
      inputs.delete(c.id);editor=null;modal.close();
      pendingPreview=c.id;
    });
  const form=target.form=$('#sheet-form');
  editor=target;
  form.addEventListener('input',e=>{
    if(!['zh','foreign'].includes(e.target.name)) return;
    target.request?.abort();target.request=null;
    if(e.target.name==='zh') form.elements.foreign.value='';
    const note=form.querySelector('#translation-note');
    note.className='notice neutral';
    note.textContent=e.target.name==='zh'?'中文已修改，请重新试译或填写译文。':'请核对手动修改的译文。';
  });
  if(result) showTranslation(form,result);
  else if(!old && text.trim()) previewText();
}
let pendingPreview='';
function preview(c,d=c?.draft) {
  if(!d) throw Error('当前草稿已失效，请打开最新会话。');
  sheet(d.quote?'报价核对':'双语预览',`${draftCard(c,d)}<small>请逐项核对原意、金额、币种、年份、单位和地点。模拟发件只写入本机。</small>`);
}
function rolesSheet() {
  sheet('切换模拟身份',`<p class="notice neutral">仅用于本机试用。切换身份会清空当前尚未保存的输入。</p>
    ${roles.map((name,i)=>btn('role',`${esc(name)} · ${i===0?'配置与历史':i===4?'只读':i===1?'二手车与库存':i===2?'新车':'卡车'}${state.user.name===name?'（当前）':''}`,state.user.name===name?'soft':'',name)).join('')}`);
}
async function handle(key,value,el) {
  const c=selected(),cid=c?.id;
  if(recording && !['voice','voice-stop','voice-cancel'].includes(key)) window.ZCZVoice.cancel();
  switch(key) {
    case 'voice':return startListening(c);
    case 'voice-stop':return recording&&stillRecording(recording)?window.ZCZVoice.finish():window.ZCZVoice.cancel();
    case 'voice-cancel':return window.ZCZVoice.cancel();
    case 'try-local':return previewText();
    case 'close': return el.closest('dialog')?.close();
    case 'drawer':
      drawer.innerHTML=`<div class="sheet-head between"><h2 id="drawer-title">客户详情</h2>${btn('close',icon('x'),'icon','','关闭')}</div><div id="drawer-body">${profile(c)}</div>`;
      drawer.showModal();drawer.scrollTop=0;return;
    case 'select': selection=value;opened=true;return render();
    case 'back':opened=false;return render();
    case 'tab':tab=value;priority='';selection=rows()[0]?.id||'';return render();
    case 'priority':priority=value;selection=rows()[0]?.id||'';return render();
    case 'clear':search='';return render();
    case 'roles':return rolesSheet();
    case 'role':
      await post('role',{name:value});modal.close();toast(`已切换为 ${value}`);return;
    case 'pause':
      await post('pause',{paused:!state.paused});toast(state.paused?'模拟发件已恢复，真实外发仍关闭':'模拟发件已暂停');return;
    case 'shutdown':
      return sheet('停止本机试用', '<p>已保存的记录会保留。请先保存正在编辑的内容。下次双击「双击启动.command」即可恢复。</p>', '确认停止',async()=>{
        await post('stop_local',{confirm:'stop-local-demo'});
        stopped=true;modal.close();socket?.close();connection();
        $('#controls').innerHTML='';$('#nav').innerHTML='';
        $('#app').innerHTML=empty('本机试用已停止','记录已保留。下次双击「双击启动.command」再打开工作台。');
      });
    case 'mock':return samples();
    case 'incoming':return incoming(value?c:null);
    case 'scenario': {
      const r=await post('scenario',{scenario:value});modal.close();openContact(r.cid);toast('已建立模拟场景');return;
    }
    case 'raise': {
      const choices=['P0','P1','P2'].filter(p=>p<c.task.priority);
      return sheet('调高优先级',select('紧急程度','priority',choices,choices.at(-1))+input('升级原因','reason','','required maxlength="160"'),'确认升级',async data=>{
        await post('priority',{cid:c.id,version:c.version,...data});modal.close();toast('优先级已更新，旧草稿已失效');
      });
    }
    case 'take':case 'mode':
      try {await post('mode',{cid,mode:value||'manual'});toast('会话模式已更新')}
      catch(e) {render();throw e}
      return;
    case 'claim':case 'progress':case 'resolve':case 'retry':
      await post(key,{cid,mid:value});toast({claim:'已认领，开始处理后请记录结果',progress:'已转为处理中',resolve:'已标记解决',retry:'已请求重试翻译'}[key]);return;
    case 'phrases':
      return sheet('常用短句',['您想找什么车型？','您需要几辆车？','您需要哪一年的车？','您需要左舵还是右舵？','请问您的预算是多少？','您的目的港是哪里？'].map(s=>btn('phrase',s,'',s)).join(''));
    case 'phrase':inputs.set(cid,value);modal.close();$('#write').value=value;$('#write').focus();return;
    case 'quote':case 'draft':return draftForm(c,key==='quote');
    case 'edit':case 'approve':case 'send': {
      const target=state.chats.find(item=>String(item.id)===value);
      const d=target?.draft;
      const id=el.closest('[data-draft]')?.dataset.draft;
      if(!d||String(d.id)!==id) throw Error('该版本已变更，请先关闭并核对最新内容。');
      if(key==='edit') return draftForm(target,!!d.quote,d);
      await post(key,{cid:target.id,draft_id:d.id});modal.close();
      if(key==='approve') pendingPreview=target.id;
      toast(key==='approve'?'已审批当前版本':'已提交模拟发件箱，未向客户外发');return;
    }
    case 'preview':return preview(c);
    case 'detail':return preview(c,quotesFor(c).find(d=>String(d.id)===value));
    case 'new-car':case 'car-info':return carForm(value);
    case 'history':case 'upload-stock':return upload(key==='history');
    case 'rollback':
      return sheet('回滚此批历史导入',`<p>确认移除本机模拟批次 ${esc(value)} 的历史记录？</p>`,'确认回滚',async()=>{
        await post('history',{op:'rollback',batch:value});modal.close();toast('历史批次已回滚');
      });
  }
}
document.addEventListener('click',e=>{
  const el=e.target.closest('[data-do]');
  if(el) run(()=>handle(el.dataset.do,el.dataset.value,el));
});
document.addEventListener('input',e=>{
  if(e.target.id==='write') {inputs.set(selection,e.target.value);checkComposer()}
  if(e.target.id==='stock-search') {stockQuery=e.target.value;stockList()}
  if(e.target.id==='search') {
    search=e.target.value;
    if(search&&tab!=='客户'&&!e.isComposing) {tab='客户';priority='';render()}
    else queueItems();
  }
});
document.addEventListener('change',e=>{
  if(e.target.id==='mode') run(()=>handle('mode',e.target.value,e.target));
});
window.addEventListener('hashchange',()=>{window.ZCZVoice?.cancel();modal.close();drawer.close();render();$('#app').scrollTop=0});
setInterval(timers,1000);
setInterval(()=>{if(state&&!document.hidden) refresh()},12000);
document.addEventListener('visibilitychange',()=>{if(!document.hidden) refresh()});
refresh();
