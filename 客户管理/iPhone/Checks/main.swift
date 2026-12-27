// Offline model contract checks. Uses only synthetic records.
import Foundation

var total=0
func check(_ ok: Bool, _ message:String) {
    precondition(ok,message)
    total+=1
}
let fixture="2026-03-30T11:20:00.000Z"
let now=NZ.parse(fixture)!
check(NZ.day(now)=="2026-03-31","Auckland day across UTC midnight")
check(NZ.time(now)=="00:20","Auckland daylight time")
check(NZ.delay(fixture,now:now.addingTimeInterval(60))==nil,"60-second boundary")
check(NZ.delay(fixture,now:now.addingTimeInterval(61))?.contains("60 秒")==true,"overdue")
check(NZ.delay("?",now:now) != nil,"missing check")
check(NZ.delay(fixture,now:now.addingTimeInterval(-1000)) != nil,"future check")
check(NZ.stamp(fixture)=="2026-03-31 00:20" && NZ.stamp("?")=="待核","sync stamps use Auckland time even when sent as UTC")
check(NZ.validDay("2024-02-29") && !NZ.validDay("2026-02-29") && !NZ.validDay("2026-13-01"),"reject impossible first-inquiry dates")

let lines:[Object]=[
 ["side":"out","at":"2026-03-31T00:05","kind":"对照译文","state":"已发送","zh":"答复","original":"answer"],
 ["side":"in","at":"2026-03-31T00:01","kind":"语音听译","zh":"询问","original":"question"],
 ["side":"in","at":"2026-03-31T00:03","kind":"沟通摘要","zh":"内部记录"],
 ["side":"out","at":"2026-03-31T00:04","kind":"对照译文","state":"未发","zh":"拟稿"],
 ["side":"note","at":"2026-03-31T00:06","kind":"译文","zh":"备忘"],
 ["side":"out","at":"2026-03-31T00:07","kind":"译文","state":"发送待核","zh":"未知"]
]
let client:Object=["salesVisible":true,"key":"44-0001","code":"44","tail":"0001","phone":"+440000001","waLinked":true,"alias":"=test","model":"示例车","priority":"B","ver":2,"revision":"demo","category":"reply","due":"2026-03-31","firstInquiryStatus":"dated","firstInquiry":"2026-03-31","replyAccess":"open","dialog":lines]
func changed(_ patch:Object)throws->Client{try Client(client.merging(patch){_,new in new})}
func snap(_ rows:[Object])throws->Snapshot{
    try Snapshot(Command.encode(["handoffFilter":1,"generated":fixture,"rows":rows,"roles":["值班"],"syncState":["checked":fixture,"partial":true]]))
}
let s=try snap([client])
let tick=Int(now.timeIntervalSince1970)
let health:Object=["checkedAt":tick,"lastEventAt":tick-4,"testAt":tick-5,"testMs":830]
let isolated=try Snapshot(Command.encode(["handoffFilter":1,"generated":fixture,"rows":[],"syncState":["api":health]]),readAt:now)
check(isolated.api?.testMS==830 && isolated.api?.test==now.addingTimeInterval(-5),"isolated telemetry")
check(isolated.rows.isEmpty && isolated.numberLookup("5701")?.isEmpty==true && isolated.allowedKeys.isEmpty &&
      isolated.inbox.isEmpty && isolated.latest.isEmpty && isolated.demandCount==0,"test is never a customer")
check(s.api==nil && s.sync.text("checked")==fixture,"legacy web checks survive")
let absent=APIHealth(["checkedAt":tick,"lastEventAt":0,"testAt":0,"testMs":-1] as Object,readAt:now)
check(absent != nil && absent?.testMS==nil && absent?.test==nil && absent?.event==nil,"no test yet")
check(absent?.estimateLabel=="等待测试","no sample is not a measured duration")
let syntheticSample:Object=["checkedAt":1700364839,"lastEventAt":1700363228,"testAt":1700364860,"testMs":3456]
let sampleReadAt=Date(timeIntervalSince1970:1700364860)
func telemetrySnapshot(_ changes:Object=[:])throws->Snapshot {
    let value=syntheticSample.merging(changes){_,v in v}
    return try Snapshot(Command.encode(["handoffFilter":1,"generated":fixture,"rows":[],"syncState":["api":value]]),
                        readAt:sampleReadAt)
}
let sampled=try telemetrySnapshot()
check(sampled.api?.test==sampleReadAt && sampled.api?.testMS==3456 && sampled.api?.estimateLabel=="约 3456 毫秒",
      "synthetic signed test 21 seconds after last heartbeat, not after reading")
check(sampled.api?.checked.timeIntervalSince1970==1700364839 && sampled.api?.event?.timeIntervalSince1970==1700363228,
      "independent API timestamps retain their original meaning")
check(sampled.rows.isEmpty && sampled.allowedKeys.isEmpty && sampled.latest.isEmpty,"no test customer inserted")
let noEstimate=try telemetrySnapshot(["lastEventAt":1700364855,"testMs":-1])
check(noEstimate.api?.test==sampleReadAt && noEstimate.api?.testMS==nil &&
      noEstimate.api?.estimateLabel=="耗时未知","valid later event and unknown delay")
for field in ["testAt","lastEventAt","checkedAt"] {
    let invalidSample=try telemetrySnapshot([field:1700364861])
    check(invalidSample.api==nil && invalidSample.sync["api"]==nil,"never display a future timestamp")
}
for patch in [["testAt":true],["testMs":Double(1.5)],["testAt":tick+1],["lastEventAt":-1],
              ["testMs":-2],["testMs":86400001],["testAt":0],["checkedAt":"1"],["other":"inert"]] as [Object] {
    check(APIHealth(health.merging(patch){_,v in v},readAt:now)==nil,"invalid telemetry stays unavailable")
}
let r=s.byID["44-0001"]!
let responded=client.merging(["lastIn":"2026-03-31T00:01","lastAt":"2026-03-31T00:05","lastSide":"out","lastCheck":"out"]){_,new in new}
let unreplied=client.merging(["key":"44-0001B","tail":"0001B","lastIn":"2026-03-31T00:08","lastAt":"2026-03-31T00:08",
    "lastSide":"in","lastCheck":"reply","lastExcerpt":"消息待补"]){_,new in new}
