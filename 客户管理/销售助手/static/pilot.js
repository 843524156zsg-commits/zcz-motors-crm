'use strict';
(() => {
  const byId = id => document.getElementById(id);
  const buttons = [...document.querySelectorAll('[data-kind]')];
  const credentials = [byId('key'), byId('secret')];
  const budget = byId('budget');
  const names = new Map([
    ['received','已收到'], ['accepted','平台已受理'], ['sent','已发送'], ['delivered','已送达'],
    ['read','已读'], ['failed','发送失败'], ['uncertain','发送结果待核'], ['held','平台审核中']
  ]);
  const types = new Map([['text','文字'], ['image','图片'], ['video','视频']]);
  const sources = new Map([['api','API 试发'], ['app','App 回显'], ['webhook','测试号来信']]);
  const epoch = value => Number.isSafeInteger(value) && value > 0 && value < 10000000000;
  const stamp = value => epoch(value) ? new Date(value * 1000).toLocaleString('zh-CN',
    {month:'2-digit',day:'2-digit',hour:'2-digit',minute:'2-digit',second:'2-digit',hour12:false}) : '—';
  const count = value => Number.isSafeInteger(value) && value >= 0 ? value : '—';
  let data = null, busy = false, reading = false, generation = 0, timer;
  let uncertain = false, beforeAttempts = -1;
  function note(message) {
    clearTimeout(timer);
    byId('notice').textContent = message;
    byId('notice').hidden = false;
    timer = setTimeout(() => { byId('notice').hidden = true; }, 5500);
  }
  function alertText(text) {
    byId('alert').hidden = !text;
    byId('alert').textContent = text || '';
  }
  function tag(id, text, tone='') {
    byId(id).textContent = text;
    byId(id).className = tone;
  }
  function controls() {
    const verified = data?.verified === true;
    const connected = data?.transport === true;
    const bound = verified || data?.hasClient === true;
    const canRecheck = verified && data?.hasClient === true;
    byId('connect').disabled = busy || bound;
    byId('connect').hidden = canRecheck;
    byId('recheck').hidden = !canRecheck;
    byId('recheck').disabled = busy || !canRecheck;
    byId('disconnect').disabled = busy;
    const scope=byId('scope');
    const allow=verified && connected && data.subscription==='off' && !data.failure;
    scope.disabled = busy || !allow;
    if(!allow) scope.checked=false;
    byId('subscribe').disabled=busy || !allow || !scope.checked;
    byId('subscription').textContent=({manual:'手动配置，请在 YCloud 单独停用。',active:'本轮通知已开启，请用测试手机发消息。',checking:'正在核验接收设置',unknown:'通知状态待核，请检查后台。',disabled:'本轮通知已停用。'})[data?.subscription]||'尚未开启';
    byId('refresh').disabled = busy || reading;
    for (const field of credentials) field.disabled = busy || bound;
    byId('copy').disabled = !byId('url').value;
    let reason = '';
    if (busy) reason = '正在处理本次操作，请勿重复点击。';
    else if (uncertain) reason = '上次提交的结果不明。请先核对平台记录，勿重试。';
    else if (!data) reason = '等待读取本机状态。';
    else if (!connected) reason = '请先检查公网回调通道。';
    else if (!verified) reason = '请先核验 YCloud 业务账号。';
    else if (!['active','manual'].includes(data.subscription)) reason = '本轮通知尚未启用，请先核对接收范围。';
    else if (!(data.counts?.inbound > 0)) reason = '等待尾号 5701 发来第一条测试消息。';
    else if (!(data.remaining > 0)) reason = '本轮测试次数已用完，请等待额度恢复。';
    else if (data.canSend !== true) reason = '试发暂不可用，请检查来信时间及上一条发送结果。';
    budget.disabled = !!reason;
    if (!busy && reason) budget.checked = false;
    if (!reason && !budget.checked) reason = '每次发送前，请先确认免费额度。';
    byId('gate').textContent = reason || '请选择一项测试。点击即向尾号 5701 发送。';
    for (const b of buttons) {
      const submitted=data?.events?.some(e=>e.source==='api'&&e.kind===b.dataset.kind);
      b.disabled=!!reason||!!submitted;
      b.querySelector('span').textContent=submitted?types.get(b.dataset.kind)+'已提交，请查回执':'发送测试'+types.get(b.dataset.kind);
    }
  }
  let previewUrl='',previewSeq=0,previewRun='';
  function hidePreview(){
    previewSeq++;
    byId('preview').hidden=true;
    byId('asset').replaceChildren();
    byId('caption').textContent='';
    if(previewUrl) URL.revokeObjectURL(previewUrl);
    previewUrl=''; previewRun='';
  }
  async function preview(event){
    if(!data?.verified || !event.preview) return;
    hidePreview();
    previewRun=data.run;
    const tick=previewSeq;
    const controller=new AbortController(), timer=setTimeout(()=>controller.abort(),30000);
    byId('preview').hidden=false;
    byId('asset').textContent='正在核对附件…';
    try{
      const r=await fetch('/preview',{method:'POST',cache:'no-store',mode:'same-origin',redirect:'error',
        headers:{'Content-Type':'application/json','X-ZCZ-Pilot':'1'},signal:controller.signal,
        body:JSON.stringify({id:event.preview,run:previewRun})});
      if(!r.ok) throw Error();
      const file=await r.blob();
      if(tick!==previewSeq || previewRun!==data?.run) return;
      if(!['image/jpeg','image/png','video/mp4'].includes(file.type)) throw Error();
      const el=document.createElement(event.kind==='image'?'img':'video');
      if(event.kind==='video') {el.controls=true;el.playsInline=true;} else el.alt='测试号发来的图片';
      el.onerror=()=>{if(tick===previewSeq)byId('asset').textContent='无法显示文件，请核对原件。';};
      previewUrl=URL.createObjectURL(file);el.src=previewUrl;
      byId('asset').replaceChildren(el);
      byId('caption').textContent=event.caption||'无配文';
    }catch{
      if(tick===previewSeq) byId('asset').textContent='未能获取或核对原件。这里只确认收到了附件通知。';
    }finally{clearTimeout(timer);}
  }
  byId('hide').addEventListener('click',hidePreview);
  const elapsed=ms=>Number.isFinite(ms)&&ms>=0?(ms/1000).toFixed(3).replace(/\.?0+$/,'')+' 秒':'—';
  function render() {
    const rows = Array.isArray(data?.events) ? data.events.filter(e => e && typeof e==='object') : [];
    const counts = data?.counts || {};
    tag('transport', !data ? '待检查' : data.transport ? '已连通' : '未连通', data?.transport ? 'good' : 'warn');
    tag('verified', !data ? '待检查' : data.verified ? '核验通过' : data.numberConnected ? '号码已连，账号待核' : data.identityIssue ? '请查看核验提示' : '未核验', data?.verified ? 'good' : 'warn');
    tag('inbound', counts.inbound > 0 ? '已收到' : '等待来信', counts.inbound > 0 ? 'good' : '');
    byId('checked').textContent = epoch(data?.checked) ? '检查于 '+stamp(data.checked) : '尚无检查记录';
    byId('verifiedAt').textContent = verifiedTime(data);
    const diag=data?.diagnostics;
    const debug=byId('diagnostics');
    debug.hidden=!diag || !['active','manual'].includes(data?.subscription);
    debug.textContent=debug.hidden?'':[
      epoch(data.activeAt)?'已确认开启 '+stamp(data.activeAt):'本轮接收统计',
      '写入 '+count(diag.saved),'重复 '+count(diag.duplicate),'已过滤 '+count(diag.filtered),
      '身份或签名未通过 '+count(diag.auth),'格式错误 '+count(diag.format+diag.payload),
      '时间偏差待重试 '+count(diag.clock),'本机异常 '+count(diag.internal)
    ].join(' · ');
    byId('url').value = typeof data?.url==='string' && /^https:\/\/[^\s]+$/.test(data.url) ? data.url : '';
    if(previewRun && previewRun!==data?.run) hidePreview();
    const lag=data?.latencyMs;
    const measured=Number.isFinite(lag) && lag>=0 && counts.inbound>0;
    tag('latency',measured?elapsed(lag):'待实测',measured?lag<=60000?'good':'warn':'');
    byId('goal').textContent=measured?lag<=60000?'最近一条来信在 60 秒内到达':'最近一条来信超过 60 秒':'最近一条来信 · 目标 60 秒内';
    byId('late').textContent=count(data?.late);
    const delivered=new Set(data?.delivered||[]);
    byId('outcome').textContent=!data?'状态待核':!data.transport?'接收地址未连通':
      data.identityIssue?'业务号核验提示':!data.verified?'接收地址已通，业务号尚未核验':!['active','manual'].includes(data.subscription)?'业务号已通过 API 查询，通知尚未确认开启':!counts.inbound?'业务号已核验，等 5701 发来消息':
      data.textConfirmed?'本轮 API 文字双向收发已验证':'本轮已收到来信，等待文字送达回执';
    byId('outcome').parentElement.classList.toggle('verified',data?.textConfirmed===true);
    byId('evidence').textContent=['text','image','video'].map(k=>types.get(k)+(delivered.has(k)?'已送达':'未证实送达')).join('　')+'　手机显示时间另行实测';
    byId('expiry').textContent=epoch(data?.expiresAt)?'临时地址于 '+stamp(data.expiresAt)+' 停止。重启后请重新核验。':'临时地址仅供测试。';
    for(const btn of buttons)btn.querySelector('small').textContent='ZCZ CRM · '+btn.dataset.kind+' test'+(data?.run?' #'+data.run:'');
    for (const name of ['inbound','echo','receipt','attempts']) byId('count-'+name).textContent = count(counts[name]);
    byId('remaining').textContent = count(data?.remaining);
    const table = document.createDocumentFragment();
    rows.sort((a,b) => b.at-a.at).forEach(e => {
      const tr = document.createElement('tr');
      for (const value of [sources.get(e.source)||'待核', types.get(e.kind)||'待核', stamp(e.at),
          stamp(e.source==='api'?e.receiptReceivedAt:e.receivedAt), names.get(e.state)||'状态待核',stamp(e.sentAt),stamp(e.receiptAt),elapsed(e.latencyMs)]) {
        const td = document.createElement('td');
        td.textContent = value;
        tr.append(td);
      }
      const file=document.createElement('td');
      if(e.preview){
        const open=document.createElement('button');open.type='button';open.textContent='核对原件';
        open.addEventListener('click',()=>preview(e));file.append(open);
      }else file.textContent=e.source==='webhook'&&['image','video'].includes(e.kind)?'仅通知':'—';
      tr.append(file);
      table.append(tr);
    });
    byId('events').replaceChildren(table);
    byId('empty').hidden = !!rows.length;
    controls();
  }
  function verifiedTime(result){
    if(!result?.verified && result?.hasClient) return '试发已暂停，请先断开再核验';
    const time=result?.verifiedAt||Number(result?.run);
    if (!result?.verified || !epoch(time)) return '核对号码归属和账号状态';
    return (result.verifiedAt?'API 核验于 ':'本轮开始于 ')+stamp(time);
  }
  async function request(path, payload) {
    const ctrl = new AbortController();
    const timeout = setTimeout(() => ctrl.abort(), payload ? 75000 : 8000);
    try {
      const options = {cache:'no-store', redirect:'error', mode:'same-origin', signal:ctrl.signal};
      if (payload) Object.assign(options, {method:'POST',headers:{'Content-Type':'application/json',
        'X-ZCZ-Pilot':'1'},body:JSON.stringify(payload)});
      const response = await fetch(path,options);
      const obj = await response.json();
      if (!response.ok || obj.error || obj.ok===false && payload) {
        const err = new Error();
        err.local = typeof obj.error==='string' && obj.error.length<=160 ? obj.error : '';
        throw err;
      }
      return obj;
    } finally { clearTimeout(timeout); }
  }
  async function status() {
    if (busy || reading) return;
    const seq = ++generation;
    reading = true;
    controls();
    try {
      const next = await request('/status');
      if (seq!==generation) return;
      data = next;
      if (uncertain && data.counts?.attempts > beforeAttempts && data.canSend === true) uncertain = false;
      byId('live').textContent = '已刷新 '+new Date().toLocaleTimeString('zh-CN',{hour12:false});
      alertText([data.identityIssue,data.failure].filter(Boolean).join(' '));
    } catch {
      if (seq!==generation) return;
      data = null;
      byId('live').textContent = '本机状态不可用';
      alertText('未能读取本机服务。已暂停试发，稍后自动检查。');
    } finally {
      if (seq===generation) { reading=false; render(); }
    }
  }
  function clearFields() { for (const f of credentials) f.value=''; }
  async function act(path, payload) {
    if (busy) return;
    generation++;
    hidePreview();
    busy=true;
    reading=false;
    budget.checked=false;
    const test = path==='/test';
    beforeAttempts = data?.counts?.attempts ?? -1;
    controls();
    try {
      const response=await request(path,payload);
      note(response.duplicate?'本次没有重发，请查看原记录。':test ? '试发请求已提交，请查看最新回执。' :
        path==='/subscribe' ? '本轮通知已核验。' : path==='/disconnect' ? '已断开并清除本机凭据。' : '核验请求已完成，请查看账号状态。');
    } catch (err) {
      if (test && !err.local) uncertain = true;
      note(err.local || (test ? '试发结果待核，请勿重发。' : '未能确认操作结果，请查看本机服务状态。'));
    } finally {
      clearFields();
      busy=false;
      data=null;
      await status();
    }
  }
  for (const f of credentials) {
    f.addEventListener('input', () => { if (f.value !== f.value.trim()) f.value = f.value.trim(); });
  }
  byId('credentials').addEventListener('submit', e => {
    e.preventDefault();
    if (busy || byId('connect').disabled) return;
    const key=byId('key').value.trim(), secret=byId('secret').value.trim();
    clearFields();
    if (!key) return note('请填写 API Key。');
    act('/connect',secret?{key,secret}:{key});
  });
  byId('scope').addEventListener('change',controls);
  byId('subscribe').addEventListener('click',()=>{
    controls();
    if(!byId('subscribe').disabled && byId('scope').checked){
      byId('scope').checked=false;
      act('/subscribe',{run:data.run,confirm:'temporary_whatsapp_all_events_5701_only'});
    }
  });
  byId('disconnect').addEventListener('click', () => { clearFields(); act('/disconnect',{}); });
  byId('recheck').addEventListener('click', () => {
    if(!byId('recheck').disabled && data?.run) act('/recheck',{run:data.run});
  });
  byId('refresh').addEventListener('click',status);
  byId('copy').addEventListener('click',async () => {
    const field = byId('url');
    if (!field.value) return;
    try { await navigator.clipboard.writeText(field.value); note('已复制回调地址。'); }
    catch { field.focus(); field.select(); note('已选中地址，请按 ⌘C 复制。'); }
  });
  for (const button of buttons) button.addEventListener('click',() => {
    controls();
    if (!button.disabled && budget.checked) act('/test',{kind:button.dataset.kind,run:data.run,free:true});
  });
  budget.addEventListener('change',controls);
  window.addEventListener('pagehide', () => { hidePreview(); clearFields(); budget.checked=false; });
  clearFields();
  budget.checked=false;
  status();
  setInterval(status,4000);
})();
