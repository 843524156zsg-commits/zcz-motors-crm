import SwiftUI

private struct ManualReply:View {
    @EnvironmentObject private var store:Store
    @Environment(\.openURL) private var openURL
    let item:Record
    let client:Client
    @State private var copied=false
    private var destination:URL? {
        guard !store.demo,store.healthy,!store.writing,
              client.matchesVersion(of:store.snapshot?.record(client.id)),
              let fresh=store.activity(for:client.id).first(where:{$0.id==item.id}),
              fresh.manualTranslation==item.manualTranslation else {return nil}
        return fresh.draftDestination(client)
    }
    var body:some View {
        VStack(alignment:.leading,spacing:6) {
            Label(copied ? "已复制。请核对号码后粘贴发送。":"未发送。请复制译文，在 WhatsApp 手动发送。",systemImage:"info.circle")
                .font(.caption).foregroundStyle(.secondary)
            HStack {
                Button(copied ? "已复制译文":"复制译文"){
                    guard destination != nil,let text=item.manualTranslation else {return}
                    UIPasteboard.general.setItems([["public.utf8-plain-text":text]],options:[.localOnly:true,.expirationDate:Date().addingTimeInterval(120)])
                    copied=true
                }
                Button("打开 WhatsApp"){
                    guard let url=destination else{return}
                    openURL(url)
                }
            }.buttonStyle(.bordered).font(.footnote).disabled(destination==nil)
        }
        .onChange(of:client.verifiedPhone){copied=false}
        .onChange(of:item.manualTranslation){copied=false}
    }
}

struct Activity:View {
    @EnvironmentObject var store:Store
    var client:String?=nil
    var showTeam=false
    @State private var history=false
    @State private var cancelling:Record?
    @State private var search=""
    var body:some View{
        let query=ClientSearch(search)
        let records=store.activity(for:client,history:history).filter{item in
            guard client != nil || showTeam || store.includes(item) else{return false}
            guard let row=store.snapshot?.record(item["key"]) else{return false}
            return query.terms.isEmpty || query.matches(row,index:ClientSearch.index([item["key"],row.verifiedPhone ?? ""]))
        }
        List {
            if client==nil && !showTeam {ScopePicker()}
            if client==nil { Picker("类型",selection:$history){
                Text("交办进度").tag(false)
                Text("同步记录").tag(true)
            }.pickerStyle(.segmented) }
            Text(store.demo ? "虚构交办，仅在本机演示，不会实际发送。" : history ? "Mac 接收后才会更新档案，接收记录不等于已发送。" : "只有显示已发送、已送达或已读的代回才算实发。").font(.footnote).foregroundStyle(.secondary)
            if records.isEmpty {Text("暂无记录").foregroundStyle(.secondary)}
            ForEach(records){t in
                VStack(alignment:.leading,spacing:8) {
                    ContactNumber(row:store.snapshot?.record(t["key"]))
                    HStack{
                        Text(t["key"]).font(.headline)
                        Text(history ? operationNames[t["op"]] ?? "同步" : modes[t["mode"]] ?? "交办").font(.caption)
                        Spacer()
                        Text(t.state).font(.caption.bold()).foregroundStyle(t.sent ? Color.jade : Color.orange)
                    }
                    Text((history ? t["at"] : t["updated"]).minute+"  "+t["actorTag"]).foregroundStyle(.secondary).font(.caption)
                    if let attachments=t.raw["mediaIds"] as? [String],!attachments.isEmpty {
                        Label("随附 \(attachments.count) 个文件",systemImage:"paperclip").font(.caption)
                    }
                    ForEach(["text","summary","error","answer","foreign"],id:\.self){field in
                        if !t[field].isEmpty {Text(t[field]).textSelection(.enabled).font(.subheadline)}
                    }
                    if !history,!store.demo,let row=store.snapshot?.record(t["key"]),t.draftDestination(row) != nil {
                        ManualReply(item:t,client:row)
                    }
                    HStack {
                        if client==nil,store.snapshot?.byID[t["key"]] != nil {NavigationLink("查看客户"){ClientDetail(key:t["key"])}}
                        if !store.demo && t.canCancel && store.snapshot?.record(t["key"])?.lookupOnly==false {Button("撤销",role:.destructive){cancelling=t}.buttonStyle(.bordered).disabled(!store.healthy || store.writing)}
                    }.font(.footnote)
                }.padding(.vertical,4)
            }
        }.navigationTitle(history ? "同步记录":"交办进度")
        .searchable(text:$search,prompt:"完整号码或客户代号")
        .onAppear{store.recentInteraction()}
        .onChange(of:records.map(\.id)){_,ids in
            if let record=cancelling,!ids.contains(record.id) {cancelling=nil}
        }
        .confirmationDialog("撤销这项操作？",isPresented:Binding(get:{cancelling != nil},set:{if !$0{cancelling=nil}}),presenting:cancelling){r in
            Button("确认撤销",role:.destructive){
                Task{do{try await store.submit(r["stage"].isEmpty ? "cancel":"withdraw",["id":r.id,"key":r["key"]])}catch{store.notice=error.localizedDescription}}
            }
        }message:{r in Text("\(r["key"]) · \(r.state)，已发出的消息不能撤回。")}
        .refreshable{await store.refresh()}
    }
}

