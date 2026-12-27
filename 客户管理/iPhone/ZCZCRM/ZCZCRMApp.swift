import SwiftUI
import UniformTypeIdentifiers

extension Color {
    static let jade=Color(red:0.03,green:0.51,blue:0.43)
    static let deep=Color(red:0.04,green:0.20,blue:0.22)
}

@main
struct ZCZCRMApp:App {
    @StateObject private var store=Store()
    @Environment(\.scenePhase) var phase

    var body: some Scene {
        WindowGroup {
            ZStack {
                VStack(spacing:8){
                    if !store.ready && !store.recovering {
                        if !store.signInStarted {
                            Welcome()
                        } else {
                            HStack{
                                Button("返回"){store.logout()}
                                Spacer()
                                Image("BrandLogo").resizable().scaledToFit().frame(width:34,height:34).accessibilityHidden(true)
                                Text("ZCZ Motors").font(.headline)
                                Spacer()
                                Button("重新登录"){store.logout();store.connect()}
                            }.padding(.horizontal)
                            if store.entering {
                                ProgressView("正在打开团队工作台").font(.footnote)
                            } else {
                                Text(store.problem.isEmpty ? "请使用获邀的 ChatGPT 账号登录" : store.problem)
                                    .font(.footnote).foregroundStyle(.secondary).multilineTextAlignment(.center)
                                Button("已完成登录，继续进入"){store.continueLogin()}
                                    .font(.subheadline.bold()).buttonStyle(.bordered).tint(.jade)
                                if !store.problem.isEmpty {
                                    Link("在浏览器打开备用工作台",destination:Store.teamHome).font(.footnote)
                                }
                            }
                        }
                    }
                    // The dedicated WebKit store retains only its own login context.
                    LoginWeb(web:store.web).id(ObjectIdentifier(store.web))
                        .frame(width:(store.ready || store.recovering || !store.signInStarted) ? 1:nil,height:(store.ready || store.recovering || !store.signInStarted) ? 1:nil)
                        .allowsHitTesting(store.signInStarted && !store.ready && !store.recovering).accessibilityHidden(store.ready || store.recovering || !store.signInStarted)
                }
                if store.ready || store.recovering {
                    if store.snapshot != nil {
                        Workspace().id(store.session)
                            .sheet(isPresented:Binding(get:{store.needsHome},set:{_ in})){HomeChoice()}
                    } else {
                        VStack(spacing:22){
                            if store.busy { ProgressView("正在核对团队资料") }
                            else {
                                Text(store.problem).multilineTextAlignment(.center)
                                Button("重新读取"){Task{await store.refresh()}}.buttonStyle(.borderedProminent)
                                Button("切换账号"){store.logout()}
                            }
                        }.padding()
                    }
                }
                if phase != .active {
                    Color.deep.ignoresSafeArea()
                    Label("ZCZ  ·  CRM",systemImage:"lock.fill").foregroundStyle(.white).font(.title2.bold())
                }
            }
            .environmentObject(store)
            .environment(\.locale,Locale(identifier:"zh_Hans"))
            .environment(\.timeZone,NZ.zone)
            .tint(.jade)
            #if targetEnvironment(simulator) && DEBUG
            .onAppear{
                if ProcessInfo.processInfo.arguments.contains("-ZCZLocalPreview") && !store.ready {store.enterDemo()}
            }
            #endif
            .onChange(of:phase){_,next in
                if next == .background {store.didBackground()}
            }
            .task(id:phase){
                guard phase == .active else{return}
                store.resume()
                await store.watchUpdates()
            }
            .alert("工作台",isPresented:Binding(get:{!store.notice.isEmpty},set:{if !$0 {store.notice=""}})){
                Button("知道了"){store.notice=""}
            } message:{Text(store.notice)}
        }
    }
}

