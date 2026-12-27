import SwiftUI
import WebKit
import CryptoKit

// 登录凭据由 WebKit 隔离保管。原生代码只接收已授权的业务响应。
@MainActor
final class Store: NSObject, ObservableObject, WKNavigationDelegate, WKUIDelegate {
    private static let site = URL(string:"https://crm.example.invalid/native")!
    static let teamHome = site.deletingLastPathComponent()
    private let world = WKContentWorld.world(name:"ZCZCRMNativeTransport")
    @Published private(set) var web = Store.browser()
    @Published private(set) var snapshot: Snapshot?
    @Published private(set) var queue: QueueState?
    @Published private(set) var ready=false
    @Published private(set) var recovering=false
    @Published private(set) var home:SalesScope?
    @Published private(set) var accountOwner:SalesScope?
    @Published var viewing:SalesScope?
    private var viewerKey=""
    private var accountVerified=false
    private var transport=UUID()
    private var backgroundAt:Date?
    private var interrupted:Command?
    private struct VoiceTarget {
        let id=UUID()
        let key:String,revision:String,version:Int,session:UUID,transport:UUID,media:[String]
    }
    private var voiceTarget:VoiceTarget?
    private var processingVoice:UUID?
    private var waitingReply:UUID?
    private var pickerID:UUID?
    func openGallery(_ client:Client,media:[ReplyMedia])throws->UUID {
        guard !demo,ready,!writing,backgroundAt==nil,pickerID==nil,voiceTarget==nil,
              !client.lookupOnly,media.count<6,media.first?.kind != .video,
              media.map(\.id)==mediaDraft(client.id).map(\.id),
              client.matchesVersion(of:snapshot?.record(client.id)) else {throw CRMError.conflict}
        let id=UUID()
        pickerID=id
        return id
    }
    @discardableResult func closeGallery(_ id:UUID)->Bool {
        guard pickerID==id else {return false}
        pickerID=nil
        recentInteraction()
        return true
    }
    private var recoveryStarted:Date?
    private var challenged=false
    private var retryAfter=Date.distantPast
    @Published private(set) var demo=false
    private var localDemo:DemoWorkspace?
    @Published private(set) var signInStarted=false
    @Published private(set) var entering=false
    @Published private(set) var busy=false
    @Published private(set) var writing=false
    @Published private(set) var problem=""
    @Published private(set) var lastRead:Date?
    private var testObservation:(sample:Date,read:Date)?
    var firstTestRead:Date? {
        guard let testObservation,snapshot?.api?.test==testObservation.sample else{return nil}
        return testObservation.read
    }
    @Published private(set) var pending:Command?
    @Published private(set) var confirmedOperation:String?
    @Published private(set) var session=UUID()
    @Published var notice=""
    @Published var favorites=Set<String>()
    private var digest=""
    private var queueDigest=""
    private var fastUntil=Date.distantPast
    private var readFailures=0
    private var lastAttempt:Date?
    // Only exact, unresolved writes survive a temporary removal from the
    // sales list. They are never displayed, retried or shared across accounts.
    private var deferred=[String:Command]()
    private var reopenedAfterLogin=false
    private var acceptedEntry=false
    private var entryAttempt=UUID()
    private var attemptedRestore=false
    var scope:SalesScope {snapshot?.salesAvailable==true ? viewing ?? home ?? .team : .team}
    var visibleRows:[Client] {rows.filter(scope.includes)}
    func includes(_ record:Record) -> Bool {
        guard let row=snapshot?.byID[record["key"]] else{return false}
        return scope.includes(row)
    }
    var needsHome:Bool {!demo && snapshot?.salesAvailable==true && home==nil && accountVerified}
    private struct Choice:Codable {let profile:UUID;let viewer:String;let owner:SalesScope}
    private static var choiceFile:URL {profileFile.appendingPathExtension("sales")}
    func selectHome(_ owner:SalesScope) {
        guard SalesScope.people.contains(owner),accountVerified || demo else{return}
        home=owner;viewing=nil
        guard !demo,let id=web.configuration.websiteDataStore.identifier else{return}
        do {
            var file=Self.choiceFile
            try JSONEncoder().encode(Choice(profile:id,viewer:viewerKey,owner:owner))
                .write(to:file,options:[.atomic,.completeFileProtection])
            var values=URLResourceValues()
            values.isExcludedFromBackup=true
            try file.setResourceValues(values)
        } catch {notice="本机暂时无法保存默认首页。"}
    }

