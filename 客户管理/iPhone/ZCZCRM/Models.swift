import Foundation
import CoreFoundation

typealias Object = [String: Any]
enum CRMError: LocalizedError {
    case signIn, unavailable, invalid, unfiltered, rejected(String), uncertain, conflict
    var errorDescription: String? {
        switch self {
        case .signIn: "请使用受邀的 ChatGPT 账号登录"
        case .unavailable: "站点暂时无法连接。保留上次资料，恢复后自动重试。"
        case .invalid: "没有读到完整的工作台资料，请重新同步。"
        case .unfiltered: "正在等待团队站点更新客户范围，暂不显示旧资料。"
        case let .rejected(message): message
        case .uncertain: "提交结果待核。系统不会自动重发。请先核对同步记录，必要时按原编号重试。"
        case .conflict: "这位客户的资料或对话已更新。请核对后重新打开表单。"
        }
    }
}

extension String {
    var clean: String { trimmingCharacters(in: .whitespacesAndNewlines) }
    func matches(_ pattern: String) -> Bool { range(of: pattern, options: .regularExpression) != nil }
    var shown: String { isEmpty ? "—" : self }
    var minute: String { String(prefix(16)).replacingOccurrences(of:"T",with:" ") }
    var digitPhone: String { replacingOccurrences(of:"[ ()\\-]",with:"",options:.regularExpression) }
}
extension Dictionary where Key == String, Value == Any {
    func text(_ field: String) -> String { self[field] as? String ?? "" }
    func yes(_ field: String) -> Bool { self[field] as? Bool == true }
    // JSON numbers 1 and 0 also bridge to Bool in Foundation. Do not accept
    // numeric truthiness or missing flags as authorization to display a row.
    var salesVisible:Bool {
        guard let flag=self["salesVisible"] as? NSNumber else{return false}
        return CFGetTypeID(flag)==CFBooleanGetTypeID() && flag.boolValue
    }
    var directOnly:Bool {
        guard let flag=self["directOnly"] as? NSNumber,let visible=self["salesVisible"] as? NSNumber else{return false}
        return CFGetTypeID(flag)==CFBooleanGetTypeID() && flag.boolValue &&
            CFGetTypeID(visible)==CFBooleanGetTypeID() && !visible.boolValue
    }
    var hasHandoffFilter:Bool {
        guard let format=self["handoffFilter"] as? NSNumber else{return false}
        return CFGetTypeID(format) != CFBooleanGetTypeID() && format==1
    }
}

enum NZ {
    static let zone = TimeZone(identifier:"Pacific/Auckland")!
    static var calendar: Calendar {
        var c = Calendar(identifier:.gregorian)
        c.timeZone = zone
        return c
    }
    static func formatter(_ pattern: String) -> DateFormatter {
        let f = DateFormatter()
        f.locale = Locale(identifier:"en_US_POSIX")
        f.timeZone = zone
        f.dateFormat = pattern
        return f
    }
    static func day(_ d: Date = Date()) -> String { formatter("yyyy-MM-dd").string(from:d) }
    static func time(_ d: Date) -> String { formatter("HH:mm").string(from:d) }
    static func dateTime(_ d: Date) -> String { formatter("yyyy-MM-dd'T'HH:mm").string(from:d) }
    static func validDay(_ value:String) -> Bool {
        let parts=value.split(separator:"-",omittingEmptySubsequences:false)
        guard parts.map(\.count)==[4,2,2],let year=Int(parts[0]),let month=Int(parts[1]),let day=Int(parts[2]) else{return false}
        return DateComponents(calendar:calendar,year:year,month:month,day:day,hour:12).isValidDate
    }
    static func parse(_ stamp: String) -> Date? {
        let f = ISO8601DateFormatter()
        if let d = f.date(from: stamp) { return d }
        f.formatOptions = [.withInternetDateTime,.withFractionalSeconds]
        return f.date(from: stamp)
    }
    static func delay(_ checked: String, now: Date = Date()) -> String? {
        guard let date = parse(checked) else { return "实查时间待核" }
        return delay(date,now:now)
    }
    static func delay(_ date:Date, now:Date) -> String? {
        let delta = now.timeIntervalSince(date)
        if delta < -60 { return "实查时间异常" }
        guard delta > 60 else { return nil }
        if delta < 120 {return "超过 60 秒未更新"}
        let n = Int(delta/60)
        return n < 60 ? "已有 \(n) 分钟未更新" : "已有 \(n/60) 小时未更新"
    }
    static func syncTime(_ date:Date?)->String {
        guard let date else {return "暂无"}
        return formatter("MM-dd HH:mm:ss").string(from:date)
    }
    static func stamp(_ value:String)->String {
        parse(value).map{dateTime($0).minute} ?? "待核"
    }
}

// Test telemetry is independent of CRM records, contact search and queue permissions.
// Zero event times and -1 duration are sentinels, never zero-latency evidence.
struct APIHealth {
    let checked:Date
    let event:Date?
    let test:Date?
    let testMS:Int?
    var estimateLabel:String {
        guard let testMS else{return test == nil ? "等待测试":"耗时未知"}
        return "约 \(testMS) 毫秒"
    }
    init?(_ value:Any?, readAt:Date = Date()) {
        guard let raw=value as? Object,Set(raw.keys)==["checkedAt","lastEventAt","testAt","testMs"] else{return nil}
        func integer(_ key:String)->Int? {
            guard let n=raw[key] as? NSNumber,CFGetTypeID(n) != CFBooleanGetTypeID(),
                  !["f","d"].contains(String(cString:n.objCType)) else{return nil}
            return Int(n.stringValue)
        }
        // Webhook events may arrive after the most recent scheduled health
        // check. Bound all three timestamps independently by this phone read.
        let ceiling=readAt.timeIntervalSince1970
        guard let tick=integer("checkedAt"),tick>0,Double(tick)<=ceiling,
              let last=integer("lastEventAt"),last>=0,Double(last)<=ceiling,
              let sample=integer("testAt"),sample>=0,Double(sample)<=ceiling,
              let ms=integer("testMs"),(-1...86_400_000).contains(ms),
              sample>0 || ms == -1 else{return nil}
        checked=Date(timeIntervalSince1970:Double(tick))
        event=last>0 ? Date(timeIntervalSince1970:Double(last)):nil
        test=sample>0 ? Date(timeIntervalSince1970:Double(sample)):nil
        testMS=ms>=0 ? ms:nil
    }
}

// Words may refer to different messages from the same customer.
struct ClientSearch {
    let terms:[String]
    let international:String?
    static func normalize(_ value:String)->String {
        value.precomposedStringWithCompatibilityMapping.lowercased().filter{!$0.isWhitespace && $0 != "-" && $0 != "+"}
    }
    static func index(_ fields:[String])->String {fields.map(normalize).joined(separator:" ")}
    init(_ query:String) {
        let number=query.clean.precomposedStringWithCompatibilityMapping.digitPhone
        international=number.hasPrefix("+") && number.matches("^\\+[1-9][0-9]{6,14}\\z") ? number:nil
        terms=international.map{[Self.normalize($0)]} ??
            query.split(whereSeparator:\.isWhitespace).map{Self.normalize(String($0))}.filter{!$0.isEmpty}
    }
    func matches(_ row:Client,index:String)->Bool {
        if let international {return row.verifiedPhone==international}
        return matches(index)
    }
    func matches(_ index:String)->Bool {terms.allSatisfy{index.contains($0)}}
}