struct PrivacyInfo:View {
    var body:some View {
        List{
            Section("团队资料"){
                Text("ZCZ CRM 供获邀员工管理车辆询盘。使用本人受邀的 ChatGPT 账号登录。团队站点通过账号标识与邮箱验证成员身份。登录密码由登录服务处理。")
                Text("工作台展示客户称呼、业务号码、市场、询盘、对话和翻译、报价需求、跟进记录及交办状态。获邀同事可以查看、编辑、导出和交办处理。")
            }
            Section("数据的使用与共享"){
                Text("业务资料保存在团队 Mac，并同步至由 OpenAI 托管的私有工作台。使用中文助手时，提交的内容和相关客户资料可交由 OpenAI 服务处理，用于翻译、拟稿与跟进。请先确保你有权处理这些资料，勿录入付款凭证、验证码或无关私人信息。")
                Text("语音代回使用本机普通话听写。只有你点「说中文」后才启用麦克风。点「结束并提交」后提交识别文字和已选附件，录音不保存、不上传。")
                Text("系统相册只交给 App 你选择的素材。点「代我回复」后，附件副本上传至私有工作台。附件须核对车牌。直发状态和译文请在交办中核对。点击打开对话会将目标号码交给相应服务。导出文件保存在你选择的位置。")
            }
            Section("保留与选择"){
                Text("设备保留登录会话和手动选择的默认首页。重新打开时会向站点核对访问权限。中文和已选附件草稿仅在本次运行中保留。处理视频会使用临时文件，导出结束即删除。退出账号会清除本机登录与临时资料，团队记录和另存的文件会保留。申请查看、更正、移除记录或撤销成员访问，请联系支持邮箱。")
                Text("演示数据仅存于本次运行的内存，退出演示时清除。App 不接入广告跟踪。")
            }
            Section("联系 ZCZ Motors"){
                Text("henry@example.invalid").textSelection(.enabled)
                Text("反馈问题时请注明 App 版本和出错时间，勿附密码、完整客户号码或客户对话。").font(.footnote)
            }
        }.navigationTitle("隐私与支持").navigationBarTitleDisplayMode(.inline)
    }
}
struct Welcome:View{
    @EnvironmentObject var store:Store
    @State private var privacy=false
    var body:some View{
        ScrollView {
            VStack(alignment:.leading,spacing:22) {
                Image("BrandLogo").resizable().scaledToFit().frame(width:100,height:100).accessibilityLabel("ZCZ Motors")
                VStack(alignment:.leading,spacing:8) {
                    Text("ZCZ CRM").font(.largeTitle.bold())
                    Text("车辆询盘与客户跟进").font(.title3).foregroundStyle(.secondary)
                }
                VStack(alignment:.leading,spacing:16){
                    Label("查看本人来信、待办和双语对话",systemImage:"bubble.left.and.bubble.right")
                    Label("按车型、市场和等级查找客户",systemImage:"person.2")
                    Label("核对每日新增和到期跟进",systemImage:"calendar")
                    Label("中文直译回复，追踪交办结果",systemImage:"text.bubble")
                }.font(.subheadline).frame(maxWidth:.infinity,alignment:.leading).padding(18)
                    .background(Color.jade.opacity(0.08),in:RoundedRectangle(cornerRadius:18))
                if !store.problem.isEmpty{
                    Text(store.problem).font(.subheadline).foregroundStyle(.orange)
                    Link("在浏览器打开备用工作台",destination:Store.teamHome)
                }
                VStack(spacing:12){
                    Button{store.connect()}label:{Text("使用受邀账号登录").frame(maxWidth:.infinity)}.buttonStyle(.borderedProminent)
                    Text("仅在本人设备登录。下次打开会自动验证会话，换人使用前请先退出账号。").font(.caption).foregroundStyle(.secondary)
                    Button{store.enterDemo()}label:{Text("体验演示 · Demo").frame(maxWidth:.infinity)}.buttonStyle(.bordered)
                    Text("演示只含虚构客户，退出后清空。").font(.caption).foregroundStyle(.secondary)
                }.controlSize(.large)
                Button("隐私与支持"){privacy=true}.frame(maxWidth:.infinity).font(.footnote.weight(.medium))
            }.padding(.horizontal,24).padding(.vertical,36)
        }.sheet(isPresented:$privacy){
            NavigationStack{PrivacyInfo().toolbar{ToolbarItem(placement:.confirmationAction){Button("完成"){privacy=false}}}}
        }
    }
}

struct HomeChoice:View {
    @EnvironmentObject var store:Store
    var body:some View {
        NavigationStack{
            List{
                Section{
                    ForEach(SalesScope.people){person in
                        Button {store.selectHome(person)} label:{
                            HStack{
                                VStack(alignment:.leading,spacing:6){
                                    Text(person.title).font(.headline)
                                    if person == .henry {Text("五菱、中兴、福顺等").font(.footnote).foregroundStyle(.secondary)}
                                    if person == .frank {Text("包括蒙古和塔吉克斯坦的二手车").font(.footnote).foregroundStyle(.secondary)}
                                }
                                Spacer()
                                Image(systemName:"chevron.right").foregroundStyle(.secondary)
                            }.padding(.vertical,8)
                        }
                    }
                } header:{Text("先选择自己的名字")} footer:{
                    Text("这台手机会记住本次登录的默认首页。随时可以查看其他人、全员和待分配的客户，三人的权限相同。")
                }
            }.navigationTitle("我的首页")
        }.interactiveDismissDisabled()
    }
}