    struct ReplyDraft {
        let text:String,revision:String
        let version:Int
        let phone:String?
    }
    private var drafts=[String:ReplyDraft]()
    private struct MediaSelection {
        let phone:String?
        let files:[ReplyMedia]
    }
    private var selections=[String:MediaSelection]()
    @Published private(set) var uploadProgress=""
    func mediaDraft(_ key:String)->[ReplyMedia] {
        guard let client=snapshot?.record(key),!client.lookupOnly,
              let selection=selections[key],selection.phone==client.verifiedPhone else{return []}
        return selection.files
    }
    func keepMedia(_ selection:[ReplyMedia],key:String,session expected:UUID) throws {
        guard session==expected,!demo,let client=snapshot?.record(key),!client.lookupOnly else {throw CRMError.conflict}
        try ReplyMedia.validate(selection,key:key)
        let other=selections.filter{$0.key != key}.values.flatMap(\.files).reduce(0){$0+$1.bytes.count}
        guard selection.isEmpty || other+selection.reduce(0,{$0+$1.bytes.count})<=96*ReplyMedia.mib else {
            throw CRMError.rejected("本机已保留多条媒体草稿，请先处理其他客户的草稿。")
        }
        selections[key]=selection.isEmpty ? nil:MediaSelection(phone:client.verifiedPhone,files:selection)
    }
    private func clearConfirmedDraft(_ command:Command) {
        guard !command.assistantMode.isEmpty else{return}
        let key=command.key+"/"+command.assistantMode
        if command.assistantMode=="reply",command.mediaIDs != mediaDraft(command.key).map(\.id) {return}
        if drafts[key]?.text==command.assistantText {drafts[key]=nil}
        if !command.mediaIDs.isEmpty,mediaDraft(command.key).map(\.id)==command.mediaIDs {
            selections[command.key]=nil
        }
    }
    private struct InterruptedSession {
        let viewer:String
        let drafts:[String:ReplyDraft]
        let selections:[String:MediaSelection]
        let pending:Command?
        let deferred:[String:Command]
    }
    private var interruptedSession:InterruptedSession?
    func draft(_ client:Client,mode:String)->ReplyDraft? {
        guard let draft=drafts[client.id+"/"+mode],draft.phone==client.verifiedPhone,
              let live=snapshot?.record(client.id),live.verifiedPhone==draft.phone else{return nil}
        return draft
    }
    func rememberDraft(_ text:String,client:Client,mode:String) {
        guard let live=snapshot?.record(client.id),live.verifiedPhone==client.verifiedPhone, modes[mode] != nil else{return}
        drafts[client.id+"/"+mode]=text.clean.isEmpty ? nil :
            ReplyDraft(text:text,revision:client["revision"],version:client.ver,phone:client.verifiedPhone)
    }
    private func verifyViewer(_ viewer:SalesViewer) throws {
        if accountVerified {
            guard viewerKey.isEmpty || viewerKey==viewer.key else {throw CRMError.signIn}
            if let accountOwner,let owner=viewer.owner,accountOwner != owner {throw CRMError.signIn}
            if viewerKey==viewer.key,accountOwner==viewer.owner {return}
        }
        viewerKey=viewer.key
        accountOwner=viewer.owner
        accountVerified=true
        viewing=nil
        home=viewer.owner
        if home==nil,let file=try? Data(contentsOf:Self.choiceFile),
           let saved=try? JSONDecoder().decode(Choice.self,from:file),
           saved.profile==web.configuration.websiteDataStore.identifier,
           saved.viewer==viewer.key,SalesScope.people.contains(saved.owner) {
            home=saved.owner
        }
        if let prior=interruptedSession {
            interruptedSession=nil
            if !viewer.key.isEmpty && prior.viewer==viewer.key {
                drafts=prior.drafts;selections=prior.selections
                pending=prior.pending
                deferred=prior.deferred
                if !drafts.isEmpty || !selections.isEmpty {notice="已恢复本次运行中未提交的草稿。请打开原客户和对应操作，核对最新对话。"}
            }
        }
    }
    // Only the random WebKit container name lives here. Never copy cookies or credentials.
    private static let profileFile=URL.applicationSupportDirectory.appendingPathComponent("ZCZLoginContainer")
    private static func profileID()->UUID? {
        guard let data=try? Data(contentsOf:profileFile) else{return nil}
        return UUID(uuidString:String(decoding:data,as:UTF8.self))
    }
    private func rememberProfile(){
        guard !demo,let id=web.configuration.websiteDataStore.identifier,Self.profileID() != id else{return}
        do {
            var file=Self.profileFile
            try FileManager.default.createDirectory(at:file.deletingLastPathComponent(),withIntermediateDirectories:true)
            try Data(id.uuidString.utf8).write(to:file,options:[.atomic,.completeFileProtection])
            var values=URLResourceValues()
            values.isExcludedFromBackup=true
            try file.setResourceValues(values)
        } catch {notice="本机未能保留登录状态，下次可能需要重新登录。"}
    }
    func restoreIfNeeded(){
        guard !attemptedRestore,!ready,!signInStarted,!demo else{return}
        attemptedRestore=true
        guard let id=Self.profileID() else{return}
        startLogin(id)
    }
    // OAuth may return an empty query, a fragment or an explicitly written HTTPS port.
    // Only the dedicated route in this app's own origin can run the data requests.
    private static func isEntry(_ url:URL?) -> Bool {
        guard let url, url.scheme=="https", url.host==site.host, (url.port ?? 443)==443,
              url.user==nil, url.password==nil else {return false}
        return url.path==site.path
    }
    private static func browser(_ id:UUID?=nil)->WKWebView {
        let configuration=WKWebViewConfiguration()
        let version = Bundle.main.object(forInfoDictionaryKey:"CFBundleShortVersionString") as? String ?? "test"
        configuration.applicationNameForUserAgent="ZCZCRM/"+version
        configuration.websiteDataStore = id.map { WKWebsiteDataStore(forIdentifier:$0) } ?? .nonPersistent()
        let w=WKWebView(frame:.zero,configuration:configuration)
        w.allowsBackForwardNavigationGestures=true
        return w
    }
    var rows:[Client] {snapshot?.rows ?? []}
    func activity(for client:String?=nil,history:Bool=false)->[Record] {
        guard let queue,let snapshot else {return []}
        return (history ? queue.history:queue.jobs).filter{record in
            let key=record["key"]
            if let client {return client==key && snapshot.record(key) != nil}
            return snapshot.byID[key] != nil
        }
    }
    var jobs:[Record]{activity()}
    var history:[Record]{activity(history:true)}
    var healthy:Bool {
        ready && problem.isEmpty && snapshot != nil && queue != nil && (demo || (lastRead?.timeIntervalSinceNow ?? -100) > -60)
    }
    func enterDemo(){
        // Discard the entire prior session before constructing any local records.
        logout()
        do {
            let workspace=try DemoWorkspace()
            demo=true
            showDemo(workspace)
            ready=true
        } catch {problem="演示资料未能载入，请重试。"}
    }
    private func showDemo(_ workspace:DemoWorkspace){
        localDemo=workspace
        snapshot=workspace.snapshot
        queue=workspace.queue
        lastRead=Date()
    }
    func connect(){
        guard !demo,!ready else{return}
        startLogin(web.configuration.websiteDataStore.identifier ?? UUID())
    }
    private func startLogin(_ id:UUID){
        guard Self.site.host?.hasSuffix(".invalid") != true else {
            attemptedRestore=true;problem="交付版本尚未配置团队服务，请先使用演示。"
            return
        }
        attemptedRestore=true
        if web.configuration.websiteDataStore.identifier != id {
            web=Store.browser(id)
            session=UUID()
        }
        signInStarted=true
        problem=""
        reopenedAfterLogin=false
        acceptedEntry=false
        entering=false
        entryAttempt=UUID()
        web.navigationDelegate=self
        web.uiDelegate=self
        web.load(URLRequest(url:Self.site,cachePolicy:.reloadIgnoringLocalCacheData))
    }
    private func clearWorkspace(){
        voiceTarget=nil;pickerID=nil
        snapshot=nil;queue=nil;lastRead=nil;testObservation=nil;digest="";queueDigest=""
        favorites.removeAll()
    }
    func logout(_ message:String=""){
        attemptedRestore=true
        let old=web.configuration.websiteDataStore
        let saved=Self.profileID()
        try? FileManager.default.removeItem(at:Self.profileFile)
        web.stopLoading()
        web.navigationDelegate=nil
        web.uiDelegate=nil
        web=Store.browser()
        try? FileManager.default.removeItem(at:Self.choiceFile)
        home=nil;viewing=nil;accountOwner=nil;viewerKey="";accountVerified=false
        drafts.removeAll();selections.removeAll();uploadProgress="";interruptedSession=nil;interrupted=nil
        transport=UUID();recovering=false;recoveryStarted=nil;backgroundAt=nil;challenged=false
        localDemo=nil;demo=false
        clearWorkspace()
        pending=nil;confirmedOperation=nil;deferred.removeAll()
        fastUntil = .distantPast;readFailures=0;lastAttempt=nil
        notice="";problem=message
        session=UUID();ready=false;signInStarted=false;busy=false;writing=false
        acceptedEntry=false;entering=false;entryAttempt=UUID()
        // New sessions never reuse this ID, even while WebKit releases the old view.
        if let id=old.identifier ?? saved {
            let retired=old.identifier==id ? old : WKWebsiteDataStore(forIdentifier:id)
            retired.removeData(ofTypes:WKWebsiteDataStore.allWebsiteDataTypes(),modifiedSince:.distantPast){
                WKWebsiteDataStore.remove(forIdentifier:id){_ in}
            }
        }
    }
    // A sign-in redirect is a request to use the normal login flow, not
    // evidence that the member was removed. Discard visible business data
    // before displaying the identity provider in the original WebKit store.
    private func requestVerification(reload:Bool) {
        if !viewerKey.isEmpty {
            interruptedSession=InterruptedSession(viewer:viewerKey,drafts:drafts,selections:selections,pending:pending ?? interrupted,deferred:deferred)
        }
        drafts.removeAll();selections.removeAll();uploadProgress="";interrupted=nil
        transport=UUID();recovering=false;recoveryStarted=nil
        session=UUID();ready=false;acceptedEntry=false;busy=false;writing=false;entering=false
        home=nil;viewing=nil;accountOwner=nil;viewerKey="";accountVerified=false
        clearWorkspace()
        pending=nil;confirmedOperation=nil;deferred.removeAll()
        fastUntil = .distantPast;readFailures=0;lastAttempt=nil
        notice=""
        if reload && !challenged,let profile=web.configuration.websiteDataStore.identifier {
            challenged=true
            startLogin(profile)
        }
        problem="登录需要重新验证。请使用本人受邀账号继续。"
    }
    private func expireLogin(){
        let previous=viewerKey.isEmpty ? interruptedSession :
            InterruptedSession(viewer:viewerKey,drafts:drafts,selections:selections,pending:pending ?? interrupted,deferred:deferred)
        logout("登录已过期或访问权限已变更。请使用本人受邀账号重新登录。")
        interruptedSession=previous
    }
    func didBackground(at date:Date=Date()){
        voiceTarget=nil;waitingReply=nil
        if backgroundAt==nil {backgroundAt=date}
    }
    func resume(at date:Date=Date()){
        let idle=backgroundAt.map{date.timeIntervalSince($0)} ?? 0
        backgroundAt=nil
        restoreIfNeeded()
        guard !demo else{return}
        if (recovering && recoveryStarted==nil) || ((ready || recovering) && idle>=1800) {recoverTransport()}
    }
    // iOS may purge just WebKit's content process while the app is suspended.
    // Retain the login container and existing forms. Invalidate outstanding
    // callbacks and reconcile a possibly completed write without reposting it.
    private func recoverTransport(){
        guard !demo,ready || recovering,let id=web.configuration.websiteDataStore.identifier else{return}
        voiceTarget=nil;pickerID=nil
        transport=UUID();uploadProgress=""
        if let interrupted {pending=interrupted;self.interrupted=nil}
        recovering=true;ready=false;acceptedEntry=false;busy=false;writing=false
        digest="";queueDigest="";entryAttempt=UUID();recoveryStarted=nil
        web.navigationDelegate=nil;web.uiDelegate=nil;web.stopLoading()
        guard backgroundAt==nil else{return}
        web=Store.browser(id)
        recoveryStarted=Date()
        startLogin(id)
        problem="正在重新核对团队登录和最新资料。"
    }
    private func pauseRecovery(){
        guard recovering else{return}
        entryAttempt=UUID();entering=false;recoveryStarted=nil
        retryAfter=Date().addingTimeInterval(5)
        problem="登录恢复暂时中断，保留上次资料，稍后自动重试。"
    }
    func webViewWebContentProcessDidTerminate(_ webView:WKWebView){
        guard webView===web,!demo else{return}
        if ready {recoverTransport()}
        else if recovering {pauseRecovery()}
        else {entering=false;problem="登录页面已暂停，请点「继续进入」。"}
    }
    func webView(_ webView:WKWebView,decidePolicyFor action:WKNavigationAction,decisionHandler:@escaping(WKNavigationActionPolicy)->Void){
        guard webView===web,let url=action.request.url,url.scheme=="https" || url.absoluteString=="about:blank" else {decisionHandler(.cancel);return}
        if (ready || recovering) && action.targetFrame?.isMainFrame==true && !Self.isEntry(url) {
            if recovering && url.scheme=="https" {
                requestVerification(reload:false)
                decisionHandler(.allow)
            } else {decisionHandler(.cancel)}
            return
        }
        decisionHandler(.allow)
    }
    func webView(_ webView:WKWebView,createWebViewWith configuration:WKWebViewConfiguration,for action:WKNavigationAction,windowFeatures:WKWindowFeatures)->WKWebView?{
        if webView===web && !ready && !recovering && action.targetFrame==nil && action.request.url?.scheme=="https" {webView.load(action.request)}
        return nil
    }
    // 登录提供方返回时可能带查询参数或落在站点根目录。只重新打开一次固定的
    // 团队登录入口。服务端重新验证成员身份，业务请求仍限精确地址和同源。
    private func reopenEntry(_ browser: WKWebView) {
        guard !ready,!reopenedAfterLogin,browser===web else{return}
        reopenedAfterLogin=true
        browser.load(URLRequest(url:Self.site,cachePolicy:.reloadIgnoringLocalCacheData))
    }
    // The sign-in service can return an HTML login challenge on the same URL.
    // The team endpoint adds its marker only after server-side authorization.
    func webView(_ webView:WKWebView,decidePolicyFor response:WKNavigationResponse,decisionHandler:@escaping(WKNavigationResponsePolicy)->Void){
        guard webView===web else {decisionHandler(.cancel);return}
        guard response.isForMainFrame,let http=response.response as? HTTPURLResponse else {
            decisionHandler(.allow);return
        }
        entryAttempt=UUID()
        let attempt=entryAttempt
        if !ready { acceptedEntry=false;entering=false }
        guard Self.isEntry(http.url) else {decisionHandler(.allow);return}
        if http.statusCode >= 400 && http.mimeType=="application/json" {
            decisionHandler(.cancel)
            if [401,403].contains(http.statusCode) {
                if recovering {
                    if http.statusCode==403 {expireLogin()} else {requestVerification(reload:true)}
                } else if !ready && !reopenedAfterLogin {
                    Task { @MainActor [weak self,weak webView] in
                        guard let self,let browser=webView,entryAttempt==attempt else{return}
                        reopenEntry(browser)
                    }
                } else {logout("请确认已接受团队邀请，再用获邀账号登录。")}
            } else if recovering {pauseRecovery()} else {problem="团队入口暂时不可用，请稍后重试。"}
            return
        }
        guard http.statusCode==200,http.mimeType=="text/html" else {decisionHandler(.allow);return}
        let marked=http.value(forHTTPHeaderField:"X-ZCZ-Team-Entry")=="ready-v1"
        if marked { entering=true;problem="" }
        decisionHandler(.allow)
        // Some identity redirects delay didFinish. Recheck the committed document,
        // not the sign-in page title, on a short bounded schedule.
        Task { [weak self,weak webView] in
            for i in 0..<15 {
                try? await Task.sleep(for:.milliseconds(400))
                guard let self,let browser=webView,browser===web,entryAttempt==attempt,!ready else{return}
                guard Self.isEntry(browser.url) else{continue}
                if !browser.isLoading || (marked && i>=2) || i==14 {
                    await verifyEntry(browser,attempt:attempt)
                    if ready {return}
                    if !marked && !browser.isLoading {
                        if recovering && entryAttempt==attempt {requestVerification(reload:false)}
                        return
                    }
                }
            }
            guard let self,entryAttempt==attempt,!ready,marked else{return}
            if recovering {pauseRecovery();return}
            entering=false
            problem="团队入口尚未就绪，请点「继续进入」。"
        }
    }
    private func verifyEntry(_ browser:WKWebView,attempt:UUID) async {
        guard browser===web,!ready,entryAttempt==attempt,Self.isEntry(browser.url) else{return}
        let probe="""
        return location.origin === originExpected && location.pathname === '/native' &&
          document.querySelector('meta[name="zcz-team-entry"]')?.content === 'ready-v1';
        """
        let valid:Bool=await withCheckedContinuation { continuation in
            browser.callAsyncJavaScript(probe,arguments:["originExpected":"https://"+Self.site.host!],in:nil,in:world) { result in
                switch result {
                case .success(let value):continuation.resume(returning:(value as? Bool)==true)
                case .failure:continuation.resume(returning:false)
                }
            }
        }
        guard browser===web, !ready,entryAttempt==attempt,Self.isEntry(browser.url),valid else{return}
        acceptedEntry=true;entering=false;ready=true;recovering=false;recoveryStarted=nil;problem=""
        await refresh()
    }
    func continueLogin(){
        guard !ready else{return}
        let attempt=entryAttempt
        Task {
            await verifyEntry(web,attempt:attempt)
            if !ready && attempt==entryAttempt {connect()}
        }
    }
    func webView(_ webView:WKWebView,didFinish navigation:WKNavigation!){
        guard webView===web,let url=webView.url,url.scheme=="https",
              url.host==Self.site.host,(url.port ?? 443)==443 else{return}
        if Self.isEntry(url) {
            let attempt=entryAttempt
            Task {await verifyEntry(webView,attempt:attempt)}
        } else if url.path=="/" {reopenEntry(webView)}
    }
    private func failed(_ browser:WKWebView,_ error:Error){
        let failure=error as NSError
        guard browser===web,!ready,!entering,failure.code != NSURLErrorCancelled,
            !(failure.domain=="WebKitErrorDomain" && failure.code==102) else{return}
        if recovering {pauseRecovery();return}
        problem="登录页尚未载入（\(failure.code)），请点「继续进入」重试。"
    }
    func webView(_ webView:WKWebView,didFailProvisionalNavigation navigation:WKNavigation!,withError error:Error){
        failed(webView,error)
    }
    func webView(_ webView:WKWebView,didFail navigation:WKNavigation!,withError error:Error){
        failed(webView,error)
    }
    struct ResultBody {let data:Data;let digest:String;let unchanged:Bool;let viewer:SalesViewer}
    private struct WriteChallenge:Error {}
    private struct LoginChallenge:Error {}
    private struct Part {
        let media:ReplyMedia,index:Int
        var parameters:Object {
            ["key":media.key,"kind":media.kind.rawValue,"uploadId":media.id,
             "part":index,"total":media.parts,"size":media.bytes.count,"mime":media.mime]
        }
        var base64:String {
            let start=index*ReplyMedia.chunk
            return media.bytes[start..<min(start+ReplyMedia.chunk,media.bytes.count)].base64EncodedString()
        }
    }
    private func request(list:Bool,post:Command?=nil,part:Part?=nil) async throws -> ResultBody {
        guard !demo,ready,acceptedEntry,!list || (post==nil && part==nil) else {throw CRMError.signIn}
        guard Self.isEntry(web.url) else {
            if post != nil {throw CRMError.rejected("登录页面尚未恢复，请先重新读取。")}
            throw LoginChallenge()
        }
        let browser=web
        let script="""
        if (location.origin !== expected || location.pathname !== '/native' || document.querySelector('meta[name="zcz-team-entry"]')?.content !== 'ready-v1') return {status:401};
        const options = {cache:'no-store',credentials:'same-origin',mode:'same-origin',redirect:'manual',headers:{},signal:AbortSignal.timeout(22000)};
        const dest=new URL(isList?'/list':(binary?'/media':'/mobile'),expected);
        if (!payload && !binary && revision) options.headers['X-Zcz-Revision']=revision;
        if (!isList && (payload || binary)) {
          options.method='POST';
          // Request a standard Origin even when the entry document used no-referrer.
          // The destination is pinned independently and redirects are never followed.
          options.mode='cors';
          options.referrerPolicy='same-origin';
          options.headers={'Content-Type':'application/json','X-Zcz-Action':'owner-v1'};
          if (binary) {
            dest.search=new URLSearchParams(params).toString();
            options.headers['Content-Type']='application/octet-stream';
            options.body=Uint8Array.from(atob(binary),c=>c.charCodeAt(0));
          } else {options.body=payload;}
        }
        const res=await fetch(dest,options);
        if (res.type==='opaqueredirect' || (res.ok && res.headers.get('content-type')?.includes('text/html'))) return {status:401};
        return {status:res.status,version:res.headers.get('X-Zcz-Revision')||'',
          viewerOwner:res.headers.get('X-Zcz-Viewer')||'',viewerKey:res.headers.get('X-Zcz-Viewer-Key')||'',text:await res.text()};
        """
        let revision=post != nil || part != nil ? "" : list ? digest:queueDigest
        let args:Object=["isList":list,"expected":"https://"+Self.site.host!, "revision":revision, "payload":post?.raw ?? "",
                         "binary":part?.base64 ?? "","params":part?.parameters ?? [:]]
        let result: Any? = try await withCheckedThrowingContinuation { continuation in
            browser.callAsyncJavaScript(script,arguments:args,in:nil,in:world) { continuation.resume(with:$0) }
        }
        guard browser===web,let raw=result as? Object,let code=raw["status"] as? Int else {throw CRMError.invalid}
        if code==401 || code==403 {
            if post != nil || part != nil {throw WriteChallenge()}
            if code==401 {throw LoginChallenge()}
            throw CRMError.signIn
        }
        let bytes=Data(raw.text("text").utf8)
        if code==204 && !revision.isEmpty && (list ? snapshot != nil : queue != nil) {
            return ResultBody(data:bytes,digest:revision,unchanged:true,viewer:SalesViewer(raw))
        }
        if code==200 {return ResultBody(data:bytes,digest:raw.text("version"),unchanged:false,viewer:SalesViewer(raw))}
        if [400,409,413,422].contains(code),let obj=try? JSONSerialization.jsonObject(with:bytes) as? Object {
            if post != nil && code==422 && obj.text("code")=="origin_rejected" {
                throw CRMError.rejected("本次未提交，来源校验未通过。请先复制保留输入的文字，再关闭并重新打开 App。")
            }
            throw CRMError.rejected(obj.text("error").shown)
        }
        throw CRMError.unavailable
    }
    // Only an attachment listed by the authorized workspace for this exact
    // customer and phone can be requested. Files never enter the upload queue.
    func permitsHistory(_ target:HistoryRequest)->Bool {
        guard !demo,healthy,accountVerified,acceptedEntry,Self.isEntry(web.url),backgroundAt==nil,
              !viewerKey.isEmpty,target.session==session,let row=snapshot?.record(target.key),
              row.verifiedPhone==target.phone else {return false}
        return row.messages.contains{$0.media.contains(target.file) && $0.showInConversation}
    }
    func fetchHistory(_ target:HistoryRequest,progress:(Double)->Void) async throws -> Data {
        let token=transport,browser=web,file=target.file
        let script="""
        if (location.origin !== expected || location.pathname !== '/native' || document.querySelector('meta[name="zcz-team-entry"]')?.content !== 'ready-v1') return {status:401};
        const dest=new URL('/history-media',expected);
        dest.search=new URLSearchParams(params).toString();
        const res=await fetch(dest,{cache:'no-store',credentials:'same-origin',mode:'same-origin',redirect:'manual',referrerPolicy:'no-referrer',signal:AbortSignal.timeout(22000)});
        const type=res.headers.get('content-type')?.split(';')[0].trim().toLowerCase();
        if (res.type==='opaqueredirect' || (res.ok && type==='text/html')) return {status:401};
        if (res.status!==200) return {status:res.status};
        if (type!=='application/octet-stream' || !res.body) return {status:422};
        const reader=res.body.getReader();
        let total=0,raw='';
        for (;;) {
          const {value,done}=await reader.read();
          if (done) break;
          total+=value.length;
          if (total>lengthLimit) {await reader.cancel();return {status:422};}
          for(let p=0;p<value.length;p+=8192) raw+=String.fromCharCode(...value.subarray(p,p+8192));
        }
        if(total!==lengthLimit) return {status:422};
        return {status:200,viewer:res.headers.get('X-Zcz-Viewer-Key')||'',digest:res.headers.get('X-Zcz-Digest')||'',bytes:btoa(raw)};
        """
        func authorized() throws {
            try Task.checkCancellation()
            guard transport==token,browser===web,permitsHistory(target) else {throw CRMError.conflict}
        }
        try authorized()
        var bytes=Data(),hash=SHA256()
        for n in 0..<file.parts {
            try authorized()
            let size=min(file.size-bytes.count,ReplyMedia.chunk)
            let args:Object=["expected":"https://"+Self.site.host!,"lengthLimit":size,
                             "params":["key":target.key,"id":file.id,"part":n] as Object]
            let result:Any?=try await withCheckedThrowingContinuation { continuation in
                browser.callAsyncJavaScript(script,arguments:args,in:nil,in:world){continuation.resume(with:$0)}
            }
            try authorized()
            guard let answer=result as? Object,let status=answer["status"] as? Int else {throw CRMError.invalid}
            if status==401 {requestVerification(reload:true);throw CRMError.signIn}
            if status==403 || (!answer.text("viewer").isEmpty && answer.text("viewer") != viewerKey) {
                expireLogin();throw CRMError.signIn
            }
            if status==404 {throw CRMError.rejected(file.label+"原件暂不可用，请稍后再查看。")}
            guard status==200,answer.text("viewer")==viewerKey,let chunk=Data(base64Encoded:answer.text("bytes")),chunk.count==size,
                  SHA256.hash(data:chunk).map({String(format:"%02x",$0)}).joined()==answer.text("digest")
            else {throw CRMError.rejected("附件未通过校验，请重新读取。")}
            bytes.append(chunk);hash.update(data:chunk)
            progress(Double(bytes.count)/Double(file.size))
        }
        try authorized()
        guard bytes.count==file.size,hash.finalize().map({String(format:"%02x",$0)}).joined()==file.id
        else {throw CRMError.rejected("附件内容与记录不一致，无法打开。")}
        return bytes
    }
    // One foreground loop owns the timer. Short bursts cover conversations
    // and new requests, then return to normal. A slow read never queues another.
    func recentInteraction(){fastUntil=Date().addingTimeInterval(60)}
    var pollSeconds:Int {
        if readFailures>0 {return [5,10,20,30][min(readFailures-1,3)]}
        return fastUntil>Date() ? 2:5
    }
    func watchUpdates() async {
        while !Task.isCancelled {
            await refresh()
            let start=Date()
            while !Task.isCancelled {
                let elapsed=Date().timeIntervalSince(max(start,lastAttempt ?? .distantPast))
                let left=Double(pollSeconds)-elapsed
                if left<=0 {break}
                // Re-evaluate if a view opened or the user submitted while asleep.
                do {try await Task.sleep(for:.seconds(min(1,left)))} catch {return}
            }
        }
    }
    func refresh() async {
        guard !demo,backgroundAt==nil else{return}
        if recovering {
            if let started=recoveryStarted {
                if Date().timeIntervalSince(started)>25 {pauseRecovery()}
            } else if Date()>=retryAfter {recoverTransport()}
            return
        }
        guard ready,!busy,!writing,pickerID==nil else{return}
        let token=transport
        busy=true
        defer{if token==transport {busy=false;lastAttempt=Date()}}
        await readWorkspace(token)
    }
    private func apply(_ next:Snapshot,revision:String) {
        // Commit an authorized narrower list even if the later queue read
        // fails. Never retain orphan jobs, counters, or a 204 for another set.
        if let old=snapshot,old.allowedKeys != next.allowedKeys {
            queue=queue?.visible(in:next)
            queueDigest=""
        }
        if !favorites.isSubset(of:next.byID.keys) {favorites.formIntersection(next.byID.keys)}
        if let cmd=pending,next.record(cmd.key)==nil {
            deferred[cmd.key]=cmd
            pending=nil
        }
        // A re-bound phone must never inherit the previous recipient's files.
        for key in Array(selections.keys) {
            if let client=next.record(key),client.verifiedPhone != selections[key]?.phone {
                selections[key]=nil
            }
        }
        drafts=drafts.filter { key,draft in
            guard let id=key.split(separator:"/").first,let client=next.record(String(id)) else{return true}
            return draft.phone==client.verifiedPhone
        }
        snapshot=next;digest=revision
    }
    private func readWorkspace(_ token:UUID) async {
        var restricted:(snapshot:Snapshot,revision:String)?
        do{
            let result=try await request(list:true)
            guard transport==token else{return}
            guard !result.viewer.key.isEmpty else {throw CRMError.invalid}
            if accountVerified {try verifyViewer(result.viewer)}
            guard pickerID==nil else{return}
            var next:Snapshot?
            if !result.unchanged {
                let fresh=try await Task.detached(priority:.userInitiated){try Snapshot(result.data)}.value
                guard transport==token else{return}
                if let previous=snapshot?.generated,let a=NZ.parse(previous),let b=NZ.parse(fresh.generated),b<a {throw CRMError.invalid}
                // Keep the current list and receipts together while /mobile
                // is in flight. On failure only apply a tighter authorized set.
                if accountVerified,let old=snapshot {
                    if old.allowedKeys != fresh.allowedKeys {queueDigest=""}
                    if !old.allowedKeys.isSubset(of:fresh.allowedKeys) ||
                        !Set(old.byID.keys).isSubset(of:fresh.byID.keys) {
                        restricted=(fresh,result.digest)
                    }
                }
                next=fresh
            }
            guard backgroundAt==nil else {
                if let restricted {apply(restricted.snapshot,revision:restricted.revision)}
                return
            }
            let q=try await request(list:false)
            guard transport==token else{return}
            let freshQueue:QueueState
            if q.unchanged {
                guard let cached=queue,!q.viewer.key.isEmpty else {throw CRMError.invalid}
                freshQueue=cached
            } else {
                freshQueue=try QueueState(q.data,requireFilter:true)
            }
            let who=try freshQueue.viewer.verified(with:q.viewer)
            guard !who.key.isEmpty else {throw CRMError.invalid}
            try verifyViewer(who.verified(with:result.viewer))
            guard pickerID==nil else{return}
            if let next {apply(next,revision:result.digest)}
            guard let snapshot else {throw CRMError.invalid}
            if !q.unchanged {queue=freshQueue.visible(in:snapshot);queueDigest=q.digest}
            if pending==nil,let key=deferred.keys.sorted().first(where:{snapshot.record($0) != nil}) {
                pending=deferred.removeValue(forKey:key)
            }
            if let cmd=pending {
                if freshQueue.confirmsCancellation(of:cmd) {
                    confirmedOperation=cmd.id
                    pending=nil
                    notice="已核实原操作已撤销，无需重试。"
                } else if freshQueue.hasReceipt(for:cmd) {
                    clearConfirmedDraft(cmd)
                    confirmedOperation=cmd.id
                    pending=nil
                    notice="上次操作已有记录，请查看同步进度，勿重复提交。"
                }
            }
            let read=Date()
            if let test=snapshot.api?.test,test != testObservation?.sample {
                testObservation=(test,read)
            }
            lastRead=read;problem="";challenged=false;readFailures=0
            rememberProfile()
        }catch{
            guard transport==token else{return}
            readFailures=min(readFailures+1,4)
            if error is LoginChallenge {requestVerification(reload:true)}
            else if case CRMError.signIn=error {expireLogin()}
            else {
                if case CRMError.unfiltered=error {clearWorkspace()}
                else if let restricted {apply(restricted.snapshot,revision:restricted.revision)}
                problem=(error as? CRMError ?? .unavailable).localizedDescription
            }
        }
    }
    // Each microphone gesture belongs to the current member, WebKit session,
    // conversation version and exact attachments, and can be consumed once.
    func beginVoice(client:Client,text:String,media:[ReplyMedia]) throws -> UUID {
        guard !demo,healthy,backgroundAt==nil,!writing,pending==nil,voiceTarget==nil,pickerID==nil,
              client.matchesVersion(of:snapshot?.record(client.id)),deferred[client.id]==nil,
              text.clean.isEmpty,draft(client,mode:"reply")==nil,
              mediaDraft(client.id).map(\.id)==media.map(\.id) else {throw CRMError.conflict}
        if let reason=client.blocked(activity(for:client.id)) {throw CRMError.rejected(reason)}
        let target=VoiceTarget(key:client.id,revision:client["revision"],version:client.ver,
                               session:session,transport:transport,media:media.map(\.id))
        voiceTarget=target
        recentInteraction()
        return target.id
    }
    func cancelVoice(_ id:UUID) {
        if voiceTarget?.id==id {voiceTarget=nil}
    }
    func submitVoice(_ id:UUID,client:Client,transcript:String,media:[ReplyMedia],uncertain:Bool=false) async throws {
        guard let target=voiceTarget,target.id==id,processingVoice != id else {throw CRMError.conflict}
        processingVoice=id
        defer {
            if processingVoice==id {processingVoice=nil}
            cancelVoice(id)
        }
        func matches()->Bool {
            !Task.isCancelled && voiceTarget?.id==id && !demo && transport==target.transport &&
            session==target.session && backgroundAt==nil && !writing && pending==nil &&
            client.id==target.key && client.ver==target.version && client["revision"]==target.revision &&
            client.matchesVersion(of:snapshot?.record(client.id)) &&
            media.map(\.id)==target.media && mediaDraft(client.id).map(\.id)==target.media
        }
        guard matches(),draft(client,mode:"reply")==nil,transcript.rangeOfCharacter(from:.alphanumerics) != nil,
              transcript.utf16.count<=2400 else {
            throw CRMError.conflict
        }
        // Preserve the complete text before any network wait.
        rememberDraft(transcript,client:client,mode:"reply")
        if let reason=VoiceTranscript.review(transcript,uncertain:uncertain) {throw CRMError.rejected(reason)}
        // Wait for an existing foreground read, or check once now. Do not
        // create a second concurrent request or send against a stale record.
        if busy {
            for _ in 0..<240 {
                guard busy,matches() else {break}
                try await Task.sleep(for:.milliseconds(50))
            }
        } else {await refresh()}
        guard matches(),healthy,!busy,draft(client,mode:"reply")?.text==transcript,
              let row=snapshot?.record(client.id) else {throw CRMError.conflict}
        if let reason=row.blocked(activity(for:client.id)) {throw CRMError.rejected(reason)}
        try await submit("assistant",row.assistantFields(mode:"reply",text:transcript),approved:true,media:media)
    }
    // A foreground poll must not make the reply button flicker. Wait only
    // for that read, then run every current account/customer/queue check.
    private func awaitReadForReply() async throws {
        guard waitingReply==nil,!writing,backgroundAt==nil,pickerID==nil else {throw CRMError.conflict}
        let token=UUID(),connection=transport,member=session,prior=pending?.id
        waitingReply=token
        defer {if waitingReply==token {waitingReply=nil}}
        for _ in 0..<240 {
            guard member==session,connection==transport,backgroundAt==nil,waitingReply==token,
                  prior==pending?.id,!writing,pickerID==nil,!Task.isCancelled else {throw CRMError.conflict}
            if !busy {return}
            try await Task.sleep(for:.milliseconds(50))
        }
        throw CRMError.rejected("读取超时，尚未提交。请保留草稿，连接恢复后重试。")
    }
    func submit(_ op:String,_ fields:Object,approved:Bool=false,media:[ReplyMedia]=[]) async throws {
        // Capture before waiting on an already running read. A phone rebind
        // can arrive without changing the version of the conversation.
        let replyPhone=op=="assistant" && fields.text("mode")=="reply" ? snapshot?.record(fields.text("key"))?.verifiedPhone:nil
        if op=="assistant" && busy {try await awaitReadForReply()}
        guard healthy,!writing,!busy,waitingReply==nil,pickerID==nil,backgroundAt==nil,!Task.isCancelled
        else {throw CRMError.rejected("同步未完成，请刷新后重试。")}
        guard snapshot?.record(fields.text("key"))?.lookupOnly != true else {throw CRMError.conflict}
        guard fields["mediaIds"]==nil else {throw CRMError.invalid}
        if !media.isEmpty {
            let key=fields.text("key")
            guard !demo,op=="assistant",fields.text("mode")=="reply",approved,
                  mediaDraft(key).map(\.id)==media.map(\.id) else {throw CRMError.conflict}
            try ReplyMedia.validate(media,key:key)
        }
        if demo {
            guard let workspace=localDemo else {throw CRMError.invalid}
            showDemo(try workspace.applying(op,fields,approved:approved))
            notice="仅在本机演示中保存，未上传或发送。退出演示后清除。"
            return
        }
        guard !fields.text("revision").hasPrefix("demo-") else {throw CRMError.conflict}
        // Check again after the form's async handoff. Explicit retries keep the original ID.
        if op=="assistant" || op=="phone" || op=="transcript" || (op=="save" && !fields.yes("create")) {
            guard let row=snapshot?.record(fields.text("key")),row.ver==(fields["ver"] as? Int),
                  row["revision"]==fields.text("revision") else {throw CRMError.conflict}
            if op=="assistant" && fields.text("mode")=="reply" {
                guard let replyPhone,row.verifiedPhone==replyPhone else {throw CRMError.conflict}
                if let reason=row.blocked(activity(for:row.id)) {throw CRMError.rejected(reason)}
                if row["replyAccess"]=="once" && !fields.yes("reviewOnce") {throw CRMError.conflict}
            }
        }
        if op=="cancel" || op=="withdraw" {
            guard snapshot?.record(fields.text("key")) != nil else {throw CRMError.conflict}
        }
        guard deferred[fields.text("key")]==nil else {throw CRMError.uncertain}
        var body=fields
        if !media.isEmpty {body["mediaIds"]=media.map(\.id)}
        let new=try Command(operation:op,fields:body,approve:approved,recipientPhone:replyPhone)
        if let old=pending,old.fingerprint != new.fingerprint {throw CRMError.rejected("上次操作结果待核，请在同步记录中重试原操作。")}
        if pending==nil && !media.isEmpty {
            let speech=processingVoice
            try await upload(media,for:new)
            if let speech,voiceTarget?.id != speech {throw CRMError.conflict}
        }
        try await dispatch(pending ?? new)
    }
    // Only called by an explicit reply submission. A part acknowledgement
    // never means a reply was queued. No command exists remotely until POST
    // /mobile, so an interrupted upload is safe to resume with the same UUID.
    private func upload(_ media:[ReplyMedia],for cmd:Command) async throws {
        guard let recipient=snapshot?.record(cmd.key) else {throw CRMError.conflict}
        let token=transport
        writing=true
        defer {if token==transport {writing=false;uploadProgress=""}}
        do {
            for (index,file) in media.enumerated() {
                for n in 0..<file.parts {
                    guard token==transport,backgroundAt==nil,!Task.isCancelled else {throw CRMError.unavailable}
                    uploadProgress="上传\(file.label) \(index+1)/\(media.count) · \(n*100/file.parts)%"
                    let result=try await request(list:false,part:Part(media:file,index:n))
                    guard token==transport,result.viewer.key.isEmpty || result.viewer.key==viewerKey,
                          let ack=try JSONSerialization.jsonObject(with:result.data) as? Object,ack.yes("ok"),
                          ack.text("mediaId")==file.id,ack["part"] as? Int==n,ack["total"] as? Int==file.parts else {
                        throw CRMError.invalid
                    }
                }
            }
            guard token==transport,backgroundAt==nil,!Task.isCancelled else {throw CRMError.unavailable}
            uploadProgress="正在核对最新对话"
            await readWorkspace(token)
            guard token==transport,healthy,backgroundAt==nil,!Task.isCancelled,pending==nil,
                  recipient.matchesVersion(of:snapshot?.record(cmd.key)),
                  mediaDraft(cmd.key).map(\.id)==cmd.mediaIDs else {throw CRMError.conflict}
            try cmd.checkReplyRetry(snapshot?.record(cmd.key),jobs:activity(for:cmd.key))
        } catch {
            guard token==transport else {throw CRMError.signIn}
            if error is WriteChallenge {await readWorkspace(token)}
            if case CRMError.conflict=error {throw error}
            if case CRMError.rejected(let message)=error {throw CRMError.rejected("附件未提交。"+message)}
            throw CRMError.rejected("附件未提交，请检查登录和网络后重试。")
        }
    }
    func retry() async throws {
        guard !demo,let cmd=pending,healthy,!writing,!busy,pickerID==nil else {throw CRMError.rejected("请先更新同步记录。")}
        guard snapshot?.record(cmd.key) != nil else {throw CRMError.conflict}
        try await dispatch(cmd)
    }
    private func dispatch(_ cmd:Command) async throws {
        guard !demo,acceptedEntry else {throw CRMError.signIn}
        guard backgroundAt==nil,!Task.isCancelled,snapshot?.record(cmd.key)?.lookupOnly != true else {throw CRMError.conflict}
        // Both explicit retries and a matching pending submission must
        // still target the originally approved full number.
        try cmd.checkReplyRetry(snapshot?.record(cmd.key),jobs:activity(for:cmd.key))
        writing=true;interrupted=cmd
        recentInteraction()
        queueDigest=""
        let token=transport
        defer{if transport==token{writing=false;interrupted=nil}}
        do{
            let result=try await request(list:false,post:cmd)
            guard token==transport else{throw CRMError.signIn}
            let freshQueue=try QueueState(result.data)
            let who=try freshQueue.viewer.verified(with:result.viewer)
            if !who.key.isEmpty && who.key != viewerKey {throw CRMError.signIn}
            if let owner=who.owner,let accountOwner,owner != accountOwner {throw CRMError.signIn}
            guard let snapshot else {throw CRMError.invalid}
            // A valid queue may be missing the actual write. Keep the original
            // command until its receipt or the targeted cancellation is visible.
            guard freshQueue.hasReceipt(for:cmd) || freshQueue.confirmsCancellation(of:cmd) else {
                throw CRMError.uncertain
            }
            queue=freshQueue.visible(in:snapshot)
            clearConfirmedDraft(cmd)
            confirmedOperation=cmd.id
            pending=nil
            notice=freshQueue.confirmsCancellation(of:cmd) ? "已核实原操作已撤销。" : "已提交，请在同步记录查看 Mac 回执。"
        }catch{
            guard token==transport else{throw CRMError.signIn}
            if error is WriteChallenge {
                // A blocked write does not prove loss of read access. Recheck without
                // reposting or releasing the original operation ID, even on timeout.
                pending=cmd
                await readWorkspace(token)
                guard token==transport else {throw CRMError.signIn}
                if confirmedOperation==cmd.id {return}
                throw CRMError.uncertain
            }
            if case CRMError.signIn=error {expireLogin();throw error}
            if case CRMError.rejected=error {
                // A refused retry says nothing about the previous ambiguous attempt.
                if pending?.id==cmd.id {throw CRMError.uncertain}
                throw error
            }
            pending=cmd;problem=CRMError.uncertain.localizedDescription
            throw CRMError.uncertain
        }
    }
}
struct LoginWeb: UIViewRepresentable {
    let web:WKWebView
    func makeUIView(context:Context)->WKWebView {web}
    func updateUIView(_ view:WKWebView,context:Context){}
}
