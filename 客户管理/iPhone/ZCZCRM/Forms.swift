import SwiftUI

struct EditClient:View {
    @EnvironmentObject var store:Store
    @Environment(\.dismiss) var dismiss
    let client:Client?
    @State private var fields:[String:String]
    @State private var transfer=""
    @State private var due:Date
    @State private var call:Date
    @State private var dueSet:Bool
    @State private var timeSet:Bool
    @State private var callSet:Bool
    @State private var working=false
    @State private var issue=""
    @State private var discard=false
    init(client:Client?){
        self.client=client
        let names=["key","model","alias","company","tags","channel","language","priority","owner","category","need","next","budget","qty","value","dealStage","call","note"]
        var initial=Dictionary(uniqueKeysWithValues:names.map{($0,client?[$0] ?? "")})
        if client==nil{
            initial["priority"]="B";initial["owner"]="值班";initial["category"]="reply";initial["phone"]=""
        }
        _fields=State(initialValue:initial)
        let day=client?["due"] ?? "",time=client?["dueTime"] ?? "",appointment=client?["callAt"] ?? ""
        let fmt=NZ.formatter("yyyy-MM-dd'T'HH:mm")
        _dueSet=State(initialValue:!day.isEmpty)
        _timeSet=State(initialValue:!time.isEmpty)
        _callSet=State(initialValue:!appointment.isEmpty)
        _due=State(initialValue:fmt.date(from:day+"T"+(time.isEmpty ? "09:00":time)) ?? Date())
        _call=State(initialValue:fmt.date(from:appointment) ?? Date())
    }
    func item(_ name:String)->Binding<String>{Binding(get:{fields[name] ?? ""},set:{fields[name]=$0})}
    var locked:Bool {!(client?["locked"] ?? "").isEmpty}
    var changed:Bool {
        guard let client else {return false}
        return !client.matchesVersion(of:store.snapshot?.record(client.id))
    }
    var invalid:Bool {
        ["key","model","need","next"].contains{(fields[$0] ?? "").clean.isEmpty} || changed || !store.healthy || store.busy || working
    }
    var body:some View{
        NavigationStack{
            Form{
                if changed {Text(CRMError.conflict.localizedDescription).foregroundStyle(.orange)}
                Section(client?.id ?? "新客户"){
                    if let client {ContactNumber(row:store.snapshot?.record(client.id))}
                    if client==nil {
                        TextField("区号-尾号，如 976-1234",text:item("key")).textInputAutocapitalization(.characters)
                        TextField("带国际区号的号码，可选",text:item("phone")).keyboardType(.phonePad)
                    }
                    TextField("称呼",text:item("alias"))
                    TextField("意向车型（必填）",text:item("model"))
                    Picker("客户等级",selection:item("priority")){ForEach(grades,id:\.self){Text($0).tag($0)}}.pickerStyle(.segmented)
                    Picker("跟进状态",selection:item("category")){ForEach(categories,id:\.self){Text(categoryNames[$0]!).tag($0)}}.disabled(locked)
                    if let client,client.salesKnown,!locked {
                        LabeledContent("当前分工",value:client.salesLabel)
                        Picker("负责人",selection:$transfer){
                            Text("保持原分工").tag("")
                            ForEach(store.snapshot?.roles ?? [],id:\.self){Text($0).tag($0)}
                        }
                        Text("跟进记录负责人为 "+client["owner"].shown+"。选择销售人员并提交后，Mac 同步时转派。")
                            .font(.caption).foregroundStyle(.secondary)
                    } else {
                        Picker("负责人",selection:item("owner")){ForEach(store.snapshot?.roles ?? [],id:\.self){Text($0).tag($0)}}.disabled(locked)
                    }
                    if locked {Text(client?["locked"] ?? "").foregroundStyle(.orange)}
                }
                Section("需求与跟进"){
                    TextField("客户需求（必填）",text:item("need"),axis:.vertical).lineLimit(2...6)
                    TextField("下一步（必填）",text:item("next"),axis:.vertical).lineLimit(2...6)
                    TextField("本次手记",text:item("note"),axis:.vertical)
                }
                Section("提醒 · 奥克兰时间"){
                    Toggle("复查",isOn:$dueSet)
                    if dueSet{
                        DatePicker("复查日",selection:$due,displayedComponents:.date)
                        Toggle("指定时间",isOn:$timeSet)
                        if timeSet{DatePicker("复查时间",selection:$due,displayedComponents:.hourAndMinute)}
                    }
                    Picker("通话进度",selection:item("call")){
                        Text("未安排").tag("")
                        ForEach(["催拨","等约","已约","未接","已完成","已处理"],id:\.self){Text($0).tag($0)}
                    }
                    Toggle("预约通话",isOn:$callSet)
                    if callSet{DatePicker("预约时间",selection:$call)}
                }
                Section("交易及资料"){
                    TextField("交易阶段",text:item("dealStage"))
                    TextField("预计金额（美元）",text:item("value")).keyboardType(.decimalPad)
                    TextField("预算及币种",text:item("budget"))
                    TextField("数量",text:item("qty"))
                    TextField("公司",text:item("company"))
                    TextField("语言",text:item("language"))
                    TextField("来源",text:item("channel"))
                    TextField("标签",text:item("tags"))
                    Text("用逗号分隔标签。添加「订单需求」「额外需求」或「找车需求」即可列入客户需求。加上「需求已处理」会隐藏该客户所有旧需求，移除可恢复。")
                        .font(.caption).foregroundStyle(.secondary)
                }
                if !issue.isEmpty{Text(issue).foregroundStyle(.red)}
                if !store.problem.isEmpty{Text(store.problem).foregroundStyle(.red)}
                Button(store.demo ? "保存演示修改":"提交至 Mac",action:save).disabled(invalid)
            }.navigationTitle(client==nil ? "新增客户":"记录跟进").navigationBarTitleDisplayMode(.inline)
            .toolbar{
                ToolbarItem(placement:.cancellationAction){Button("取消"){discard=true}}
                ToolbarItem(placement:.confirmationAction){Button(store.demo ? "演示保存":"提交",action:save).disabled(invalid)}
            }.disabled(working)
            .interactiveDismissDisabled()
            .confirmationDialog("放弃未保存的修改？",isPresented:$discard){Button("放弃",role:.destructive){dismiss()}}
        }
    }
    private func save(){
        var body:Object=fields.mapValues{$0.clean}
        if let r=client {
            guard !changed else {issue=CRMError.conflict.localizedDescription;return}
            r.applyTransfer(transfer,roles:store.snapshot?.roles ?? [],to:&body)
            body.merge(r.identity){_,new in new}
        }else{
            let key=body.text("key").uppercased()
            guard key.matches("^[1-9][0-9]{0,3}-[0-9]{4}[A-Z]?$"),store.snapshot?.record(key)==nil else{issue="请核对客户编号和重号。";return}
            let phone=body.text("phone").digitPhone
            if !phone.isEmpty {
                let pair=key.split(separator:"-")
                guard phone.matches("^\\+[1-9][0-9]{6,14}$"),phone.hasPrefix("+"+String(pair[0])),phone.hasSuffix(pair[1].prefix(4)),!store.rows.contains(where:{$0["phone"]==phone}) else{issue="号码与编号不符或已关联。";return}
            }
            body["key"]=key;body["phone"]=phone
        }
        body["create"]=client==nil
        body["due"]=dueSet ? NZ.day(due):""
        body["dueTime"]=dueSet && timeSet ? NZ.time(due):""
        body["callAt"]=callSet ? NZ.dateTime(call):""
        working=true
        Task{
            defer{working=false}
            do{try await store.submit("save",body);dismiss()}
            catch{issue=error.localizedDescription}
        }
    }
}
struct MoreForm:View {
    @EnvironmentObject var store:Store
    @Environment(\.dismiss) var dismiss
    let client:Client
    let phone:Bool
    @State private var number=""
    @State private var side="in"
    @State private var kind="对照译文"
    @State private var at=Date()
    @State private var original=""
    @State private var zh=""
    @State private var issue=""
    @State private var confirm=false
    @State private var working=false
    var changed:Bool {!client.matchesVersion(of:store.snapshot?.record(client.id))}
    var body:some View{
        NavigationStack{
            Form{
                Section(client.id+" · "+client["model"]){
                    ContactNumber(row:store.snapshot?.record(client.id))
                    if phone{
                        Text("请在 WhatsApp 对照区号、完整号码和客户原话。")
                        if !client["lastExcerpt"].isEmpty{Text(client["lastExcerpt"]).font(.footnote)}
                        TextField("带国际区号的号码",text:$number).keyboardType(.phonePad)
                        if client.linked{Text("清空号码后确认可解除关联。").foregroundStyle(.secondary)}
                    }else{
                        Picker("发言",selection:$side){Text("客户").tag("in");Text("我方").tag("out");Text("内部记录").tag("note")}
                        Picker("类型",selection:$kind){ForEach(["对照译文","语音听译","沟通摘要"],id:\.self){Text($0).tag($0)}}
                        DatePicker("时间 · 奥克兰",selection:$at,in:...Date())
                        TextField("原文",text:$original,axis:.vertical).lineLimit(3...12)
                        TextField("中文",text:$zh,axis:.vertical).lineLimit(3...12)
                        Text("补录仅存档，不触发发送。").font(.footnote)
                    }
                }
                if changed {Text(CRMError.conflict.localizedDescription).foregroundStyle(.orange)}
                if !issue.isEmpty {Text(issue).foregroundStyle(.red)}
                if !store.problem.isEmpty {Text(store.problem).foregroundStyle(.red)}
                Button(store.demo ? "保存到演示档案" : phone ? "核对与提交":"保存到档案"){if phone{confirm=true}else{submit()}}
                    .disabled(changed || !store.healthy || store.busy || working || (phone ? number.digitPhone==(client.verifiedPhone ?? "") : zh.clean.isEmpty || (kind=="对照译文" && original.clean.isEmpty)))
            }.navigationTitle(phone ? "管理号码":"补录对话").navigationBarTitleDisplayMode(.inline)
            .onAppear{number=client.verifiedPhone ?? ""}
            .toolbar{ToolbarItem(placement:.cancellationAction){Button("取消"){dismiss()}.disabled(working)}}
            .confirmationDialog("请确认 \(client.id) 的会话",isPresented:$confirm,titleVisibility:.visible){
                if number.clean.isEmpty{Button("解除关联",role:.destructive){submit()}}
                else {Button("核实并关联 "+number.digitPhone){submit()}}
            }.interactiveDismissDisabled(working || !zh.isEmpty || !original.isEmpty)
        }
    }
    func submit(){
        guard !changed else {issue=CRMError.conflict.localizedDescription;return}
        var fields=client.identity
        if phone{
            fields["previous"]=client["phone"];fields["verified"]=true;fields["phone"]=number.digitPhone
        }else{
            fields["side"]=side;fields["kind"]=kind;fields["at"]=NZ.dateTime(at);fields["original"]=original;fields["zh"]=zh
        }
        working=true
        Task{
            defer{working=false}
            do{try await store.submit(phone ? "phone":"transcript",fields);dismiss()}
            catch{issue=error.localizedDescription}
        }
    }
}
