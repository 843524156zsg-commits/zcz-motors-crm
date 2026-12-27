import AppKit
import WebKit
import UniformTypeIdentifiers
import Foundation

import Speech
import AVFoundation
import ImageIO

// 与手机版相同的本机普通话听写。仅将识别文字交给当前窗口，不保存或上传录音。
private enum CaptureError:LocalizedError {
    case rejected(String)
    var errorDescription:String? {switch self {case let .rejected(text):return text}}
}

// The tap runs on an audio callback, never on the UI actor. Copy through the
// converter into a fresh buffer before AVAudioEngine can reuse the input.
// Fail closed on interruption, lost frames, a bounded stream overflow or silence.
@available(iOS 26.0, macOS 26.0, *)
final class MandarinAudio:@unchecked Sendable {
    let stream:AsyncStream<AnalyzerInput>
    private let continuation:AsyncStream<AnalyzerInput>.Continuation
    private let lock=NSLock()
    private let converter:AVAudioConverter
    private var duration=0.0
    private var audible=0.0
    private var finished=false
    private var failed=false
    static func safeFormat(_ format:AVAudioFormat)->Bool {
        format.commonFormat == .pcmFormatInt16 && format.channelCount==1 &&
        format.sampleRate.isFinite && format.sampleRate>0
    }
    static func format(for module:DictationTranscriber) async ->AVAudioFormat? {
        if let best=await SpeechAnalyzer.bestAvailableAudioFormat(compatibleWith:[module]),
           safeFormat(best) {return best}
        return await module.availableCompatibleAudioFormats.first(where:safeFormat)
    }
    static func dictation(_ locale:Locale)->DictationTranscriber {
        var preset=DictationTranscriber.Preset.progressiveLongDictation
        preset.reportingOptions.insert(.alternativeTranscriptions)
        preset.attributeOptions.insert(.transcriptionConfidence)
        return DictationTranscriber(locale:locale,preset:preset)
    }
    static func addHints(to analyzer:SpeechAnalyzer) async throws {
        let context=AnalysisContext()
        context.contextualStrings[.general]=["看车","看车吗","可以看车","试车","验车","提车","车况","里程","车源","二手车","新车","卡车","实拍","报价","运费","口岸","交车"]
        try await analyzer.setContext(context)
    }
    init(from:AVAudioFormat,to:AVAudioFormat)throws {
        // AnalyzerInput(buffer:) 对不兼容的 PCM 会直接中断进程，不能靠 catch 兜底。
        guard Self.safeFormat(to) else {
            throw CaptureError.rejected("本机听写音频格式暂不支持，请直接输入中文。")
        }
        guard from.sampleRate.isFinite,from.sampleRate>0,from.channelCount>0,from.commonFormat == .pcmFormatFloat32,
              let converter=AVAudioConverter(from:from,to:to) else {throw CaptureError.rejected("麦克风不可用，请检查输入设备。")}
        self.converter=converter
        converter.primeMethod = .none
        (stream,continuation)=AsyncStream.makeStream(of:AnalyzerInput.self,bufferingPolicy:.bufferingOldest(48))
    }
    func accept(_ buffer:AVAudioPCMBuffer) {
        lock.lock();defer{lock.unlock()}
        guard !finished,!failed else{return}
        guard buffer.format==converter.inputFormat,buffer.frameLength>0,
              let samples=buffer.floatChannelData?[0] else {failed=true;return}
        let frames=Int(buffer.frameLength)
        let seconds=Double(frames)/buffer.format.sampleRate
        var power:Float=0,mean:Float=0
        for i in 0..<frames {
            let value=samples[i*buffer.stride]
            power+=value*value
            mean+=value
        }
        duration+=seconds
        mean/=Float(frames)
        if power/Float(frames)-mean*mean>0.000001 {audible+=seconds}
        let format=converter.outputFormat
        let capacity=AVAudioFrameCount(ceil(seconds*format.sampleRate)+64)
        guard let output=AVAudioPCMBuffer(pcmFormat:format,frameCapacity:capacity) else {failed=true;return}
        var error:NSError?
        var supplied=false
        let status=converter.convert(to:output,error:&error) {_,request in
            if supplied {request.pointee = .noDataNow;return nil}
            supplied=true;request.pointee = .haveData
            return buffer
        }
        guard status != .error,error==nil,supplied,output.frameLength>0,
              Self.safeFormat(output.format),output.int16ChannelData != nil else {failed=true;return}
        if case .enqueued=continuation.yield(AnalyzerInput(buffer:output)) {} else {failed=true}
    }
    @discardableResult func finish()->Bool {
        lock.lock();defer{lock.unlock()}
        if !finished {finished=true;continuation.finish()}
        return !failed && duration>=0.20 && audible>=0.08
    }
}