struct ScopePicker:View {
    @EnvironmentObject var store:Store
    var body:some View {
        if let data=store.snapshot,data.salesAvailable {
            let grouped=Dictionary(grouping:data.rows,by:\.salesScope)
            let mine=store.home==store.scope
            VStack(alignment:.leading,spacing:4){
                HStack{
                    Menu{
                        Picker("查看范围",selection:Binding(get:{store.scope},set:{store.viewing=$0})){
                            ForEach(SalesScope.allCases){scope in
                                let count=scope == .team ? data.rows.count:grouped[scope]?.count ?? 0
                                Text(scope.title + (scope==store.home ? "（我）" : "") + " · \(count)").tag(scope)
                            }
                        }
                    }label:{
                        HStack(spacing:6){
                            Image(systemName:mine ? "person.crop.circle.fill" : "person.2.fill")
                            Text(store.scope.title)
                            Image(systemName:"chevron.down").font(.caption.bold())
                        }.font(.headline)
                    }.buttonStyle(.borderless)
                    Spacer(minLength:4)
                    if mine || store.home==nil {
                        Text("\(store.visibleRows.count) 位客户").font(.caption).foregroundStyle(.secondary)
                    } else {
                        Button("回到我的"){store.viewing=nil}.font(.subheadline.bold()).buttonStyle(.borderless)
                    }
                }
                if !data.salesComplete {Text("分工未齐，缺少分工的客户列入待分配。").font(.caption).foregroundStyle(.orange)}
            }
        } else {
            Label("分工待同步，当前显示全员资料。",systemImage:"clock").font(.footnote).foregroundStyle(.orange)
        }
    }
}

struct ContactNumber:View {
    @Environment(\.scenePhase) private var phase
    let row:Client?
    var body:some View {
        Text(verbatim:phase == .active ? row?.phoneLabel ?? "号码待核":"号码已隐藏")
            .font(.subheadline.monospacedDigit().weight(.semibold))
            .foregroundStyle(row?.linked==true ? Color.jade:Color.secondary)
            .lineLimit(1).minimumScaleFactor(0.68)
            .privacySensitive()
    }
}

struct SalesLine:View {
    let row:Client
    var body:some View {
        if row.salesKnown {
            Text([row.salesLabel,row.salesStage,row.translationMissing>0 ? "\(row.translationMissing) 条待译":""]
                .filter{!$0.isEmpty}.joined(separator:"  ·  "))
                .font(.caption.weight(.semibold)).foregroundStyle(row.handoff ? Color.orange : Color.jade)
        }
    }
}

private struct ExactContact:View {
    let contacts:[Client]
    var body:some View {
        Section("全员及历史客户 · \(contacts.count) 位"){
            if contacts.isEmpty {
                Text("没有匹配档案，请核对尾号或完整号码。").foregroundStyle(.secondary)
            } else if contacts.count>1 {
                Text("有多个匹配，请核对完整号码和代号后选择客户。").font(.footnote).foregroundStyle(.orange)
            }
            ForEach(contacts){row in
                NavigationLink{ClientDetail(key:row.id,explicitLookup:true)} label:{
                    VStack(alignment:.leading,spacing:5){
                        ContactNumber(row:row)
                        Text([row.id,row["alias"],row["market"]].filter{!$0.isEmpty}.joined(separator:" · ")).font(.headline)
                        Text([row.adModel,row.salesLabel].filter{!$0.isEmpty}.joined(separator:" · ")).font(.subheadline)
                        Text(row.lookupOnly ? "历史档案 · 仅供查阅":"查看完整对话").font(.caption).foregroundStyle(.secondary)
                    }
                }
            }
        }
    }
}