struct SyncPage:View {
    @EnvironmentObject var store:Store
    @State private var signOut=false
    var body:some View{
        let s=store.snapshot?.sync ?? [:]
        List{
            if store.demo {
                Section("本机演示"){
                    Text("这里显示的是虚构的客户与交办记录。不会读取团队资料、联系客户或向团队提交数据。请勿输入真实资料。")
                    LabeledContent("演示客户",value:String(store.rows.count))
                }
            } else {
            Section("同步状态 · 奥克兰时间"){
                SyncLine()
                LabeledContent("Mac 生成资料",value:NZ.syncTime(NZ.parse(store.snapshot?.generated ?? "")))
                Button{Task{await store.refresh()}}label:{Label(store.busy ? "正在读取":"立即读取",systemImage:"arrow.clockwise")}
                    .disabled(store.busy || store.writing)
                Text("前台通常在每轮读取后等 5 秒，打开会话或交办后的 1 分钟内等 2 秒。后台、选片和提交时暂停。").font(.footnote).foregroundStyle(.secondary)
            }
            Section {
                if let api=store.snapshot?.api {
                    LabeledContent("最近接口事件",value:NZ.syncTime(api.event))
                    LabeledContent("测试来信验签",value:NZ.syncTime(api.test))
                    LabeledContent("平台到 Mac 估算",value:api.estimateLabel)
                    LabeledContent("本次登录首次看到",value:NZ.syncTime(store.firstTestRead))
                } else {
                    Text("尚无可核对的接口状态").foregroundStyle(.secondary)
                }
            } header:{Text("WhatsApp 接口 · 只读验收")}
              footer:{Text("测试不计入客户。接口检查仅核对服务状态。估算基于平台签名时间与 Mac 接收时间，不代表手机端到端耗时。首次看到的可能是旧记录。")}
            Section("网页实查与归档"){
                LabeledContent("网页实查",value:NZ.syncTime(NZ.parse(s.text("checked"))))
                if s.yes("partial"){Text("最近一轮仅做部分检查。").foregroundStyle(.secondary)}
                if !s.text("failedAt").isEmpty{
                    LabeledContent("检查未完成",value:NZ.syncTime(NZ.parse(s.text("failedAt"))))
                }
                LabeledContent("答复后再次来信",value:"\(store.rows.count) 位")
                LabeledContent("已关联号码",value:"\(store.rows.filter(\.linked).count) 位")
                if let matched=s["matched"] as? Int,let expected=s["expected"] as? Int {
                    LabeledContent("本轮归档原话",value:"\(matched) / \(expected)")
                }
                if let missing=s["missing"] as? Int,missing>0{Text("本轮缺 \(missing) 条原话").foregroundStyle(.orange)}
                if let unresolved=s["unresolved"] as? Int,unresolved>0{Text("另有 \(unresolved) 项待核").foregroundStyle(.orange)}
            }
            }
            if let cmd=store.pending,store.snapshot?.byID[cmd.key] != nil {
                Section("结果待核"){
                    ContactNumber(row:store.snapshot?.record(cmd.key))
                    Text("\(cmd.key) · 请先核对交办和同步记录，重试将沿用之前的操作编号。")
                    Button("按原编号重试"){
                        Task{do{try await store.retry()}catch{store.notice=error.localizedDescription}}
                    }.disabled(!store.healthy || store.writing || store.busy)
                }
            }
            Section("我的首页"){
                if let person=store.accountOwner {
                    LabeledContent("登录账号",value:person.title)
                } else if store.snapshot?.salesAvailable==true {
                    Picker("默认首页",selection:Binding(get:{store.home ?? .team},set:{store.selectHome($0)})){
                        ForEach(SalesScope.people){Text($0.title).tag($0)}
                        if store.home==nil {Text("全员").tag(SalesScope.team)}
                    }
                }
                ScopePicker()
                Text("切换查看范围不影响分工和权限。要转派客户，请到「记录跟进」修改负责人并提交。").font(.footnote).foregroundStyle(.secondary)
            }
            Section("团队工作台"){
                NavigationLink("全员交办和同步记录"){Activity(showTeam:true)}
                LabeledContent("ZCZ CRM",value:Bundle.main.object(forInfoDictionaryKey:"CFBundleShortVersionString") as? String ?? "测试")
                NavigationLink("隐私与支持"){PrivacyInfo()}
                if !store.demo {
                    Link("在浏览器打开备用工作台",destination:Store.teamHome)
                    Text("重新打开会自动验证登录。换人使用前请退出账号，清除此设备的登录与临时资料。").font(.footnote)
                }
                Button(store.demo ? "退出演示":"退出账号",role:.destructive){signOut=true}.disabled(store.writing)
            }
        }.navigationTitle("同步与账号")
        .confirmationDialog("退出并清除本机临时资料？",isPresented:$signOut){
            Button("退出",role:.destructive){store.logout()}
        }
    }
}