let categoryNames = ["reply":"等我回复","supply":"等我补资料","progress":"可推进","waiting":"等客户","manual":"人工接手","hold":"待核或暂停","stop":"停止跟进","done":"已完成"]
let categories = ["reply","supply","progress","waiting","manual","hold","stop","done"]
let grades = ["A","B","C","D"]
let modes = ["ask":"提问","draft":"只拟稿","reply":"代我回复"]
let operationNames = ["assistant":"中文交办","save":"客户跟进","transcript":"补录","phone":"号码关联","cancel":"撤销交办","withdraw":"撤销提交"]
let actionStates = ["waiting":"等待 Mac 接收","taken":"Mac 接收中","ok":"Mac 已接收","cancelled":"已撤销","error":"写入失败"]
let jobStates = ["queued":"排队中","claimed":"核对中","sent":"已发送","delivered":"已送达","read":"已读","uncertain":"发送待核","needs_info":"待补充","answered":"已答复","cancelled":"已撤销"]

// A scope is a view on the shared team list. It grants no additional access.
enum SalesScope:String,CaseIterable,Codable,Identifiable {
    case frank="Frank", derek="Derek", henry="Henry", team="全员", unassigned="待分配"
    static let people:[Self]=[.frank,.derek,.henry]
    var id:String {rawValue}
    var title:String {
        switch self {
        case .frank:"Frank · 二手车"
        case .derek:"Derek · 卡车"
        case .henry:"Henry · 新车"
        case .team:"全员"
        case .unassigned:"待分配"
        }
    }
    static func person(_ value:String)->Self? {people.first{$0.rawValue==value.clean}}
    func includes(_ row:Client)->Bool {self == .team || self == row.salesScope}
}

struct SalesViewer {
    let key:String
    let owner:SalesScope?
    init(_ data:Object) {
        let identifier=data.text("viewerKey").clean
        key=identifier.matches("^[0-9a-f]{16}$") ? identifier:""
        owner=SalesScope.person(data.text("viewerOwner"))
    }
    // The queue is read even when /list is unchanged. Neither historical
    // submitters nor the order of the role list identifies today's viewer.
    func verified(with list:SalesViewer?) throws -> SalesViewer {
        guard let list else{return self}
        if !key.isEmpty && !list.key.isEmpty && key != list.key {throw CRMError.signIn}
        if let owner,let other=list.owner,owner != other {throw CRMError.signIn}
        return SalesViewer(["viewerKey":key.isEmpty ? list.key:key,"viewerOwner":(owner ?? list.owner)?.rawValue ?? ""])
    }
}

struct HistoryFile:Identifiable,Equatable {
    let id:String,kind:ReplyMedia.Kind,mime:String,size:Int
    var parts:Int {(size+ReplyMedia.chunk-1)/ReplyMedia.chunk}
    var label:String {kind == .image ? "图片":"视频"}
    init?(_ input:Any) {
        guard let object=input as? Object,let type=ReplyMedia.Kind(rawValue:object.text("kind")),
              let count=object["size"] as? NSNumber,CFGetTypeID(count) != CFBooleanGetTypeID(),
              let length=object["size"] as? Int,length>0,length<=(type == .image ? 10:32)*ReplyMedia.mib,
              object.text("id").matches("^[a-f0-9]{64}\\z"),
              (type == .image ? ["image/jpeg","image/png","image/webp"]:["video/mp4","video/quicktime"]).contains(object.text("mime"))
        else{return nil}
        id=object.text("id");kind=type;mime=object.text("mime");size=length
    }
}

struct HistoryRequest:Identifiable {
    let id=UUID()
    let key:String,phone:String?,session:UUID,file:HistoryFile
}

struct Message: Identifiable {
    let id: Int
    let raw: Object
    subscript(_ name: String) -> String { raw.text(name) }
    let media:[HistoryFile],missingMedia:String
    init(id:Int,raw:Object) {
        self.id=id;self.raw=raw
        let entries=raw["media"] as? [Any] ?? []
        var known=Set<String>()
        media=entries.compactMap(HistoryFile.init).filter{known.insert($0.id).inserted}
        if raw.text("mediaMissing")=="image" {missingMedia="图片原件待补"}
        else if raw.text("mediaMissing")=="video" {missingMedia="视频原件待补"}
        else if media.count != entries.count || (raw["media"] != nil && !(raw["media"] is [Any])) {missingMedia="附件资料不完整"}
        else {missingMedia=""}
    }
    var outgoing: Bool { self["side"]=="out" }
    var hasAttachment:Bool {!media.isEmpty || !missingMedia.isEmpty}
    var attachmentLabels:[String] {media.map{$0.label}+(missingMedia.isEmpty ? []:[missingMedia])}
    var hasTranslation:Bool {
        isDialogue || (hasAttachment && !self["zh"].clean.isEmpty &&
            !self["kind"].matches("待译|待补|备注|摘要|记录|核查") &&
            !self["zh"].matches("^(待译|译文待补|仅留原话|未附译文|尚无译文|暂无译文|原文未加载|正文待补|仅预览|未发送)"))
    }
    var speaker: String { outgoing ? "我方" : self["side"]=="in" ? "客户" : "内部记录" }
    var incomingOriginal:Bool {
        self["side"]=="in" && !self["original"].clean.isEmpty &&
        !self["kind"].matches("自动问候|广告正文|自动回复|内部|回执|草稿|摘要|核查|备注|系统通知") &&
        !self["state"].matches("待处理|失败|待发送|草稿|未发送|撤销|发送中|排队")
    }
    var sentOriginal:Bool {
        outgoing && !self["original"].clean.isEmpty &&
        ["已发送","已送达","已读","已人工回复"].contains(self["state"]) &&
        !self["kind"].matches("自动问候|广告正文|自动回复|预填问句|内部|回执|草稿|摘要|核查|备注|待发|未发|撤销")
    }
    var showInConversation:Bool {
        guard ["in","out"].contains(self["side"]),
              !(self["kind"]+" "+self["state"]).matches("摘要|备注|草稿|内部|回执|核查|待发|未发|定时|待核发送|发送中|发送待核|发送失败|排队|未确认|手记|建议回复|拟回复|撤销|广告正文|待处理|已撤回|已删除|系统通知|处理中"),
              self["state"] != "失败", !self["zh"].matches("^(仅预览|建议回复|未发送|草稿|拟回复|待发送|发送失败)") else {return false}
        return hasAttachment || isDialogue || !self["original"].clean.isEmpty
    }
    var translatedText:String {
        if hasTranslation {return self["zh"].clean}
        return hasAttachment && self["original"].clean.isEmpty ? "" : "译文待补"
    }
    var archiveText:String {
        ([timeLabel,speaker,self["state"]]+attachmentLabels+[translatedText,self["original"]]).filter{!$0.isEmpty}.joined(separator:"\n")
    }
    var timeLabel:String {self["at"].isEmpty ? "时间待核":self["at"].minute}
    var isDialogue: Bool {
        let kind=self["kind"], zh=self["zh"].clean
        return ["in","out"].contains(self["side"]) && !zh.isEmpty &&
            kind.matches("译文|听译|翻译") &&
            !kind.matches("摘要|待译|待补|核查|记录|备注|回执|手记|广告正文") &&
            !(kind+self["state"]).matches("草稿|待发|待核发送|未发|发送待核|发送中|发送失败|定时|未确认|撤销|排队|处理中") &&
            !zh.matches("^(草稿|拟回复|建议回复|未发出|尚未发送|未发送|仅预览|待发送|发送失败|仅留原话|未附译文|尚无译文|暂无译文|原文未加载|只见贴图|消息未加载|正文待补)") &&
            !(self["original"].isEmpty && zh.matches("^(\\d+\\s*秒语音|语音催找|语音质疑|两次索要|1949 询价)"))
    }
}