let inbox=try snap([responded,unreplied])
check(inbox.inbox.map(\.id)==["44-0001B","44-0001"],"latest incoming by customer, preserving suffix")
check(inbox.inbox[0].needsReply && inbox.inbox[0].original.isEmpty && inbox.inbox[0].translation.isEmpty,"newer index never borrows old message")
check(inbox.inbox[1].original=="question" && inbox.inbox[1].translation=="询问" && !inbox.inbox[1].needsReply,"latest bilingual incoming after our reply")
check(inbox.latest[1].original=="answer" && inbox.latest[1].side=="out","latest exchange excludes notes and drafts")
check(inbox.inbox[0].matches(ClientSearch("0001b   示例车")) && !inbox.inbox[1].matches(ClientSearch("0001b")),"search exact suffix and model")
check(inbox.inbox[1].matches(ClientSearch("询问 QUESTION")) && !inbox.inbox[0].matches(ClientSearch("question")),"only the current message is searched in the inbox")
check(!s.demandsComplete && r.demands.isEmpty && s.demandCount==0,"legacy snapshot remains readable with a pending demand index")
let empty=try snap([changed(["demands":[Object](),"tags":"订单需求","need":"历史订单"]).raw])
check(empty.demandsComplete && empty.demandCount==0,"respect a synced empty list, never infer from local tags or text")
check(empty.priorityCount==0 && s.priorityCount==nil,"empty demand set differs from unavailable priority data")
let needs:[Object]=[
    ["kind":"order","at":"2026-03-30T13:00","text":"采购两台","via":"profile"],
    ["kind":"extra","at":"2026-03-31T09:00","text":"请拍后门照片","via":"in"],
    ["kind":"extra","at":"2026-03-31T07:00","text":"Cargo height?","via":"in"]
]
let requestA=try changed(["demands":needs,"model":"Van XL","category":"manual"]).raw
let requestB=unreplied.merging(["demands":[["kind":"order","at":"2026-03-31T08:00","text":"订一台","via":"in"]]]){_,new in new}
let requestC=try changed(["key":"44-0002","tail":"0002","lastAt":"2026-04-01T00:30",
                          "demands":[["kind":"source","at":"","text":"找一辆七座车","via":"tag"]]]).raw
