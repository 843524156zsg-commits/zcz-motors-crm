import SwiftUI

struct DemandLink:View {
    @EnvironmentObject var store:Store
    var body:some View {
        NavigationLink{DemandPage()}label:{
            Label("客户需求",systemImage:"list.clipboard").font(.body.weight(.semibold))
            Spacer()
            if let data=store.snapshot,data.demandsComplete {
                VStack(alignment:.trailing,spacing:2){
                    if data.priorityCount != nil {
                        let count=store.visibleRows.filter{!$0.demandAction.isEmpty}.count
                        Text("优先处理 \(count)").font(.subheadline.bold()).foregroundStyle(Color.jade)
                    } else {
                        Text("优先项待同步").font(.caption).foregroundStyle(.secondary)
                    }
                    Text("共 \(store.visibleRows.filter{!$0.demands.isEmpty}.count) 位").font(.caption).foregroundStyle(.secondary)
                }.monospacedDigit()
            } else {
                Text("待同步").font(.subheadline).foregroundStyle(.secondary)
            }
        }
    }
}

struct DemandPage:View {
    @EnvironmentObject var store:Store
    @State private var search=""
    @State private var kind:DemandKind?
    @State private var priorityOnly=false
    @State private var help=false
    var body:some View {
        let hasActions=store.snapshot?.priorityCount != nil
        let focused=hasActions && priorityOnly
        let results=DemandResults(store.visibleRows,query:search,kind:kind,priorityOnly:focused)
        let frankCount=results.items.filter{$0.client.demandAction=="Frank处理"}.count
        let complete=store.snapshot?.demandsComplete==true
        List {
            Section {
                ScopePicker()
                SyncLine()
                if !complete {
                    Label("需求资料待同步。请等 Mac 更新后下拉刷新。",systemImage:"clock")
                        .font(.footnote).foregroundStyle(.orange)
                } else if !hasActions {
                    Label("优先处理名单待同步，当前可查看全部需求。",systemImage:"clock")
                        .font(.footnote).foregroundStyle(.orange)
                } else {
                    Toggle(isOn:$priorityOnly) {
                        Label("优先处理 \(results.priorityCount) 位",systemImage:"flag.fill")
                            .font(.headline.monospacedDigit())
                    }
                }
                if complete || (store.snapshot?.demandCount ?? 0)>0 {
                    DemandFilters(results:results,kind:$kind)
                }
                if hasActions && search.clean.isEmpty && frankCount>0 {
                    Button("Frank 处理 \(frankCount) 位"){search="Frank处理"}
                        .foregroundStyle(Color.jade)
                } else if search=="Frank处理" {
                    Button("清除 Frank 筛选"){search=""}
                }
            } footer:{
                Text(focused ? "只看有明确待办的客户。人工接手由负责人处理。" : "每位客户只计一次，分类可重叠。订单意向不代表已下单。")
            }
            if complete || !results.items.isEmpty {
                Section("\(results.items.count) 位客户 · \(focused ? "等级优先，同级按最新需求" : "最新需求优先") · 奥克兰时间"){
                    if results.items.isEmpty {
                        if search.clean.isEmpty && kind==nil && !focused {
                            ContentUnavailableView("暂无客户需求",systemImage:"list.clipboard",
                                description:Text("可在客户的「记录跟进」里添加需求标签。"))
                        } else {
                            ContentUnavailableView {
                                Label(focused ? "当前范围内没有优先待办" : "没有匹配的需求",systemImage:"magnifyingglass")
                            } actions:{
                                if focused {Button("查看此范围内的所有需求"){priorityOnly=false}}
                                if kind != nil || !search.clean.isEmpty {
                                    Button("清除全部筛选"){search="";kind=nil;priorityOnly=false}
                                }
                            }
                        }
                    }
                    ForEach(results.items){item in
                        NavigationLink{ClientDetail(key:item.id,page:"客户摘要")}label:{
                            DemandLine(item:item,showAll:!search.clean.isEmpty)
                        }
                    }
                }
            }
        }
        .navigationTitle("客户需求")
        .navigationBarTitleDisplayMode(.inline)
        .searchable(text:$search,prompt:"号码、代号、车型、需求或下一步")
        .toolbar{ToolbarItem(placement:.topBarTrailing){
            Button("标记说明",systemImage:"questionmark.circle"){help=true}
        }}
        .alert("怎样标记需求？",isPresented:$help){
            Button("知道了",role:.cancel){}
        } message:{
            Text("打开客户，点「记录跟进」，在「标签」里添加「订单需求」「额外需求」或「找车需求」，用逗号分隔。\n\n加上「需求已处理」会隐藏该客户所有旧需求，包括手动标记。新来信有符合条件的需求时会再次显示。移除此标签可恢复旧需求。\n\n提交后以 Mac 同步结果为准。")
        }
        .refreshable{await store.refresh()}
    }
}

