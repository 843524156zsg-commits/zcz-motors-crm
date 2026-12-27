/* 号码归属与车型索引。只从传入的档案计算，不改动原始车型或跟进状态。 */
(() => {
  'use strict';
  const country = new Map(Object.entries({
    992:'塔吉克斯坦', 976:'蒙古国', 93:'阿富汗', 7:'俄罗斯或哈萨克斯坦（待核）',
    966:'沙特阿拉伯', 971:'阿联酋', 92:'巴基斯坦', 86:'中国', 64:'新西兰',
    998:'乌兹别克斯坦', 996:'吉尔吉斯斯坦', 993:'土库曼斯坦', 994:'阿塞拜疆',
    995:'格鲁吉亚', 374:'亚美尼亚', 98:'伊朗', 90:'土耳其', 964:'伊拉克',
    965:'科威特', 974:'卡塔尔', 973:'巴林', 968:'阿曼', 962:'约旦',
    81:'日本', 82:'韩国', 91:'印度', 880:'孟加拉国', 977:'尼泊尔', 95:'缅甸',
    84:'越南', 66:'泰国', 60:'马来西亚', 65:'新加坡', 62:'印度尼西亚', 63:'菲律宾',
    61:'澳大利亚', 852:'中国香港', 853:'中国澳门', 886:'中国台湾', 1:'北美等（待核）',
    44:'英国', 49:'德国', 33:'法国', 34:'西班牙', 39:'意大利', 380:'乌克兰', 375:'白俄罗斯',
    20:'埃及', 27:'南非', 234:'尼日利亚', 254:'肯尼亚', 255:'坦桑尼亚', 233:'加纳'
  }));
  const codeOf = code => String(code ?? '').trim().replace(/^(?:\+|00)/,'');
  function countryName(code) {
    const n = codeOf(code);
    return country.get(n) || (/^\d+$/.test(n) ? '+' + n + '（待核）' : '国家待核');
  }

  const unknown = '车型待核';
  const names = new Map(Object.entries({
    '原文待同步':unknown, '车型未明':unknown, '未确认车型':unknown, '待核':unknown,
    '询盘性质待核':unknown, '身份待核':unknown, '核对同尾号':unknown, '限时消息':unknown,
    '五菱或中兴':unknown, '五菱或中兴待核':unknown, '系统通知':'非购车信息',
    '暂停':'暂无购车需求', '已找到车':'暂无购车需求', '暂不购车':'暂无购车需求',
    '中国找车':'找车 · 车型未定', '中国车源':'找车 · 车型未定',
    '按预算找车':'找车 · 车型未定', '预算内找车':'找车 · 车型未定',
    '蒙古按订单进口合作':'进口合作', '经济型四驱':'经济型四驱车', '全新纯电家用':'纯电家用车',
    '六座':'六座车', '油电混动':'油电混动车', '17 人出行':'17 人用车',
    '载货车 · 2 吨需求':'2 吨货车', '农用拖拉机 1 台':'农用拖拉机',
    '中兴四驱皮卡':'中兴皮卡（待核）', '中兴皮卡配件':'中兴皮卡配件',
    'Starex 换纯电':'Starex 换纯电', 'Bajaj 待核':'Bajaj（待核）', 'Labo类小货车':'Labo 类微卡'
  }));
  // 只归并已知车系。新增的自由文本如“五菱缤果”保留为独立项。
  const aliases = [
    [/扬光|yang[ -]*guang|(?:五菱|wu[ -]?ling)(?=$|\s*(?:440|14|十四|[69六九]座?|询盘|·|纯电|EV\b))/i,'五菱扬光'],
    [/(?:五菱|wuling)\s*(?:宏光)?\s*(?:mini|мини)/i,'五菱 MINI'],
    [/福顺|fu[- ]*shun|(?:江铃|jmc)(?=$|\s*(?:\d|两台|比较))/i,'江铃福顺'],
    // 只写品牌和驱动方式的询盘保留为中兴四驱，不能据此指定 1986 或 1949。
    [/^(?:中兴|zx[ -]*auto)[ -]*(?:4\s*[x×*]\s*4|4wd|四驱)$/i,'中兴 4×4'],
    [/豪沃|howo/i,'豪沃 HOWO'],
    [/(?:中兴|zx[ -]*(?:auto)?)[ -]*1986|^1986(?:$|\s|柴油|汽油|四驱)/i,'中兴 1986'],
    [/(?:中兴|zx[ -]*(?:auto)?)[ -]*1949|^1949(?:$|\s|柴油|汽油|四驱)/i,'中兴 1949'],
    [/(?:坦克|tank)[ -]*400(?:\b|hi4)/i,'坦克 400'],
    [/(?:极氪|zeekr)[ -]*9[ -]?x(?:\b|ultra)/i,'极氪 9X'],
    [/瑞驰\s*r5\b/i,'瑞驰 R5'],
    [/actros|阿克托斯/i,'奔驰 Actros'],
    [/陆巡\s*200|兰德酷路泽\s*200|land\s*cruiser\s*200|\blc\s*200\b/i,'丰田陆巡 200'],
    [/rav[ -]?4\b|荣放/i,'丰田 RAV4'],
    [/海狮\s*06|sea\s*lion\s*06/i,'比亚迪海狮 06'],
    [/(?:雷克萨斯|lexus)?\s*rx[ -]*450h\b/i,'雷克萨斯 RX 450h'],
    [/(?:hi[ -]?ace|丰田海狮).*?(?:4\s*[x×*]\s*4|四驱)|四驱.*?(?:hi[ -]?ace|丰田海狮)/i,'丰田 Hiace 4×4'],
    [/帕杰罗|pajero/i,'帕杰罗'],
    [/(?:凯美瑞|camry).*(?:混动|hybrid)|(?:混动|hybrid).*(?:凯美瑞|camry)/i,'丰田凯美瑞混动'],
    [/hilux|海拉克斯/i,'丰田 Hilux'],
    [/navara|纳瓦拉/i,'日产 Navara'],
    [/bronco|烈马/i,'福特烈马'],
    [/森林人|forester/i,'斯巴鲁森林人'],
    [/korando\s*sports/i,'双龙 Korando Sports'],
    [/(?:江淮|jac)\s*t9\b/i,'江淮 T9']
  ];

  const normalize = s => String(s ?? '').normalize('NFKC').trim().replace(/\s+/g,' ');
  function splitModels(text) {
    // 保留座位组合以及 4x4、17+1，不能当成车型分隔符。
    return text.replace(/(\d{1,2}(?:\s*\/\s*\d{1,2})+)\s*座/g, m => m.replace(/\//g,'、'))
      .split(/\/|(?:或|与|和|及|、|,|;|\+|&|,?\s*另询)(?=\s*(?:不要|不考虑|五菱|wuling|江铃|JMC|中兴|ZX|极氪|zeekr|坦克|tank|福顺|1986|1949|Navara|Hilux|RAV4|雷克萨斯|lexus|丰田|瑞驰|豪沃|howo|海狮|sea lion|日产|福特|比亚迪))/i)
      .map(s => s.trim()).filter(Boolean);
  }
  const unverified = /广告|仅推荐|已介绍|备选|待定$|未确认车型|未明确车型|车型未确认|车型未指定|未提供车型|暂无车型|暂未确定车型|未选定车型|无明确车型|车型未(?:定|明)|车型待核|车型不明|未知车型|未选车型|未指定|尚未确定|^未确认$|^不明$|^未知$|^无$|^[-—?]+$|^\+\d+ 市场及身份待核$/;
  const negative = /不要|不需要|不想要|不考虑|不感兴趣|不接受|不合适|已拒绝|不买|排除|拒绝|并非|不是/;
  const manualModel = r => !!(r.edits?.[0]?.manualModel || r.manualModel);
  function modelParts(r) {
    const raw = normalize(r.model);
    const single = name => new Map([[name,[]]]);
    if (!raw) return single(unknown);
    let current = raw;
    const earlier = [];
    const need = normalize(r.need);
    if (!manualModel(r)) {
      if (/^(?:非销售|非购车|误联|系统通知)$/.test(r.kind)) return single('非购车信息');
      if (/^(?:拒绝|已拒绝|暂不购车|已找到车)$/.test(r.kind) || /预算不够,拒绝|明确两个都不要/.test(need)) return single('暂无购车需求');
      if (/广告内容无法加载,无法核实原文|广告[与和]预填.*不一致/.test(need)) return single(unknown);
      // 限定在已有明确询盘的摘要格式。禁止全局扫描历史报价、车型建议和同尾号提醒。
      if (raw === '塔语五菱' && /改问\s*Wuling\s*мини/i.test(need)) current = /原问扬光六座/.test(need) ? '五菱 MINI / 五菱扬光六座' : '五菱 MINI';
      if (raw === '9 人用车,已介绍五菱 440 EV' && /福顺、五菱/.test(need)) current = '五菱扬光 / 江铃福顺';
      if (raw === '中兴 1986 备选' && /原问\s*Hilux|首询汽油Hilux/i.test(need + r.history)) current = /首询汽油Hilux/i.test(need) ? '汽油Hilux' : 'Hilux';
      if (raw === '蒙古按订单进口合作' && /已收到.*RAV4.*雷克萨斯RX.*研究/i.test(need) && /RX\s*450h/i.test(r.history)) current = '丰田 RAV4 / 雷克萨斯 RX 450h';
      if (raw === '17 人出行' && /问五菱/.test(r.history)) earlier.push('五菱扬光');
      if (raw === '汽油微巴(原五菱)' && /纯电不匹配/.test(need)) current = '汽油微巴';
    }
    if (names.has(current) && !earlier.length) return new Map([[names.get(current),[current]]]);
    current = current.replace(/\(原(?:询|问|车型)?\s*([^()]+)\)/g, (_, old) => {
      earlier.push(old);
      return '';
    });
    const groups = new Map();
    const append = (group, part) => {
      if (!groups.has(group)) groups.set(group,[]);
      groups.get(group).push(part);
    };
    const add = part => {
      if (!part || unverified.test(part) || negative.test(part)) return;
      if (part === '中兴两款皮卡') {
        append('中兴 1986',part);
        append('中兴 1949',part);
        return;
      }
      const group = names.get(part) || aliases.find(([test]) => test.test(part))?.[1] || part.replace(/\bzx[ -]*auto(?![a-z])[ -]*/i,'中兴 ').trim();
      if (!manualModel(r)) {
        // 仅剔除直接指向该车的否定说法，拒绝面谈等不代表拒绝购车。
        const rejected = need.matchAll(/(?:不要|不考虑|不想买|不接受|不需要|不买|排除)\s*([^,。;!?\s]{1,20})/g);
        for (const [,target] of rejected) {
          if (aliases.some(([test,name]) => name===group && test.test(target))) return;
        }
      }
      if (group !== unknown) append(group,part);
    };
    for (const part of splitModels(current)) {
      const chain = part.split(/\s*(?:转(?:向|问|询)?|改问|改询|改要|只要)\s*(?=江铃|福顺|五菱|中兴|瑞驰|载货车|极氪|坦克|RAV4|丰田|雷克萨斯|Hilux|Navara)/i);
      add(chain.pop());
      earlier.push(...chain.reverse());
    }
    for (const old of earlier) splitModels(old).forEach(add);
    return groups.size ? groups : single(unknown);
  }
  function modelGroups(r) { return [...modelParts(r).keys()]; }

  const chineseSeats = {三:3,四:4,五:5,六:6,七:7,八:8,九:9,十:10,十一:11,十二:12,十三:13,十四:14,十五:15,十六:16,十七:17,十八:18,十九:19,二十:20};
  function marketVariants(r, group) {
    const parts = modelParts(r);
    if (!parts.has(group) || [unknown,'非购车信息','暂无购车需求'].includes(group)) return [];
    const variants = new Set();
    function read(text) {
      if (negative.test(text) || /广告|不确定|待核|待确认|示例|未确认|不匹配|未选/.test(text)) return;
      const seats = text.replace(/[一二三四五六七八九十]{1,2}(?=\s*座)/g,m=>chineseSeats[m] || m);
      for (const m of seats.matchAll(/(?:^|[^\d.])(\d{1,2}(?:\s*(?:、|或|\/|和|及)\s*\d{1,2})*)\s*座/g))
        for (const n of m[1].match(/\d+/g)) if (+n >= 2 && +n <= 55) variants.add(+n+'座');
      if (/(?:^|\D)17\s*\+\s*1(?!\d)/.test(text)) variants.add('18座');
      if (/柴油|diesel/i.test(text)) variants.add('柴油');
      if (/汽油|petrol|gasoline/i.test(text)) variants.add('汽油');
      if (/混动|油电混合|插混|hybrid|Hi4[ -]?T|PHEV|RX\s*450h/i.test(text)) variants.add('混动');
      if (/纯电|(?:^|[^A-Z])B?EV\b|E[- ](?:福顺|Fu[ -]?shun)/i.test(text)) variants.add('纯电');
      if (/四驱|4\s*[x×*]\s*4|\b(?:AWD|4WD)\b|Hi4[ -]?T/i.test(text)) variants.add('四驱');
    }
    for (const part of parts.get(group)) {
      read(part);
      if (group==='五菱扬光' && /^五菱\s*14$/.test(part)) variants.add('14座');
      if (group==='江铃福顺' && /^江铃\s*16$/.test(part)) variants.add('16座');
    }
    // 仅采纳明确由客户提出的需求，排除销售方问句、历史报价和广告参数。
    if (!manualModel(r)) {
      const need = normalize(r.need);
      const primary = parts.keys().next().value;
      const shared = group==='丰田 Hilux' || group==='日产 Navara';
      if (shared && /^Hilux或Navara,左舵柴油四驱/i.test(need)) read('柴油四驱');
      if (group===primary && (parts.size===1 || /\(原/.test(normalize(r.model)))) {
        const first = need.split(/[,。;!?]/)[0];
        if (!/已答|已发|回复|报价|已报|询是否|问是否|询要|问要|愿否|愿意|我方|建议|提议|参考|还是|要不要|是否愿|已读|转问|问偏好|能否接受|说明|核实|送达/.test(first)
            && /^(?:要|想看|首批要|找近年|要求看|一台|农场自用|汽油涡轮|中兴\s*19|问五菱|\d{4}年起陆巡)|(?:客户|新客)(?:急要|想看|询|明确要|明确选|需要|想要|指定|要求|要|选定)|已转向福顺|依要求发五菱/.test(first)
            && !aliases.some(([test,name]) => name!==group && test.test(first))) read(first);
        if (/^自称车行,主要看价格,偏好福顺18座/.test(need) && group==='江铃福顺') read('18座');
      }
    }
    return [...variants].sort((a,b)=> (parseInt(a)||100)-(parseInt(b)||100));
  }

  function marketTree(rows) {
    const markets = new Map();
    for (const row of rows) {
      const code = codeOf(row.code || row.key?.split('-')[0]);
      if (!markets.has(code)) markets.set(code, {clients:new Set(), models:new Map()});
      const {clients, models} = markets.get(code);
      // 完整代号包含国家码及同尾号后缀。不同车型可重复列出客户，每款车内只计一次。
      const id = row.key || row.tail || row;
      clients.add(id);
      for (const name of modelGroups(row)) {
        if (!models.has(name)) models.set(name, new Set());
        models.get(name).add(id);
      }
    }
    const descending = (a,b) => b.count - a.count || a.name.localeCompare(b.name,'zh-CN');
    return Array.from(markets, ([code, market]) => ({
      code, name:countryName(code), count:market.clients.size,
      models:Array.from(market.models, ([name, ids]) => ({name,count:ids.size})).sort(descending)
    })).sort(descending);
  }

  Object.assign(globalThis, {countryName, modelGroups, marketTree, marketVariants});
})();