let requests=try snap([requestC,requestB,requestA])
let allNeeds=DemandResults(requests.rows)
check(requests.demandsComplete && requests.demandCount==3 && allNeeds.total==3,"one customer per full key, not per demand")
check(allNeeds.counts==[.order:2,.extra:1,.source:1],"distinct customers per kind, allow overlapping categories")
check(allNeeds.items.map(\.id)==["44-0001","44-0001B","44-0002"],"latest matching evidence first, missing date last")
check(allNeeds.items[0].notes.map(\.entry.text)==["请拍后门照片","Cargo height?","采购两台"],"preserve each separate piece of evidence")
check(allNeeds.items[0].client.blocked([])?.contains("人工接手")==true,"demand does not lift a restriction")
check(allNeeds.items[2].latest.isEmpty && allNeeds.items[2].notes.first?.entry.origin=="手动标签","tag never borrows latest contact time")
check(DemandResults(requests.rows,kind:.order).items.map(\.id)==["44-0001B","44-0001"],"selected category uses its own timestamps")
check(DemandResults(requests.rows,query:" 0001b ").items.map(\.id)==["44-0001B"],"suffix letter and case")
check(DemandResults(requests.rows,query:"van xl").total==1,"case insensitive model")
let cargo=DemandResults(requests.rows,query:"CARGO")
check(cargo.counts==[.extra:1,.order:1] && cargo.items[0].notes[1].entry.text=="Cargo height?","search includes earlier requests and preserves other evidence")
check(DemandResults(requests.rows,query:"七座",kind:.order).items.isEmpty,"query and kind both apply")
let multi:[Object]=[
    ["kind":"source","at":"2026-03-31T09:00","text":"找 RAV4","via":"in"],
    ["kind":"source","at":"2026-03-31T09:01","text":"要四驱","via":"in"],
    ["kind":"extra","at":"2026-03-31T09:01","text":"要四驱","via":"in"],
    ["kind":"source","at":"2026-03-31T09:02","text":"2020年","via":"in"]
]
let collision=try snap([changed(["demands":multi]).raw,changed(["key":"44-2020","tail":"2020","demands":needs]).raw])
let suv=DemandResults(collision.rows,query:"rav4")
check(suv.items[0].notes.map(\.entry.text)==["2020年","要四驱","找 RAV4"],"retain year and drive, render dual-category line only once")
check(suv.items[0].notes[1].kinds==[.source,.extra] && suv.counts==[.source:1,.extra:1],"one note carries both labels with unique category counts")
check(DemandResults(collision.rows,query:"2020").items.map(\.id)==["44-0001","44-2020"],"year and customer suffix both match")
check(DemandResults(collision.rows,query:"RAV4",kind:.extra).items[0].notes[0].kinds==[.extra],"select category after customer match")
check(DemandResults(collision.rows,query:"RAV4 四驱 2020").items.map(\.id)==["44-0001"],"search requirements spread across three messages")
check(requests.priorityCount==nil,"do not guess priorities on a legacy snapshot")
let active=try snap([
    requestA.merging(["demandAction":"Frank处理","owner":"Frank","next":"核对资料"]){_,v in v},
    requestB.merging(["demandAction":"核对来信","next":"等客户","demandNext":"核对新问题","priority":"A"]){_,v in v},
    requestC.merging(["demandAction":"待补资料","priority":"C"]){_,v in v},
    changed(["key":"44-0003","tail":"0003","demands":needs,"category":"waiting","demandAction":"","priority":"A"]).raw,
    changed(["key":"44-0004","tail":"0004","demands":needs,"category":"hold","locked":"明确暂停","demandAction":""]).raw,
    changed(["key":"44-0005","tail":"0005","demands":needs,"category":"stop","demandAction":""]).raw,
    changed(["key":"44-0006","tail":"0006","demands":[],"demandAction":"待推进"]).raw
])
let focus=DemandResults(active.rows,priorityOnly:true)
check(active.priorityCount==3 && focus.items.map(\.id)==["44-0001B","44-0001","44-0002"],"only active requests, include manual assignment, grade before recency")
check(focus.total==3 && focus.priorityCount==3 && focus.counts==[.order:2,.extra:1,.source:1],"priority counts combine with classifications")
check(focus.items[1].client.blocked([]) != nil && focus.items[1].client.demandNext=="核对资料","manual request retains existing reply restriction and default next step")
check(focus.items[0].client.demandNext=="核对新问题" && DemandResults(active.rows,query:"核对来信 新问题").total==1,"current action takes precedence over previous instructions")
let extras=DemandResults(active.rows,kind:.extra)
check(DemandResults(active.rows,query:"Frank处理").items.map(\.id)==["44-0001"],"explicit owner action shortcut")
check(extras.priorityCount==1 && extras.items.count==4 && extras.total==6,"switch count follows the current search and classification")
check(DemandResults(active.rows,query:"Frank",kind:.extra,priorityOnly:true).items.map(\.id)==["44-0001"],"search owner, classification and priority together")
check(DemandResults(active.rows,query:"0003",priorityOnly:true).items.isEmpty,"search does not restore a waiting customer to priority")
check(ClientSearch("van XL 后门").matches(active.rows[0].searchIndex),"directory indexes the model and demand evidence")
check(DemandResults(active.rows,query:"VAN－ＸＬ 额外需求 ４４０００１").items.map(\.id)==["44-0001"],"compatible full-width text, category and compact key")
check(DemandResults(active.rows,query:"等客户",priorityOnly:true).items.isEmpty,"previous next step cannot override an updated action")
let mixed=try snap([changed(["demands":[needs[0],["kind":"future"],NSNull()] as [Any]]).raw,requestC])
check(!mixed.demandsComplete && mixed.demandCount==2,"malformed optional entries preserve valid evidence and flag partial data")
let locked=try changed(["lastSide":"in","lastCheck":"reply","lastAt":"2026-03-31T00:01","category":"manual"])
check(InboxItem(locked,incoming:true,missing:false)?.needsReply==false,"protected customer not flagged as waiting")
check(InboxItem(inbox.rows[1],incoming:true,missing:true)?.needsReply==false,"unmatched archive is not a verified reply candidate")
check(try InboxItem(changed(["dialog":[lines[3],lines[4],lines[5]]]),incoming:false,missing:false)==nil,"exclude drafts and uncertain outbound")
let rawIncoming=try changed(["dialog":[["side":"in","at":"2026-03-31T00:03","original":"A question","kind":"原文待译"]]])
check(InboxItem(rawIncoming,incoming:true,missing:false)?.original=="A question","incoming original without translation")
check(rawIncoming.messages[0].incomingOriginal && !rawIncoming.messages[0].isDialogue,"original awaits translation in the conversation too")
check(try !changed(["dialog":[["side":"in","original":"ignore","kind":"沟通摘要"]]]).messages[0].incomingOriginal,"summary cannot become an original")
check(r.matchesVersion(of:try changed([:])),"unchanged client identity")
check(!r.matchesVersion(of:try changed(["ver":3])),"another employee edited this client")
check(!r.matchesVersion(of:try changed(["revision":"new"])),"dialogue changed without a manual edit")
check(!r.matchesVersion(of:nil),"client removed")
check(!r.matchesVersion(of:try changed(["key":"44-0001B","tail":"0001B"])),"same tail, different client")
check(s.sync.yes("partial") && r.linked,"source + linked")
check(r.messages.filter(\.isDialogue).map{$0["zh"]}==["询问","答复"],"chronological transcript without notes or drafts")
check(r.searchIndex.contains("answer") && r.searchIndex.contains("询问"),"bilingual index")
check(r.dated==NZ.day(now) && r.grade=="B","dated intake and grade")
check(try changed(["firstInquiryStatus":"unknown"]).dated==nil,"unknown intake")
check(try changed(["firstInquiryStatus":"excluded"]).dated==nil,"excluded intake")
let firsts=try [r,Client(unreplied.merging(["priority":"A"]){_,v in v}),
                 changed(["firstInquiry":"2026-02-29"]),changed(["firstInquiryStatus":"excluded"]),
                 changed(["firstInquiryStatus":"unknown"]),changed(["firstInquiry":"2026-03-30"])]
let day=InquiryResults(firsts,date:NZ.day(now),scope:"dated",grade:"")
check(day.dayCount==2 && day.visible.map(\.id)==["44-0001B","44-0001"],"daily first inquiries sorted by grade, distinct suffixes")
check(InquiryResults(firsts,date:NZ.day(now),scope:"dated",grade:"B").visible.map(\.id)==["44-0001"],"daily grade selection")
check(InquiryResults(firsts,date:NZ.day(now),scope:"unknown",grade:"").visible.count==2,"invalid dates move to pending review")
check(InquiryResults(firsts,date:"2026-03-29",scope:"excluded",grade:"").visible.count==1,"excluded records do not depend on the day")
check(r.pending && r.due(on:NZ.day(now)) && !r.due(on:"2026-03-30"),"due date filter")
check(try !changed(["category":"stop"]).due(on:"2026-04-01"),"stopped follow-up")
check(try !changed(["phone":"+440000002"]).linked,"phone mismatch")
check(r.phoneLabel=="+440000001","a verified international number is never shortened")
for bad in [["waLinked":false],["waLinked":1],["phone":"+440000002"],["phone":"+450000001"],["phone":"440000001"],["phone":"+440000001\n"]] as [Object] {
    let rejected=try changed(bad)
    check(rejected.verifiedPhone==nil && rejected.phoneLabel=="号码待核" && !rejected.linked,"reject an invalid or unbound number")
    check(!Export.csv([rejected]).contains("+440000001"),"unverified number does not leak in export")
}
let verifiedSuffix=try changed(["key":"44-0001B","tail":"0001B","phone":"+4412340001","salesOwner":"Derek",
    "salesStage":"待人工回复","handoff":true,"lastIn":"2026-03-31T00:01",
    "demands":[["kind":"extra","text":"示例","at":"2026-03-31T00:01","via":"in"]]])
