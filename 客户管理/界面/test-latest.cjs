// 仅加载前端源码与模拟资料，不访问数据库或网络。
const {readFileSync}=require('node:fs'),{join}=require('node:path')
const assert=require('node:assert/strict'),vm=require('node:vm')
const context=vm.createContext({OFFLINE:null,URLSearchParams,location:{pathname:'/'},
 addEventListener(){},document:{querySelector(){return {addEventListener(){}}},addEventListener(){}}})
const scripts=['markets','insights','whatsapp','desk','assistant','latest','app']
 .map(name=>readFileSync(join(__dirname,name+'.js'),'utf8')).join('\n')
const run=s=>vm.runInContext(s,context)
run(scripts.slice(0,scripts.indexOf("$('#mag').innerHTML")))
const at='2026-12-25T09:31'
const message={side:'in',original:'<test>',zh:'价格？',at,kind:'对照译文'}
const line=(at,patch)=>({...message,at,...patch})
const row={key:'976-1234B',tail:'1234B',model:'测试',code:'976',category:'reply',lastCheck:'reply',lastAt:at,lastSide:'in',
 dialog:[message,line('2026-12-24T20:30:00Z',{side:'out',state:'已发送'}),line('2026-12-25T09:32',{original:'仅原话',kind:'原文与摘要',zh:'内部摘要'}),
 line('2026-12-25T09:36',{kind:'回执核查',side:'note'}),line('2026-12-25T09:40',{kind:'沟通摘要'}),
 line('2026-12-25T09:35',{side:'out',state:'待处理'}),line('2026-12-25T09:34',{side:'out',state:'草稿'}),
 line('2026-12-25T09:42',{side:'out',kind:'自动问候译文'}),line('2026-12-25'),line('2026-02-30T10:12')]}
context.row=row
run('D={};all=[row];const data=latestData(all)')
assert.equal(run('data.length'),3)
assert.equal(run('data.map(x=>x.at).join(",")'),'2026-12-25T09:32,2026-12-25T09:31,2026-12-25T09:30:00')
assert.match(run('latestRow(data[0],0)'),/中文待补/)
assert.doesNotMatch(run('latestRow(data[0],0)'),/内部摘要/)
assert.match(run('latestRow(data[1],1)'),/1234B.*|&lt;test&gt;/)
assert.doesNotMatch(run('latestRow(data[1],1)'),/<test>/)
assert.equal(run('latestEvidence(row)[1]'),'待回')
assert.equal(run("latestEvidence({...row,replyAccess:'blocked'})[1]"),'受保护')
assert.equal(run("pendingLatest(latestData([{...row,dialog:[row.dialog[0],{...row.dialog[0],at:row.lastAt+':30',zh:'追加'}]}])).length"),1)
assert.equal(run("pendingLatest(latestData([{...row,dialog:[row.dialog[0],{...row.dialog[0],at:row.lastAt+':30',zh:'追加'}]}]))[0].m.zh"),'追加')
assert.equal(run("latestEvidence({...row,category:'manual'})[1]"),'人工接手')
assert.equal(run("latestEvidence({...row,lastSide:'out',lastCheck:'out',pendingReceipt:true})[1]"),'我方已发 · 送达待核')
assert.equal(run("latestEvidence({...row,lastSide:'out',lastCheck:'out'})[1]"),'我方已回')
assert.equal(run("latestEvidence({...row,category:'stop'})[1]"),'停止跟进')
assert.equal(run("latestEvidence({...row,category:'hold'})[1]"),'待核或暂停')
assert.equal(run("D.syncState={unmatchedKeys:[row.key]};latestEvidence(row)[1]"),'归档待核')
assert.equal(run("S=restoreDesk(new URLSearchParams('view=latest&messages=both'));deskUrl()"),'/?view=latest&messages=both')
console.log('消息排序、时间精度、翻译与摘要隔离、待回与保护、链接恢复检查通过')
