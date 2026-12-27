import {test} from 'node:test'
import assert from 'node:assert/strict'
import {observe,identity} from './实时桥.mjs'
test('continuous operation, new message in flight, idle, network retry and access revoked',async()=>{
 let serial=1,n=0,stamps=[],marks=[],dur=0
 await observe({current:()=>n<110,signature:()=>serial,
   sync:async changes=>{marks.push(changes);n++
     if(n===2)serial++
     if(n===5)throw Error('offline')
     if(n===107)throw Error('站点未确认 HTTP 403')
     return changes?{ok:true,unchanged:true}:{ok:true,count:n}},
   sleep:async ms=>{dur+=ms},progress:(r,ok)=>stamps.push([r.count,ok])})
 assert.equal(n,107);assert.ok(dur>355000)
 assert.deepEqual(marks.slice(0,7),[false,true,false,true,true,false,true])
 assert.deepEqual(stamps.slice(3,6),[[3,true],[3,false],[6,true]])
 assert.deepEqual(stamps.at(-1),[6,false])
})
test('membership bound independently of order, stale changes must trigger reauth',()=>{
 const a={members:['a','b'],owner:'c'}
 assert.equal(identity(a),identity({...a,members:['b','a']}))
 assert.notEqual(identity(a),identity({...a,members:['b','d']}))
})
test('access removed during transfer does not update acknowledgement',async()=>{
 let access=true
 await observe({current:()=>access,signature:()=>1,sync:async()=>{access=false;return {ok:true}},progress:()=>assert.fail('stale receipt')})
})
import {changed,reduceApi} from './接口状态.mjs'
test('signature timing cannot include text, keys or identifiers',()=>{
 const raw={configured:true,active:true,connected:true,route:true,checkAt:1000,testAt:922,testMs:2411,lastAt:961,secret:'x',text:'private'}
 const clean=reduceApi(raw,1000)
 assert.deepEqual(clean,{checkedAt:1000,testAt:922,testMs:2411,lastEventAt:961})
 for(const p of [{active:false},{testMs:-4},{lastAt:1001},{error:'down'},{checkAt:933},{testAt:'123'}])assert.equal(reduceApi({...raw,...p},1000),null)
 assert.equal(reduceApi({...raw,testAt:0,testMs:-1},1000).testAt,0)
 assert.equal(changed(clean,{...clean,checkedAt:1020}),false)
 assert.equal(changed(clean,{...clean,testAt:933}),true)
 assert.equal(changed(clean,null),true)
 assert.equal(changed(clean,{...clean,checkedAt:1039}),true)
})
import {timings} from './实时桥.mjs'
test('actual test event can post before the subsequent health check, no reset on repeat',()=>{
 const api={checkedAt:1798364839,lastEventAt:1798363228,testAt:1798364860,testMs:3419}
 const raw={configured:true,active:true,connected:true,route:true,checkAt:api.checkedAt,lastAt:api.lastEventAt,testAt:api.testAt,testMs:api.testMs}
 assert.deepEqual(reduceApi(raw,1798364862),api)
 assert.equal(reduceApi({...raw,testMs:-1},1798364862).testMs,-1)
 assert.equal(changed(api,{...api,checkedAt:api.checkedAt+25}),true)
 const first=timings({api,published:'2026-12-27T09:47:50.241Z'})
 assert.equal(first.testAt.ack,1798364870241)
 assert.deepEqual(timings({api,published:'2026-12-27T09:48:50.241Z'},first),first)
 assert.deepEqual(timings({},first),first)
 assert.equal(timings({api:{...api,testAt:1798364890},published:'2026-12-27T09:48:50.241Z'},first).testAt.ack,1798364930241)
})
test('quota and failed authentication never repeatedly call the private service',async()=>{
 for(const code of [401,403,429]){
  let n=0
  await observe({current:()=>n<3,signature:()=>1,sync:async()=>{n++;throw Error('HTTP '+code)},progress:(_,ok)=>assert.equal(ok,false),sleep:async()=>{}})
  assert.equal(n,1)
 }
})
test('warm startup must not manufacture elapsed time for an older event',()=>{
 assert.deepEqual(timings({api:{testAt:100},published:new Date(400000).toISOString()},{},380),{})
})

test('an interrupted history upload retries without new messages, then returns to light checks',async()=>{
 const modes=[]
 let time=0, attempts=0
 await observe({current:()=>modes.length<12, signature:()=>1,
   sync:async light=>{
    modes.push([time,light])
    if(light)return {ok:true,unchanged:true}
    attempts++
    return {ok:true,mediaPending:attempts<3?1:0}
   },sleep:async ms=>{time+=ms},progress:(_,ok)=>assert.ok(ok)})
 assert.equal(attempts,3)
 assert.deepEqual(modes.filter(x=>!x[1]).map(x=>x[0]),[0,4000,12000])
 assert.equal(modes.at(-1)[1],true)
})

test('no success on a text error flag, then recover and observe the next change',async()=>{
 let n=0,flags=[]
 await observe({current:()=>flags.length<2,signature:()=>1,sleep:async()=>{},sync:async()=>{
   n++
   return n===1?{ok:'false'}:{ok:true}
 },progress:(_,ok)=>flags.push(ok)})
 assert.deepEqual(flags,[false,true])
})
