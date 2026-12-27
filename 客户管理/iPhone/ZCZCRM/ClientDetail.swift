import SwiftUI

private enum DetailSheet:String {case edit,ask,reply,phone,transcript}
private struct Presented:Identifiable {
    let row:Client
    let action:DetailSheet
    var id:String{row.id+action.rawValue}
}
struct ClientDetail:View{
    @EnvironmentObject var store:Store
    let key:String
    let explicitLookup:Bool
    private var selected:Client? {
        explicitLookup ? store.snapshot?.record(key) : store.snapshot?.byID[key]
    }
    @State private var page:String
    @State private var original=true
    @State private var keyword=""
    @State private var modal:Presented?
    init(key:String,page:String="完整对话",explicitLookup:Bool=false){
        self.key=key;self.explicitLookup=explicitLookup
        _page=State(initialValue:page)
    }
    private func open(_ sheet:DetailSheet,_ row:Client){modal=Presented(row:row,action:sheet)}
    var body: some View{
        Group{
            if let row=selected {
                VStack(alignment:.leading,spacing:8){
                    VStack(alignment:.leading,spacing:6){
                        ContactNumber(row:row).textSelection(.enabled)
                        Text(row["market"]+"  ·  "+row["model"]).font(.headline)
                        SalesLine(row:row)
                        SyncLine()
                        if let job=store.activity(for:key).first(where:{$0["mode"]=="reply"}) {
                            NavigationLink{Activity(client:key)}label:{
                                HStack{
                                    Image(systemName:job.sent ? "checkmark.circle":"clock")
                                    Text("最近代回 · "+job.state)
                                    Spacer()
                                    Text(job["updated"].minute).monospacedDigit()
                                    Image(systemName:"chevron.right")
                                }.font(.caption.weight(.medium))
                            }
                        }
                        Picker("详情",selection:$page){
                            ForEach(["完整对话","客户摘要","跟进","资料"],id:\.self){Text($0).tag($0)}
                        }.pickerStyle(.segmented)
                    }.padding(.horizontal)
                    if page=="完整对话" {Conversation(row:row,original:$original,keyword:$keyword)}
                    else {ClientFacts(row:row,page:page,openPhone:{open(.phone,row)})}
                    if row.lookupOnly {
                        Label("历史档案 · 仅供查阅",systemImage:"lock").font(.footnote).foregroundStyle(.secondary)
                            .frame(maxWidth:.infinity).padding(.bottom,6)
                    } else {
                        HStack {
                            Button("记录跟进"){open(.edit,row)}.buttonStyle(.bordered)
                            Spacer()
                            Button("中文助手"){open(.ask,row)}.buttonStyle(.bordered)
                            Button("代我回复"){open(.reply,row)}.buttonStyle(.borderedProminent)
                        }.padding(.horizontal).padding(.bottom,5).font(.subheadline.bold())
                    }
                }
                .navigationTitle(row.id+" · "+row.status)
                .navigationBarTitleDisplayMode(.inline)
                .toolbar{
                    if !row.lookupOnly {
                    ToolbarItem(placement:.primaryAction){Menu{
                        if !row.raw.directOnly {
                            Button(store.favorites.contains(key) ? "取消星标":"星标客户"){
                                if !store.favorites.insert(key).inserted {store.favorites.remove(key)}
                            }
                        }
                        if !store.demo {Button("关联 WhatsApp"){open(.phone,row)}}
                        Button("补录对话"){open(.transcript,row)}
                    }label:{Image(systemName:"ellipsis.circle")}}
                    ToolbarItem(placement:.topBarTrailing){
                        ExportButton(isCSV:false){
                            row.messages.filter(\.showInConversation).map(\.archiveText).joined(separator:"\n\n")
                        }.disabled(!store.healthy)
                    }
                    }
                }
                .sheet(item:$modal){sheet in
                    switch sheet.action {
                    case .ask,.reply:AssistantForm(client:sheet.row,mode:sheet.action.rawValue)
                    case .edit:EditClient(client:sheet.row)
                    case .phone,.transcript:MoreForm(client:sheet.row,phone:sheet.action == .phone)
                    }
                }
            } else {ContentUnavailableView("该客户已不在当前工作台",systemImage:"person.crop.circle.badge.questionmark")}
        }
        .onAppear{store.recentInteraction()}
        .onChange(of:selected?.lookupOnly){_,locked in if locked==true {modal=nil}}
        .onChange(of:selected != nil){_,visible in
            if !visible {modal=nil;keyword=""}
        }
    }
}
struct Conversation:View{
    @EnvironmentObject var store:Store
    let row:Client
    @Binding var original:Bool
    @Binding var keyword:String
    @State private var preview:HistoryRequest?
    var body:some View{
        let query=ClientSearch(keyword)
        let lines=row.messages.filter{m in
            m.showInConversation && (query.terms.isEmpty ||
                query.matches(ClientSearch.index([m["original"],m.hasTranslation ? m["zh"] : ""]+m.attachmentLabels)))
        }
        VStack(spacing:0){
            HStack {
                TextField("搜索原文或中文",text:$keyword).textFieldStyle(.roundedBorder)
                Button(original ? "只看中文":"双语对照"){original.toggle()}.font(.footnote.bold())
            }.padding(.horizontal).padding(.bottom,6)
            Text("双方已归档记录 · 历史未核完整 · 奥克兰时间")
                .font(.caption2).foregroundStyle(.secondary).padding(.bottom,5)
            ScrollView {
                LazyVStack(spacing:14){
                    if lines.isEmpty{ContentUnavailableView("暂无匹配的逐句对话",systemImage:"text.bubble",description:Text("可到客户摘要查看其他记录"))}
                    ForEach(lines){m in
                        let out=m.outgoing
                        VStack(alignment:out ? .trailing:.leading,spacing:4){
                            Text([m.speaker,m.timeLabel,m["state"]].filter{!$0.isEmpty}.joined(separator:" · ")).font(.caption2).foregroundStyle(.secondary)
                            VStack(alignment:.leading,spacing:6){
                                ForEach(m.media){file in
                                    Button {
                                        preview=HistoryRequest(key:row.id,phone:row.verifiedPhone,session:store.session,file:file)
                                    } label:{
                                        HStack {
                                            Label(file.kind == .image ? "查看图片":"播放视频",systemImage:file.kind == .image ? "photo":"play.circle")
                                            Text(file.size.formatted(.byteCount(style:.file))).font(.caption)
                                        }
                                    }.buttonStyle(.bordered).disabled(!store.healthy || store.demo)
                                }
                                if !m.missingMedia.isEmpty {
                                    Label(m.missingMedia,systemImage:"paperclip").font(.caption).foregroundStyle(.secondary)
                                }
                                if m.hasTranslation {Text(m["zh"])}
                                else if !m.translatedText.isEmpty {Text(m.translatedText).font(.caption).foregroundStyle(.secondary)}
                                if original || !m.hasTranslation {
                                    if !m["original"].clean.isEmpty {
                                        if m.hasTranslation {Divider()}
                                        Text(m["original"]).font(.subheadline).foregroundStyle(.secondary)
                                    } else if !m.hasAttachment {
                                        Text("原文未留存").font(.caption).foregroundStyle(.secondary)
                                    }
                                }
                                if !m["kind"].isEmpty && m["kind"] != "对照译文"{Text(m["kind"]).font(.caption2).foregroundStyle(.secondary)}
                            }.textSelection(.enabled).padding(12)
                                .background(out ? Color.jade.opacity(0.14):Color(uiColor:.secondarySystemGroupedBackground),in:RoundedRectangle(cornerRadius:14))
                        }.padding(out ? .leading:.trailing,32).frame(maxWidth:.infinity,alignment:out ? .trailing:.leading)
                    }
                }.padding()
            }.defaultScrollAnchor(.bottom).background(Color(uiColor:.systemGroupedBackground)).refreshable{await store.refresh()}
        }
        .sheet(item:$preview){target in
            HistoryPreview(target:target)
        }
        .onChange(of:row.id){_,_ in preview=nil}
        .onChange(of:store.session){_,_ in preview=nil}
        .onDisappear{preview=nil}
    }
}
struct ClientFacts:View{
    @EnvironmentObject var store:Store
    @Environment(\.openURL) private var openURL
    let row:Client
    let page:String
    let openPhone:()->Void
    private func launch(_ prefix:String){
        guard !store.demo,store.healthy,let current=store.snapshot?.record(row.id),row.matchesVersion(of:current),
              current.linked,current["phone"]==row["phone"],current["category"] != "stop",
              let destination=URL(string:prefix+String(current["phone"].dropFirst())) else {
            store.notice="请刷新客户资料，核对最新号码和跟进状态。"
            return
        }
        openURL(destination)
    }
    var body:some View {
        List{
            if page=="客户摘要"{
                Section("客户需求"){
                    if !row.demandAction.isEmpty {
                        Label(row.demandAction,systemImage:"flag.fill").font(.headline).foregroundStyle(Color.jade)
                    }
                    Text(row["need"].shown)
                    Text("下一步 · "+row.demandNext.shown).font(.subheadline.weight(.medium))
                    LabeledContent("销售分工",value:row.salesLabel)
                    LabeledContent("跟进负责人",value:row["owner"].shown)
                }
                if !row.demands.isEmpty {
                    Section {
                        ForEach(DemandNote.grouped(row.demands)){note in DemandEvidence(note:note).textSelection(.enabled)}
                    } header:{Text("需求依据 · 奥克兰时间")}
                      footer:{Text("订单意向不代表已下单。请在完整对话中核对客户原话。")}
                }
                Section("摘要和内部记录"){
                    ForEach(row.messages.reversed().filter{!$0.showInConversation}){m in
                        VStack(alignment:.leading,spacing:4){
                            Text(m["at"].minute+" · "+m["kind"]+" · "+m.speaker).font(.caption).foregroundStyle(.secondary)
                            Text(m["zh"].isEmpty ? m["original"] : m["zh"]).textSelection(.enabled)
                        }
                    }
                }
            }else if page=="跟进"{
                Section("下一步"){
                    Text(row["next"].shown)
                    LabeledContent("销售分工",value:row.salesLabel)
                    LabeledContent("跟进负责人",value:row["owner"].shown)
                    LabeledContent("复查",value:(row["due"]+" "+row["dueTime"]).clean.shown)
                    LabeledContent("通话",value:(row["call"]+" "+row["callAt"].minute).clean.shown)
                    LabeledContent("交易阶段",value:row["dealStage"].shown)
                    NavigationLink("本客交办"){Activity(client:row.id)}
                }
                Section("跟进手记"){
                    let edits=row.raw["edits"] as? [Object] ?? []
                    ForEach(edits.indices,id:\.self){i in
                        let e=edits[i]
                        VStack(alignment:.leading){Text(e.text("saved").minute).font(.caption).foregroundStyle(.secondary);Text(e.text("note").isEmpty ? e.text("next"):e.text("note"))}
                    }
                }
            }else{
                Section("联系人"){
                    LabeledContent("称呼",value:row["alias"].shown)
                    LabeledContent("号码"){ContactNumber(row:row).textSelection(.enabled)}
                    if !row["locked"].isEmpty || !row["guard"].isEmpty {Text(row["locked"]+" "+row["guard"]).foregroundStyle(.orange)}
                    if !store.demo && !row.lookupOnly && row.linked && row["category"] != "stop" {
                        Button("WhatsApp 打开对话"){launch("whatsapp://send?phone=")}.disabled(!store.healthy)
                        Button("打开网页版"){launch("https://web.whatsapp.com/send?phone=")}.disabled(!store.healthy)
                        Text("打开的是本机账号，使用团队账号回复请点「代我回复」。").font(.footnote).foregroundStyle(.secondary)
                    }
                    if !store.demo && !row.lookupOnly {Button("核对及管理号码",action:openPhone)}
                }
                Section("首询与等级"){
                    LabeledContent("首询日期",value:row.firstLabel)
                    Text(row["firstInquirySource"].shown).font(.footnote)
                    LabeledContent("客户等级",value:row.grade)
                    Text(row["gradeReason"].shown).font(.footnote)
                    LabeledContent("首次广告车型",value:row.raw.yes("firstAdVerified") ? row["firstAdModel"]:"待核")
                }
                Section("采购"){
                    LabeledContent("公司",value:row["company"].shown)
                    LabeledContent("语言",value:row["language"].shown)
                    LabeledContent("来源",value:row["channel"].shown)
                    LabeledContent("标签",value:row["tags"].shown)
                    LabeledContent("数量",value:row["qty"].shown)
                    LabeledContent("预算",value:row["budget"].shown)
                    LabeledContent("预计金额（美元）",value:row["value"].shown)
                }
            }
        }.refreshable{await store.refresh()}
    }
}
