import AppKit
import WebKit
import UniformTypeIdentifiers

// This client only connects to the existing team service. There is no database,
// background WhatsApp session, embedded account or publish credential here.
enum Destination {
    static let home = URL(string:"https://crm.example.invalid/")!
    static func team(_ url:URL?) -> Bool {
        guard let u=url else { return false }
        return u.scheme=="https" && u.host==home.host && (u.port ?? 443)==443 && u.user==nil && u.password==nil
    }
    static func login(_ u:URL) -> Bool {
        guard let host=u.host, u.scheme=="https", (u.port ?? 443)==443, u.user==nil, u.password==nil else {return false}
        return host.lowercased()=="login.example.invalid"
    }
    static func external(_ u:URL) -> Bool {
        if u.scheme=="whatsapp" {
            guard u.host=="send",let query=URLComponents(url:u,resolvingAgainstBaseURL:false)?.queryItems,query.count==1,query[0].name=="phone",let value=query[0].value else{return false}
            return value.range(of:"^[1-9][0-9]{6,14}$",options:.regularExpression) != nil
        }
        return u.scheme=="https" && (u.port ?? 443)==443 && u.user==nil && u.password==nil &&
            ["wa.me","web.whatsapp.com","api.whatsapp.com"].contains(u.host ?? "")
    }
    static func exportURL(_ url:URL,ext:String,reserved:Set<URL>) -> URL? {
        guard url.isFileURL,["csv","txt"].contains(ext),url.pathExtension.lowercased()==ext else{return nil}
        let fm=FileManager.default,folder=url.deletingLastPathComponent(),base=url.deletingPathExtension().lastPathComponent
        for i in 1...1000 {
            let file=i==1 ? url : folder.appendingPathComponent("\(base) (\(i)).\(ext)")
            if !reserved.contains(file) && !fm.fileExists(atPath:file.path) &&
                (try? fm.destinationOfSymbolicLink(atPath:file.path)) == nil {return file}
        }
        return nil
    }
    static func retryable(_ error:NSError) -> Bool {
        error.domain==NSURLErrorDomain && [NSURLErrorNotConnectedToInternet,NSURLErrorTimedOut,NSURLErrorNetworkConnectionLost,NSURLErrorCannotConnectToHost,NSURLErrorCannotFindHost,NSURLErrorDNSLookupFailed].contains(error.code)
    }
}
final class TeamClient:NSObject,NSApplicationDelegate,NSWindowDelegate,WKNavigationDelegate,WKUIDelegate,WKDownloadDelegate {
    var win:NSWindow!
    var web:WKWebView!
    var host:NSView!
    var label=NSTextField(wrappingLabelWithString:"")
    var overlay=NSStackView()
    var clearing=false,closing=false
    private var initialLoad:WKNavigation?
    private var exports=[ObjectIdentifier:URL]()
    var store=WKWebsiteDataStore.default()
    func applicationDidFinishLaunching(_ note:Notification) {
        let bar=NSMenu()
        func menu(_ name:String)->NSMenu {
            let item=NSMenuItem();bar.addItem(item)
            let menu=NSMenu(title:name);item.submenu=menu;return menu
        }
        let app=menu("ZCZ CRM 同步版")
        app.addItem(withTitle:"关于 ZCZ CRM 同步版",action:#selector(NSApplication.orderFrontStandardAboutPanel(_:)),keyEquivalent:"")
        app.addItem(withTitle:"隐藏",action:#selector(NSApplication.hide(_:)),keyEquivalent:"h")
        app.addItem(withTitle:"退出应用",action:#selector(NSApplication.terminate(_:)),keyEquivalent:"q")
        let edit=menu("编辑")
        for (title,cmd,key) in [("撤销","undo:","z"),("重做","redo:","Z"),("剪切","cut:","x"),("复制","copy:","c"),("粘贴","paste:","v"),("全选","selectAll:","a")] {
            edit.addItem(withTitle:title,action:Selector(cmd),keyEquivalent:key)
        }
        let team=menu("工作台")
        for (title,cmd,key) in [("重新读取",#selector(refresh),"r"),("放大",#selector(zoomIn),"="),("缩小",#selector(zoomOut),"-"),("原始大小",#selector(reset),"0"),("在浏览器打开备用工作台",#selector(fallback),""),("退出此 Mac 的账号…",#selector(logout),"")] {
            team.addItem(withTitle:title,action:cmd,keyEquivalent:key).target=self
        }
        let windowMenu=menu("窗口")
        windowMenu.addItem(withTitle:"最小化",action:#selector(NSWindow.performMiniaturize(_:)),keyEquivalent:"m")
        windowMenu.addItem(withTitle:"关闭窗口",action:#selector(NSWindow.performClose(_:)),keyEquivalent:"w")
        NSApp.windowsMenu=windowMenu;NSApp.mainMenu=bar
        let f=NSScreen.main?.visibleFrame ?? NSRect(x:0,y:0,width:1350,height:860)
        win=NSWindow(contentRect:NSRect(x:0,y:0,width:min(f.width*0.94,1510),height:min(f.height*0.9,1000)),styleMask:[.titled,.closable,.miniaturizable,.resizable],backing:.buffered,defer:false)
        win.title="ZCZ CRM 同步版";win.delegate=self;win.minSize=NSSize(width:760,height:540)
        win.isReleasedWhenClosed=false;win.center();win.setFrameAutosaveName("ZCZTeamWindow")
        host=win.contentView!
        let image=NSImageView(image:NSApp.applicationIconImage)
        image.imageScaling = .scaleProportionallyUpOrDown
        image.widthAnchor.constraint(equalToConstant:112).isActive=true
        image.heightAnchor.constraint(equalToConstant:112).isActive=true
        let title=NSTextField(labelWithString:"ZCZ Motors  ·  团队工作台")
        title.font = .systemFont(ofSize:23,weight:.semibold)
        label.alignment = .center;label.textColor = .secondaryLabelColor
        label.preferredMaxLayoutWidth=420;label.font = .systemFont(ofSize:15)
        let buttons=NSStackView(views:[NSButton(title:"重新连接",target:self,action:#selector(refresh)),NSButton(title:"浏览器备用入口",target:self,action:#selector(fallback))])
        overlay=NSStackView(views:[image,title,label,buttons]);overlay.orientation = .vertical;overlay.spacing=16
        overlay.translatesAutoresizingMaskIntoConstraints=false;host.addSubview(overlay)
        NSLayoutConstraint.activate([overlay.centerXAnchor.constraint(equalTo:host.centerXAnchor),overlay.centerYAnchor.constraint(equalTo:host.centerYAnchor)])
        win.makeKeyAndOrderFront(nil);NSApp.activate(ignoringOtherApps:true)
        connect()
    }
    func message(_ t:String) {label.stringValue=t;web?.isHidden=true;overlay.isHidden=false}
    func notice(_ text:String,browser:Bool=false){
        let a=NSAlert();a.messageText=text
        a.addButton(withTitle:"知道了")
        if browser {a.addButton(withTitle:"浏览器备用入口")}
        a.beginSheetModal(for:win){if browser && $0 == .alertSecondButtonReturn {self.fallback()}}
    }
    func connect(){
        guard !clearing else{return}
        let first = web == nil
        initialLoad=nil
        if first {
            let config=WKWebViewConfiguration()
            config.websiteDataStore=store
            config.applicationNameForUserAgent="ZCZTeamMac/1.0"
            web=WKWebView(frame:host.bounds,configuration:config)
            web.autoresizingMask=[.width,.height];web.navigationDelegate=self;web.uiDelegate=self
            host.addSubview(web,positioned:.below,relativeTo:overlay)
        }
        guard Destination.home.host?.hasSuffix(".invalid") != true else {message("尚未配置团队服务，见 APPLE.md。");return}
        message("正在连接。首次使用请用获邀的 ChatGPT 账号登录。")
        var request=URLRequest(url:Destination.home,cachePolicy:.reloadIgnoringLocalCacheData,timeoutInterval:35)
        request.httpMethod="GET"
        let navigation=web.load(request)
        if first {initialLoad=navigation}
    }
    func applicationShouldHandleReopen(_ sender:NSApplication,hasVisibleWindows flag:Bool)->Bool{
        win.makeKeyAndOrderFront(nil);return true
    }
    func windowShouldClose(_ sender:NSWindow)->Bool{sender.orderOut(nil);return false}
    func applicationShouldTerminate(_ sender:NSApplication)->NSApplication.TerminateReply{
        if clearing {return .terminateCancel}
        if closing || web == nil || web.isHidden || !Destination.team(web.url) {return .terminateNow}
        confirmIfEditing{ok in self.closing=ok;sender.reply(toApplicationShouldTerminate:ok)}
        return .terminateLater
    }
    func confirmIfEditing(_ action:@escaping(Bool)->Void){
        guard web != nil && Destination.team(web.url) && !web.isHidden else{action(true);return}
        web.evaluateJavaScript("Boolean((typeof busy!=='undefined'&&busy)||(typeof dirty!=='undefined'&&dirty)||(typeof assistantUnsaved==='function'&&assistantUnsaved()))"){value,error in
            if value as? Bool==true || error != nil {
                let a=NSAlert();a.messageText="有尚未保存或提交的内容，是否离开？"
                a.addButton(withTitle:"继续编辑");a.addButton(withTitle:"放弃并离开")
                action(a.runModal() == .alertSecondButtonReturn)
            } else {action(true)}
        }
    }
    @objc func refresh(){confirmIfEditing{if $0 {self.connect()}}}
    @objc func zoomIn(){if let w=web{w.pageZoom=min(1.6,w.pageZoom+0.1)}}
    @objc func zoomOut(){if let w=web{w.pageZoom=max(0.7,w.pageZoom-0.1)}}
    @objc func reset(){web?.pageZoom=1}
    @objc func fallback(){if Destination.home.host?.hasSuffix(".invalid") != true {NSWorkspace.shared.open(Destination.home)}}
    @objc func logout(){
        guard !clearing else{return}
        confirmIfEditing { ok in
            guard ok else{return}
            let a=NSAlert();a.messageText="退出这台 Mac 上的团队工作台？"
            a.informativeText="仅清除此应用的登录和缓存。其他设备及已提交的交办不受影响。"
            a.addButton(withTitle:"取消");a.addButton(withTitle:"退出账号")
            guard a.runModal() == .alertSecondButtonReturn else{return}
            self.clearing=true;self.initialLoad=nil;self.web?.stopLoading();self.web?.navigationDelegate=nil
            self.web?.removeFromSuperview();self.web=nil;self.message("正在清除此应用的登录记录…")
            self.store.removeData(ofTypes:WKWebsiteDataStore.allWebsiteDataTypes(),modifiedSince:.distantPast){
                self.clearing=false;self.message("已退出。点「重新连接」使用获邀账号登录。")
            }
        }
    }
    func webView(_ w:WKWebView,decidePolicyFor a:WKNavigationAction,decisionHandler:@escaping(WKNavigationActionPolicy)->Void){
        guard w===web,let u=a.request.url else{decisionHandler(.cancel);return}
        if a.targetFrame?.isMainFrame==true && (a.request.httpMethod != "GET" || u != Destination.home) {initialLoad=nil}
        if Destination.team(w.url) && a.shouldPerformDownload && u.absoluteString.hasPrefix("blob:"+Destination.home.absoluteString){
            decisionHandler(.download);return
        }
        if Destination.team(u) || Destination.login(u) || u.absoluteString=="about:blank" ||
            (a.targetFrame?.isMainFrame==false && u.scheme=="https"){
            decisionHandler(.allow);return
        }
        decisionHandler(.cancel)
        if a.navigationType == .linkActivated && Destination.team(w.url) && Destination.external(u) {NSWorkspace.shared.open(u)}
        else if a.targetFrame?.isMainFrame != false {
            initialLoad=nil
            let text="应用无法打开此跳转。若正在登录，请用「浏览器备用入口」打开团队工作台。"
            if w.isHidden {message(text)} else {notice(text,browser:true)}
        }
    }
    func webView(_ w:WKWebView,createWebViewWith configuration:WKWebViewConfiguration,for a:WKNavigationAction,windowFeatures:WKWindowFeatures)->WKWebView? {
        if let u=a.request.url,Destination.login(u) || Destination.team(u) {w.load(a.request)}
        return nil
    }
    func webView(_ w:WKWebView,didFinish n:WKNavigation!){
        guard w===web else{return}
        initialLoad=nil
        win.title=Destination.team(w.url) ? "ZCZ CRM 同步版  ·  团队工作台" : "ZCZ CRM 同步版  ·  "+(w.url?.host ?? "登录")
        overlay.isHidden=true;w.isHidden=false
    }
    func fail(_ w:WKWebView,_ n:WKNavigation?,_ e:Error){
        let error=e as NSError
        guard w===web,!clearing,error.code != NSURLErrorCancelled,
              !(error.domain=="WebKitErrorDomain" && error.code==102) else{return}
        // 只重试首次打开的首页 GET。登录、表单和已显示的工作台均不自动重载。
        if let n=n,n===initialLoad,w.isHidden,Destination.retryable(error) {
            message("首次连接中断，3 秒后再试一次。也可点「重新连接」。")
            DispatchQueue.main.asyncAfter(deadline:.now()+3){[weak self,weak w] in
                guard let self=self,let w=w,w===self.web,self.initialLoad===n,w.isHidden,!self.clearing else{return}
                self.connect()
            }
            return
        }
        initialLoad=nil
        if w.isHidden {message("连接未完成，请核对网络后重新连接。")}
        else {notice("连接中断。请保留当前输入，联网后先核对交办进度，勿重复提交。",browser:true)}
    }
    func webView(_ w:WKWebView,didFailProvisionalNavigation n:WKNavigation!,withError e:Error){fail(w,n,e)}
    func webView(_ w:WKWebView,didFail n:WKNavigation!,withError e:Error){fail(w,n,e)}
    func webViewWebContentProcessDidTerminate(_ w:WKWebView){
        guard w===web else{return}
        initialLoad=nil
        message("工作台已中断，请重新连接，先核对上一笔交办状态。")
    }
    func webView(_ w:WKWebView,navigationAction:WKNavigationAction,didBecome download:WKDownload){download.delegate=self}
    func download(_ d:WKDownload,decideDestinationUsing response:URLResponse,suggestedFilename:String,completionHandler:@escaping(URL?)->Void){
        let ext=(suggestedFilename as NSString).pathExtension.lowercased()
        guard Destination.team(web?.url),["csv","txt"].contains(ext) else {
            d.delegate=nil;completionHandler(nil);notice("无法导出。请从团队工作台选择 CSV 或 TXT 文件。");return
        }
        let save=NSSavePanel();save.nameFieldStringValue=(suggestedFilename as NSString).lastPathComponent
        save.allowedContentTypes=[ext=="csv" ? .commaSeparatedText : .plainText]
        save.canCreateDirectories=true
        save.message="同名文件将自动编号，保留原件。"
        if let folder=save.directoryURL,let free=Destination.exportURL(folder.appendingPathComponent(save.nameFieldStringValue),ext:ext,reserved:Set(exports.values)) {
            save.nameFieldStringValue=free.lastPathComponent
        }
        save.beginSheetModal(for:win){[weak web=self.web] result in
            guard result == .OK,let url=save.url else {d.delegate=nil;completionHandler(nil);return}
            guard let web=web,web===self.web,Destination.team(web.url),
                  let file=Destination.exportURL(url,ext:ext,reserved:Set(self.exports.values)) else {
                d.delegate=nil;completionHandler(nil);self.notice("导出未完成。请核对当前账号，另选文件名或保存位置。");return
            }
            self.exports[ObjectIdentifier(d)]=file
            completionHandler(file)
        }
    }
    func downloadDidFinish(_ d:WKDownload){
        if let url=exports.removeValue(forKey:ObjectIdentifier(d)){notice("已导出「\(url.lastPathComponent)」。")}
    }
    func download(_ d:WKDownload,didFailWithError error:Error,resumeData:Data?){
        exports.removeValue(forKey:ObjectIdentifier(d))
        notice("导出失败。请确认目标文件夹可写并有足够空间，再重新导出。")
    }
    func webView(_ w:WKWebView,runJavaScriptConfirmPanelWithMessage message:String,initiatedByFrame frame:WKFrameInfo,completionHandler:@escaping(Bool)->Void){
        let a=NSAlert();a.messageText=message;a.addButton(withTitle:"确定");a.addButton(withTitle:"取消")
        a.beginSheetModal(for:win){completionHandler($0 == .alertFirstButtonReturn)}
    }
    func webView(_ w:WKWebView,runJavaScriptAlertPanelWithMessage message:String,initiatedByFrame frame:WKFrameInfo,completionHandler:@escaping()->Void){
        let a=NSAlert();a.messageText=message;a.beginSheetModal(for:win){_ in completionHandler()}
    }
}
let app=NSApplication.shared
let client=TeamClient()
app.delegate=client
app.setActivationPolicy(.regular)
app.run()