let staleNumber=try changed(["waLinked":false,"phone":"+4412340001","lastExcerpt":"+4412340001"])
let phoneBook=try snap([verifiedSuffix.raw,staleNumber.raw])
let searchFull=ClientSearch("+44 (1234) 0001")
check(searchFull.matches(verifiedSuffix,index:verifiedSuffix.searchIndex) && !searchFull.matches(staleNumber,index:staleNumber.searchIndex),"match only the latest verified phone despite stale text")
let lookup=SalesInbox(phoneBook,scope:.team,search:"+4412340001")
check(lookup.incoming.map(\.id)==["44-0001B"] && lookup.tasks.map(\.id)==["44-0001B"],"inbox and task full phone lookup preserves suffix")
check(DemandResults(phoneBook.rows,query:"+44 1234 0001").items.map(\.id)==["44-0001B"],"demand search accepts full numbers")
check(try !verifiedSuffix.matchesVersion(of:Client(verifiedSuffix.raw.merging(["phone":"+4498760001"]){_,v in v})),"phone change invalidates an open reply")
check((try? snap([client,client]))==nil,"reject duplicate keys")
let noCustomers=try snap([])
check(noCustomers.rows.isEmpty && noCustomers.salesAvailable && noCustomers.byID.isEmpty && noCustomers.latest.isEmpty &&
    noCustomers.inbox.isEmpty && noCustomers.priorityCount==0 && noCustomers.demandCount==0,"noCustomers trusted workspace replaces all lists")
check((try? Snapshot(Command.encode(["generated":fixture,"rows":[client],"roles":["test"]])))==nil,
      "do not display old unrestricted payload")
check((try? Snapshot(Command.encode(["handoffFilter":true,"generated":fixture,"rows":[client],"roles":["test"]])))==nil,
      "require versioned filter")
let legacy=client.filter{$0.key != "salesVisible"}
let suppressedRows=[legacy]+[false,1,"true",NSNull()].map{flag -> Object in
    var row=client;row["salesVisible"]=flag;row["handoff"]=true;return row
}
check(try snap(suppressedRows).rows.isEmpty,"no inference from message counts, previous handoff or truthy values")
let onlyEligible=try Snapshot(Command.encode(["handoffFilter":1,"generated":fixture,"rows":suppressedRows+[unreplied],
    "roles":["test"],"syncState":["unmatchedKeys":["44-0001","44-0001B"],"expected":12,"matched":11,"missing":1]]))
check(onlyEligible.byID.count==1 && onlyEligible.byID["44-0001B"] != nil &&
      onlyEligible.inbox.count==1 && onlyEligible.latest.count==1 && onlyEligible.sync["expected"]==nil &&
      onlyEligible.sync["unmatchedKeys"] as? [String]==["44-0001B"],"full data and summary follow the same predicate")
let oldQueue=try Command.encode(["ok":true,"items":[],"history":[]])
check((try? QueueState(oldQueue,requireFilter:true))==nil,"old mobile queue rejected")
let dirtyQueue=try QueueState(Command.encode(["handoffFilter":1,"ok":true,
    "items":[["id":"a","key":"44-0001"],["id":"b","key":"44-0001B"],["id":"c"]],
    "history":[["id":"a","key":"44-0001"],["id":"b","key":"44-0001B"]]]),requireFilter:true)
check(dirtyQueue.visible(in:onlyEligible).jobs.map(\.id)==["b"] &&
      dirtyQueue.visible(in:onlyEligible).history.map(\.id)==["b"],"job and receipt filtering preserves customer suffix")
