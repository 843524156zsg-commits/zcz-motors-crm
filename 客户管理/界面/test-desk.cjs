'use strict';
// node test-desk.cjs [预期档案总数]。只读本机 /list，不显示号码、客户编号或对话。
const vm = require('node:vm');
const {readFileSync} = require('node:fs');
const {join} = require('node:path');
const origin = 'http://127.0.0.1:'+Number(process.env.CRM_SMOKE_PORT || 28761);
const failures = new Map();
let linkTests = 0;
function check(value, field) {
  if (!value) failures.set(field,(failures.get(field)||0)+1);
}
function sameCounts(pairs, rows, values, name) {
  const expected = new Map();
  for (const r of rows) for (const v of new Set(values(r))) expected.set(v,(expected.get(v)||0)+1);
  check(expected.size===pairs.length && new Set(pairs.map(x=>x[0])).size===expected.size,name+' 组数');
  check(pairs.every(([v,n],i)=>expected.get(v)===n && (!i||pairs[i-1][1]>=n)),name+' 人数或排序');
}
const initial=()=>({view:'home',code:'',model:'',spec:'',queue:'focus',query:'',priority:'',inquiry:'',owner:'',
  status:'',stage:'',has:'',sort:'priority',ins:'',title:''});
async function test() {
  const response=await fetch(origin+'/list',{redirect:'error',signal:AbortSignal.timeout(15000)});
  if(!response.ok) throw Error('list');
  const D=await response.json(), all=D.rows, dash=['reply','supply','progress'];
  const judge=Object.fromEntries(['all','focus','call','videos','review','dates','plan','phone','star','changed','orig','missing','ins'].map(k=>[k,true]));
  const ctx=vm.createContext({
    D,all,initial,dash,judge,label:D.labels,URLSearchParams,
    S:initial(),location:{pathname:'/'},wide:false,selected:'',OFFLINE:null,
    today:()=>D.generated.slice(0,10),
    waNumber:r=>r.waLinked && /^\+[1-9]\d{6,14}$/.test(r.phone||'') && r.phone.startsWith('+'+r.code)
      && r.phone.endsWith(r.tail.slice(0,4)) ? r.phone.slice(1) : ''
  });
  for (const name of ['markets.js','insights.js','desk.js','personal.js']) {
    vm.runInContext(readFileSync(join(__dirname,name),'utf8'),ctx,{filename:name});
  }
  const {inCountry,onModel,inVariant,focusTypes}=vm.runInContext('({inCountry,onModel,inVariant,focusTypes})',ctx);
  ctx.prepareDesk(all);
  ctx.tree=ctx.marketTree(all);
  const {tree,countsFor,insightMatch}=ctx;
  const queues=ctx.deskQueues();
  Object.assign(judge,queues);
  if (process.argv[2]) check(all.length===Number(process.argv[2]),'与指定档案总数不同');
  check(all.length>0 && all.every(r=>!!r.key) && new Set(all.map(r=>r.key)).size===all.length,'档案编号完整且唯一');
  check(tree.reduce((n,c)=>n+c.count,0)===all.length,'地区合计');
  sameCounts(tree.map(t=>[t.code,t.count]),all,r=>[r.code],'区号');
  const multiple=all.filter(r=>r.groups.length>1).length;
  check(multiple>0,'缺少多车型测试样本');
  for (const r of all) {
    check(r.groups.length>0 && new Set(r.groups).size===r.groups.length,'车型未归组或重复');
    check(!r.groups.includes('车型待核')||r.groups.length===1,'已知车型重复计入待核');
    const other=all.filter(q=>r!==q&&q.tail.slice(0,4)===r.tail.slice(0,4));
    check(other.length===r.sameTail.length && other.every(q=>r.sameTail.includes(q.key)),'同尾号识别');
    check(queues.linked(r)!==queues.unlinked(r),'关联状态不互补');
    check(queues.collision(r)===(other.length>0),'同尾号队列');
    check(queues.trade(r)===(insightMatch(r,'all|signal|trade')||insightMatch(r,'all|signal|batch')),'车行与批量');
    for(const k of ['finance','budget'])check(queues[k](r)===insightMatch(r,'all|signal|'+k),'意向-'+k);
    check(queues.source(r)===(insightMatch(r,'all|signal|source')||(!['stop','done'].includes(r.category)&&r.dealStage==='找车核价')),'找车');
    check(ctx.urgent(r)===['催拨','等约','未接','已约'].includes(r.call),'通话队列');
    for(const [id,re] of Object.entries({wuling:/五菱/,jmc:/江铃/,tank:/坦克 400/,zeekr:/极氪 9X/,howo:/豪沃/,zx:/中兴/})){
      check(insightMatch(r,'all|model|'+id)===(insightMatch(r,'active')&&r.groups.some(g=>re.test(g))),'分析与客户列表车型不一致-'+id);
    }
  }
  // 链接中不保存客户名称、电话、跨对话搜索词，选择客户后才添加档案片段。
  const roundtrip=(state,wide=false)=>{
    ctx.S={...initial(),...state,query:'private-search-token'};
    ctx.wide=wide;
    ctx.selected=wide?'id/with space+符号':'';
    const url=new URL(ctx.deskUrl(),origin);
    check(url.origin===origin && !url.href.includes('private-search-token'),'链接泄漏搜索内容');
    check(wide?decodeURIComponent(url.hash.slice(8))===ctx.selected:!url.hash,'档案链接编码');
    const restored=ctx.restoreDesk(url.searchParams);
    for (const k of ['view','code','model','spec','queue','sort','priority','inquiry','owner','stage','status','has']) {
      check(restored[k]===ctx.S[k],'链接恢复-'+ctx.S.view+'-'+k);
    }
    linkTests++;
  };
  const client={view:'clients',queue:'all'};
  const advanced={priority:'A',owner:D.roles[0],stage:all.find(r=>!!r.dealStage)?.dealStage||'',status:'supply',has:'orig',sort:'new'};
  const scopes=[{code:'',count:all.length},...tree];
  let combinations=0,specTests=0;
  for(const {code,count,models} of scopes){
    const scope=all.filter(r=>inCountry(r,code));
    check(count===scope.length,'国家范围人数');
    const pending=scope.filter(r=>insightMatch(r,'pending'));
    check(pending.length===scope.filter(queues.frank).length+scope.filter(queues.team).length,'待办分工合计');
    check(pending.every(r=>queues.frank(r)!==queues.team(r)),'待办重复');
    check(scope.length===Object.keys(D.labels).reduce((n,k)=>n+scope.filter(r=>r.category===k).length,0),'跟进状态总数');
    const pairs=countsFor(scope,r=>r.groups);
    sameCounts(pairs,scope,r=>r.groups,'车型');
    if(models)sameCounts(models.map(m=>[m.name,m.count]),scope,r=>r.groups,'国家车型');
    roundtrip({...client,code});
    for(const [model,n] of pairs){
      const rows=scope.filter(r=>onModel(r,model));
      combinations++;
      check(rows.length===n,'按车型筛选');
      roundtrip({...client,code,model});
      const choices=countsFor(rows,r=>r.specs[model]);
      sameCounts(choices,rows,r=>r.specs[model],'配置');
      for(const [spec,total] of choices){
        specTests++;
        const bySpec=scope.filter(r=>onModel(r,model)&&inVariant(r,model,spec));
        check(bySpec.length===total && bySpec.every(r=>ctx.marketVariants(r,model).includes(spec)),'配置筛选');
        roundtrip({...client,code,model,spec,...advanced,queue:'frank'},true);
      }
    }
  }
  check(specTests>0,'缺少配置测试样本');
  const queueKeys=new Set(['all','focus',...dash,'waiting','call',...Object.keys(focusTypes)]);
  for(const queue of queueKeys){
    roundtrip({...client,queue});
    roundtrip({queue,...advanced});
  }
  for(const [field,allowed] of Object.entries({priority:['A','B','C','D'],inquiry:[D.generated.slice(0,10),'unknown','excluded'],owner:D.roles,stage:new Set(all.map(r=>r.dealStage).filter(Boolean)),
    status:Object.keys(D.labels),has:Object.keys(judge).filter(k=>k!=='ins'),sort:['priority','new','old','due','tail']})){
    for(const v of allowed)roundtrip({...client,[field]:v});
  }
  for(const view of ['star','videos','phone','manual','missing','plan','board','analysis']){
    roundtrip({view,queue:['board','analysis'].includes(view)?'all':view,sort:view==='plan'?'due':'priority'});
  }
  for (const queue of ['videos','phone','manual','missing']){
    const legacy=ctx.restoreDesk(new URLSearchParams({queue}));
    check(legacy.view===queue && legacy.queue===queue,'旧入口恢复');
  }
  const invalid=ctx.restoreDesk(new URLSearchParams('country=invalid&model=invalid&spec=invalid&sort=invalid&queue=invalid&priority=E&inquiry=2026-02-31&status=other&owner=other&stage=other&has=ins'));
  check(Object.keys(initial()).every(k=>initial()[k]===invalid[k]),'无效筛选回退');
  const sample=tree[0];
  const badSpec=ctx.restoreDesk(new URLSearchParams({country:sample.code,model:sample.models[0].name,spec:'invalid'}));
  check(!badSpec.spec && badSpec.code===sample.code && badSpec.model===sample.models[0].name,'失效配置保留国家及车型');
  console.log('只读核验', {档案:all.length,地区:tree.length,车型:countsFor(all,r=>r.groups).length,多车型:multiple,
    含配置:all.filter(r=>r.groups.some(m=>r.specs[m].length)).length,区域车型组合含全区:combinations,
    配置组合含全区:specTests,链接往返:linkTests,待办:all.filter(r=>insightMatch(r,'pending')).length});
  if(failures.size){
    for(const [msg,n] of failures)console.error('失败',msg,n);
    process.exitCode=1;
  } else console.log('工作台分类、统计和链接恢复通过');
}
test().catch(e=>{
  // 错误中可能有接口正文，仅输出错误类别和脚本行号。
  const at=(e.stack||'').match(/(?:desk\.js|markets\.js|insights\.js|test-desk\.cjs):\d+:\d+/);
  console.error('无法完成核验，请确认本机 CRM 和界面脚本已就绪。',e.name,at?.[0]||'');
  process.exitCode=1;
});
