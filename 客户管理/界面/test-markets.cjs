'use strict';
const assert = require('node:assert/strict');
require('./markets.js');
const check = (model, groups, need = '') => assert.deepEqual(modelGroups({model, need}), groups);
const variants = (model, group, values, need = '', history = '') =>
  assert.deepEqual(marketVariants({model, need, history},group),values);
check('极氪9X Ultra / TANK400 Hi4-T',['极氪 9X','坦克 400']);
check('中兴 1986 与 1949',['中兴 1986','中兴 1949']);
check('ZX AUTO 4×4 与中兴 4x4',['中兴 4×4']);
check('ZX AUTO 4×4 / 中兴 1949 柴油',['中兴 4×4','中兴 1949']);
check('ZX AUTO 4×4 广告',['车型待核']);
check('ZX AUTO 4×4',['车型待核'],'不要中兴四驱');
variants('ZX AUTO 4×4','中兴 4×4',['四驱']);
variants('ZX AUTO 4×4 / 中兴 1949 柴油','中兴 1949',['柴油']);
// 检查电脑、团队工作台和只读视图的车型归组与统计。使用独立上下文，避免加载到上一端的实现。
const {readFileSync}=require('node:fs'),{join}=require('node:path'),vm=require('node:vm');
for(const base of ['.','../手机私有版/ui/workbench','../手机私有版/ui']){
 const ctx=vm.createContext({});
 for(const script of ['markets.js','insights.js'])vm.runInContext(readFileSync(join(__dirname,base,script),'utf8'),ctx);
 for(const model of ['ZX AUTO 4×4','zx-auto 4 x 4','中兴 4*4','中兴四驱','ZX AUTO 4WD','ZX AUTO 柴油','ZX AUTO']){
  const r={model,category:'reply'};
  r.groups=ctx.modelGroups(r);
  assert.equal(r.groups[0],model==='ZX AUTO'?'中兴':model==='ZX AUTO 柴油'?'中兴 柴油':'中兴 4×4');
  assert.equal(ctx.insightMatch(r,'all|model|zx'),true);
  assert.equal(ctx.insightMatch({...r,category:'stop'},'all|model|zx'),false);
  assert.equal(r.model,model);
 }
}
check('五菱及中兴 1949',['五菱扬光','中兴 1949']);
check('福顺与五菱扬光 / JMC E-Fushun',['江铃福顺','五菱扬光']);
check('五菱转江铃福顺',['江铃福顺','五菱扬光']);
check('五菱缤果',['五菱缤果']);
check('中兴 1986 备选',['丰田 Hilux'],'首询汽油Hilux');
check('五菱 440 EV / 江铃福顺',['江铃福顺'],'不要五菱，问福顺');
check('五菱 440 EV',['五菱扬光'],'不接受面谈');
check('五菱或中兴',['车型待核']);
check('车型未明',['车型待核'],'已发中兴 1949 报价');
check('ZX AUTO 1986 广告',['车型待核']);
check('豪沃广告',['车型待核']);
check('暂不购车',['暂无购车需求'],'已给五菱三档价');
variants('五菱 14 或江铃 16','五菱扬光',['14座']);
variants('五菱 14 或江铃 16','江铃福顺',['16座']);
variants('五菱 6/9/14 座','五菱扬光',['6座','9座','14座']);
variants('五菱 440EV 九座','五菱扬光',['9座','纯电']);
variants('江铃 17+1 城际','江铃福顺',['18座']);
variants('瑞驰 R5（原五菱 440 EV）','瑞驰 R5',['6座'],'要一台 2026 瑞驰 R5 非营运六座 2+2+2');
variants('五菱 440','五菱扬光',[],'已发6/9/14座报价','原先报价六座，广告十四座');
variants('极氪9X Ultra / 坦克400 Hi4-T','极氪 9X',[],'请发广告四驱六座样车');
variants('中兴 1986 柴油四驱 / 1949 汽油','中兴 1949',['汽油']);
variants('中兴 1986 柴油四驱 / 1949 汽油','中兴 1986',['柴油','四驱']);
variants('HOWO 6×4','豪沃 HOWO',[]);
const first = {key:'992-0000',code:'+992',model:'中兴两款皮卡'};
const [country] = marketTree([first,first,{...first,key:'992-0000B',model:'ZX AUTO 1986'}]);
assert.equal(country.name,'塔吉克斯坦');
assert.equal(country.count,2);
assert.deepEqual(country.models,[{name:'中兴 1986',count:2},{name:'中兴 1949',count:1}]);
console.log('车型分类与配置测试通过');