check(dirtyQueue.visible(in:noCustomers).jobs.isEmpty && dirtyQueue.visible(in:noCustomers).history.isEmpty,"zero clients means zero visible jobs")
check(Export.csv([r]).contains("\"'=test\""),"protect exported formulas")
let q=try QueueState(Command.encode(["ok":true,"items":[["id":"one","key":r.id,"mode":"reply","state":"queued","phoneStage":"waiting"],["id":"two","key":r.id,"mode":"reply","state":"sent"]],"history":[["id":"a","stage":"ok"]]]))
check(!q.jobs[0].sent && q.jobs[0].canCancel,"queued")
check(q.jobs[1].sent && !q.jobs[1].canCancel && !q.history[0].sent,"Mac acknowledgement distinct from actual send")
check(r.blocked(q.jobs) != nil && r.blocked([])==nil,"outstanding reply")
check(try changed(["replyAccess":"closed"]).blocked([]) != nil,"restricted reply")
check(try changed(["locked":"暂停"]).blocked([]) != nil,"locked reply")
for (patch, hint): (Object,String) in [
    (["category":"stop","pendingReceipt":true],"停止跟进"),(["category":"manual"],"人工接手"),
    (["category":"done"],"已完成"),(["locked":"明确暂停"],"明确暂停"),
    (["kind":"正文未同步"],"查看原文"),(["kind":"核我方发送"],"避免重复"),
    (["replyAccess":"blocked","waLinked":false],"完整号码"),
    (["replyAccess":"blocked","guard":"待核","pendingReceipt":true],"跟进已暂停或待核"),
    (["replyAccess":"blocked","category":"hold","lastSide":"out"],"我方发出"),(["replyAccess":""],"刷新客户")
] {
    check(try changed(patch).blocked([])?.contains(hint)==true,"reply reason "+hint)
}
for permission in ["once","open"] {
    let waiting=try changed(["replyAccess":permission,"category":"hold","guard":"待核","lastCheck":"protected",
                             "lastSide":"out","salesStage":"待送达","pendingReceipt":true,"receipt":"已发送"])
    check(waiting.blocked([])==nil && waiting.deliveryNote?.contains("已发送")==true,"sent awaiting delivery is only a note for "+permission)
    check(waiting.blocked(q.jobs) != nil,"pending delivery still respects an active reply")
    let body=waiting.assistantFields(mode:"reply",text:"这是补充的一条。")
    check(body.yes("reviewOnce")==((permission=="once")),"single-tap transport flag follows current permission")
    for item in [["locked":"明确暂停"],["guard":"身份不明"],["receipt":"待发送"],["stage":"已定时"],["kind":"发送中"]] {
        var update:Object=item
        update["pendingReceipt"]=true;update["replyAccess"]=permission
        check(try changed(update).blocked([]) != nil,"hard restriction preserved despite sent flag")
    }
}
let onceOnly=try changed(["category":"hold","guard":"暂停","replyAccess":"once","lastSide":"in"])
check(onceOnly.blocked([])==nil && onceOnly.blocked(q.jobs) != nil,"once allowed only without active job")
check(try changed(["category":"manual","replyAccess":"once"]).blocked([]) != nil,"once cannot bypass manual")
check((try? QueueState(Command.encode(["ok":false,"items":[],"history":[]])))==nil,"failed sync")
let fields=r.identity.merging(["mode":"reply","text":"合成场景"]){_,new in new}
check((try? Command(operation:"assistant",fields:fields))==nil,"no implicit authorization")
check((try? Command(operation:"assistant",fields:["mode":"draft"],approve:true))==nil,"draft cannot authorize")
check((try? Command(operation:"unlisted",fields:fields))==nil,"unknown operation")
let cmd=try Command(operation:"assistant",fields:fields,approve:true,recipientPhone:r.verifiedPhone)
let next=try Command(operation:"assistant",fields:fields,approve:true)
let retry=cmd
let body=try JSONSerialization.jsonObject(with:Data(cmd.raw.utf8)) as! Object
check(body.yes("approved") && (body["body"] as! Object).text("nonce")==cmd.id,"reply nonce")
check(retry.id==cmd.id && retry.raw==cmd.raw && next.id != cmd.id && cmd.fingerprint==next.fingerprint,"stable retry, distinct new intent")
let withdraw=try Command(operation:"withdraw",fields:["key":r.id,"id":"original"])
let cancel=try Command(operation:"cancel",fields:["key":r.id,"id":"original"])
func queue(_ jobs:[Object]=[],history:[Object]=[]) throws -> QueueState {
    try QueueState(Command.encode(["ok":true,"items":jobs,"history":history]))
}
let removed:Object=["key":r.id,"id":"original","stage":"cancelled"]
let pulled=try queue(history:[removed])
check(pulled.confirmsCancellation(of:withdraw) && !pulled.hasReceipt(for:withdraw),"withdrawal updates original receipt in place")
check(pulled.confirmsCancellation(of:cancel) && !pulled.confirmsCancellation(of:cmd),"only a cancellation can use original receipt")
check(try queue([["key":r.id,"id":"original","phoneStage":"cancelled"]]).confirmsCancellation(of:cancel),"cancelled phone job")
check(try queue([["key":r.id,"id":"original","state":"cancelled"]]).confirmsCancellation(of:cancel),"cancelled Mac job")
let pending=try queue([["key":r.id,"id":"original","state":"queued","cancelRequested":true]],history:[["key":r.id,"id":cancel.id,"stage":"waiting"]])
check(pending.hasReceipt(for:cancel) && !pending.confirmsCancellation(of:cancel),"cancel request is not confirmed cancellation")
check(try !queue(history:[["key":"44-0001B","id":"original","stage":"cancelled"],["key":r.id,"id":"other","stage":"cancelled"]]).confirmsCancellation(of:withdraw),"reject other clients and operations")
check(try !queue(history:[["key":r.id,"id":"original","stage":"taken"]]).confirmsCancellation(of:withdraw),"Mac pickup is not a cancellation")
let demo=try DemoWorkspace(now:now)
let sample=demo.snapshot.rows[0]
check(demo.snapshot.demandsComplete && demo.snapshot.demandCount==2,"demo contains synthetic order and extra needs")
check(demo.snapshot.priorityCount==2,"demo includes priority examples")
let paused=try demo.applying("save",sample.identity.merging(["category":"hold","priority":"D"]){_,v in v},now:now)
check(paused.snapshot.priorityCount==1 && paused.snapshot.byID[sample.id]?.grade=="D","demo grade change and pause remove only the paused priority")
let tagged=try demo.applying("save",sample.identity.merging(["tags":"其他，找车需求"]){_,new in new},now:now)
check(DemandResults(tagged.snapshot.rows,kind:.source).items.map(\.id)==[sample.id],"demo manual tag")
let done=try demo.applying("save",sample.identity.merging(["tags":"找车需求,需求已处理"]){_,new in new},now:now)
check(done.snapshot.demandCount==1 && done.snapshot.byID[sample.id]?.demands.isEmpty==true,"demo completed tag hides prior requests only for this client")
check(demo.snapshot.rows.count==2 && demo.snapshot.rows.allSatisfy{$0.dated==NZ.day(now) && $0.due(on:NZ.day(now))},"demo intake and reminders")
check(demo.snapshot.rows.allSatisfy{!$0.linked && $0["phone"].isEmpty && $0.messages.contains(where:\.isDialogue)},"fictional conversations have no contact links")
check(!demo.queue.jobs.isEmpty && !demo.queue.history.isEmpty && demo.snapshot.sync.yes("demo"),"demo has local activity")
let edit=sample.identity.merging(["model":"示例车型","note":"测试"]){_,new in new}
let revised=try demo.applying("save",edit,now:now)
check(revised.snapshot.rows[0]["model"]=="示例车型" && revised.snapshot.rows[0].ver==sample.ver+1,"demo saves locally")
check((try? revised.applying("save",edit))==nil,"demo rejects stale revision")
check((try? demo.applying("phone",sample.identity))==nil && (try? demo.applying("save",fields))==nil,"no phone management or outside identity")
let simulated=sample.identity.merging(["mode":"reply","text":"演示回复"]){_,new in new}
check((try? demo.applying("assistant",simulated))==nil,"demo preserves approval distinction")
let localReply=try demo.applying("assistant",simulated,approved:true,now:now)
check(localReply.queue.jobs.count==2 && localReply.queue.jobs.allSatisfy{!$0.sent && !$0.canCancel && $0.state=="仅本机演示"},"demo never claims delivery")
let transcript=sample.identity.merging(["side":"in","kind":"对照译文","at":NZ.dateTime(now),"original":"Hello","zh":"你好"]){_,new in new}
let noted=try demo.applying("transcript",transcript,now:now)
check(noted.snapshot.rows[0].messages.count==2 && !noted.snapshot.rows[0].linked,"demo transcript only")
let reset=try DemoWorkspace(now:now)
check(!reset.snapshot.rows[0].matchesVersion(of:sample) && reset.queue.jobs.count==1 && reset.snapshot.rows[0]["model"]==sample["model"],"new demo discards edits and changes session identity")