private struct DemandFilters:View {
    @Environment(\.dynamicTypeSize) private var size
    let results:DemandResults
    @Binding var kind:DemandKind?
    private func choice(_ type:DemandKind?,_ count:Int)->some View {
        let title=type?.label ?? "全部"
        let selected=kind==type
        return Button{kind=type}label:{
            VStack(spacing:3){
                Text("\(count)").font(.title3.bold().monospacedDigit())
                Text(title).font(.caption.weight(.medium))
            }.frame(maxWidth:.infinity).padding(.vertical,7)
                .background(selected ? Color.jade.opacity(0.15) : Color(uiColor:.tertiarySystemFill),
                            in:RoundedRectangle(cornerRadius:10))
                .overlay(RoundedRectangle(cornerRadius:10).stroke(selected ? Color.jade : .clear,lineWidth:1.5))
        }.buttonStyle(.plain)
            .accessibilityLabel("\(title)，\(count) 位客户")
            .accessibilityAddTraits(selected ? .isSelected : [])
    }
    var body:some View {
        LazyVGrid(columns:Array(repeating:GridItem(.flexible(),spacing:6),count:size >= .xxLarge ? 2:4),spacing:6){
            choice(nil,results.total)
            ForEach(DemandKind.allCases,id:\.self){type in choice(type,results.counts[type,default:0])}
        }
    }
}

private struct DemandLine:View {
    let item:DemandItem
    let showAll:Bool
    var body:some View {
        let row=item.client
        let notes=item.notes
        let protection=row["locked"].isEmpty ? row["guard"] : row["locked"]
        let restricted = !protection.isEmpty || row.raw.yes("lastProtected") || row["lastCheck"]=="protected" ||
            row["replyAccess"]=="blocked" || ["manual","hold","stop","done"].contains(row["category"])
        let status=restricted && row.pending ? "受保护" : row.status
        let firstAd=row.raw.yes("firstAdVerified") ? row["firstAdModel"] : ""
        VStack(alignment:.leading,spacing:7){
            HStack(alignment:.firstTextBaseline){
                GradeBadge(row:row)
                Text(row["alias"].isEmpty ? row.id : row.name).font(.headline).lineLimit(1)
                Spacer(minLength:4)
                if row.demandAction.isEmpty {
                    Text(protection.isEmpty ? status : protection).font(.caption.bold()).foregroundStyle(.secondary)
                } else {
                    Label(row.demandAction,systemImage:"flag.fill").font(.caption.bold()).foregroundStyle(Color.jade)
                }
            }
            ContactNumber(row:row)
            Text([row["alias"].isEmpty ? "" : row.id,row["market"],row["model"]]
                .filter{!$0.isEmpty}.joined(separator:" · ")).font(.subheadline).foregroundStyle(.secondary)
            SalesLine(row:row)
            if !firstAd.isEmpty && firstAd != row["model"] {
                Text("首询 "+firstAd).font(.caption).foregroundStyle(.secondary)
            }
            if !row["dealStage"].isEmpty {
                Text("交易阶段 · "+row["dealStage"]).font(.caption).foregroundStyle(.secondary)
            }
            if !row.demandAction.isEmpty && restricted {
                Text(protection.isEmpty ? "受保护 · 仅供核对" : protection).font(.caption.bold()).foregroundStyle(.orange)
            }
            if !row.demandNext.isEmpty {
                let lead=row["owner"].isEmpty ? "下一步" : row["owner"]+" · 下一步"
                Text(lead+" · "+row.demandNext).font(.subheadline.weight(.medium)).lineLimit(2)
            }
            ForEach(showAll ? notes : Array(notes.prefix(2))){note in DemandEvidence(note:note,compact:true)}
            if !showAll && notes.count>2 {
                Text("另有 \(notes.count-2) 条，点开查看全部依据").font(.caption).foregroundStyle(.secondary)
            }
        }.padding(.vertical,4)
    }
}

struct DemandEvidence:View {
    let note:DemandNote
    var compact=false
    private var labels:some View {
        HStack(spacing:5){
            ForEach(note.kinds,id:\.self){type in
                Text(type.label).fontWeight(.bold)
                    .foregroundStyle(type == .order ? Color.indigo : type == .source ? Color.blue : Color.jade)
            }
        }
    }
    private var source:some View {
        Text(note.entry.origin+" · "+(note.entry.at.isEmpty ? "时间待核" : note.entry.at.minute))
            .monospacedDigit().foregroundStyle(.secondary)
    }
    var body:some View {
        VStack(alignment:.leading,spacing:4){
            ViewThatFits(in:.horizontal) {
                HStack(alignment:.firstTextBaseline,spacing:6){labels;Spacer(minLength:0);source}
                VStack(alignment:.leading,spacing:2){labels;source}
            }.font(.caption)
            Text(note.entry.text).font(compact ? .subheadline : .body).lineLimit(compact ? 3 : nil)
        }
    }
}