enum DemandKind:String,CaseIterable {
    case order,extra,source
    var label:String {
        switch self {
        case .order: "订单意向"
        case .extra: "额外需求"
        case .source: "找车需求"
        }
    }
}

// Only the shared snapshot determines inclusion. A match never changes reply access.
struct Demand:Identifiable {
    let id:Int
    let kind:DemandKind
    let text:String,at:String,origin:String
    init?(_ index:Int,_ value:Any) {
        guard let r=value as? Object,let category=DemandKind(rawValue:r.text("kind")),
              let source=["in":"客户来信","profile":"客户档案","tag":"手动标签"][r.text("via")],
              !r.text("text").clean.isEmpty else {return nil}
        id=index;kind=category;origin=source;text=r.text("text").clean
        let stamp=r.text("at")
        at=stamp.matches("^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}$") ? stamp : ""
    }
}

struct Client: Identifiable {
    let raw: Object
    let id: String
    let ver: Int
    let verifiedPhone:String?
    var phoneLabel:String {verifiedPhone ?? "号码待核"}
    let messages: [Message]
    let demands:[Demand]
    let demandsComplete:Bool
    let searchIndex: String
    let demandIndex:String
    let dated:String?
    init(_ r: Object) throws {
        let key = r.text("key")
        guard key.matches("^[1-9][0-9]{0,3}-[0-9]{4}[A-Z]?$"),
              key == r.text("code")+"-"+r.text("tail"), let v = r["ver"] as? Int,
              !r.text("revision").isEmpty, let dialog=r["dialog"] as? [Object] else { throw CRMError.invalid }
        raw=r; id=key; ver=v
        let phone=r.text("phone")
        if let flag=r["waLinked"] as? NSNumber,CFGetTypeID(flag)==CFBooleanGetTypeID(),flag.boolValue,
           phone.matches("^\\+[1-9][0-9]{6,14}\\z"),phone.hasPrefix("+"+r.text("code")),phone.hasSuffix(r.text("tail").prefix(4)) {
            verifiedPhone=phone
        } else {verifiedPhone=nil}
        let entries=r["demands"] as? [Any]
        demands=(entries ?? []).enumerated().compactMap{Demand($0.offset,$0.element)}.sorted{
            $0.at==$1.at ? $0.id<$1.id : $0.at>$1.at
        }
        demandsComplete=entries?.count==demands.count
        let day=r.text("firstInquiry")
        dated=r.text("firstInquiryStatus")=="dated" && NZ.validDay(day) ? day:nil
        messages=dialog.enumerated().map{ Message(id:$0.offset,raw:$0.element) }.sorted {
            $0["at"] == $1["at"] ? $0.id < $1.id : $0["at"] < $1["at"]
        }
        // History is reachable by explicit number lookup only. Avoid building
        // a second, full-text copy of every archived conversation.
        if r.directOnly {searchIndex="";demandIndex="";return}
        var fields=["key","tail","market","model","alias","company","owner","demandAction","dealStage","salesOwner","salesCategory","salesStage"].map{r.text($0)}
        fields.append(r.text("demandNext").clean.isEmpty ? r.text("next"):r.text("demandNext"))
        fields.append(categoryNames[r.text("category")] ?? "")
        if let country=["992":"塔吉克斯坦","976":"蒙古国","93":"阿富汗","7":"俄罗斯或哈萨克斯坦（待核）",
                        "966":"沙特阿拉伯","971":"阿联酋","92":"巴基斯坦"][r.text("code")] {fields.append(country)}
        if r.yes("firstAdVerified") {fields.append(r.text("firstAdModel"))}
        fields += r["groups"] as? [String] ?? []
        fields += (r["specs"] as? [String:[String]] ?? [:]).values.flatMap{$0}
        fields += demands.flatMap{[$0.text,$0.kind.label]}
        if let verifiedPhone {fields.append(verifiedPhone)}
        demandIndex=demands.isEmpty ? "" : ClientSearch.index(fields)
        fields += ["need","next","tags","budget","history","lastExcerpt"].map{r.text($0)}
        fields += dialog.map{$0.text("original")+" "+$0.text("zh")}
        searchIndex=ClientSearch.index(fields)
    }
    subscript(_ name: String) -> String { raw.text(name) }
    var identity: Object { ["key":id,"ver":ver,"revision":self["revision"]] }
    func matchesVersion(of current:Client?) -> Bool {
        guard let current else {return false}
        return id==current.id && ver==current.ver && self["revision"]==current["revision"] && verifiedPhone==current.verifiedPhone && lookupOnly==current.lookupOnly
    }
    var lookupOnly:Bool {raw.yes("lookupOnly")}
    var grade: String { self["priority"] }
    var gradeRank:Int {grades.firstIndex(of:grade) ?? grades.count}
    var name: String { self["alias"].isEmpty ? id : self["alias"] }
    var salesKnown:Bool {raw["salesOwner"] is String}
    var salesScope:SalesScope {SalesScope.person(self["salesOwner"]) ?? .unassigned}
    var salesLabel:String {
        guard salesKnown else{return "分工待同步"}
        let category=self["salesCategory"].clean
        return salesScope.rawValue + (category.isEmpty || category=="待分配" ? "" : " · "+category)
    }
    func applyTransfer(_ selected:String,roles:[String],to body:inout Object) {
        guard salesKnown,self["locked"].isEmpty,!selected.isEmpty,roles.contains(selected) else{return}
        body["owner"]=selected
        if SalesScope.person(selected) != nil {body["transferSales"]=true}
    }
    var translationMissing:Int {max(0,raw["translationMissing"] as? Int ?? 0)}
    var salesHold:String {
        if !self["locked"].isEmpty {return self["locked"]}
        if ["done","stop","manual"].contains(self["category"]) {return status}
        return ["暂停","已停联","已完成"].contains(self["salesStage"]) ? self["salesStage"] : ""
    }
    var handoff:Bool {raw.yes("handoff") && salesHold.isEmpty && self["salesStage"] != "待送达"}
    var salesStage:String {
        if !salesHold.isEmpty {return salesHold}
        if handoff {return "待人工回复"}
        return self["salesStage"]=="待人工回复" ? "待核对" : self["salesStage"].clean
    }
    var adModel:String {
        raw.yes("firstAdVerified") && !self["firstAdModel"].clean.isEmpty ? self["firstAdModel"] : self["model"]
    }
    var status: String { categoryNames[self["category"]] ?? self["category"] }
    var pending: Bool { ["reply","supply","progress"].contains(self["category"]) }
    // The Mac owns this decision. A legacy snapshot must not imply zero active requests.
    var demandAction:String { demands.isEmpty ? "" : self["demandAction"].clean }
    var demandNext:String { demandAction.isEmpty || self["demandNext"].clean.isEmpty ? self["next"].clean:self["demandNext"].clean }
    var demandActionKnown:Bool { demandsComplete && (demands.isEmpty || raw["demandAction"] is String) }
    var firstLabel: String { dated ?? (self["firstInquiryStatus"]=="excluded" ? "不计入新增" : "日期待核") }
    var linked:Bool {verifiedPhone != nil}
    func due(on day: String) -> Bool {
        !["done","stop"].contains(self["category"]) && !self["due"].isEmpty && self["due"]<=day
    }
    var deliveryNote:String? {
        raw.yes("pendingReceipt") ? "上一条已发送，尚未收到送达回执。" : nil
    }
    // Explain the existing decision. Never derive permission from a display string.
    private var replyHint: String {
        let category=self["category"]
        let flags=Set(["locked","guard","kind","stage","timeState","salesStage","receipt"].map { self[$0] })
        func has(_ labels: String...) -> Bool { !flags.isDisjoint(with:labels) }
        if category=="stop" || has("停止跟进","已停联","停联","拒绝联系","勿扰","勿跟进","拒绝","拒绝跟进","已拒绝") {
            return "已停止跟进或客户拒绝联系。请保留停联记录。"
        }
        if category=="manual" || has("人工接手","人工处理","人工","人工优先待核") {
            return "已由人工接手，请交给当前负责人处理。"
        }
        if category=="done" || has("已完成") {return "跟进已完成。如有新来信，请先核对原会话。"}
        if has("明确暂停","暂缓购车") {return "已明确暂停跟进，请等待恢复通知。"}
        if has("重号待核","身份不明","身份待核","同号待核") || (raw["waLinked"] != nil && !linked) {
            return "客户身份或号码待核。请对照 WhatsApp 完整号码和档案编号，不能只看尾号。"
        }
        if has("正文未同步","未读占位","待手机展开","手机占位","正文不可见","待复听") {
            return "来信内容尚未核实。请在 WhatsApp 查看原文或复听语音。"
        }
        if has("核我方发送","待核发送","待处理消息","待发","待发送","已定时","定时待发","发送中","待处理","发送待核","未发送") {
            return "已有待发消息或发送结果不明，请先确认原消息，避免重复。"
        }
        if has("旧价") {return "原报价已过期，请先核实本车现价和交车地点。"}
        if category=="hold" || has("暂停","表内暂停","待核","等资料","索引待核") {
            if self["lastSide"]=="out" || self["lastCheck"]=="out" {
                return "跟进已暂停或待核。最后一条由我方发出，尚无更新的待答来信。"
            }
            return "跟进已暂停或待核。请核对客户详情中的跟进记录和最新来信。"
        }
        if self["replyAccess"].isEmpty {return "未读到代回权限。请刷新客户资料后再核对。"}
        if !self["replyBlockReason"].clean.isEmpty {return self["replyBlockReason"]}
        return "团队工作台暂未开放本客代回，请刷新或查看跟进记录。"
    }
    // The explicit submit tap applies to this customer and text, independent
    // of the current sales filter. Keep legacy single-message transport fields.
    func assistantFields(mode:String,text:String)->Object {
        var fields=identity
        fields["mode"]=mode
        fields["text"]=mode=="reply" ? text:text.clean
        if mode=="reply" && self["replyAccess"]=="once" {fields["reviewOnce"]=true}
        return fields
    }
    func blocked(_ queue: [Record]) -> String? {
        if lookupOnly {return "此历史档案仅供查阅。"}
        // An acknowledged send awaiting delivery cannot be treated as unsent.
        // Open/once are the current server decision, even with a stale soft
        // hold or protected last-turn classification. Retain hard protections.
        let hard = Set(["停联","已停联","停止跟进","拒绝","拒绝联系","明确拒绝","勿扰","暂缓购车","明确暂停",
                        "身份不明","身份待核","同号待核","重号待核","正文未同步","待核发送","待处理消息",
                        "待发","待发送","已定时","定时待发","发送中","待处理","发送待核","未发送"])
        if !["open","once"].contains(self["replyAccess"]) || !self["locked"].isEmpty ||
            (raw["waLinked"] != nil && !linked) || ["stop","manual","done"].contains(self["category"]) ||
            ["guard","stage","salesStage","kind","timeState","receipt"].contains(where:{hard.contains(self[$0])}) ||
            (self["kind"]=="核我方发送" && !raw.yes("pendingReceipt")) {
            return id+" 暂不能代回。"+replyHint
        }
        if queue.contains(where:{$0["key"]==id && $0["mode"]=="reply" && ["queued","claimed","uncertain"].contains($0["state"])}) {
            return "该客户已有待核实的代回，请先查看交办进度。"
        }
        return nil
    }
}