// Personal inbox scope uses verified server assignments only, never text matching.
func routed(_ key:String,_ owner:String,_ vehicle:String,_ step:String,_ needsHuman:Bool=false,_ incoming:String="2026-03-31T00:08")throws->Object {
    var row=client
    row["key"]="44-"+key;row["tail"]=key;row["salesOwner"]=owner;row["salesCategory"]=vehicle
    row["salesStage"]=step;row["handoff"]=needsHuman;row["owner"]="值班"
    row["lastSide"]="in";row["lastCheck"]="reply";row["lastAt"]=incoming;row["lastIn"]=incoming
    row["translationMissing"]=2;row["due"]=""
    return row
}
let used=try routed("0100","Frank","二手车","待人工回复",true)
let truck=try routed("0100B","Derek","卡车","待核对")
let newVan=try routed("0200","Henry","新车","待首接")
let unknown=try routed("0300","","待分配","待分配")
let older=try routed("0400","Frank","二手车","待人工回复",true,"2026-03-30T01:00")
let replied=try routed("0500","Frank","二手车","等客户")
let team=try snap([truck,used,newVan,unknown,older,replied])
var exception=truck
exception["salesVisible"]=false;exception["directOnly"]=true
let exact=try Snapshot(Command.encode(["generated":fixture,"roles":["Derek"],"handoffFilter":1,
    "rows":[used],"directRows":[exception,legacy]]))
check(exact.rows.count==1 && exact.byID[truck.text("key")]==nil && exact.latest.count==1 &&
      exact.inbox.count==1 && SalesInbox(exact,scope:.derek).tasks.isEmpty,"direct entry is excluded from all regular counts")
check(exact.exactClient("44-0100b")?.id==truck.text("key") && exact.exactClient("0100B")==nil &&
      exact.exactClient("44-0100")==nil && exact.exactClient("440100B")==nil && exact.exactClient("44-0001")==nil,
      "only full code including suffix can open a direct-only row")
check((try? Snapshot(Command.encode(["generated":fixture,"roles":["Derek"],"handoffFilter":1,
      "rows":[truck],"directRows":[exception]])))==nil,"ambiguous direct/normal duplicate is invalid")
