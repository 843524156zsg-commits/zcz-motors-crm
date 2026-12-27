/* Business analysis and list drill-down share the same predicates. */
(() => {
  'use strict';

  const queue = ['reply', 'supply', 'progress'];
  const markets = ['塔吉克', '蒙古', '阿富汗'];
  const market = r => markets.includes(r.market) ? r.market : '其他号码';
  const owner = r => r.owner || '待分配';
  const stage = r => String(r.dealStage || '').trim();
  const pending = r => queue.includes(r.category);
  const active = r => pending(r) || r.category === 'waiting';
  const due = (r, date) => !['stop','done'].includes(r.category) &&
    /^\d{4}-\d{2}-\d{2}$/.test(r.due) && r.due <= date;
  const hasTag = (r, ...names) => String(r.tags || '').split(/[,，、]/).some(t => names.includes(t.trim()));

  // Match explicit signals only. Never infer a sale from follow-up status, amount or priority.
  const signals = [
    ['trade','车行或渠道合作',r => r.kind === '车行采购' || r.stage === '车行看价' ||
      /自称车行|金融机构合作|有下家/.test(r.need) || hasTag(r,'车行','经销商','渠道合作','金融机构')],
    ['batch','多台询购',r => /^(?:[2-9]|[1-9]\d+|[两二三四五六七八九十]+)\s*(台|辆)?$/.test(r.qty) ||
      /批量询盘|(?:两|五)台/.test(r.stage) || /两台|两辆|[2-9]\s*辆/.test(r.model) ||
      hasTag(r,'批量','批量采购','多台','多台采购')],
    ['conditional','有条件购买',r => /喜欢就买|运来就买|合适就买|满意就买/.test(r.need) ||
      hasTag(r,'有条件购买','条件性订单','条件性购买')],
    ['budget','已给预算',r => /\d/.test(r.budget || '') || ['已确认预算','已说明预算','确认预算'].includes(r.stage) ||
      (r.kind === '找车' && /\d\s*万蒙图|\d\s*美元含运至扎门乌德/.test(r.need))],
    ['finance','付款或分期',r => /付款|贷款|分期/.test(r.kind) || /问贷款|问办公室、付款|首批要.{1,12}货到付款/.test(r.need) ||
      hasTag(r,'贷款','分期','付款方式','货到付款')],
    ['pickup','询交期或提车',r => ['核交期','两车供期'].includes(r.kind) || /询提车/.test(r.stage) ||
      hasTag(r,'询交期','急提车','提车时间')],
    ['source','找车需求',r => ['找车','催找车','按配置找车','找车及图价'].includes(r.kind) || stage(r)==='找车核价' ||
      hasTag(r,'找车','指定找车')]
  ];
  const models = [
    ['wuling','五菱',/五菱|扬光|wuling/i], ['howo','豪沃 HOWO',/豪沃|howo/i],
    ['jmc','江铃 / 福顺',/江铃|福顺|fushun|jmc/i], ['zx','中兴 ZX AUTO',/中兴|zx\s*auto/i],
    ['tank','坦克 400',/(坦克|tank)\s*400/i], ['zeekr','极氪 9X',/(极氪|zeekr)\s*9x/i]
  ];
  const modelName = r => String(r.model || '').replace(/[（(]原[^）)]*[）)]|五菱广告|^五菱转/g, '');
  const signalEligible = r => !['stop','done'].includes(r.category) &&
    !['已成交','成交','已流失','流失','已关闭'].includes(stage(r));
  const filters = {
    all: () => true,
    pending, active,
    high: r => pending(r) && r.priority === 'A',
    waiting: r => r.category === 'waiting',
    review: r => r.category === 'waiting' && !!r.review,
    due, reply: r => r.category === 'reply', supply: r => r.category === 'supply',
    progress: r => r.category === 'progress',
    signal: r => signalEligible(r) && signals.some(([, , test]) => test(r)),
    untagged: r => !stage(r)
  };
  // A key encodes both the column and the group. No cached record IDs or global search state.
  function match(r, key, date) {
    const [metric, group, ...tail] = String(key).split('|');
    if (!Object.prototype.hasOwnProperty.call(filters, metric) || !filters[metric](r, date)) return false;
    const value = tail.join('|');
    switch (group) {
      case undefined: return true;
      case 'market': return market(r) === value;
      case 'owner': return owner(r) === value;
      case 'category': return r.category === value;
      case 'stage': return stage(r) === value;
      case 'signal': return signalEligible(r) && signals.some(([id, , test]) => id === value && test(r));
      case 'model': return active(r) && models.some(([id, , re]) => id === value && (r.groups || modelGroups(r)).some(g=>re.test(g)));
      default: return false;
    }
  }
  globalThis.insightMatch = (r, key) => match(r, key, String(key).startsWith('due') ? today() : '');

  const icons = {
    people:'M15 21v-2a4 4 0 0 0-4-4H7a4 4 0 0 0-4 4v2M13 7a4 4 0 1 1-8 0 4 4 0 0 1 8 0Zm8 14v-2a4 4 0 0 0-3-3.87M16 3.13a4 4 0 0 1 0 7.75',
    tasks:'M9 5h6v4H9zM9 7H6a1 1 0 0 0-1 1v12a1 1 0 0 0 1 1h12a1 1 0 0 0 1-1V8a1 1 0 0 0-1-1h-3M9 14l2 2 4-4',
    flag:'M5 21V4c5-4 9 4 15 0v11c-6 4-10-4-15 0',
    clock:'M21 12a9 9 0 1 1-18 0 9 9 0 1 1 18 0ZM12 7v5l3 2',
    arrow:'m9 6 6 6-6 6'
  };
  const icon = name => `<svg aria-hidden="true" width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="${icons[name]}"/></svg>`;
  const bar = (value, max, tone = 'green') => `<span class="ins-track" aria-hidden="true"><i class="ins-${tone}" style="width:${100 * value / (max || 1)}%"></i></span>`;
  const panel = (title, aside, body, foot = '', extra = '') => `
    <section class="ins-panel ${extra}">
      <div class="ins-head"><h3>${title}</h3>${aside}</div>
      ${body}${foot ? `<p class="ins-note">${foot}</p>` : ''}
    </section>`;
  const head = (...items) => `<div class="ins-row ins-labels">${items.map(item => `<span>${item}</span>`).join('')}</div>`;
  const empty = text => `<div class="ins-empty">${text}</div>`;

  globalThis.insightHTML = (rows, D = {}) => {
    if (!rows.length) return `<div class="ins-root"><div class="ins-panel">${empty('当前筛选下没有档案，请调整筛选条件。')}</div></div>`;
    const date = today();
    const counts = new Map();
    const count = key => {
      if (!counts.has(key)) counts.set(key, rows.filter(r => match(r, key, date)).length);
      return counts.get(key);
    };
    const button = (key, title, content, cls = '') => {
      const total = count(key);
      const hint = E(`${title} · ${total} 条档案`);
      return `<button type="button" class="ins-btn ${cls}" data-ins="${E(key)}" data-title="${E(title)}" title="${hint}" aria-label="${hint}"${total ? '' : ' disabled'}>${content}</button>`;
    };
    const number = (key, title) => button(key, title, count(key), 'ins-num');
    const badge = (key, title) => button(key, title, `${title} ${count(key)}${icon('arrow')}`, 'ins-badge');
    const summary = (key, title, subtitle, glyph) => button(key, title, `
      <span class="ins-klabel">${title}</span><span class="ins-icon ins-${glyph}">${icon(glyph)}</span>
      <strong>${count(key)}</strong><span class="ins-sub">${subtitle}</span>`, 'ins-kpi');
    const cards = `<div class="ins-cards">
      ${summary('all', '客户档案', '含待核、暂停及停联', 'people')}
      ${summary('pending', '我方待办', `待答 ${count('reply')} · 待补 ${count('supply')} · 推进 ${count('progress')}`, 'tasks')}
      ${summary('high', 'A 级待办', '我方待办中优先处理', 'flag')}
      ${summary('waiting', '等客户回复', `其中 ${count('review')} 条可复核`, 'clock')}
    </div>`;

    const marketNames = [...markets, '其他号码'].filter(m => count('all|market|' + m));
    const maxTasks = Math.max(...marketNames.map(m => count('pending|market|' + m)));
    const marketRows = marketNames.map(m => {
      const suffix = '|market|' + m;
      const bars = queue.map(q => `<i class="ins-${q}" style="width:${100 * count(q + suffix) / (maxTasks || 1)}%"></i>`).join('');
      const tasks = button('pending' + suffix, m + ' · 我方待办',
        `<span class="ins-track" aria-hidden="true">${bars}</span><b>${count('pending' + suffix)}</b>`, 'ins-meter');
      return `<div class="ins-row">${button('all' + suffix, m + ' · 全部档案', m, 'ins-name')}
        ${number('all' + suffix, m + ' · 全部档案')}${tasks}
        ${queue.map(q => number(q + suffix, m + ' · ' + (D.labels?.[q] || q))).join('')}</div>`;
    }).join('');
    const statuses = [['review','复联待核'],['all|category|hold','待核或暂停'],['all|category|manual','人工接手'],['all|category|stop','停止跟进']];
    if (count('all|category|done')) statuses.push(['all|category|done','跟进完成']);
    const breakdown = `<div class="ins-status">${statuses.map(([key, name]) =>
      button(key, name, `${name} <b>${count(key)}</b>`)).join('')}</div>`;
    const marketPanel = panel('市场进度', '<span>点数字查看明细</span>',
      head('市场','档案','待办','<i class="ins-reply"></i>待答','<i class="ins-supply"></i>待补','<i class="ins-progress"></i>推进') + marketRows + breakdown,
      '按号码归属分组。待答、待补和可并行推进三项合计为我方待办。', 'ins-market');

    const staff = [...new Set(rows.map(owner))].sort((a,b) => count('pending|owner|' + b) - count('pending|owner|' + a));
    const top = count('pending|owner|' + staff[0]);
    const staffRows = staff.map(name => {
      const suffix = '|owner|' + name;
      const n = count('pending' + suffix);
      return `<div class="ins-row">${button('all' + suffix, name + ' · 全部档案', E(name), 'ins-name')}
        ${button('pending' + suffix, name + ' · 我方待办', bar(n, top) + `<b>${n}</b>`, 'ins-meter')}
        ${number('high' + suffix, name + ' · A 级待办')}${number('due' + suffix, name + ' · 到期复查')}</div>`;
    }).join('');
    const teamPanel = panel('待办分工', badge('due','到期复查'),
      head('负责人','我方待办','A 级','到期复查') + staffRows,
      '复查按奥克兰日期统计今天及逾期的未结档案，可与待办重叠。','ins-team');

    const modelList = models.map(([id, label]) => ({id, label, n:count('all|model|' + id)}))
      .filter(item => item.n).sort((a,b) => b.n - a.n);
    const modelRows = modelList.map(({id,label,n}) => {
      const suffix = '|model|' + id;
      return `<div class="ins-row">${button('all' + suffix, label + ' · 在跟档案',
        `<span>${label}</span>${bar(n, modelList[0].n,'blue')}<b>${n}</b>`, 'ins-model')}
        ${number('pending' + suffix, label + ' · 我方待办')}</div>`;
    }).join('');
    const modelPanel = panel('重点车型关注度', badge('active','在跟档案'),
      modelRows ? head('品牌 / 车系','在跟','待办') + modelRows : empty('当前在跟档案未提及这六个品牌或车系。'),
      '在跟包括我方待办和等客户。按车型栏归类，比较多款车时可重复计入。','ins-models');

    const signalRows = signals.map(([id,label]) => {
      const suffix = '|signal|' + id;
      return `<div class="ins-row">${button('all' + suffix, label, label, 'ins-name')}
        ${number('all' + suffix, label)}${number('pending' + suffix, label + ' · 我方待办')}
        ${number('high' + suffix, label + ' · A 级待办')}</div>`;
    }).join('');
    const signalPanel = panel('采购意向', badge('signal','意向档案'),
      head('需求线索','档案','待办','A 级') + signalRows,
      '从标签、需求和台账提取，可能重叠或遗漏。含人工及待核记录，须核对原话，不代表订单。','ins-signals');

    const stages = [...new Set(rows.map(stage).filter(Boolean))];
    const deals = stages.map(name => {
      const key = 'all|stage|' + name;
      const values = rows.filter(r => stage(r) === name && /^\d+(\.\d+)?$/.test(String(r.value ?? '').trim()))
        .map(r => Number(r.value)).filter(Number.isFinite);
      const total = values.reduce((a,v) => a + v, 0).toLocaleString('en-US',{maximumFractionDigits:2});
      return button(key, '交易阶段 · ' + name,
        `<span>${E(name)}</span><b>${count(key)}</b><small>${values.length ? `${values.length} 条已填金额 · USD ${total}` : '尚未填写金额'}</small>`, 'ins-deal');
    }).join('');
    const dealPanel = panel('交易阶段', badge('untagged','未填阶段'),
      deals ? `<div class="ins-deals">${deals}</div>` : '',
      (deals ? '按手填阶段分组，金额只合计该组已填写的部分。' : '暂未录入交易阶段。') + '跟进已完成不代表成交。','ins-stages');
    return `<div class="ins-root">${cards}<div class="ins-grid">${marketPanel}${teamPanel}${modelPanel}${signalPanel}</div>${dealPanel}</div>`;
  };
})();