// A single message can be evidence for more than one category.
struct DemandNote:Identifiable {
    let entry:Demand
    var kinds:[DemandKind]
    var id:Int {entry.id}
    static func grouped(_ entries:[Demand])->[DemandNote] {
        var notes=[DemandNote](),positions=[[String]:Int]()
        for entry in entries {
            let key=[entry.at,entry.origin,entry.text]
            if let i=positions[key] {
                if !notes[i].kinds.contains(entry.kind) {notes[i].kinds.append(entry.kind)}
            } else {
                positions[key]=notes.count
                notes.append(DemandNote(entry:entry,kinds:[entry.kind]))
            }
        }
        return notes
    }
}

struct DemandItem:Identifiable {
    let client:Client
    let evidence:[Demand]
    var id:String {client.id}
    var latest:String {evidence.first?.at ?? ""}
    var notes:[DemandNote] {DemandNote.grouped(evidence)}
}

struct DemandResults {
    let items:[DemandItem]
    let total:Int,priorityCount:Int
    let counts:[DemandKind:Int]
    init(_ rows:[Client],query:String="",kind:DemandKind?=nil,priorityOnly:Bool=false) {
        let search=ClientSearch(query)
        var matches=[DemandItem](),byKind=[DemandKind:Int](),customers=0,priority=0
        for row in rows where !row.demands.isEmpty && search.matches(row,index:row.demandIndex) {
            if query.clean.lowercased()=="frank处理" && row.demandAction != "Frank处理" {continue}
            let active = !row.demandAction.isEmpty
            if priorityOnly && !active {continue}
            customers+=1
            for category in Set(row.demands.map(\.kind)){byKind[category,default:0]+=1}
            let selected=kind.map{selected in row.demands.filter{$0.kind==selected}} ?? row.demands
            guard !selected.isEmpty else {continue}
            if active {priority+=1}
            matches.append(DemandItem(client:row,evidence:selected))
        }
        total=customers;counts=byKind;priorityCount=priority
        items=matches.sorted{a,b in
            if priorityOnly && a.client.gradeRank != b.client.gradeRank {return a.client.gradeRank<b.client.gradeRank}
            return a.latest==b.latest ? a.id<b.id : a.latest>b.latest
        }
    }
}