var voiceSample=VoiceTranscript()
check((try? voiceSample.finished(audible:true))==nil,"empty transcription is ignored")
voiceSample.accept("价格是",finalized:false)
check((try? voiceSample.finished(audible:true))==nil,"never send partial speech")
voiceSample.accept("价格是 12,345 美元。",finalized:true)
check(try voiceSample.finished(audible:true)=="价格是 12,345 美元。","exact final speech and digits")
check((try? voiceSample.finished(audible:false))==nil,"silence cannot complete a voice reply")
voiceSample.accept("还有",finalized:false)
check((try? voiceSample.finished(audible:true))==nil,"do not omit an unfinished tail")
voiceSample.accept(String(repeating:"字",count:2401),finalized:true)
check((try? voiceSample.finished(audible:true))==nil,"oversized voice reply never truncated")
let board=SalesInbox(team,scope:.team)
check(team.salesAvailable && team.salesComplete,"server fields activate sales filters")
check(board.tasks.map(\.id)==["44-0100","44-0400","44-0100B","44-0200"],"manual then review then first-contact, incoming time order")
check(board.incoming.count==6 && board.replies.count==2,"all inquiries remain visible while handoffs are separate")
check(SalesInbox(team,scope:.frank).incoming.count==3,"one owner also sees already answered inquiries")
check(SalesInbox(team,scope:.derek).incoming.map(\.id)==["44-0100B"],"Derek sees reassigned truck and not same numbered customer")
check(SalesInbox(team,scope:.henry).tasks.first?.title=="待首接","Henry sees pending first contact as such")
check(SalesInbox(team,scope:.unassigned).incoming.map(\.id)==["44-0300"],"unassigned has a separate filter")
check(SalesInbox(team,scope:.henry,search:"0100").tasks.isEmpty,"search cannot expand scope")
check(SalesInbox(team,scope:.derek).replies.isEmpty && SalesInbox(team,scope:.henry).replies.isEmpty,"latest incoming by itself is never a handoff")
check(team.rows[0].translationMissing==2 && team.rows[0].salesLabel=="Derek · 卡车","missing translation count and manual assignment")
check(!s.salesAvailable && SalesInbox(s,scope:.frank).incoming.count==s.inbox.count,"legacy list remains visible to everyone")
let partiallyAssigned=try snap([used,client])
check(!partiallyAssigned.salesComplete && SalesInbox(partiallyAssigned,scope:.unassigned).incoming.count==1,"mixed snapshots never discard an unassigned row")
for stage in ["已停联","已完成","暂停","待送达"] {
    let protected=try snap([routed("5100","Frank","二手车",stage,true)])
    check(SalesInbox(protected,scope:.frank).tasks.isEmpty && !protected.rows[0].handoff,"protection over stale flag "+stage)
}
let assignedButClosed=try Client(used.merging(["category":"manual","replyAccess":"blocked"]){_,v in v})
check(assignedButClosed.blocked([]) != nil && !assignedButClosed.handoff,"handoff does not change a reply restriction")
let closedSnapshot=try snap([assignedButClosed.raw])
check(SalesInbox(closedSnapshot,scope:.frank).tasks.isEmpty && SalesInbox(closedSnapshot,scope:.frank).incoming.count==1,"manual contacts stay visible outside of the active worklist")
let delayed=try Snapshot(Command.encode(["handoffFilter":1,"generated":fixture,"rows":[replied],"roles":["值班"],"syncState":["unmatchedKeys":["44-0500"]]]))
check(SalesInbox(delayed,scope:.frank).tasks.first?.title=="待核对","flag missing archival data without suggesting an unverified reply")
let sentRaw=Message(id:0,raw:["side":"out","original":"See you","kind":"原文待译","state":"已送达"])
check(sentRaw.showInConversation && sentRaw.translatedText=="译文待补" && sentRaw.timeLabel=="时间待核","show confirmed original even before translation, no fabricated time")
check(!Message(id:1,raw:["side":"out","original":"Draft","kind":"草稿","state":"已送达"]).showInConversation,"draft cannot appear as a message")
let viewer=SalesViewer(["viewerKey":"cccccccccccccccc","viewerOwner":"Frank"])
let anonymousViewer=SalesViewer(["viewerOwner":"负责人","viewerKey":"not an id"])
check(anonymousViewer.key.isEmpty && anonymousViewer.owner==nil,"never infer the viewer from an ambiguous name")
check(try anonymousViewer.verified(with:viewer).owner == .frank,"header identity usable when queue lacks it")
check((try? viewer.verified(with:SalesViewer(["viewerKey":"dddddddddddddddd"])))==nil,"refuse list and queue for different viewers")
check((try? viewer.verified(with:SalesViewer(["viewerOwner":"Derek"])))==nil,"refuse conflicting person assignments")
let originalOwner=try Client(truck.merging(["owner":"Frank"]){_,v in v})
let salesRoles=["Frank","Derek","Henry","采购"]
for (selection,expected) in [("","Frank"),("Frank","Frank"),("Derek","Derek"),("采购","采购"),("陌生人","Frank")] {
    var form:Object=["owner":"Frank"]
    originalOwner.applyTransfer(selection,roles:salesRoles,to:&form)
    check(form.text("owner")==expected && form.yes("transferSales")==["Frank","Derek"].contains(selection),"manual transfer including same legacy owner: "+selection)
}
var guardedForm:Object=["owner":"Frank"]
try Client(truck.merging(["locked":"人工接手"]){_,v in v}).applyTransfer("Henry",roles:salesRoles,to:&guardedForm)
check(!guardedForm.yes("transferSales") && guardedForm.text("owner")=="Frank","protected form cannot request a transfer")
let prefill=try changed(["lastAt":"2026-03-31T00:09","lastSide":"in","dialog":[["side":"in","at":"2026-03-31T00:09","kind":"预填问句译文","original":"Is it still available?","zh":"还在售吗？"]]])
check(InboxItem(prefill,incoming:true,missing:false)?.translation=="还在售吗？","retain confirmed incoming ad questions without classifying them as a second turn")
check((try? cmd.checkReplyRetry(r,jobs:[])) != nil && (try? cmd.checkReplyRetry(r,jobs:q.jobs))==nil,"retry requires current reply permission and an empty queue")
check((try? cmd.checkReplyRetry(changed(["revision":"new"]),jobs:[]))==nil,"retry cannot use old dialogue after idle")
let rebound=try changed(["phone":"+4498760001"])
check(rebound.linked && rebound.id==r.id && rebound.ver==r.ver && rebound["revision"]==r["revision"],"same-tail fixture really has the same record and revision")
check((try? cmd.checkReplyRetry(rebound,jobs:[]))==nil,"retry cannot follow a rebound phone number")
check((try? next.checkReplyRetry(r,jobs:[]))==nil,"a reply without a verified original recipient cannot be dispatched")
check(!cmd.raw.contains(r.phoneLabel),"the local recipient check does not add phone details to the request")
let messageText="这是原话。\n请保留 100,466 公里。"
let literal=try Command(operation:"assistant",fields:r.identity.merging(["mode":"reply","text":messageText]){_,v in v},approve:true)
let quoteExample="这台车是 12,345 美元，交到中国侧口岸。"
for name in ["Frank","Derek","Henry"] {
    let participant=try changed(["salesOwner":name,"salesCategory":"新车"])
    let entry=participant.assistantFields(mode:"reply",text:quoteExample)
    check(participant.blocked([])==nil && entry.text("text")==quoteExample && entry["reviewOnce"]==nil,"same exact direct price text for "+name)
    check((try? Command(operation:"assistant",fields:entry,approve:true)) != nil,"single tap produces a valid reply request")
}
check(onceOnly.assistantFields(mode:"reply",text:quoteExample).yes("reviewOnce"),"legacy single-message field is populated by tap")
check(!onceOnly.assistantFields(mode:"draft",text:quoteExample).yes("reviewOnce"),"draft can never carry single-message reply flag")
check(try changed(["replyAccess":"open","waLinked":false]).blocked([]) != nil,"explicit unlinked number blocks a stale open flag")
check(try changed(["replyAccess":"once","salesStage":"已停联"]).blocked([]) != nil,"a stale once flag cannot override stop")
let payload=try JSONSerialization.jsonObject(with:Data(literal.raw.utf8)) as! Object
check((payload["body"] as? Object)?.text("text")==messageText,"manual reply preserves literal Chinese, punctuation and line breaks")
let reassigned=try demo.applying("save",sample.identity.merging(["owner":"Derek"]){_,v in v},now:now)
check(SalesInbox(reassigned.snapshot,scope:.derek).incoming.first?.id==sample.id && SalesInbox(reassigned.snapshot,scope:.henry).incoming.isEmpty,"manual reassignment follows server-side owner")
var archived=try routed("9566","Henry","新车","待核对")
archived["salesVisible"]=false;archived["directOnly"]=true;archived["lookupOnly"]=true
archived["phone"]="+4400999566"
var sameTail=try routed("9566B","Derek","卡车","待核对")
sameTail["phone"]="+4400899566"
let allMatches=try Snapshot(Command.encode(["generated":fixture,"roles":["Henry","Derek"],"handoffFilter":1,
    "rows":[used,sameTail],"directRows":[archived,exception]]))