struct AssistantForm: View {
    @EnvironmentObject var store:Store
    @Environment(\.dismiss) var dismiss
    let client:Client
    @State var mode:String
    @State private var text=""
    @State private var issue=""
    @State private var files=[ReplyMedia]()
    @State private var importing=false
    @State private var gallery:GalleryRequest?
    @State private var selectedProviders=[NSItemProvider]()
    @State private var galleryOwner:GalleryRequest?
    @State private var importTask:Task<Void,Never>?
    @FocusState private var editing:Bool
    private func openGallery(){
        guard !importing,galleryOwner==nil,!recording,!working,mode=="reply",phase == .active else{return}
        do {
            let id=try store.openGallery(client,media:files)
            let ticket=GalleryRequest(id:id,session:store.session,key:client.id,previous:files.map(\.id))
            editing=false;issue="";selectedProviders=[];importing=true
            galleryOwner=ticket
            gallery=ticket
        } catch {issue=error.localizedDescription}
    }
    private func galleryClosed(){
        guard let ticket=galleryOwner else{return}
        let providers=selectedProviders
        selectedProviders=[];galleryOwner=nil
        guard store.closeGallery(ticket.id),ticket.session==store.session,ticket.key==client.id else {
            importing=false;issue="会话已变化，请重新选择。";return
        }
        Task {await store.refresh()}
        guard !providers.isEmpty else {importing=false;return}
        importTask=Task { @MainActor in
            defer {importTask=nil;importing=false}
            do {
                try Task.checkCancellation()
                guard providers.count+files.count<=6 else {throw CRMError.rejected("最多选择 6 张照片。")}
                var all=files
                for provider in providers {
                    guard store.session==ticket.session,mode=="reply",client.id==ticket.key,
                          files.map(\.id)==ticket.previous else {throw CRMError.conflict}
                    let export=try await PickedFile.load(provider)
                    try Task.checkCancellation()
                    all.append(ReplyMedia(key:ticket.key,kind:export.kind,bytes:export.bytes,thumbnail:export.thumbnail))
                    try ReplyMedia.validate(all,key:ticket.key)
                }
                try Task.checkCancellation()
                guard mode=="reply",client.id==ticket.key,files.map(\.id)==ticket.previous,
                      let recipient=store.snapshot?.record(ticket.key),recipient.verifiedPhone==client.verifiedPhone,
                      store.mediaDraft(ticket.key).map(\.id)==ticket.previous else {throw CRMError.conflict}
                try store.keepMedia(all,key:ticket.key,session:ticket.session)
                files=all;issue=""
            }catch {
                if !Task.isCancelled {issue=(error as? CRMError)?.localizedDescription ?? "无法读取所选附件，请重新选择。"}
            }
        }
    }
    @State private var recording=false
    @State private var submittingVoice:UUID?
    @Environment(\.scenePhase) private var phase
    private func submitSpeech(_ id:UUID,_ recognized:String,_ uncertain:Bool) {
        guard mode=="reply",phase == .active,!working,!importing,pendingID==nil,text.clean.isEmpty else {
            store.cancelVoice(id);issue="输入状态已变化，未提交语音。";return
        }
        working=true;submittingVoice=id
        let currentSession=store.session
        let attachments=files
        Task { @MainActor in
            defer {working=false;submittingVoice=nil}
            do {
                try await store.submitVoice(id,client:client,transcript:recognized,media:attachments,uncertain:uncertain)
                dismiss()
            } catch {
                guard store.session==currentSession else{return}
                if case CRMError.uncertain=error,store.pending?.key==client.id {pendingID=store.pending?.id}
                if let saved=store.draft(client,mode:"reply") {text=saved.text}
                issue=error.localizedDescription
            }
        }
    }
    private var hasFiles:Bool {mode=="reply" && !files.isEmpty}
    private var empty:Bool {text.clean.isEmpty && !hasFiles}
    private func discardDraft(){
        store.rememberDraft("",client:client,mode:mode)
        if mode=="reply" {try? store.keepMedia([],key:client.id,session:store.session)}
    }
    @State private var pendingID:String?
    @State private var working=false
    @State private var discard=false
    @State private var loadedMode=""
    @State private var restoredFromEarlier=false
    private func loadDraft(){
        guard loadedMode != mode else{return}
        let saved=store.draft(client,mode:mode)
        restoredFromEarlier=saved.map{$0.version != client.ver || $0.revision != client["revision"]} ?? false
        loadedMode=mode
        files=mode=="reply" ? store.mediaDraft(client.id):[]
        text=saved?.text ?? ""
        issue=""
    }
    var body: some View{
        let current=store.snapshot?.record(client.id)
        let changed = !client.matchesVersion(of:current)
        let lock=mode=="reply" ? current?.blocked(store.activity(for:client.id)) : nil
        let live=current ?? client
        let recorded=pendingID != nil && pendingID==store.confirmedOperation
        NavigationStack{
            Form {
                Section(client.id+" · "+client["market"]){
                    ContactNumber(row:current).textSelection(.enabled)
                    Text(live.adModel).font(.headline)
                    if !store.demo {SyncLine()}
                    if mode=="reply",let note=live.deliveryNote {
                        Text(note).font(.caption).foregroundStyle(.secondary)
                    }
                    if let last=store.snapshot?.inbox.first(where:{$0.id==client.id}) ?? InboxItem(live,incoming:true,missing:false) {
                        Text("最近来信 · "+last.at+" · 奥克兰").font(.caption).foregroundStyle(.secondary)
                        if !last.original.isEmpty {Text(last.original).font(.subheadline).lineLimit(3).textSelection(.enabled)}
                        Text(last.preview)
                            .font(.subheadline.bold()).lineLimit(3).textSelection(.enabled)
                    } else if !client["lastExcerpt"].isEmpty {
                        Text("摘录待核 · "+client["lastExcerpt"]).font(.subheadline)
                    }
                }
                Section{
                    Picker("操作",selection:$mode){
                        ForEach(["ask","draft","reply"],id:\.self){Text(modes[$0]!).tag($0)}
                    }.pickerStyle(.segmented).disabled(recording || importing || pendingID != nil)
                    if mode=="reply" && !store.demo {
                        let status=SalesReplyStatus(store.snapshot?.sync,healthy:store.healthy)
                        Label(hasFiles ? "附件提交后先核对车牌。请在交办查看进度。":status.message,systemImage:"info.circle")
                            .font(.subheadline).foregroundStyle(status == .enabled && !hasFiles ? Color.jade : Color.orange)
                    }
                    if let lock {
                        Label(lock,systemImage:"exclamationmark.circle").font(.subheadline).foregroundStyle(.orange)
                    }
                    if #available(iOS 26.0,*),mode=="reply",!store.demo {
                        VoiceControls(active:$recording,issue:$issue,client:client,text:text,files:files,
                            unavailable:importing || !store.healthy || changed || lock != nil || pendingID != nil,
                            submit:submitSpeech)
                    }
                    TextField(hasFiles ? "中文说明（选填）" : mode=="reply" ? "输入发给客户的中文原话":"用中文输入内容",text:$text,axis:.vertical)
                        .focused($editing)
                        .lineLimit(3...14).autocorrectionDisabled(mode=="reply")
                        .disabled(recording || pendingID != nil)
                        .onAppear{loadDraft()}
                        .onChange(of:mode){loadDraft()}
                        .onChange(of:text){
                            if loadedMode==mode && !working {store.rememberDraft(text,client:client,mode:mode)}
                        }
                    if mode=="reply" && !store.demo {
                        ReplyPicker(client:client,files:$files,importing:$importing,issue:$issue,open:openGallery)
                            .disabled(recording || pendingID != nil || changed)
                        if let importTask {
                            Button("取消读取附件"){importTask.cancel()}.buttonStyle(.borderless)
                        }
                    }
                    if restoredFromEarlier {
                        Text("已恢复之前的输入，客户资料有更新。").font(.footnote).foregroundStyle(.secondary)
                    }
                    if text.utf16.count>2000 {
                        Text("\(text.utf16.count) / 2400").font(.caption).foregroundStyle(.secondary)
                    }
                }footer:{
                    Text(store.demo ? "仅模拟处理，请勿输入真实资料。演示不会连接外部服务。" : mode=="reply" ? "按客户语言直译，不增删。排队中表示还没发出，请在交办里查看回执。" : "同意将你的指令与相关客户对话交给 OpenAI 辅助处理后再提交。仅供团队使用，不向客户发送。")
                }
                if changed{Text("档案已更新，请保留这段文字，核对新消息后重新打开。").foregroundStyle(.orange)}
                if store.demo && !store.problem.isEmpty{Text(store.problem).foregroundStyle(.red)}
                if recorded {
                    Text("刚才的交办已有记录。请查看交办进度，无需重复提交。").foregroundStyle(.secondary)
                } else if !issue.isEmpty {Text(issue).foregroundStyle(.red).textSelection(.enabled)}
                Section{
                    if mode=="reply" {ContactNumber(row:current)}
                    if working && !store.uploadProgress.isEmpty {ProgressView(store.uploadProgress)}
                    else if submittingVoice != nil {ProgressView("正在核对客户并提交文字")}
                    Button(pendingID != nil ? "按原编号重试交办" : store.demo ? "模拟提交 · 仅在本机" : mode=="reply" ? "代我回复 · "+client.id : mode=="draft" ? "提交拟稿":"提交问题"){
                        working=true
                        let fields=live.assistantFields(mode:mode,text:text)
                        let reply=mode=="reply"
                        let selected=reply ? files:[]
                        Task{
                            do{
                                guard client.matchesVersion(of:store.snapshot?.record(client.id)) else {throw CRMError.conflict}
                                if let pendingID {
                                    guard store.pending?.id==pendingID,store.pending?.key==client.id else {throw CRMError.uncertain}
                                    try await store.retry()
                                } else {
                                    try await store.submit("assistant",fields,approved:reply,media:selected)
                                }
                                if store.demo {store.rememberDraft("",client:client,mode:mode)}
                                dismiss()
                            }
                            catch{
                                if case CRMError.uncertain=error,store.pending?.key==client.id {pendingID=store.pending?.id}
                                issue=error.localizedDescription
                            }
                            working=false
                        }
                    }.disabled(recorded || recording || working || importing || (pendingID != nil && store.busy) || !store.healthy || lock != nil || changed || empty || text.utf16.count>2400)
                        .buttonStyle(.borderedProminent).controlSize(.large).frame(maxWidth:.infinity)
                }
            }
            .disabled(working)
            .onAppear{store.recentInteraction()}
            .onChange(of:phase){_,state in
                if state != .active,let id=submittingVoice {store.cancelVoice(id)}
            }
            .onDisappear{
                if let id=submittingVoice {store.cancelVoice(id)}
                if galleryOwner==nil {importTask?.cancel()}
            }
            .navigationTitle("中文助手").navigationBarTitleDisplayMode(.inline)
            .toolbar{ToolbarItem(placement:.cancellationAction){Button("取消"){if empty{dismiss()}else{discard=true}}.disabled(recording || working || importing)}}
            .interactiveDismissDisabled(recording || working || importing || !empty)
            .confirmationDialog("保留本次草稿？",isPresented:$discard){Button("保留草稿并关闭"){dismiss()};Button("放弃",role:.destructive){discardDraft();dismiss()}}
        }
        .fullScreenCover(item:$gallery,onDismiss:galleryClosed){ticket in
            SystemGallery(request:ticket){providers in
                guard gallery?.id==ticket.id,galleryOwner?.id==ticket.id else{return}
                selectedProviders=providers
                gallery=nil
            }.ignoresSafeArea().interactiveDismissDisabled()
        }
    }
}