struct VoiceTranscript {
    private(set) var final=""
    private(set) var partial=""
    private var segments=[[String]]()
    private var unclear=false
    var preview:String {final+partial}
    @available(macOS 26.0, *)
    mutating func accept(_ event:DictationTranscriber.Result) {
        if event.isFinal {
            for run in event.text.runs {
                if let confidence=run.transcriptionConfidence, confidence<0.5,
                   event.text[run.range].characters.contains(where:{$0.isLetter || $0.isNumber}) {
                    unclear=true
                }
            }
        }
        accept(String(event.text.characters),finalized:event.isFinal,
               alternatives:event.isFinal ? event.alternatives.prefix(8).map{String($0.characters)} : [])
    }
    mutating func accept(_ text:String,finalized:Bool,alternatives:[String]=[]) {
        if finalized {
            final+=text;partial=""
            segments.append([text]+alternatives.prefix(8).filter{!$0.isEmpty && $0 != text})
        }
        else {partial=text}
    }
    // Compare the recognizer's own candidates in the context of the entire
    // utterance, including actions split across adjacent final segments.
    // Never change the transcript or infer a price from the conversation.
    private static let terms=try! NSRegularExpression(pattern:#"看车|开车|试车|验车|交车|提车|试驾|订车|退车|不|未|无|别|没|含|另付|买方|卖方|运费|税费|清关|发货|到港|单价|总价|美元|美金|人民币|欧元|新西兰元|元|美刀|USD|CNY|NZD|JPY|EUR|[¥$€₮]|[0-9]+(?:\.[0-9]+)?|[零〇一二两三四五六七八九十百千万亿]+"#)
    private static func significant(_ text:String)->[String] {
        let s=text.precomposedStringWithCompatibilityMapping.uppercased()
            .filter{!$0.isWhitespace}
            .replacingOccurrences(of:#"(?<=\d),(?=\d{3}(?:\D|$))"#,with:"",options:.regularExpression)
        return terms.matches(in:s,range:NSRange(s.startIndex...,in:s)).map{(s as NSString).substring(with:$0.range)}
    }
    var needsReview:Bool {
        if unclear {return true}
        // Reproduced locally even with no opposing alternative and high
        // recognition confidence. Keep the real phrase editable, never swap it.
        if final.filter({!$0.isWhitespace}).range(of:"[看开]车(?!门|况|窗|架|身|型|牌|灯)",options:.regularExpression) != nil {return true}
        let expected=Self.significant(final)
        for (i,part) in segments.enumerated() where part.count>1 {
            let start=segments.prefix(i).map{$0[0]}.joined()
            let end=segments.dropFirst(i+1).map{$0[0]}.joined()
            for alt in part.dropFirst() where Self.significant(start+alt+end) != expected {return true}
        }
        return false
    }
    func finished(audible:Bool)throws->String {
        let result=final.trimmingCharacters(in:.whitespacesAndNewlines)
        guard audible,!result.contains("\0"),partial.trimmingCharacters(in:.whitespacesAndNewlines).isEmpty,result.rangeOfCharacter(from:.alphanumerics) != nil else {
            throw CaptureError.rejected("没有识别到完整语音，未提交。请重试。")
        }
        guard result.utf16.count<=2400 else {throw CaptureError.rejected("语音文字太长，未提交。请分段说。")}
        return result
    }
}

@available(macOS 26.0, *)
@MainActor final class DeskSpeech {
    enum Phase {case idle,permission,model,listening,finishing}
    private(set) var phase=Phase.idle {didSet {if phase != .idle {emit(String(describing:phase),"")}}}
    private(set) var preview="" {didSet {if !preview.isEmpty {emit("preview",preview)}}}
    private(set) var seconds=0 {didSet {if seconds>0 {emit("clock",String(seconds))}}}
    var emit:(String,String)->Void = {_,_ in}
    var foreground:()->Bool = {false}
    private var runID=UUID()
    private var analyzer:SpeechAnalyzer?
    private var source:MandarinAudio?
    private var engine:AVAudioEngine?
    private var output:Task<VoiceTranscript,Error>?
    private var timer:Task<Void,Never>?
    private var changes:NSObjectProtocol?
    private var tapped=false
    private func guardRun(_ token:UUID)throws {
        guard runID==token,!Task.isCancelled,foreground() else {throw CancellationError()}
    }
    private func closeMicrophone() {
        if let changes {NotificationCenter.default.removeObserver(changes);self.changes=nil}
        if let engine {
            if tapped {engine.inputNode.removeTap(onBus:0);tapped=false}
            engine.stop()
        }
        engine=nil
    }
    func cancel(_ message:String="") {
        runID=UUID()
        timer?.cancel();timer=nil
        closeMicrophone()
        source?.finish();source=nil
        output?.cancel();output=nil
        if let analyzer {Task {await analyzer.cancelAndFinishNow()}}
        analyzer=nil
        phase = .idle;preview="";seconds=0
        if !message.isEmpty {emit("error",message)}
    }
    private nonisolated static func microphone(_ audio:MandarinAudio)->AVAudioNodeTapBlock {
        {buffer,_ in audio.accept(buffer)}
    }
    private func schedule(_ token:UUID,limit:Int,message:String) {
        timer?.cancel()
        timer=Task { [weak self] in
            for n in 1...limit {
                do {try await Task.sleep(for:.seconds(1))}catch{return}
                guard let self,token==runID else{return}
                if phase == .listening {seconds=n}
            }
            self?.cancel(message)
        }
    }
    func start() async {
        guard phase == .idle else{return}
        cancel()
        let token=runID
        phase = .permission
        do {
            let granted=await AVCaptureDevice.requestAccess(for:.audio)
            // The system permission sheet can briefly retain key focus after
            // dismissal. Wait for our own unchanged page, never record behind it.
            guard runID==token,!Task.isCancelled else {throw CancellationError()}
            guard granted else {
                throw CaptureError.rejected("麦克风未获允许。可在系统设置的隐私与安全性中为 ZCZ CRM 开启麦克风，或直接输入中文。")
            }
            for _ in 0..<30 {
                if foreground() {break}
                guard runID==token else {throw CancellationError()}
                try await Task.sleep(for:.milliseconds(50))
            }
            try guardRun(token)
            phase = .model
            schedule(token,limit:120,message:"普通话资源准备超时，未提交。请稍后重试。")
            guard let locale=await DictationTranscriber.supportedLocale(equivalentTo:Locale(identifier:"zh-CN")) else {
                throw CaptureError.rejected("此设备暂不支持本机普通话听写，请直接输入中文。")
            }
            try guardRun(token)
            let dictation=MandarinAudio.dictation(locale)
            if !(await DictationTranscriber.installedLocales.contains(locale)),
               let download=try await AssetInventory.assetInstallationRequest(supporting:[dictation]) {
                try guardRun(token)
                try await download.downloadAndInstall()
            }
            try guardRun(token)
            guard let format=await MandarinAudio.format(for:dictation) else {
                throw CaptureError.rejected("本机普通话资源暂不可用，请稍后重试。")
            }
            try guardRun(token)
            let analyzer=SpeechAnalyzer(modules:[dictation])
            self.analyzer=analyzer
            try? await MandarinAudio.addHints(to:analyzer)
            try guardRun(token)
            try await analyzer.prepareToAnalyze(in:format)
            try guardRun(token)
            let engine=AVAudioEngine()
            self.engine=engine
            let node=engine.inputNode
            let input=node.outputFormat(forBus:0)
            let source=try MandarinAudio(from:input,to:format)
            self.source=source
            output=Task { @MainActor [weak self] in
                var transcript=VoiceTranscript()
                do {
                    for try await event in dictation.results {
                        guard let self,runID==token else {throw CancellationError()}
                        transcript.accept(event)
                        preview=transcript.preview
                    }
                    guard let self,runID==token,phase == .finishing else {throw CancellationError()}
                    return transcript
                } catch {
                    if let self,self.runID==token {self.cancel("语音识别中断，未提交。请重试。")}
                    throw error
                }
            }
            try await analyzer.start(inputSequence:source.stream)
            try guardRun(token)
            guard foreground(),node.outputFormat(forBus:0)==input else {throw CancellationError()}
            node.installTap(onBus:0,bufferSize:1024,format:nil,block:Self.microphone(source))
            tapped=true
            changes=NotificationCenter.default.addObserver(forName:.AVAudioEngineConfigurationChange,object:engine,queue:.main) { [weak self] _ in
                Task { @MainActor in
                    if let self, self.runID==token {self.cancel("录音设备已变化，未提交。")}
                }
            }
            engine.prepare()
            try engine.start()
            phase = .listening
            schedule(token,limit:60,message:"录音达到 60 秒，未提交。请分段说。")
        } catch {
            guard runID==token else{return}
            let fallback=phase == .model ? "无法准备普通话听写，请检查网络和麦克风后重试。":"录音没有开始，请重试。"
            cancel((error as? CaptureError)?.localizedDescription ?? fallback)
        }
    }
    func stop() async -> (text:String,review:Bool)? {
        guard phase == .listening,let analyzer,let source,let output else{return nil}
        let token=runID
        phase = .finishing
        schedule(token,limit:12,message:"识别未完成，未提交。请重试。")
        let running=engine?.isRunning==true
        closeMicrophone()
        do {
            guard source.finish(),running else {throw CaptureError.rejected("没有录到清晰语音，未提交。")}
            try await analyzer.finalizeAndFinishThroughEndOfInput()
            let transcript=try await output.value
            try guardRun(token)
            let text=try transcript.finished(audible:true)
            self.analyzer=nil;self.output=nil
            cancel()
            return (text,transcript.needsReview)
        } catch {
            if runID==token {cancel((error as? CaptureError)?.localizedDescription ?? "语音识别失败，未提交。请重试。")}
            return nil
        }
    }
}

// The computer picker also accepts iPhone HEIC photos. Convert only explicitly
// selected HEIC/HEIF files to a JPEG that the existing upload route understands.
// Discard the source metadata and give each converted file a random name.
enum PickerFiles {
    static let types:[UTType]=[.jpeg,.png,.webP,.heic,.heif,.mpeg4Movie,.quickTimeMovie]
    static let megabyte=1024*1024
    static func prepare(_ urls:[URL],in folder:URL)throws ->[URL] {
        guard (1...6).contains(urls.count) else {throw CaptureError.rejected("一次最多选择 6 张照片或 1 条视频。")}
        var prepared=[URL]()
        var total=0
        for url in urls {
            guard url.isFileURL,
                  let info=try? url.resourceValues(forKeys:[.isRegularFileKey,.isSymbolicLinkKey,.fileSizeKey,.contentTypeKey]),
                  info.isRegularFile==true,info.isSymbolicLink != true,let size=info.fileSize,size>0,
                  let type=info.contentType,types.contains(type) else {
                throw CaptureError.rejected("请选本机可用的 JPG、PNG、WebP、HEIC 照片或 MOV、MP4 视频。")
            }
            let video=type.conforms(to:.movie)
            if video && urls.count != 1 {throw CaptureError.rejected("每次只能选择一条视频，请与照片分开。")}
            let result:URL
            if type == .heic || type == .heif {
                guard size<=32*megabyte else {throw CaptureError.rejected("HEIC 原图过大，请先导出较小的 JPG。")}
                result=try jpeg(url,in:folder)
            } else {result=url}
            let bytes=try result.resourceValues(forKeys:[.fileSizeKey]).fileSize ?? 0
            total+=bytes
            guard bytes>0,bytes<=(video ? 32:10)*megabyte,total<=48*megabyte else {
                throw CaptureError.rejected("每张照片最多 10 MB，合计最多 48 MB，视频最多 32 MB。")
            }
            prepared.append(result)
        }
        return prepared
    }
    static func jpeg(_ url:URL,in folder:URL)throws->URL {
        let failed=CaptureError.rejected("无法读取这张 HEIC 照片。请先导出 JPG 后再选。")
        guard let src=CGImageSourceCreateWithURL(url as CFURL,nil),
              let kind=CGImageSourceGetType(src) as String?,kind==UTType.heic.identifier || kind==UTType.heif.identifier,
              CGImageSourceGetCount(src)>0 else {throw failed}
        try FileManager.default.createDirectory(at:folder,withIntermediateDirectories:true,attributes:[.posixPermissions:0o700])
        let dest=folder.appendingPathComponent(UUID().uuidString).appendingPathExtension("jpg")
        let opts:[CFString:Any]=[kCGImageSourceThumbnailMaxPixelSize:4096,
            kCGImageSourceCreateThumbnailFromImageAlways:true,kCGImageSourceCreateThumbnailWithTransform:true]
        guard let image=CGImageSourceCreateThumbnailAtIndex(src,0,opts as CFDictionary),
              let out=CGImageDestinationCreateWithURL(dest as CFURL,UTType.jpeg.identifier as CFString,1,nil)
        else {throw failed}
        CGImageDestinationAddImage(out,image,[kCGImageDestinationLossyCompressionQuality:0.91] as CFDictionary)
        guard CGImageDestinationFinalize(out) else {throw failed}
        return dest
    }
}

@MainActor final class DeskApp: NSObject, NSApplicationDelegate, NSWindowDelegate, WKNavigationDelegate, WKUIDelegate, WKDownloadDelegate, WKScriptMessageHandler {
    let home = URL(string: "http://127.0.0.1:18711/")!
    var win: NSWindow!
    var web: WKWebView!
    var status: NSTextField!
    var retry: NSButton!
    var child: Process?
    var allowedToQuit = false
    var generation = 0
    private var speech:AnyObject?
    private var voiceToken:String?
    private var voiceKey:String?
    private var picker:NSOpenPanel?
    private var preparing=false
    private var pickerGeneration=0
    private var convertedFiles=[URL]()
    private func clearPickerFiles(){
        pickerGeneration+=1
        picker?.cancel(nil)
        for folder in convertedFiles {try? FileManager.default.removeItem(at:folder)}
        convertedFiles.removeAll()
    }
    private func mainPage(_ u:URL?)->Bool {
        local(u) && u?.password == nil && u?.path == "/"
    }
    private func trusted(_ frame:WKFrameInfo)->Bool {
        let origin=frame.securityOrigin
        return frame.isMainFrame && origin.protocol=="http" && origin.host=="127.0.0.1"
            && origin.port==18711 && mainPage(frame.request.url) && mainPage(web.url)
    }
    private var front:Bool {
        win.isKeyWindow && NSApp.isActive && !web.isHidden && !web.isLoading && mainPage(web.url)
    }
    private func interruptVoice(_ reason:String="录音已中断，未提交。") {
        if #available(macOS 26.0,*),let session=speech as? DeskSpeech {
            session.cancel(!reason.isEmpty && session.phase == .permission ?
                           "请先允许使用麦克风，再点「说中文」。这次还未录音。":reason)
        }
        speech=nil;voiceToken=nil;voiceKey=nil
    }
    private func notifyVoice(_ token:String,_ key:String,_ phase:String,_ text:String) {
        guard voiceToken==token,voiceKey==key else{return}
        if ["error","result","review"].contains(phase) {speech=nil;voiceToken=nil;voiceKey=nil}
        guard mainPage(web.url),!web.isLoading,phase=="error" || front else{return}
        let event=["token":token,"key":key,"phase":phase,"text":text]
        web.callAsyncJavaScript("return window.zczVoiceEvent?.(voiceEvent) === true",
                                arguments:["voiceEvent":event],in:nil,in:.page) { [weak self] reply in
            guard let self,self.voiceToken==token else{return}
            if case .success(let ok)=reply,ok as? Bool==true {return}
            self.interruptVoice("录音页面已变化，未提交。")
        }
    }
    func userContentController(_ controller:WKUserContentController,didReceive message:WKScriptMessage) {
        guard #available(macOS 26.0,*),message.name=="zczVoice",message.webView===web,
              trusted(message.frameInfo),let payload=message.body as? [String:String],payload.count==3,
              let action=payload["action"],let token=payload["token"],UUID(uuidString:token) != nil,
              let key=payload["key"],key.range(of:"^[1-9][0-9]{0,3}-[0-9]{4}[A-Z]?$",options:.regularExpression) != nil else{return}
        if action=="cancel",token==voiceToken,key==voiceKey {interruptVoice("");return}
        guard front,picker==nil,!preparing else {interruptVoice();return}
        if action=="start",voiceToken==nil {
            let session=DeskSpeech()
            voiceToken=token;voiceKey=key;speech=session
            session.foreground={ [weak self] in self?.front==true && self?.voiceToken==token }
            session.emit={ [weak self] phase,text in self?.notifyVoice(token,key,phase,text) }
            Task { @MainActor [weak self] in
                guard let self,self.voiceToken==token else{return}
                guard self.front else {self.interruptVoice();return}
                await session.start()
            }
        } else if action=="stop",token==voiceToken,key==voiceKey,
                  let session=speech as? DeskSpeech,session.phase == .listening {
            Task { @MainActor [weak self] in
                if let result=await session.stop(),let self,self.front,self.voiceToken==token {
                    self.notifyVoice(token,key,result.review ? "review":"result",result.text)
                }
            }
        }
    }
    let client: URLSession = {
        let conf = URLSessionConfiguration.ephemeral
        conf.timeoutIntervalForRequest = 2
        conf.connectionProxyDictionary = [:]
        return URLSession(configuration: conf)
    }()
    func applicationDidFinishLaunching(_ notification: Notification) {
        let bar = NSMenu()
        func menu(_ title: String) -> NSMenu {
            let i = NSMenuItem(); bar.addItem(i)
            let m = NSMenu(title:title); i.submenu = m; return m
        }
        let app = menu("ZCZ CRM")
        app.addItem(withTitle:"关于 ZCZ CRM",action:#selector(NSApplication.orderFrontStandardAboutPanel(_:)),keyEquivalent:"")
        app.addItem(.separator())
        app.addItem(withTitle:"隐藏 ZCZ CRM",action:#selector(NSApplication.hide(_:)),keyEquivalent:"h")
        app.addItem(withTitle:"退出 ZCZ CRM",action:#selector(NSApplication.terminate(_:)),keyEquivalent:"q")
        let edit = menu("编辑")
        for (name,method,key) in [("撤销","undo:","z"),("重做","redo:","Z"),("剪切","cut:","x"),("复制","copy:","c"),("粘贴","paste:","v"),("全选","selectAll:","a")] {
            edit.addItem(withTitle:name,action:Selector(method),keyEquivalent:key)
        }
        let view = menu("工作台")
        for (name,method,key) in [("刷新工作台",#selector(refresh),"r"),("放大",#selector(increase),"="),("缩小",#selector(decrease),"-"),("实际大小",#selector(normal),"0"),("用浏览器打开工作台",#selector(inBrowser),"")] {
            view.addItem(withTitle:name,action:method,keyEquivalent:key).target = self
        }
        let m = menu("窗口")
        m.addItem(withTitle:"最小化",action:#selector(NSWindow.performMiniaturize(_:)),keyEquivalent:"m")
        m.addItem(withTitle:"关闭窗口",action:#selector(NSWindow.performClose(_:)),keyEquivalent:"w")
        NSApp.windowsMenu=m; NSApp.mainMenu=bar
        let bounds=NSScreen.main?.visibleFrame ?? NSRect(x:0,y:0,width:1300,height:850)
        let size=NSRect(x:0,y:0,width:min(1490,bounds.width*0.94),height:min(965,bounds.height*0.90))
        win=NSWindow(contentRect:size,styleMask:[.titled,.closable,.miniaturizable,.resizable],backing:.buffered,defer:false)
        win.title="ZCZ Motors  ·  三人工作台";win.minSize=NSSize(width:780,height:540)
        win.delegate=self;win.isReleasedWhenClosed=false;win.center()
        win.setFrameAutosaveName("ZCZCRMWorkspace")
        let host=win.contentView!
        let config=WKWebViewConfiguration()
        config.websiteDataStore = .default()
        config.userContentController.addUserScript(WKUserScript(
            source:"Object.defineProperty(window,'zczNativePicker',{value:true});",
            injectionTime:.atDocumentStart,forMainFrameOnly:true))
        if #available(macOS 26.0,*) {config.userContentController.add(self,name:"zczVoice")}
        web=WKWebView(frame:host.bounds,configuration:config)
        web.navigationDelegate=self; web.uiDelegate=self
        web.autoresizingMask=[.width,.height];web.allowsBackForwardNavigationGestures=false
        web.isHidden=true;host.addSubview(web)
        status=NSTextField(labelWithString:"正在连接本机客户库…");status.font=NSFont.systemFont(ofSize:16,weight:.medium)
        retry=NSButton(title:"重新连接",target:self,action:#selector(launch)); retry.isHidden=true
        let stack=NSStackView(views:[status,retry]);stack.orientation = .vertical;stack.spacing=20
        host.addSubview(stack);stack.translatesAutoresizingMaskIntoConstraints=false
        NSLayoutConstraint.activate([stack.centerXAnchor.constraint(equalTo:host.centerXAnchor),stack.centerYAnchor.constraint(equalTo:host.centerYAnchor)])
        win.makeKeyAndOrderFront(nil);NSApp.activate(ignoringOtherApps:true); launch()
    }
    func applicationShouldHandleReopen(_ sender:NSApplication,hasVisibleWindows flag:Bool)->Bool{
        win.makeKeyAndOrderFront(nil);resumeDesk();return true
    }
    func applicationDidBecomeActive(_ notification: Notification) { resumeDesk() }
    private func lostFocus(){
        if #available(macOS 26.0,*),let session=speech as? DeskSpeech,session.phase == .permission {return}
        interruptVoice()
    }
    func applicationWillResignActive(_ notification:Notification) {lostFocus()}
    func windowDidResignKey(_ notification:Notification) {lostFocus()}
    func webView(_ webView:WKWebView,didStartProvisionalNavigation navigation:WKNavigation!) {
        interruptVoice();clearPickerFiles()
    }
    func resumeDesk() {
        guard let web=web,!web.isHidden,mainPage(web.url),!web.isLoading,picker==nil,!preparing,voiceToken==nil else { return }
        // Resume conditionally, preserving edits and the current customer.
        web.evaluateJavaScript("if (!document.hidden && typeof postponeRead==='function' && !postponeRead()) { if (typeof refresh==='function') void refresh(false); if (typeof loadAssistant==='function') void loadAssistant(); } void 0;")
    }
    func windowShouldClose(_ sender:NSWindow)->Bool{interruptVoice();pickerGeneration+=1;picker?.cancel(nil);sender.orderOut(nil);return false}
    func applicationWillTerminate(_ notification: Notification) {interruptVoice("");clearPickerFiles()}
    func applicationShouldTerminate(_ sender:NSApplication)->NSApplication.TerminateReply{
        if allowedToQuit || web == nil || web.isHidden {return .terminateNow}
        checkUnsaved{ ok in self.allowedToQuit=ok; sender.reply(toApplicationShouldTerminate:ok)}
        return .terminateLater
    }
    func checkUnsaved(_ action:@escaping(Bool)->Void){
        web.evaluateJavaScript("Boolean((typeof busy !== 'undefined' && busy) || (typeof dirty !== 'undefined' && dirty) || (typeof assistantUnsaved === 'function' && assistantUnsaved()))"){val,err in
            if val as? Bool == true || err != nil {
                let alert=NSAlert();alert.messageText="要放弃尚未保存的内容吗？"
                alert.addButton(withTitle:"返回工作台");alert.addButton(withTitle:"放弃并继续")
                action(alert.runModal() == .alertSecondButtonReturn)
            } else {action(true)}
        }
    }
    @objc func increase(){web.pageZoom=min(1.6,web.pageZoom+0.1)}
    @objc func decrease(){web.pageZoom=max(0.7,web.pageZoom-0.1)}
    @objc func normal(){web.pageZoom=1}
    @objc func inBrowser(){if localEnabled {NSWorkspace.shared.open(home)}}
    @objc func refresh(){guard picker==nil,!preparing else{return};interruptVoice();checkUnsaved{if $0 {self.launch()}}}
    func failure(_ message:String){interruptVoice();clearPickerFiles();web.isHidden=true; status.stringValue=message;status.isHidden=false;retry.isHidden=false}
    var localEnabled:Bool { Bundle.main.object(forInfoDictionaryKey:"EnableLocalCRM") as? Bool == true }
    @objc func launch(){
        guard localEnabled else {failure("交付版本未启用本机连接，请查阅 APPLE.md。");return}
        generation += 1;status.stringValue="正在连接本机客户库…";status.isHidden=false;retry.isHidden=true
        connect(attempt:0,version:generation)
    }
    func local(_ u:URL?)->Bool {u?.scheme=="http" && u?.host=="127.0.0.1" && u?.port==18711 && u?.user==nil}
    func connect(attempt:Int,version:Int){
        client.dataTask(with:home.appendingPathComponent("check")){data,resp,error in
            DispatchQueue.main.async{
                guard version==self.generation else{return}
                if let response=resp as? HTTPURLResponse {
                    guard self.local(response.url),response.statusCode==200,let data=data,
                          let info=try? JSONSerialization.jsonObject(with:data) as? [String:Any],
                          info["app"] as? String == "zcz-motors-crm-1" else {
                        self.failure("本机端口被其他服务占用。请先检查客户管理台。");return
                    }
                    self.web.load(URLRequest(url:self.home,cachePolicy:.reloadIgnoringLocalCacheData));return
                }
                self.failure("请手动启动独立的本机演示服务。")
            }
        }.resume()
    }
    func webView(_ webView:WKWebView,didFinish navigation:WKNavigation!){
        guard local(webView.url) else{return}
        status.isHidden=true;retry.isHidden=true;webView.isHidden=false;win.makeFirstResponder(webView)
    }
    func webView(_ webView:WKWebView,didFailProvisionalNavigation navigation:WKNavigation!,withError error:Error){
        if (error as NSError).code != NSURLErrorCancelled {failure("暂时无法读取本机客户库，请重新连接。")}
    }
    func webViewWebContentProcessDidTerminate(_ webView:WKWebView){failure("工作台已停止，请重新连接。")}
    func webView(_ webView:WKWebView,decidePolicyFor action:WKNavigationAction,decisionHandler:@escaping (WKNavigationActionPolicy)->Void){
        guard let u=action.request.url else {decisionHandler(.cancel);return}
        if local(u){decisionHandler(.allow);return}
        if action.shouldPerformDownload && u.absoluteString.hasPrefix("blob:"+home.absoluteString){decisionHandler(.download);return}
        decisionHandler(.cancel)
        if u.scheme=="whatsapp",action.navigationType == .linkActivated,
           let parts=URLComponents(url:u,resolvingAgainstBaseURL:false),u.user==nil,u.password==nil,u.port==nil,u.fragment==nil {
            if u.absoluteString=="whatsapp://" { NSWorkspace.shared.open(u);return }
            if parts.host=="send", parts.path.isEmpty, let items=parts.queryItems,items.count==1,
               items[0].name=="phone",let phone=items[0].value,phone.range(of:"^[1-9][0-9]{6,14}$",options:.regularExpression) != nil {
                if !NSWorkspace.shared.open(u),let fallback=URL(string:"https://web.whatsapp.com/send?phone="+phone){NSWorkspace.shared.open(fallback)}
            }
            return
        }
        if u.scheme=="https",["wa.me","web.whatsapp.com"].contains(u.host ?? ""), action.navigationType == .linkActivated {NSWorkspace.shared.open(u)}
    }
    func webView(_ webView:WKWebView,navigationAction:WKNavigationAction,didBecome download:WKDownload){download.delegate=self}
    func download(_ download:WKDownload,decideDestinationUsing response:URLResponse,suggestedFilename:String,completionHandler:@escaping(URL?)->Void){
        let save=NSSavePanel();save.nameFieldStringValue=(suggestedFilename as NSString).lastPathComponent
        save.beginSheetModal(for:win){result in completionHandler(result == .OK ? save.url : nil)}
    }
    private func releasePicker(_ reason:String=""){
        guard mainPage(web.url),!web.isLoading else{return}
        web.callAsyncJavaScript("""
            window.zczPickerCancelled?.()
            const feedback=document.getElementById('aqFeedback')
            if (reason && feedback) { feedback.textContent=reason; feedback.className='' }
            return true
            """,arguments:["reason":reason],in:nil,in:.page,completionHandler:nil)
    }
    func webView(_ webView: WKWebView, runOpenPanelWith parameters: WKOpenPanelParameters,
                 initiatedByFrame frame: WKFrameInfo, completionHandler: @escaping ([URL]?) -> Void) {
        guard webView===web,trusted(frame) else { completionHandler(nil);return }
        guard picker==nil,!preparing else {completionHandler(nil);return}
        guard voiceToken==nil,win.attachedSheet==nil,!webView.isLoading else {
            completionHandler(nil);releasePicker("请先结束语音或关闭当前弹窗，再选择附件。");return
        }
        let picker=NSOpenPanel()
        let version=pickerGeneration
        self.picker=picker
        picker.canChooseDirectories=false;picker.canChooseFiles=true
        picker.prompt="添加"
        picker.message="最多 6 张照片或 1 条视频。添加后可在原会话填写配文。"
        picker.allowsMultipleSelection=parameters.allowsMultipleSelection
        picker.allowedContentTypes=PickerFiles.types
        picker.beginSheetModal(for:win){ [weak self] result in
            guard let self,self.picker===picker else {completionHandler(nil);return}
            self.picker=nil
            guard result == .OK,self.pickerGeneration==version,self.mainPage(webView.url),!webView.isLoading else {
                completionHandler(nil);self.releasePicker();return
            }
            let folder=FileManager.default.temporaryDirectory.appendingPathComponent("ZCZ-CRM-"+UUID().uuidString,isDirectory:true)
            let files=picker.urls
            self.preparing=true
            Task { @MainActor in
                let selection=await Task.detached(priority:.userInitiated){
                    Result { try PickerFiles.prepare(files,in:folder) }
                }.value
                self.preparing=false
                if case .success(let ready)=selection, self.pickerGeneration==version,
                   self.mainPage(webView.url),!webView.isLoading,self.win.isVisible {
                    if ready != files {self.convertedFiles.append(folder)}
                    completionHandler(ready)
                    return
                }
                try? FileManager.default.removeItem(at:folder)
                completionHandler(nil)
                if case .failure(let problem)=selection, self.pickerGeneration==version {
                    self.releasePicker((problem as? CaptureError)?.localizedDescription ?? "文件暂时无法打开，请下载到本机后重试。")
                } else {self.releasePicker()}
            }
        }
    }
    func webView(_ webView:WKWebView,runJavaScriptConfirmPanelWithMessage message:String,initiatedByFrame frame:WKFrameInfo,completionHandler:@escaping(Bool)->Void){
        let a=NSAlert();a.messageText=message;a.addButton(withTitle:"确定");a.addButton(withTitle:"取消")
        a.beginSheetModal(for:win){completionHandler($0 == .alertFirstButtonReturn)}
    }
}
MainActor.assumeIsolated {
    let application = NSApplication.shared
    let desk = DeskApp()
    application.delegate=desk
    application.setActivationPolicy(.regular)
    withExtendedLifetime(desk) {application.run()}
}