struct InquiryResults {
    let dayCount:Int
    let selected:[Client],visible:[Client]
    init(_ rows:[Client],date:String,scope:String,grade:String) {
        let day=rows.filter{$0.dated==date}
        dayCount=day.count
        selected=scope=="dated" ? day:rows.filter{
            $0.dated==nil && ($0["firstInquiryStatus"]=="excluded") == (scope=="excluded")
        }
        visible=selected.filter{grade.isEmpty || $0.grade==grade}.sorted{a,b in
            if a.gradeRank != b.gradeRank {return a.gradeRank<b.gradeRank}
            return a["lastAt"]==b["lastAt"] ? a.id<b.id : a["lastAt"]>b["lastAt"]
        }
    }
}

enum SalesReplyStatus {
    case enabled, manual, offline
    init(_ sync:Object?,healthy:Bool) {
        guard healthy else { self = .offline; return }
        switch sync?.text("salesReply") {
        case "on":self = .enabled
        case "offline":self = .offline
        default:self = .manual
        }
    }
    var message:String {
        switch self {
        case .enabled:return "翻译后发送。以交办回执为准。"
        case .manual:return "直发未启用。提交后到交办查看译文，需手动发送。"
        case .offline:return "直发服务暂未连接。请先核对交办进度，避免重复发送。"
        }
    }
}

struct Record: Identifiable {
    var manualTranslation:String? {
        guard !id.isEmpty,!self["key"].isEmpty,self["mode"]=="reply",self["state"]=="needs_info",
              self["answer"].hasPrefix("译文已备好"),!self["foreign"].clean.isEmpty,
              self["phoneStage"].isEmpty,self["stage"].isEmpty,!raw.yes("cancelRequested"),
              raw["mediaIds"] == nil || (raw["mediaIds"] as? [String])?.isEmpty == true else {return nil}
        return self["foreign"]
    }
    func draftDestination(_ row:Client?) -> URL? {
        guard manualTranslation != nil,let row,row.id==self["key"],!row.lookupOnly,
              row["category"] != "stop",let number=row.verifiedPhone else {return nil}
        return URL(string:"whatsapp://send?phone="+number.dropFirst())
    }

    let raw:Object
    var id:String { self["id"] }
    subscript(_ name:String)->String { raw.text(name) }
    var state:String {
        if self["stage"]=="demo" || self["state"]=="demo" {return "仅本机演示"}
        if raw.yes("cancelRequested"){return "撤销待确认"}
        if let n=actionStates[self["phoneStage"]] { return n }
        if let n=actionStates[self["stage"]] {return n}
        if manualTranslation != nil {return "待手动发送"}
        return jobStates[self["state"]] ?? "待核"
    }
    var sent:Bool { ["read","sent","delivered"].contains(self["state"]) && self["mode"]=="reply" && self["phoneStage"].isEmpty }
    var canCancel:Bool {
        if !self["stage"].isEmpty {return self["stage"]=="waiting" && self["op"] != "cancel"}
        return !raw.yes("cancelRequested") && (self["phoneStage"]=="waiting" ||
            (self["phoneStage"].isEmpty && ["queued","needs_info"].contains(self["state"])))
    }
}

// One stable row per conversation. A newer index timestamp must never inherit an
// older message body. Only the last-turn review determines whether a reply is due.
struct InboxItem: Identifiable {
    let client:Client
    let at:String,side:String,original:String,translation:String,excerpt:String,status:String,attachmentSummary:String
    var preview:String {
        let caption=translation.isEmpty && !original.isEmpty ? "译文待补" : translation
        let value=[attachmentSummary,caption].filter{!$0.isEmpty}.joined(separator:" · ")
        return value.isEmpty ? "正文待核，请查原会话":value
    }
    let needsReply:Bool
    var id:String {client.id}
    var speaker:String {side=="in" ? "客户" : side=="out" ? "我方" : "方向待核"}
    func matches(_ search:ClientSearch)->Bool {
        guard !search.terms.isEmpty else{return true}
        let fields=[id,client.name,client.verifiedPhone ?? "",client["market"],client["model"],client.adModel,client["company"],original,translation,excerpt,attachmentSummary]
        return search.matches(client,index:ClientSearch.index(fields))
    }
    static func latestFirst(_ a:Self,_ b:Self)->Bool {a.at==b.at ? a.id<b.id : a.at>b.at}
    init?(_ row:Client,incoming:Bool,missing:Bool) {
        client=row
        let last=row["lastAt"].minute,who=row["lastSide"]
        let indexed=incoming ? max(row["lastIn"].minute,who=="in" ? last:"") : last
        let line=row.messages.last { m in
            guard (!incoming || m["side"]=="in"),!m["at"].isEmpty,
                  m["at"].minute>=indexed,!m["kind"].matches("自动问候|广告正文|自动回复|内部|回执|草稿|系统通知"),
                  !m["state"].matches("待处理|失败|待发送|草稿|未发送|撤销|发送中|排队") else {return false}
            // An uncaptioned file is a message in its own right, even if
            // it follows text in the same minute. Keep archival exclusions.
            let attachment=m.hasAttachment && m.showInConversation
            if m.hasAttachment && !attachment {return false}
            if m.outgoing {
                return (m.isDialogue || m.sentOriginal || attachment) && (["已发送","已送达","已读","已人工回复"].contains(m["state"]) ||
                    (who=="out" && m["at"].minute==last))
            }
            return m["side"]=="in" && (m.isDialogue || m.incomingOriginal || attachment)
        }
        let time=max(indexed,line?["at"].minute ?? "")
        guard !time.isEmpty else{return nil}
        at=time
        let direction=incoming ? "in" : (time==last ? who : line?["side"] ?? "")
        side=direction
        let matching=line?["at"].minute==time && line?["side"]==direction
        original=matching ? line?["original"] ?? "" : ""
        translation=matching && line?.hasTranslation==true ? line?["zh"] ?? "" : ""
        attachmentSummary=matching ? line?.attachmentLabels.joined(separator:" · ") ?? "" : ""
        let current=time==last && direction==who
        excerpt=current && original.isEmpty && translation.isEmpty && attachmentSummary.isEmpty ? row["lastExcerpt"] : ""
        let protected=row["lastCheck"]=="protected" || row.raw.yes("lastProtected") ||
            !row["locked"].isEmpty || ["manual","hold","done","stop"].contains(row["category"])
        needsReply=current && direction=="in" && row["lastCheck"]=="reply" && !protected && !missing
        if protected {status=row["locked"].isEmpty ? "受保护" : row["locked"]}
        else if missing {status="原话待核"}
        else if needsReply {status="待回"}
        else if who=="out" && row["lastCheck"]=="out" && last>=time {status=direction=="in" ? "我方已回":"我方末句"}
        else {status="待核"}
    }
}