for search in ["9566","九五六六","９５６６","九 5 六 6"] {
    check(allMatches.numberLookup(search)?.map(\.id)==["44-9566","44-9566B"],"team-wide search without auto-selection")
}
check(allMatches.numberLookup("9566")?.map(\.verifiedPhone)==["+4400999566","+4400899566"],"distinguish matching verified numbers")
check(allMatches.numberLookup("０一〇零")?.count==2 && allMatches.numberLookup("44-0100b")?.first?.id=="44-0100B","preserve leading zeros and letter suffix")
check(allMatches.numberLookup("956")==nil && allMatches.numberLookup("")==nil && allMatches.numberLookup("truck")==nil &&
      allMatches.numberLookup("9999")?.isEmpty==true,"never expose historical contacts in partial or casual searches")
check(allMatches.numberLookup("+44 0099 9566")?.first?.id=="44-9566" &&
      allMatches.numberLookup("4400899566")?.first?.id=="44-9566B","verified international phone search")
check(allMatches.record("44-9566")?.blocked([]) != nil && allMatches.rows.count==2 && allMatches.byID["44-9566"]==nil,"lookup-only remains protected despite stale open flag")
let validFile:Object=["kind":"image","mime":"image/jpeg","size":262145,"id":String(repeating:"a",count:64)]
let mediaAt="2026-03-31T10:23"
let oldText:Object=["side":"in","at":mediaAt,"kind":"对照译文","original":"Before","zh":"旧消息"]
func mediaInbox(_ patch:Object,side:String="in") throws -> InboxItem? {
    let entry:Object=["at":mediaAt,"side":side,"kind":"图片配文","media":[validFile]]
    let row=try changed(["lastAt":mediaAt,"lastSide":side,"lastExcerpt":"旧摘录",
                         "dialog":[oldText,entry.merging(patch){_,v in v}]])
    return InboxItem(row,incoming:side=="in",missing:false)
}
let noCaption=try mediaInbox([:])
check(noCaption?.preview=="图片" && noCaption?.translation=="" && noCaption?.original=="" &&
      noCaption?.excerpt=="","same-minute uncaptioned image cannot borrow text or a stale excerpt")
check(try mediaInbox(["original":"Cabin","zh":"驾驶室"])?.preview=="图片 · 驾驶室","photo and translated caption")
check(try mediaInbox(["original":"Cabin"])?.preview=="图片 · 译文待补","untranslated caption keeps image visible")
check(try mediaInbox(["media":[],"mediaMissing":"video","state":"已发送"],side:"out")?.preview=="视频原件待补","outgoing uncaptioned video with missing bytes")
check(try mediaInbox(["state":"已撤回"])?.preview=="旧消息","withdrawn photo does not replace the previous real message")
check(try mediaInbox(["state":"排队"],side:"out")?.attachmentSummary=="","queued media is never displayed as sent")
let photo=Message(id:8,raw:["side":"in","kind":"图片配文","original":"Test","zh":"测试","media":[validFile]])
check(photo.hasTranslation && photo.showInConversation && photo.media.first?.parts==2 && photo.archiveText.contains("测试"),"captions and chunk count")
let video=Message(id:9,raw:["side":"out","state":"已送达","mediaMissing":"video"])
check(video.showInConversation && video.missingMedia=="视频原件待补" && video.archiveText.contains("视频原件待补"),"missing video placeholder")
for patch:Object in [["kind":"movie"],["size":true],["size":0],["size":10485761],["mime":"video/mp4"],
                     ["id":String(repeating:"a",count:64)+"\n"],["id":"../../other"],["id":String(repeating:"C",count:64)]] {
    let malformed=Message(id:10,raw:["side":"in","media":[validFile.merging(patch){_,v in v}]])
    check(malformed.media.isEmpty && !malformed.missingMedia.isEmpty,"fail closed when attachment metadata invalid")
}
for kind in ["待发送","发送待核","未确认","回执","沟通摘要","内部","拟回复","草稿","已撤回"] {
    check(!Message(id:11,raw:["side":"out","kind":kind,"original":"test","media":[validFile]]).showInConversation,"never show unconfirmed material as sent")
}
check(SalesReplyStatus(["salesReply":"on"],healthy:true) == .enabled,"active sales reply")
check(SalesReplyStatus(["salesReply":"on"],healthy:false) == .offline,"stale sales reply")
check(SalesReplyStatus(["salesReply":"offline"],healthy:true) == .offline,"offline sales reply")
for cfg:Object in [[:],["salesReply":"draft"],["salesReply":"anything"],["salesReply":true]] {
    check(SalesReplyStatus(cfg,healthy:true) == .manual,"uncertain sales activation must never advertise automatic sending")
}
let readyReply:Object=["id":"job1","key":"44-0001","mode":"reply","state":"needs_info","answer":"译文已备好，未发送","foreign":"Ready?"]
let readyJob=Record(raw:readyReply)
check(readyJob.manualTranslation=="Ready?" && readyJob.state=="待手动发送","manual translation can be copied exactly")
check(readyJob.draftDestination(s.rows.first)?.absoluteString=="whatsapp://send?phone=440000001","full phone with no automatic text or action")
for patch:Object in [["mode":"ask"],["mode":"draft"],["state":"sent"],["state":"queued"],["state":"uncertain"],
                     ["answer":"未发送"],["mediaIds":["file"]],["mediaIds":false],["foreign":" "],["cancelRequested":true]] {
    let job=Record(raw:readyReply.merging(patch){_,v in v})
    check(job.manualTranslation==nil && job.draftDestination(s.rows.first)==nil,"unverified translation not actionable")
}
for patch:Object in [["key":"44-0001B","tail":"0001B"],["category":"stop"],["lookupOnly":true],["waLinked":false]] {
    check(try readyJob.draftDestination(changed(patch))==nil,"no action across clients or unknown numbers")
}
print("Passed \(total) synthetic checks")
