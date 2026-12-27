'use strict';
(() => {
  const $ = id => document.getElementById(id);
  const langs = {en:'英语',mn:'蒙古语',tg:'塔吉克语',ru:'俄语',fa:'达里语',es:'西班牙语',ar:'阿拉伯语',ps:'普什图语'};
  const sampleIn = 'Boss, any touch-up? 3 units, best FOB price?';
  let vehicleExamples={},seatReply="";
  const samples = {en:sampleIn,es:'¿Son 18.500 USD por unidad o por las dos?',ar:'آخر سعر للكاش؟'};
  const sampleOut = '每辆 23,500 美元，预计 7 天内发货，不含运费。';
  const replySamples = {en:sampleOut};
  const incoming = $('incoming'), draft = $('draft'), foreign = $('foreign');
  const buttonNames={preview:'正在翻译…',check:'正在核对…',confirm:'正在模拟发送…'};
  let state=null, busy='', generation=0, pendingCheck=0, poll=0, receiving=null;
  let ticket=null, checked=false, issueList=[], lastThread='', notice='', offline=false;
  const drafts=new Map();
  const chat=()=>state?.chats.find(c=>c.id===state.cid);
  const ready=()=>!!state?.enabled && (state.mode==='demo'||state.mode==='luna'&&state.verified===true);
  const signature=()=>JSON.stringify([state?.user,state?.cid,chat()?.rev,chat()?.language,state?.modelId,state?.mode,state?.enabled,state?.verified]);
  const fresh=()=>ticket && ticket.scope===signature() && ticket.draft===draft.value && ticket.id===state?.preview?.id;
  function options(select,entries){
    const key=JSON.stringify(entries);
    if(select.dataset.key===key)return;
    select.dataset.key=key;
    select.replaceChildren(...entries.map(([value,name])=>new Option(name,value)));
  }
  options($('language'),Object.entries(langs));
  options($('engine'),[['demo','本机样例演示'],['luna','GPT-6 Luna 试用']]);
  function reset(message=''){
    generation++;
    clearTimeout(pendingCheck);
    ticket=null;checked=false;issueList=[];notice=message;
    foreign.value='';
  }
  function error(text=''){
    $('problem').hidden=!text;
    $('error').textContent=text;
  }
  function controls(){
    const blocked=!!busy || !chat() || offline;
    const valid=!!fresh(), needsCheck=valid && !checked;
    const reviewed=valid && checked && !issueList.length && ticket.foreign===foreign.value;
    for(const name of ['engine','toggle','contact','language','probe']){
      if($(name))$(name).disabled=blocked;
    }
    $('retest').hidden=!state?.enabled || state.mode!=='luna';
    $('retest').disabled=blocked;
    $('retest').textContent=busy==='retest'?'正在核对两个方向…':'重新试译两句 · 使用订阅额度';
    $('refresh').disabled=!!busy;
    $('add').disabled=blocked||!incoming.value.trim();
    $('translate').disabled=blocked||!ready()||!draft.value.trim()||!(replySamples[chat()?.language]||vehicleExamples[chat()?.language]);
    $('translate').textContent=busy==='preview'?buttonNames[busy]:'翻译预览';
    $('send').disabled=blocked||!ready()||!reviewed||!foreign.value.trim();
    $('send').textContent=busy==='confirm'?buttonNames[busy]:'确认模拟发送';
    const switching=['switch','settings','language','verify','retest','confirm'].includes(busy);
    draft.disabled=incoming.disabled=$('fillIn').disabled=$('fillOut').disabled=switching;
    foreign.disabled=!valid||switching;
    $('restore').hidden=!valid||ticket.original===foreign.value;
    $('restore').disabled=foreign.disabled;
    foreign.setAttribute('aria-invalid',String(!!issueList.length));
    $('previewStatus').textContent=buttonNames[busy]||(issueList.length?'需确认':needsCheck?'待核对':reviewed?'请核对译文':'待预览');
    $('previewStatus').classList.toggle('warn',!!issueList.length);
    const review=[...issueList,valid&&ticket.note].filter(Boolean);
    $('review').hidden=!review.length;
    $('review').textContent=review.length?'内部提醒 · 不随消息发送\n'+review.join('\n'):'';
    $('guide').textContent=offline?'本机状态未确认，草稿已保留。':!state?'正在读取本机状态…':
      !state.enabled?'翻译已暂停。可在翻译设置中恢复。':
      !ready()?'指定模型尚未通过验证。可在翻译设置中选用本机样例演示。':
      issueList.length?'请恢复原译文，或修改中文后重新预览。':notice||
      (valid?'请核对金额、币种和交期。可调整排版，内容有变请改中文后重新预览。':'预览后再确认。按回车只会换行。');
    $('thread').querySelectorAll('button').forEach(b=>b.disabled=blocked||!ready());
  }
  function node(tag,text,cls){
    const el=document.createElement(tag);
    if(cls)el.className=cls;
    el.textContent=text;
    return el;
  }
  function messages(c){
    const sig=JSON.stringify([state.user,c.id,c.messages]);
    if(sig===lastThread)return;
    lastThread=sig;
    const list=$('thread'), fragment=document.createDocumentFragment();
    if(!c.messages.length){
      const blank=node('p','点「模拟来信」，这里会先显示原文，再显示中文。');
      blank.id='empty';fragment.append(blank);
    }
    for(const m of c.messages){
      const out=m.side==='out', bubble=node('article','',out?'out':'in');
      const head=node('div','','split');
      const timing=Number.isFinite(m.elapsedMs)&&m.elapsedMs>0?' · '+(m.elapsedMs/1000).toFixed(2)+' 秒':'';
      head.append(node('b',out?'我方 · 模拟发送':c.name),node('span',m.state+timing));
      const original=node('div',m.text,'text');original.dir='auto';
      bubble.append(head,original);
      if(m.zh && m.zh!==m.text)bubble.append(node('div',m.zh,'zh'));
      if(m.note)bubble.append(node('p','内部提醒 · '+m.note,'note'));
      if(!out && ['暂不可用','保留原文','需确认','已暂停'].includes(m.state)){
        const retry=node('button','重试翻译','link');
        retry.addEventListener('click',()=>action('retry',{id:m.id}));
        bubble.append(retry);
      }
      fragment.append(bubble);
    }
    list.replaceChildren(fragment);
    list.scrollTop=list.scrollHeight;
  }
  function render(){
    if(!state){controls();return;}
    const c=chat(), live=state.verified===true, demo=state.mode==='demo';
    $('mode').textContent=!state.enabled?'翻译已暂停':demo?'本机样例演示 · 无外发':live?'模型试用 · 无外发':'模型未启用 · 无外发';
    $('mode').classList.toggle('paused',!ready());
    $('modelStatus').textContent=state.model+' · '+(live?'已通过真实模型测试':'未通过真实模型验证');
    $('model').textContent=state.model+(state.modelId?' ('+state.modelId+')':'');
    $('verified').textContent=live?'已通过真实模型测试':'尚未通过';
    $('detail').textContent=state.detail||'仅供本人使用虚构消息试用。';
    $('cost').textContent=state.usage||'模型用量与费用未知。';
    $('toggle').textContent=state.enabled?'关闭翻译':'开启翻译';
    $('engine').value=state.mode;
    options($('contact'),state.chats.map(x=>[x.id,x.name]));
    $('contact').value=state.cid;
    $('language').value=c.language;
    $('recipient').textContent='收件人 · '+c.name+' / '+(langs[c.language]||'请选择语言');
    $('counter').textContent='本会话已模拟发送 '+c.messages.filter(m=>m.side==='out').length+' 条';
    $('seatIn').hidden=$('seatOut').hidden=!vehicleExamples[c.language];
    $('fillIn').hidden=!samples[c.language];
    $('fillIn').textContent='填入'+(c.language==='en'?'英文':langs[c.language].split(' · ')[0])+'示例';
    $('fillOut').hidden=!replySamples[c.language];
    $('fillOut').textContent=c.language==='en'?'填入报价示例':'填入预算问句';
    $('sourceHint').textContent=!ready()?'仅保留原文':demo?'本机样例对照':'汽车贸易口译 · 仅限核准样例';
    messages(c);controls();
  }
  function schedule(){
    clearTimeout(poll);
    if(!offline&&chat()?.messages.some(m=>m.state==='翻译中'))poll=setTimeout(()=>action('read'),550);
  }
  async function action(name,extra={}){
    if(busy || name!=='read' && (!state||offline))return;
    clearTimeout(poll);
    const read=name==='read', who=state?.cid, originalIn=incoming.value;
    if(['switch','language','settings','verify','retest','preview','receive','retry'].includes(name))reset();
    const turn=generation, oldScope=signature();
    busy=name;controls();
    const controller=new AbortController();
    const timeout=setTimeout(()=>controller.abort(),read?8000:name==='retest'?150000:75000);
    try{
      const options={cache:'no-store',mode:'same-origin',redirect:'error',signal:controller.signal};
      if(!read)Object.assign(options,{method:'POST',headers:{'X-ZCZ-Trial':'1','Content-Type':'application/json'},
        body:JSON.stringify({action:name,cid:state.cid,rev:chat().rev,...extra})});
      const response=await fetch(read?'/api/state':'/api/action',options);
      const result=await response.json();
      if(!response.ok||result.ok!==true){
        const e=new Error();
        if(response.status===400&&typeof result.error==='string')e.reason=result.error.slice(0,220);
        throw e;
      }
      if(!Array.isArray(result.chats)||!result.chats.some(c=>c.id===result.cid))throw new Error();
      if(who && (who!==result.cid||state.user!==result.user)){
        drafts.set(JSON.stringify([state.user,who]),[draft.value,incoming.value]);
        const inputs=drafts.get(JSON.stringify([result.user,result.cid]))||['',''];
        draft.value=inputs[0];incoming.value=inputs[1];receiving=null;
      }
      state=result;offline=false;error();
      if(name==='receive'){
        if(originalIn===incoming.value)incoming.value='';
        receiving=null;
      }
      if(name==='confirm'){
        draft.value='';reset('已模拟发送。请在对话记录中核对。');
      }else if(name==='preview'||name==='check'){
        const p=result.preview;
        if(turn===generation && oldScope===signature() && draft.value===extra.zh && p?.zh===extra.zh &&
          p.id && typeof p.foreign==='string' && Array.isArray(p.issues) &&
          (name==='preview'||(p.id===extra.id&&foreign.value===extra.foreign&&p.foreign===extra.foreign))){
          ticket={scope:signature(),draft:draft.value,id:p.id,foreign:p.foreign,note:p.note,original:name==='preview'?p.foreign:ticket.original};
          foreign.value=p.foreign;issueList=p.issues;checked=true;notice='';
        }else if(turn===generation)reset('会话或预览已变化，请重新预览。');
      }else if(ticket&&!fresh())reset('会话已更新，请重新预览。');
      if(name==='verify'||name==='retest')notice=result.detail;
    }catch(e){
      if(!e.reason||read||name==='confirm')offline=true;
      if(ticket||name==='preview'||name==='confirm')reset('请重新核对草稿和会话。');
      error(e.reason||(name==='confirm'?'模拟发送结果待核。请先刷新对话，勿重复发送。':'未能读取本机试用状态。请确认服务已开启，再刷新状态。'));
    }finally{
      clearTimeout(timeout);busy='';render();schedule();
    }
  }
  $('settingsButton').addEventListener('click',()=>{
    $('settings').hidden=!$('settings').hidden;
    $('settingsButton').setAttribute('aria-expanded',String(!$('settings').hidden));
  });
  $('probe').addEventListener('click',()=>action('verify'));
  $('retest').addEventListener('click',()=>action('retest'));
  $('toggle').addEventListener('click',()=>action('settings',{enabled:!state.enabled,mode:state.mode}));
  $('engine').addEventListener('change',()=>action('settings',{enabled:state.enabled,mode:$('engine').value}));
  $('contact').addEventListener('change',()=>action('switch',{to:$('contact').value}));
  $('language').addEventListener('change',()=>{
    if(incoming.value===samples[chat()?.language])incoming.value=samples[$('language').value]||'';
    if(draft.value===replySamples[chat()?.language])draft.value=replySamples[$('language').value]||'';
    action('language',{target:$('language').value});
  });
  $('refresh').addEventListener('click',()=>action('read'));
  $('fillIn').addEventListener('click',()=>{
    incoming.value=samples[chat()?.language]||'';incoming.focus();controls();
  });
  $('fillOut').addEventListener('click',()=>{
    reset();draft.value=replySamples[chat().language]||'';draft.focus();controls();
  });
  incoming.addEventListener('input',controls);
  draft.addEventListener('input',()=>{
    const changed=ticket||busy==='preview';
    reset(changed?'原稿已修改，请重新预览。':'');controls();
  });
  $('add').addEventListener('click',()=>{
    const text=incoming.value.trim();
    if(!text||busy)return;
    if(!receiving||receiving.text!==text||receiving.cid!==state.cid){
      const bytes=crypto.getRandomValues(new Uint8Array(16));
      receiving={text,cid:state.cid,id:Array.from(bytes,x=>x.toString(16).padStart(2,'0')).join('')};
    }
    action('receive',{text,eventId:receiving.id});
  });
  $('translate').addEventListener('click',()=>{
    if(!ready()||busy||!draft.value.trim())return;
    draft.value=draft.value.trim();
    action('preview',{zh:draft.value});
  });
  function checkEdit(){
    if(!fresh()||offline||!foreign.value.trim())return;
    if(busy){pendingCheck=setTimeout(checkEdit,190);return;}
    action('check',{id:ticket.id,zh:draft.value,foreign:foreign.value});
  }
  foreign.addEventListener('input',()=>{
    generation++;clearTimeout(pendingCheck);checked=false;issueList=[];
    notice=foreign.value.trim()?'正在核对修改后的译文…':'请填写完整的外语正文。';
    controls();pendingCheck=setTimeout(checkEdit,350);
  });
  $('restore').addEventListener('click',()=>{
    if(!fresh())return;
    foreign.value=ticket.original;
    foreign.dispatchEvent(new Event('input'));
  });
  $('send').addEventListener('click',()=>{
    controls();
    if($('send').disabled||!fresh())return;
    action('confirm',{id:ticket.id,zh:draft.value,foreign:foreign.value});
  });
  document.addEventListener('visibilitychange',()=>{if(!document.hidden&&!busy)action('read');});
  $('seatIn').addEventListener('click',()=>{
    if(busy||!vehicleExamples[chat()?.language])return;
    incoming.value=vehicleExamples[chat().language];incoming.focus();controls();
  });
  $('seatOut').addEventListener('click',()=>{
    if(busy||!seatReply)return;
    reset();draft.value=seatReply;draft.focus();controls();
  });
  incoming.value=sampleIn;
  async function init(){
    try{
      const r=await fetch('/api/examples',{mode:'same-origin',cache:'no-store',redirect:'error'});
      const data=await r.json();
      if(data.vehicles&&typeof data.seats==='string'){
        vehicleExamples=data.vehicles;seatReply=data.seats;
      }
      for(const lang of ['mn','tg','ru','fa']){
        if(typeof data.regional?.[lang]==='string' && typeof data.budget==='string'){
          samples[lang]=data.regional[lang];
          replySamples[lang]=data.budget;
        }
      }
    }catch{}
    await action('read');
  }
  init();
})();
