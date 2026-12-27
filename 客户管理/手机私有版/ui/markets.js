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
    [/扬光|yang\s*guang|(?:五菱|wuling)(?=$|\s*(?:440|14|[69六九]座?|询盘|·|广告))/i,'五菱扬光'],
    [/(?:五菱|wuling)\s*(?:宏光)?\s*(?:mini|мини)/i,'五菱 MINI'],
    [/福顺|fu[- ]?shun|(?:江铃|jmc)(?=$|\s*(?:\d|两台|比较))/i,'江铃福顺'],
    // 只写品牌和驱动方式的询盘保留为中兴四驱，不能据此指定 1986 或 1949。
    [/^(?:中兴|zx[ -]*auto)[ -]*(?:4\s*[x×*]\s*4|4wd|四驱)$/i,'中兴 4×4'],
    [/豪沃|howo/i,'豪沃 HOWO'],
    [/(?:中兴|zx\s*auto)\s*1986|^1986$/i,'中兴 1986'],
    [/(?:中兴|zx\s*auto)\s*1949|^1949$/i,'中兴 1949'],
    [/(?:坦克|tank)\s*400\b/i,'坦克 400'],
    [/(?:极氪|zeekr)\s*9x\b/i,'极氪 9X'],
    [/瑞驰\s*r5\b/i,'瑞驰 R5'],
    [/actros|阿克托斯/i,'奔驰 Actros'],
    [/陆巡\s*200|兰德酷路泽\s*200|land\s*cruiser\s*200|\blc\s*200\b/i,'丰田陆巡 200'],
    [/rav[ -]?4\b|荣放/i,'丰田 RAV4'],
    [/海狮\s*06|sea\s*lion\s*06/i,'比亚迪海狮 06'],
    [/雷克萨斯\s*rx\s*450h|lexus\s*rx\s*450h/i,'雷克萨斯 RX 450h'],
    [/hilux|海拉克斯/i,'丰田 Hilux'],
    [/navara|纳瓦拉/i,'日产 Navara'],
    [/bronco|烈马/i,'福特烈马'],
    [/森林人|forester/i,'斯巴鲁森林人'],
    [/korando\s*sports/i,'双龙 Korando Sports'],
    [/(?:江淮|jac)\s*t9\b/i,'江淮 T9']
  ];

  // 斜杠可录入任意多款车。排除座位档次的“6/9/14 座”，避免产生“9 座”车型。
  function splitModels(text) {
    return text.replace(/(\d{1,2}(?:\s*\/\s*\d{1,2})+)\s*座/g, m => m.replace(/\//g,'、'))
      .split(/\/|(?:或|与|和|及|、|,|,?\s*另询)(?=\s*(?:五菱|江铃|中兴|极氪|坦克|福顺|1986|1949|Navara|Hilux|RAV4|雷克萨斯|丰田|瑞驰))/i)
      .map(s => s.trim()).filter(Boolean);
  }

  function modelGroups(r) {
    const raw = String(r.model || '').normalize('NFKC').trim().replace(/\s+/g,' ');
    if (!raw) return [unknown];
    const manual = r.edits?.[0]?.manualModel || r.manualModel;
    const evidence = String(r.need || '') + ' ' + String(r.history || '');
    let current = raw;
    const earlier = [];
    // 只补充特定摘要中明确出现的车型，不扫描聊天里的示例、提议或同尾号提示。
    if (!manual) {
      if (/^(?:豪沃|ZX AUTO 1986)\s*广告$/.test(raw) && /非销售|非购车/.test(r.kind))
        return ['非购车信息'];
      if (raw === '豪沃广告') return [unknown];
      if (raw === '塔语五菱' && /改问\s*Wuling\s*мини/i.test(evidence)) current = '五菱 MINI / 五菱扬光';
      if (/^五菱广告.*16 座/.test(raw) && /福顺.*已报/.test(evidence)) current = '江铃福顺 / 五菱扬光';
      if (raw === '9 人用车,已介绍五菱 440 EV' && /福顺、五菱/.test(evidence)) current = '五菱扬光 / 江铃福顺';
      if (raw === '中兴 1986 备选' && /原问\s*Hilux|首询汽油Hilux/i.test(evidence)) earlier.push('丰田 Hilux');
      if (raw === '蒙古按订单进口合作' && /RAV4/i.test(evidence) && /RX\s*450h/i.test(evidence))
        current = '丰田 RAV4 / 雷克萨斯 RX 450h';
      if (raw === '17 人出行' && /问五菱/.test(evidence)) earlier.push('五菱扬光');
      if (raw === '暂不购车' && /已给五菱/.test(evidence)) current = '五菱扬光';
    }
    if (names.has(current)) return [...new Set([names.get(current), ...earlier])];
    if (/^\+\d+ 市场及身份待核$/.test(current)) return [unknown];

    current = current.replace(/\(原(?:询|问|车型)?\s*([^()]+)\)/g, (_, old) => {
      earlier.push(old);
      return '';
    });
    const groups = new Set();
    const add = s => {
      if (s === '中兴两款皮卡') {
        groups.add('中兴 1986');
        groups.add('中兴 1949');
        return;
      }
      groups.add(names.get(s) || aliases.find(([test]) => test.test(s))?.[1] || s.replace(/\bzx[ -]*auto(?![a-z])[ -]*/i,'中兴 ').trim());
    };
    for (const part of splitModels(current)) {
      const chain = part.split(/\s*转(?:向|问|询)?\s*(?=江铃|福顺|五菱|中兴|瑞驰|载货车|极氪|坦克)/);
      add(chain.pop());
      earlier.push(...chain.reverse());
    }
    for (const old of earlier) splitModels(old).forEach(add);
    return groups.size ? [...groups] : [unknown];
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

  Object.assign(globalThis, {countryName, modelGroups, marketTree});
})();