struct LatestMessages:View {
    @EnvironmentObject var store:Store
    @State private var filter=0
    @State private var onlyHandoff=false
    @State private var search=""
    var body:some View {
        let numbers=store.snapshot?.numberLookup(search)
        let data=SalesInbox(store.snapshot,scope:store.scope,search:numbers==nil ? search:"")
        let personal=filter==0
        let visibleTasks=onlyHandoff && filter==1 ? data.replies:data.tasks
        let tasks=personal ? Array(visibleTasks.prefix(3)):visibleTasks
        let pinned=Set(tasks.map(\.id))
        let items=personal ? data.incoming.filter{!pinned.contains($0.id)} : filter==3 ? data.latest:data.incoming
        List {
            if numbers==nil {
                Section {
                    ScopePicker()
                    if store.scope == .unassigned {
                        NavigationLink("查看所有待分配客户"){Directory()}
                    }
                    Picker("消息范围",selection:$filter){
                        Text("首页").tag(0)
                        Text("待办 \(data.tasks.count)").tag(1)
                        Text("客户来信").tag(2)
                        Text("双方最新").tag(3)
                    }.pickerStyle(.segmented)
                    VStack(alignment:.leading,spacing:4) {
                        SyncLine()
                        if !store.demo {
                            if store.snapshot?.salesAvailable==true {
                                Text("仅显示我方答复首问后，客户又发来消息的对话。").font(.caption).foregroundStyle(.secondary)
                            }
                        }
                    }
                }
            }
            if let numbers {ExactContact(contacts:numbers)}
            if numbers==nil && (personal || filter==1) {
                Section {
                    if tasks.isEmpty {
                        Text(onlyHandoff && !personal ? "没有待人工回复的客户" : "暂无匹配待办").foregroundStyle(.secondary)
                    }
                    ForEach(tasks){task in
                        NavigationLink(value:task.id){TaskLine(task:task)}
                    }
                    if personal && data.tasks.count>tasks.count {
                        Button("查看全部 \(data.tasks.count) 项待办"){filter=1;onlyHandoff=false}
                    }
                } header:{
                    HStack{
                        Text(personal ? "待办 · \(data.tasks.count)" : "待办 · \(tasks.count)")
                        Spacer()
                        if !data.replies.isEmpty || (onlyHandoff && !personal) {
                            Button(onlyHandoff && !personal ? "显示全部待办" : "待人工回复 \(data.replies.count)"){
                                onlyHandoff=personal || !onlyHandoff
                                filter=1
                            }.font(.caption.bold())
                        }
                    }
                }
            }
            if numbers==nil && filter != 1 {
                Section("\(filter==3 ? "双方最新" : personal && !tasks.isEmpty ? "其他来信" : "最近来信") · \(items.count) 位客户"){
                    if items.isEmpty {
                        if personal && !tasks.isEmpty {Button("查看全部来信"){filter=2}}
                        else {ContentUnavailableView("暂无匹配消息",systemImage:"bubble.left.and.bubble.right")}
                    }
                    ForEach(items){item in
                        NavigationLink(value:item.id){InboxLine(item:item)}
                    }
                }
            }
        }
        .navigationTitle(store.home==store.scope ? "我的消息" : "工作台")
        .navigationBarTitleDisplayMode(.inline)
        .navigationDestination(for:String.self){key in ClientDetail(key:key)}
        .searchable(text:$search,prompt:"尾号、完整号码、代号、车型或对话")
        .toolbar{
            ToolbarItem(placement:.topBarLeading){NavigationLink{DemandPage()}label:{Label("需求",systemImage:"list.clipboard")}.labelStyle(.titleAndIcon)}
            ToolbarItem(placement:.topBarTrailing){
                NavigationLink{InquiryDays()}label:{Label("每日新增",systemImage:"calendar.badge.plus")}
            }
        }
        .onChange(of:store.scope){search="";filter=0;onlyHandoff=false}
        .onAppear{store.recentInteraction()}
        .onChange(of:filter){store.recentInteraction();if filter != 1 {onlyHandoff=false}}
        .refreshable{await store.refresh()}
    }
}

private struct TaskLine:View {
    let task:SalesTask
    var body:some View {
        let row=task.client
        let time=task.at.isEmpty ? "来信时间待核":task.at
        let restricted=row["replyAccess"]=="blocked" || row.raw.yes("lastProtected") || row["lastCheck"]=="protected"
        let restriction=row["guard"].isEmpty ? restricted ? "受保护 · 先核对原会话":"" : row["guard"]
        VStack(alignment:.leading,spacing:5) {
            HStack(alignment:.firstTextBaseline){
                GradeBadge(row:row)
                Text(row.id).font(.subheadline.bold())
                Text(task.title).font(.caption.bold()).foregroundStyle(row.handoff ? Color.orange : Color.jade)
                Spacer(minLength:3)
                Text(time).font(.caption2.monospacedDigit()).foregroundStyle(.secondary)
            }
            ContactNumber(row:row)
            Text([row.salesKnown ? row.salesScope.rawValue:"",row["market"],row.adModel].filter{!$0.isEmpty}.joined(separator:" · "))
                .font(.caption).foregroundStyle(.secondary).lineLimit(2)
            if !restriction.isEmpty {Text(restriction).font(.caption.bold()).foregroundStyle(.orange)}
            if let incoming=task.incoming {
                Text(incoming.preview)
                    .font(.subheadline).lineLimit(2)
                if !incoming.original.isEmpty {Text(incoming.original).font(.footnote).foregroundStyle(.secondary).lineLimit(2)}
            }
            if task.rank==3 && !row.demandNext.isEmpty {Text(row.demandNext).font(.subheadline).lineLimit(2)}
        }.padding(.vertical,2)
    }
}