// Human follow-up is explicitly supplied by the Mac. A message count, inquiry
// text, the last speaker, or a change of viewing scope is never a handoff.
struct SalesTask:Identifiable {
    let client:Client
    let incoming:InboxItem?
    let rank:Int
    let title:String
    var id:String {client.id}
    var at:String {incoming?.at ?? ""}
    init?(_ row:Client,incoming:InboxItem?,missing:Bool) {
        client=row;self.incoming=incoming
        guard row.salesHold.isEmpty else{return nil}
        if row.handoff {
            rank=0;title="待人工回复"
        } else if row.salesStage=="待首接" {
            rank=2;title="待首接"
        } else if row.salesStage=="待核对" || missing || (!row.salesKnown && incoming?.needsReply==true) {
            rank=1;title=row.salesKnown || missing ? "待核对":"待回"
        } else if !row.demandAction.isEmpty {
            rank=3;title=row.demandAction
        } else {return nil}
    }
}

struct SalesInbox {
    let tasks:[SalesTask]
    let incoming:[InboxItem],latest:[InboxItem]
    var replies:[SalesTask] {tasks.filter{$0.client.handoff}}
    init(_ data:Snapshot?,scope:SalesScope,search:String="") {
        guard let data else {incoming=[];latest=[];tasks=[];return}
        let filter=data.salesAvailable ? scope : .team
        let query=ClientSearch(search)
        let matching:(InboxItem)->Bool={filter.includes($0.client) && $0.matches(query)}
        incoming=data.inbox.filter(matching)
        latest=data.latest.filter(matching)
        let byKey=Dictionary(uniqueKeysWithValues:data.inbox.map{($0.id,$0)})
        let missing=Set(data.sync["unmatchedKeys"] as? [String] ?? [])
        tasks=data.rows.compactMap{row in
            guard filter.includes(row),let task=SalesTask(row,incoming:byKey[row.id],missing:missing.contains(row.id)) else{return nil}
            if !query.terms.isEmpty && !query.matches(row,index:row.searchIndex+" "+ClientSearch.normalize(task.title)) {return nil}
            return task
        }.sorted{a,b in
            if a.rank != b.rank {return a.rank<b.rank}
            return a.at==b.at ? a.id<b.id : a.at>b.at
        }
    }
}