private struct InboxLine:View {
    let item:InboxItem
    var body:some View{
        let row=item.client
        VStack(alignment:.leading,spacing:6){
            HStack(alignment:.firstTextBaseline){
                GradeBadge(row:row)
                Text(row["alias"].isEmpty ? row.id : row["alias"]).font(.headline).lineLimit(1)
                Spacer(minLength:4)
                Text(item.at).font(.caption.monospacedDigit()).foregroundStyle(.secondary)
            }
            ContactNumber(row:row)
            Text([row["alias"].isEmpty ? "":row.id,row["market"],row.adModel].filter{!$0.isEmpty}.joined(separator:" · "))
                .font(.caption).foregroundStyle(.secondary).lineLimit(2)
            SalesLine(row:row)
            HStack{
                Label(item.speaker,systemImage:item.side=="in" ? "arrow.down.left.circle.fill" : item.side=="out" ? "arrow.up.right.circle":"questionmark.circle")
                    .foregroundStyle(item.side=="in" ? Color.jade : Color.secondary)
                if row.salesStage.isEmpty || !["待回","待核"].contains(item.status) {
                    Text(item.status).foregroundStyle(item.needsReply ? Color.orange : Color.secondary)
                }
            }.font(.caption.bold())
            if !item.attachmentSummary.isEmpty {
                Text(item.attachmentSummary).font(.subheadline.bold()).foregroundStyle(Color.jade).lineLimit(2)
            }
            if !item.translation.isEmpty {Text(item.translation).font(.body).lineLimit(3)}
            if !item.original.isEmpty {
                Text(item.original).font(.subheadline).foregroundStyle(.secondary).lineLimit(3)
                if item.translation.isEmpty {Text("译文待补").font(.caption).foregroundStyle(.secondary)}
            } else if item.translation.isEmpty && item.attachmentSummary.isEmpty {
                Text(item.excerpt.isEmpty ? "正文待核，请查原会话" : "摘录待核 · "+item.excerpt)
                    .font(.subheadline).foregroundStyle(.secondary).lineLimit(2)
            } else if item.attachmentSummary.isEmpty {Text("原文未留存").font(.caption).foregroundStyle(.secondary)}
        }.padding(.vertical,5)
    }
}