struct Snapshot {
    let rows:[Client],roles:[String],sync:Object,generated:String
    let api:APIHealth?
    let salesAvailable:Bool,salesComplete:Bool
    let demandCount:Int,demandsComplete:Bool,priorityCount:Int?
    let inbox:[InboxItem],latest:[InboxItem]
    let byID:[String: Client]
    // The archive has no browsing, counting, reminder or bulk export path.
    // Explicit number searches are team-wide. Never pick one of several matches.
    private let direct:[String:Client]
    var allowedKeys:Set<String>{Set(byID.keys).union(direct.keys)}
    func exactClient(_ query:String)->Client? {direct[query.clean.uppercased()]}
    func numberLookup(_ query:String)->[Client]? {
        let digits:[Character:Character]=["零":"0","〇":"0","一":"1","幺":"1","二":"2","两":"2","三":"3","四":"4","五":"5","六":"6","七":"7","八":"8","九":"9"]
        let normalized=query.clean.precomposedStringWithCompatibilityMapping.uppercased().filter{!$0.isWhitespace}
        let value=String(normalized.map{digits[$0] ?? $0})
        if value.matches("^[1-9][0-9]{0,3}-[0-9]{4}[A-Z]?$") {
            return record(value).map{[$0]} ?? []
        }
        let matches:(Client)->Bool
        if value.matches("^[0-9]{4}$") {matches = {$0["tail"].prefix(4)==value}}
        else if value.digitPhone.matches("^\\+?[1-9][0-9]{6,14}$") {
            let phone=value.hasPrefix("+") ? value.digitPhone:"+"+value.digitPhone
            matches = {$0.verifiedPhone==phone}
        } else {return nil}
        return (rows.filter(matches)+direct.values.filter(matches)).sorted{$0.id<$1.id}
    }
    func record(_ key:String)->Client? {byID[key] ?? direct[key]}
    init(_ data: Data,readAt:Date = Date()) throws {
        guard let obj=try JSONSerialization.jsonObject(with:data) as? Object else {throw CRMError.invalid}
        guard obj.hasHandoffFilter else {throw CRMError.unfiltered}
        guard let input=obj["rows"] as? [Object],NZ.parse(obj.text("generated")) != nil else {throw CRMError.invalid}
        // While the team migrates, /list may send only an explicitly filtered
        // empty list. It is authoritative and may omit the role directory.
        guard input.isEmpty || obj["roles"] is [String] else {throw CRMError.invalid}
        let roles=obj["roles"] as? [String] ?? []
        rows=try input.filter{$0.salesVisible && !$0.yes("directOnly")}.map(Client.init)
        let exceptions=try (obj["directRows"] as? [Object] ?? []).filter(\.directOnly).map(Client.init)
        let standard=Set(rows.map(\.id)),special=Set(exceptions.map(\.id))
        guard exceptions.count<=1000,standard.count==rows.count,special.count==exceptions.count,standard.isDisjoint(with:special) else {throw CRMError.invalid}
        direct=Dictionary(uniqueKeysWithValues:exceptions.map{($0.id,$0)})
        salesAvailable=rows.isEmpty || rows.contains(where:\.salesKnown)
        salesComplete=rows.allSatisfy(\.salesKnown)
        demandCount=rows.filter{!$0.demands.isEmpty}.count
        demandsComplete=rows.allSatisfy(\.demandsComplete)
        priorityCount=rows.allSatisfy(\.demandActionKnown) ? rows.filter{!$0.demandAction.isEmpty}.count:nil
        byID=Dictionary(uniqueKeysWithValues: rows.map{($0.id,$0)})
        generated=obj.text("generated");self.roles=roles
        let keys=Set(byID.keys)
        var state=obj["syncState"] as? Object ?? [:]
        api=APIHealth(state.removeValue(forKey:"api"),readAt:readAt)
        let unmatched=state["unmatchedKeys"] as? [String] ?? []
        let missing=Set(unmatched).intersection(keys)
        state["unmatchedKeys"]=missing.sorted()
        if rows.isEmpty || rows.count != input.count || !Set(unmatched).isSubset(of:keys) {
            for name in ["expected","matched","missing","unresolved"] {state.removeValue(forKey:name)}
        }
        sync=state
        inbox=rows.compactMap{InboxItem($0,incoming:true,missing:missing.contains($0.id))}.sorted(by:InboxItem.latestFirst)
        latest=rows.compactMap{InboxItem($0,incoming:false,missing:missing.contains($0.id))}.sorted(by:InboxItem.latestFirst)
    }
}
struct QueueState {
    let jobs:[Record],history:[Record]
    let viewer:SalesViewer
    private init(jobs:[Record],history:[Record],viewer:SalesViewer) {
        self.jobs=jobs;self.history=history;self.viewer=viewer
    }
    func visible(in snapshot:Snapshot)->QueueState {
        let permitted:(Record)->Bool={snapshot.record($0["key"]) != nil}
        return QueueState(jobs:jobs.filter(permitted),history:history.filter(permitted),viewer:viewer)
    }
    init(_ data:Data,requireFilter:Bool=false) throws {
        guard let obj=try JSONSerialization.jsonObject(with:data) as? Object,obj.yes("ok"),
              let items=obj["items"] as? [Object],let actions=obj["history"] as? [Object] else {throw CRMError.invalid}
        if requireFilter && !obj.hasHandoffFilter {throw CRMError.unfiltered}
        viewer=SalesViewer(obj)
        jobs=items.map(Record.init).sorted{$0["updated"]>$1["updated"]}
        history=actions.reversed().map(Record.init)
    }
    // Immediate phone withdrawals update the target in place. A Mac cancellation
    // may also have its own receipt while the original task is still queued.
    func confirmsCancellation(of command:Command) -> Bool {
        guard let target=command.cancellationTarget else {return false}
        if history.contains(where:{$0.id==target && $0["key"]==command.key && $0["stage"]=="cancelled"}) {
            return true
        }
        return jobs.contains { item in
            guard item.id==target, item["key"]==command.key else {return false}
            return item["phoneStage"].isEmpty ? item["state"]=="cancelled" : item["phoneStage"]=="cancelled"
        }
    }
    func hasReceipt(for command:Command) -> Bool {
        history.contains { $0.id==command.id && $0["key"]==command.key }
    }
}
// In-memory exports, bound to one customer. Neither the Photos identifier
// nor the original filename is part of an attachment or an outbound command.
struct ReplyMedia:Identifiable {
    enum Kind:String {case image,video}
    static let mib=1024*1024
    static let chunk=256*1024
    let id=UUID().uuidString.lowercased()
    let key:String,kind:Kind,bytes:Data
    var thumbnail:Data?=nil
    var mime:String {kind == .image ? "image/jpeg":"video/mp4"}
    var parts:Int {(bytes.count+Self.chunk-1)/Self.chunk}
    var label:String {kind == .image ? "照片":"视频"}
    static func validate(_ files:[Self],key:String)throws {
        guard !key.isEmpty,files.allSatisfy({$0.key==key}),Set(files.map(\.id)).count==files.count else {
            throw CRMError.conflict
        }
        guard files.count<=6,files.count<=1 || files.allSatisfy({$0.kind == .image}) else {
            throw CRMError.rejected("一次可选 1 至 6 张照片，或 1 条视频。")
        }
        for (i,file) in files.enumerated() where files.prefix(i).contains(where:{$0.bytes==file.bytes}) {
            throw CRMError.rejected("已选择相同的照片，请勿重复添加。")
        }
        guard files.allSatisfy({!$0.bytes.isEmpty && $0.bytes.count<=($0.kind == .image ? 10:32)*mib}),
              files.reduce(0,{$0+$1.bytes.count})<=48*mib else {
            throw CRMError.rejected("单张照片限 10 MB，照片合计限 48 MB，单条视频限 32 MB。")
        }
    }
}
// Only the final, complete transcription is eligible. A provisional preview
// never becomes either the reply draft or an outbound command.
struct VoiceTranscript {
    private(set) var final=""
    private(set) var partial=""
    private(set) var uncertain=false
    var preview:String {final+partial}
    mutating func accept(_ text:String,finalized:Bool,lowConfidence:Bool=false) {
        if finalized {
            uncertain = uncertain || lowConfidence
            final+=text;partial=""
        }
        else {partial=text}
    }
    // The same local dictation engine returned 开车 for 看车 with >90%
    // confidence. Never assume a car viewing when a test drive is possible.
    static func review(_ text:String,uncertain:Bool)->String? {
        let words=String(text.filter{$0.isLetter || $0.isNumber})
        if words.contains("开车") {
            return "听到「开车」，请核对是否想说「看车」。文字已保留，尚未提交。"
        }
        return uncertain ? "部分语音没有听清。请核对下方文字，尚未提交。":nil
    }
    func finished(audible:Bool)throws->String {
        let result=final.clean
        guard audible,partial.clean.isEmpty,result.rangeOfCharacter(from:.alphanumerics) != nil else {
            throw CRMError.rejected("没有识别到完整语音，未提交。请重试。")
        }
        guard result.utf16.count<=2400 else {throw CRMError.rejected("语音文字太长，未提交。请分段说。")}
        return result
    }
}
struct Command {
    let id:String
    let raw:String
    let key:String
    let cancellationTarget:String?
    let assistantMode:String,assistantText:String
    let mediaIDs:[String]
    // Local only. A matching four-digit key and revision do not guarantee
    // that the verified WhatsApp number still belongs to this submission.
    private let version:Int?,revision:String,reviewOnce:Bool,recipientPhone:String?
    func checkReplyRetry(_ row:Client?,jobs:[Record]) throws {
        guard assistantMode=="reply" else{return}
        guard let row,let recipientPhone,row.verifiedPhone==recipientPhone,
            row.id==key,row.ver==version,row["revision"]==revision,
            row["replyAccess"] != "once" || reviewOnce else {throw CRMError.conflict}
        if let reason=row.blocked(jobs) {throw CRMError.rejected(reason)}
    }
    let fingerprint:Data
    static func encode(_ object:Object) throws -> Data {
        try JSONSerialization.data(withJSONObject:object, options:[.sortedKeys,.withoutEscapingSlashes])
    }
    init(operation:String,fields:Object,approve:Bool=false,recipientPhone:String?=nil) throws {
        guard ["assistant","save","transcript","phone","cancel","withdraw"].contains(operation) else {throw CRMError.invalid}
        version=fields["ver"] as? Int
        revision=fields.text("revision");reviewOnce=fields.yes("reviewOnce")
        assistantMode=operation=="assistant" ? fields.text("mode"):""
        assistantText=operation=="assistant" ? fields.text("text"):""
        let isReply=assistantMode=="reply"
        self.recipientPhone=isReply ? recipientPhone:nil
        mediaIDs=fields["mediaIds"] as? [String] ?? []
        if fields["mediaIds"] != nil {
            guard isReply,(1...6).contains(mediaIDs.count),Set(mediaIDs).count==mediaIDs.count,
                  mediaIDs.allSatisfy({UUID(uuidString:$0)?.uuidString.lowercased()==$0}) else {throw CRMError.invalid}
        }
        guard approve==isReply else {throw CRMError.invalid}
        key=fields.text("key"); id=UUID().uuidString.lowercased()
        if operation=="cancel" || operation=="withdraw" {
            guard !fields.text("id").isEmpty, !key.isEmpty else {throw CRMError.invalid}
            cancellationTarget=fields.text("id")
        } else {cancellationTarget=nil}
        fingerprint=try Self.encode(["op":operation,"body":fields,"approved":approve])
        var body=fields
        if operation=="assistant"{body["nonce"]=id}
        raw=String(decoding:try Self.encode(["id":id,"op":operation,"body":body,"approved":approve]),as:UTF8.self)
    }
}

// In-memory fixtures only. No live snapshot, phone numbers, transport or persistent store.
struct DemoWorkspace {
    let snapshot:Snapshot
    let queue:QueueState