struct Workspace: View {
    @EnvironmentObject var store:Store
    @State private var section=0
    var body:some View{
        VStack(spacing:0) {
            if store.demo {
                HStack{
                    Label("演示 · 仅本机虚构资料",systemImage:"rectangle.on.rectangle").font(.caption.bold())
                    Spacer()
                    Button("退出演示"){store.logout()}.font(.subheadline.bold())
                }.padding(.horizontal).padding(.vertical,7).background(Color.jade.opacity(0.1))
            }
            TimelineView(.periodic(from:.now,by:1)){_ in
                if !store.healthy {
                    HStack(spacing:10){
                        Image(systemName:"exclamationmark.triangle.fill").foregroundStyle(.orange)
                        VStack(alignment:.leading,spacing:2){
                            Text("当前显示上次读取的资料").font(.subheadline.bold())
                            Text("奥克兰 \(store.lastRead.map(NZ.dateTime)?.replacingOccurrences(of:"T",with:" ") ?? "时间待核") · 暂停提交、导出和跳转")
                                .font(.caption).foregroundStyle(.secondary)
                        }
                        Spacer(minLength:2)
                        Button(store.busy ? "读取中" : "重试"){Task{await store.refresh()}}
                            .disabled(store.busy || store.writing).font(.subheadline.bold())
                    }.padding(.horizontal).padding(.vertical,8).background(.regularMaterial)
                }
            }
            TabView(selection:$section) {
                NavigationStack{LatestMessages()}.tag(0).tabItem{Label("消息",systemImage:"bubble.left.and.bubble.right.fill")}
                .badge(store.visibleRows.filter(\.handoff).count)
                NavigationStack{Directory()}.tag(1).tabItem{Label("客户",systemImage:"person.2.fill")}
                NavigationStack{Reminders()}.tag(2).tabItem{Label("跟进",systemImage:"calendar.badge.clock")}
                NavigationStack{Activity()}.tag(3).tabItem{Label("交办",systemImage:"tray.full.fill")}
                    .badge(store.jobs.filter{store.includes($0) && ["needs_info","uncertain"].contains($0["state"])}.count)
                NavigationStack{SyncPage()}.tag(4).tabItem{Label("同步",systemImage:"arrow.triangle.2.circlepath")}
            }
            #if targetEnvironment(simulator) && DEBUG
            .onAppear{
                if store.demo,let idx=ProcessInfo.processInfo.arguments.firstIndex(of:"-ZCZLocalPreview"),
                    let tab=Int(ProcessInfo.processInfo.arguments.dropFirst(idx+1).first ?? ""), (0...4).contains(tab) {section=tab}
            }
            #endif
        }
    }
}
struct SyncLine: View {
    @EnvironmentObject var store:Store
    var body:some View {
        if store.demo {
            Text("演示资料 · 不连接真实工作台").font(.caption).foregroundStyle(.secondary)
        } else {
            TimelineView(.periodic(from:.now,by:1)){clock in
                let s=store.snapshot?.sync ?? [:],stamp=s.text("checked")
                let api=store.snapshot?.api
                let checked=api?.checked ?? NZ.parse(stamp)
                let source=api == nil ? "网页实查":"接口检查"
                let partial=api == nil && s.yes("partial") ? " · 部分检查":""
                VStack(alignment:.leading,spacing:3){
                    Label("\(source)  \(NZ.syncTime(checked))\(partial)",systemImage:"clock.arrow.circlepath")
                        .fontWeight(.medium).foregroundStyle(.secondary)
                    Text("手机读取  \(NZ.syncTime(store.lastRead)) · 奥克兰").foregroundStyle(.secondary)
                    if let checked {
                        if let late=NZ.delay(checked,now:clock.date) {
                            Text(source+" · "+late).bold().foregroundStyle(.orange)
                        }
                    } else {
                        Text("WhatsApp 实查时间待核").foregroundStyle(.orange)
                    }
                    if let read=store.lastRead,clock.date.timeIntervalSince(read)>60 {
                        Text("手机超过 60 秒未成功读取").bold().foregroundStyle(.orange)
                    }
                    if api==nil && !s.text("failedAt").isEmpty {
                        Text("最近一次网页检查未完成").foregroundStyle(.orange)
                    }
                    if !store.problem.isEmpty {Text(store.problem).foregroundStyle(.red)}
                }.font(.caption).monospacedDigit()
            }
        }
    }
}
struct ListExport: FileDocument {
    static var readableContentTypes:[UTType]{[.commaSeparatedText,.plainText]}
    var text:String
    init(_ string:String){text=string}
    init(configuration:ReadConfiguration)throws{throw CRMError.invalid}
    func fileWrapper(configuration:WriteConfiguration)throws->FileWrapper{FileWrapper(regularFileWithContents:Data(text.utf8))}
}
struct ExportButton:View {
    @EnvironmentObject var store:Store
    var isCSV=true
    let content:()->String
    @State private var showing=false
    @State private var document:ListExport?
    @State private var problem=""
    var body:some View{
        Button{
            guard !store.demo,store.healthy else {problem="请先刷新工作台，再导出资料。";return}
            document=ListExport(content());showing=true
        }label:{Label(isCSV ? "导出筛选名单" : "导出该客对话",systemImage:"square.and.arrow.up")}
        .disabled(!store.healthy || store.demo)
        .fileExporter(isPresented:$showing,document:document,contentType:isCSV ? .commaSeparatedText : .plainText,defaultFilename:isCSV ? "ZCZ-客户名单" : "ZCZ-对话"){
            if case .failure=$0 {problem="未能导出，请检查保存位置。"}
            document=nil
        }
        .alert("导出",isPresented:Binding(get:{!problem.isEmpty},set:{_ in problem=""})){Button("知道了"){}}message:{Text(problem)}
    }
}
struct GradeBadge:View {
    let row:Client
    var body:some View {
        Text(row.grade.shown).font(.caption.bold()).frame(minWidth:22,minHeight:22)
            .background(row.grade=="A" ? Color.orange.opacity(0.18):Color.jade.opacity(0.13),in:RoundedRectangle(cornerRadius:6))
            .accessibilityLabel("客户等级 "+row.grade.shown)
    }
}
struct GradeFilter:View {
    let rows:[Client]
    @Binding var grade:String
    var body:some View {
        let counts=Dictionary(grouping:rows,by:\.grade)
        Picker("客户等级",selection:$grade){
            Text("共 \(rows.count)").tag("")
            ForEach(grades,id:\.self){g in Text("\(g) \(counts[g]?.count ?? 0)").tag(g)}
        }.pickerStyle(.segmented)
    }
}
struct ClientLine:View{
    let row:Client
    var body:some View{
        NavigationLink{ClientDetail(key:row.id)}label:{
            VStack(alignment:.leading,spacing:7){
                HStack{
                    GradeBadge(row:row)
                    Text(row.name).font(.headline).lineLimit(1)
                    Text(row["market"]).font(.caption).foregroundStyle(.secondary)
                    Spacer()
                    Text(row.status).font(.caption.bold()).foregroundStyle(row.pending ? Color.orange : Color.jade)
                }
                SalesLine(row:row)
                ContactNumber(row:row)
                Text(row["model"]).font(.subheadline.bold()).lineLimit(1)
                Text(row["lastExcerpt"].isEmpty ? row["need"] : row["lastExcerpt"]).font(.subheadline).foregroundStyle(.secondary).lineLimit(2)
                HStack{
                    if !row["alias"].isEmpty {Text(row.id)}
                    if !row["due"].isEmpty{Text("复查 "+row["due"]+" "+row["dueTime"])}
                    Spacer()
                    Text(row["owner"])
                }.font(.caption2).foregroundStyle(.secondary)
            }.padding(.vertical,4)
        }
    }
}
struct Directory:View {
    @EnvironmentObject var store:Store
    @State private var search=""
    @State private var grade=""
    @State private var group=""
    @State private var market=""
    @State private var add=false
    @State private var latest=false
    @State private var lastTurn=""
    private var filtered:[Client] {
        let q=ClientSearch(search)
        let unmatched=Set(store.snapshot?.sync["unmatchedKeys"] as? [String] ?? [])
        let found=store.visibleRows.filter{r in
            (lastTurn.isEmpty || r["lastCheck"]==lastTurn || (lastTurn=="gap" && unmatched.contains(r.id))) &&
            (market.isEmpty || market==r["code"]) &&
            (group.isEmpty || group==r["category"] || (group=="focus" && r.pending) ||
             (group=="star" && store.favorites.contains(r.id)) || (group=="last" && r["lastSide"]=="in")) &&
            q.matches(r,index:r.searchIndex)
        }
        return found.sorted { a,b in
            if !latest && a.pending != b.pending {return a.pending}
            if !latest && a.gradeRank != b.gradeRank {return a.gradeRank<b.gradeRank}
            return a["lastAt"]==b["lastAt"] ? a.id<b.id : a["lastAt"]>b["lastAt"]
        }
    }
    var body:some View{
        let numbers=store.snapshot?.numberLookup(search)
        let candidates=filtered
        let results=candidates.filter{grade.isEmpty || grade==$0.grade}
        List{
            if numbers==nil {
                Section{
                    ScopePicker()
                    SyncLine()
                    DemandLink()
                    NavigationLink{InquiryDays()}label:{Label("每日新增",systemImage:"calendar.badge.plus")}
                    GradeFilter(rows:candidates,grade:$grade)
                    HStack{
                        Picker("市场",selection:$market){
                            Text("全部市场").tag("")
                            ForEach(Set(store.visibleRows.map{$0["code"]}).sorted(),id:\.self){country in
                                Text((store.rows.first{$0["code"]==country}?["market"] ?? "")+" +"+country).tag(country)
                            }
                        }.labelsHidden()
                        Spacer()
                        Picker("队列",selection:$group){
                            Text("所有状态").tag("")
                            Text("待办").tag("focus")
                            Text("客户末句").tag("last")
                            Text("星标客户").tag("star")
                            ForEach(categories,id:\.self){Text(categoryNames[$0]!).tag($0)}
                        }.labelsHidden()
                    }
                }
            }
            if let numbers {ExactContact(contacts:numbers)}
            else {
                if !lastTurn.isEmpty {
                    Button("清除末句筛选"){lastTurn=""}
                }
                Section("共 \(results.count) 位 · "+(latest ? "最近互动" : "待办与等级优先")){
                    if results.isEmpty {Text("没有匹配客户").foregroundStyle(.secondary)}
                    ForEach(results){ClientLine(row:$0)}
                }
            }
        }
        .navigationTitle("跟进工作台")
        .onChange(of:store.scope){search="";market="";grade="";group="";lastTurn=""}
        .searchable(text:$search,prompt:"尾号、完整号码、代号、车型或对话")
        .toolbar{
            ToolbarItem(placement:.topBarLeading){Menu{
                Toggle("最近互动优先",isOn:$latest)
                Picker("按末句筛选",selection:$lastTurn){
                    Text("不限末句").tag("")
                    Text("未见后续回复").tag("reply")
                    Text("末句待核").tag("verify")
                    Text("受保护").tag("protected")
                    Text("本轮归档待核").tag("gap")
                }
                Button("清除筛选"){search="";market="";grade="";group="";lastTurn=""}
            }label:{Image(systemName:"slider.horizontal.3")}}
            ToolbarItem(placement:.topBarTrailing){ExportButton{Export.csv(results)}}
            if !store.demo {ToolbarItem(placement:.primaryAction){Button("新增客户",systemImage:"plus"){add=true}}}
        }
        .sheet(isPresented:$add){EditClient(client:nil)}
        .refreshable{await store.refresh()}
    }
}
struct InquiryDays:View {
    @EnvironmentObject var store:Store
    @State private var day=Date()
    @State private var scope="dated"
    @State private var grade=""
    var body:some View {
        let date=NZ.day(day)
        let results=InquiryResults(store.visibleRows,date:date,scope:scope,grade:grade)
        let visible=results.visible
        List{
            Section{
                ScopePicker()
                DatePicker("奥克兰日期",selection:$day,in:...Date(),displayedComponents:.date)
                HStack(spacing:12){
                    VStack(alignment:.leading){Text("当日新增").font(.caption);Text(String(results.dayCount)).font(.largeTitle.bold())}
                    Spacer()
                    Button("前一天"){day=NZ.calendar.date(byAdding:.day,value:-1,to:day) ?? day}
                    Button("后一天"){day=min(Date(),NZ.calendar.date(byAdding:.day,value:1,to:day) ?? day)}.disabled(date>=NZ.day())
                    Button("今天"){day=Date()}
                }.buttonStyle(.borderless)
                Picker("首询状态",selection:$scope){
                    Text("当日首询").tag("dated");Text("日期待核").tag("unknown");Text("不计入").tag("excluded")
                }.pickerStyle(.segmented)
                GradeFilter(rows:results.selected,grade:$grade)
                Text(scope=="dated" ? "仅统计我方答复后再次来信的客户，按首次询车日期计入。" : "此处显示全部日期的独立记录，不计入当日新增。").font(.footnote).foregroundStyle(.secondary)
            }
            Section("匹配 \(visible.count) 位"){
                if visible.isEmpty {Text("当前范围内暂无客户").foregroundStyle(.secondary)}
                ForEach(visible){ClientLine(row:$0)}
            }
        }
        .navigationTitle("每日新增")
        .onChange(of:date){scope="dated"}
        .toolbar{ExportButton{Export.csv(visible)}}
        .refreshable{await store.refresh()}
    }
}
struct Reminders:View {
    @EnvironmentObject var store:Store
    @State private var mode="due"
    var body:some View{
        let today=NZ.day()
        let rows=store.visibleRows.filter {r in
            mode=="due" ? r.due(on:today) : mode=="calls" ? !r["call"].isEmpty || !r["callAt"].isEmpty : !r["due"].isEmpty
        }.sorted{a,b in mode=="calls" ? a["callAt"]<b["callAt"] : a["due"]+a["dueTime"] < b["due"]+b["dueTime"]}
        List{
            ScopePicker()
            Picker("跟进范围",selection:$mode){
                Text("到期复查").tag("due");Text("全部复查").tag("all");Text("通话安排").tag("calls")
            }.pickerStyle(.segmented)
            Section("\(rows.count) 位 · 奥克兰时间"){
                ForEach(rows){row in
                    VStack(alignment:.leading){
                        if mode=="calls"{Text(row["call"]+" "+row["callAt"].minute).foregroundStyle(Color.jade).font(.caption)}
                        ClientLine(row:row)
                        Text(row["next"]).font(.footnote).lineLimit(2)
                    }
                }
            }
        }.navigationTitle("跟进提醒").refreshable{await store.refresh()}
    }
}