    init(now:Date=Date()) throws {
        let day=NZ.day(now),at=NZ.dateTime(now)
        func sample(_ tail:String,_ name:String,_ model:String,_ original:String,_ need:String,_ next:String)->Object {
            let message:Object=["side":"in","at":at,"kind":"对照译文","original":original,"zh":need,"state":"虚构示例"]
            return ["key":"999-"+tail,"code":"999","tail":tail,"market":"示例市场","alias":name,
                    "model":model,"need":need,"next":next,"owner":"值班","priority":tail=="0101" ? "A":"B",
                    "category":"reply","replyAccess":"open","lastCheck":"reply","lastSide":"in",
                    "lastAt":at,"lastExcerpt":need,"dialog":[message],"edits":[Object](),
                    "firstInquiryStatus":"dated","firstInquiry":day,"firstInquirySource":"演示来信",
                    "firstAdModel":model,"firstAdVerified":true,"due":day,"dueTime":"10:00",
                    "ver":1,"revision":"demo-"+UUID().uuidString]
        }
        var van=sample("0101","灯塔花店（虚构）","电动厢式车","I'd like to order two vans. How wide is the rear door?",
                       "我想订两台厢式车，后门有多宽？","核对后门尺寸和花架宽度。")
        van["call"]="已约";van["callAt"]=day+"T10:00"
        van["salesCategory"]="新车"
        var car=sample("0202","海湾旅舍（虚构）","二手七座商务车","Can I see the third row?",
                       "能看看第三排座椅吗？","准备第三排照片。")
        car["salesCategory"]="二手车"
        let task:Object=["id":"demo-draft","key":car.text("key"),"mode":"draft","text":"拟一条回复，先确认想看哪个角度。",
                         "answer":"示例草稿 · 您想看第三排的腿部空间，还是座椅放倒后的行李空间？",
                         "actorTag":"演示","updated":at,"state":"demo"]
        let log:Object=["id":"demo-draft","key":car.text("key"),"op":"assistant","stage":"demo",
                        "at":at,"actorTag":"演示","summary":"已保存本机草稿示例"]
        try self.init(rows:[van,car],jobs:[task],history:[log],now:now)
    }

    private init(rows:[Object],jobs:[Object],history:[Object],now:Date) throws {
        let stamp=NZ.formatter("yyyy-MM-dd'T'HH:mm:ssXXXXX").string(from:now)
        // Fixed fictional examples only. Real records always use the Mac classification.
        let examples=rows.map{sample -> Object in
            var row=sample
            let tags=sample.text("tags").components(separatedBy:CharacterSet(charactersIn:",，")).map(\.clean)
            var entries=[Object]()
            if !tags.contains("需求已处理") {
                let first=(sample["dialog"] as? [Object])?.first ?? [:]
                let kind=sample.text("tail")=="0101" ? "order" : "extra"
                entries.append(["kind":kind,"text":first.text("zh"),"at":first.text("at"),"via":"in"])
                for type in DemandKind.allCases where type.rawValue != kind && tags.contains(type == .order ? "订单需求" : type.label) {
                    entries.append(["kind":type.rawValue,"text":sample.text("need"),"at":"","via":"tag"])
                }
            }
            row["salesVisible"]=true
            row["demands"]=entries
            let assigned=SalesScope.person(sample.text("owner"))
            row["salesOwner"]=(assigned ?? (sample.text("tail")=="0101" ? SalesScope.henry:.frank)).rawValue
            let handoff=sample.text("category")=="reply" && sample.text("tail")=="0101"
            row["handoff"]=handoff
            row["salesStage"]=handoff ? "待人工回复" : sample.text("category")=="reply" ? "待核对" : categoryNames[sample.text("category")] ?? ""
            row["translationMissing"]=0
            let actions=["reply":"待回客户","supply":"待补资料","progress":"待推进","manual":"Frank处理"]
            row["demandAction"]=entries.isEmpty ? "" : actions[sample.text("category")] ?? ""
            return row
        }
        snapshot=try Snapshot(Command.encode(["handoffFilter":1,"rows":examples,"roles":["值班","采购","物流","Frank","Derek","Henry"],"generated":stamp,
                                               "syncState":["demo":true]]))
        queue=try QueueState(Command.encode(["ok":true,"items":jobs,"history":history]))
    }

    func applying(_ op:String,_ fields:Object,approved:Bool=false,now:Date=Date()) throws -> DemoWorkspace {
        guard ["save","transcript","assistant"].contains(op),!fields.yes("create"),
              fields["phone"]==nil else {throw CRMError.rejected("演示仅支持修改虚构客户、补录和模拟交办。")}
        let key=fields.text("key"),at=NZ.dateTime(now),id="demo-"+UUID().uuidString
        guard let index=snapshot.rows.firstIndex(where:{$0.id==key}) else {throw CRMError.conflict}
        let client=snapshot.rows[index]
        guard fields.text("revision")==client["revision"],(fields["ver"] as? Int)==client.ver else {throw CRMError.conflict}
        var rows=snapshot.rows.map(\.raw),jobs=queue.jobs.map(\.raw)
        var row=client.raw
        if op=="assistant" {
            let mode=fields.text("mode"),text=fields.text("text").clean
            guard modes[mode] != nil, approved==(mode=="reply"),!text.isEmpty else {throw CRMError.invalid}
            let answer=mode=="ask" ? "示例答复 · 当前需求是「"+client["need"]+"」。建议"+client["next"] :
                "本机模拟 · 已记录文字，未联系客户。"
            jobs.insert(["id":id,"key":key,"mode":mode,"text":text,"answer":answer,
                         "updated":at,"actorTag":"演示","state":"demo"],at:0)
        } else {
            if op=="save" {
                for name in ["alias","company","model","priority","owner","category","need","next","due","dueTime",
                             "call","callAt","budget","qty","tags","channel","language","dealStage","value"] {
                    if let value=fields[name] as? String {row[name]=value}
                }
                var edits=row["edits"] as? [Object] ?? []
                edits.insert(["saved":at,"note":fields.text("note"),"next":row.text("next")],at:0)
                row["edits"]=edits
            } else {
                var dialog=client.messages.map(\.raw)
                var message:Object=["state":"演示补录"]
                for name in ["side","kind","at","original","zh"] {message[name]=fields.text(name)}
                dialog.append(message)
                row["dialog"]=dialog
            }
            row["ver"]=client.ver+1;row["revision"]=id
            rows[index]=row
        }
        var history=queue.history.reversed().map(\.raw)
        history.append(["id":id,"key":key,"op":op,"stage":"demo","actorTag":"演示","at":at,"summary":"本机模拟，未上传或发送"])
        return try DemoWorkspace(rows:rows,jobs:jobs,history:history,now:now)
    }
}

enum Export {
    static func csv(_ rows:[Client]) -> String {
        let fields=["key","alias","market","phone","model","priority","category","owner","need","next","due","budget","firstInquiry","firstInquiryStatus"]
        func escape(_ text:String)->String {
            let safe=text.clean.matches("^[=+@-]") ? "'"+text : text
            return "\""+safe.replacingOccurrences(of:"\"",with:"\"\"")+"\""
        }
        return "\u{feff}"+(["编号,称呼,地区,号码,车型,等级,状态,负责人,需求,下一步,复查日期,预算,首询,日期状态"]+rows.map{row in fields.map{escape($0=="phone" ? row.phoneLabel:row[$0])}.joined(separator:",")}).joined(separator:"\r\n")
    }
}
