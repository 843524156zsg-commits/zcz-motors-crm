import SwiftUI
import Speech
import AVFoundation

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
    // AnalyzerInput has a non-throwing PCM precondition. Validate the
    // recommended format and every converted buffer before crossing it.
    static func safeFormat(_ format:AVAudioFormat)->Bool {
        format.commonFormat == .pcmFormatInt16 && format.channelCount==1 &&
        format.sampleRate.isFinite && format.sampleRate>0
    }
    // A small, static vocabulary biases local dictation only. Never rewrite
    // a transcript, pass customer information, or inject a suggested reply.
    static func addHints(to analyzer:SpeechAnalyzer) async throws {
        let context=AnalysisContext()
        context.contextualStrings[.general]=["看车","看车吗","可以看车","试车","验车","提车","车况","里程","车源","二手车","新车","卡车","实拍","报价","运费","口岸","交车"]
        try await analyzer.setContext(context)
    }
    static func transcriber(_ locale:Locale)->DictationTranscriber {
        var preset=DictationTranscriber.Preset.progressiveLongDictation
        preset.attributeOptions.insert(.transcriptionConfidence)
        return DictationTranscriber(locale:locale,preset:preset)
    }
    static func collect(_ event:DictationTranscriber.Result,into transcript:inout VoiceTranscript) {
        let uncertain=event.isFinal && event.text.runs.contains { run in
            guard let confidence=run.transcriptionConfidence,confidence<0.65 else{return false}
            return event.text[run.range].characters.contains(where:{$0.isLetter || $0.isNumber})
        }
        transcript.accept(String(event.text.characters),finalized:event.isFinal,lowConfidence:uncertain)
    }
    static func format(for dictation:DictationTranscriber) async ->AVAudioFormat? {
        if let preferred=await SpeechAnalyzer.bestAvailableAudioFormat(compatibleWith:[dictation]),
           safeFormat(preferred) {return preferred}
        return await dictation.availableCompatibleAudioFormats.first(where:safeFormat)
    }
    init(from:AVAudioFormat,to:AVAudioFormat)throws {
        guard Self.safeFormat(to),from.commonFormat == .pcmFormatFloat32,
              from.sampleRate.isFinite,from.sampleRate>0,from.channelCount>0,
              let converter=AVAudioConverter(from:from,to:to) else {throw CRMError.unavailable}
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
        var power:Float=0
        for i in 0..<frames {
            let value=samples[i*buffer.stride]
            power+=value*value
        }
        duration+=seconds
        if power/Float(frames)>0.000001 {audible+=seconds}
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

#if os(iOS)
@available(iOS 26.0, *)
@MainActor final class MandarinCapture:ObservableObject {
    enum Phase {case idle,permission,model,listening,finishing}
    @Published private(set) var phase=Phase.idle
    @Published private(set) var preview=""
    @Published private(set) var seconds=0
    @Published private(set) var failure=""
    private var runID=UUID()
    private var analyzer:SpeechAnalyzer?
    private var source:MandarinAudio?
    private var engine:AVAudioEngine?
    private var output:Task<VoiceTranscript,Error>?
    private var timer:Task<Void,Never>?
    private var ownsSession=false
    private var tapped=false
    private func guardRun(_ token:UUID)throws {
        guard runID==token,!Task.isCancelled else {throw CancellationError()}
    }
    private func closeMicrophone() {
        if let engine {
            if tapped {engine.inputNode.removeTap(onBus:0);tapped=false}
            engine.stop()
        }
        engine=nil
        if ownsSession {
            try? AVAudioSession.sharedInstance().setActive(false,options:.notifyOthersOnDeactivation)
            ownsSession=false
        }
    }
    func cancel(_ message:String="") {
        runID=UUID()
        timer?.cancel();timer=nil
        closeMicrophone()
        source?.finish();source=nil
        output?.cancel();output=nil
        if let analyzer {Task {await analyzer.cancelAndFinishNow()}}
        analyzer=nil
        phase = .idle;preview="";seconds=0;failure=message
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
            let granted=await AVAudioApplication.requestRecordPermission()
            try guardRun(token)
            guard granted else {
                throw CRMError.rejected("麦克风未获允许。可在手机设置中为 ZCZ CRM 开启麦克风，或直接输入中文。")
            }
            // The system permission sheet can still be dismissing when
            // requestRecordPermission returns. Do not open a background mic.
            for _ in 0..<40 {
                if UIApplication.shared.applicationState != .inactive {break}
                try await Task.sleep(for:.milliseconds(50))
                try guardRun(token)
            }
            guard UIApplication.shared.applicationState == .active else {throw CancellationError()}
            phase = .model
            schedule(token,limit:120,message:"普通话资源准备超时，未提交。请稍后重试。")
            guard let locale=await DictationTranscriber.supportedLocale(equivalentTo:Locale(identifier:"zh-CN")) else {
                throw CRMError.rejected("此设备暂不支持本机普通话听写，请直接输入中文。")
            }
            try guardRun(token)
            let dictation=MandarinAudio.transcriber(locale)
            if let download=try await AssetInventory.assetInstallationRequest(supporting:[dictation]) {
                try guardRun(token)
                try await download.downloadAndInstall()
            }
            try guardRun(token)
            guard let format=await MandarinAudio.format(for:dictation) else {
                throw CRMError.rejected("本机普通话资源暂不可用，请稍后重试。")
            }
            try guardRun(token)
            let analyzer=SpeechAnalyzer(modules:[dictation])
            self.analyzer=analyzer
            try? await MandarinAudio.addHints(to:analyzer)
            try guardRun(token)
            try await analyzer.prepareToAnalyze(in:format)
            try guardRun(token)
            guard UIApplication.shared.applicationState == .active else {throw CancellationError()}
            let session=AVAudioSession.sharedInstance()
            try session.setCategory(.record,mode:.measurement)
            try session.setActive(true)
            ownsSession=true
            guard session.isInputAvailable else {throw CRMError.rejected("当前没有可用的麦克风。")}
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
                        MandarinAudio.collect(event,into:&transcript)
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
            guard UIApplication.shared.applicationState == .active,node.outputFormat(forBus:0)==input else {throw CancellationError()}
            node.installTap(onBus:0,bufferSize:1024,format:nil,block:Self.microphone(source))
            tapped=true
            engine.prepare()
            try engine.start()
            phase = .listening
            schedule(token,limit:60,message:"录音达到 60 秒，未提交。请分段说。")
        } catch {
            guard runID==token else{return}
            let fallback=phase == .model ? "无法准备普通话听写，请检查网络和麦克风后重试。":"录音没有开始，请重试。"
            cancel((error as? CRMError)?.localizedDescription ?? fallback)
        }
    }
    func stop() async -> (text:String,uncertain:Bool)? {
        guard phase == .listening,let analyzer,let source,let output else{return nil}
        let token=runID
        phase = .finishing
        schedule(token,limit:12,message:"识别未完成，未提交。请重试。")
        let running=engine?.isRunning==true
        closeMicrophone()
        do {
            guard source.finish(),running else {throw CRMError.rejected("没有录到清晰语音，未提交。")}
            try await analyzer.finalizeAndFinishThroughEndOfInput()
            let transcript=try await output.value
            try guardRun(token)
            let text=try transcript.finished(audible:true)
            self.analyzer=nil;self.output=nil
            cancel()
            return (text,transcript.uncertain)
        } catch {
            if runID==token {cancel((error as? CRMError)?.localizedDescription ?? "语音识别失败，未提交。请重试。")}
            return nil
        }
    }
}
#endif

#if os(iOS)
@available(iOS 26.0, *)
struct VoiceControls:View {
    @EnvironmentObject var store:Store
    @Environment(\.scenePhase) private var scene
    @StateObject private var microphone=MandarinCapture()
    @State private var target:UUID?
    @State private var stopping=false
    @Binding var active:Bool
    @Binding var issue:String
    let client:Client
    let text:String
    let files:[ReplyMedia]
    let unavailable:Bool
    let submit:(UUID,String,Bool)->Void
    private var suffix:String {
        guard let kind=files.first?.kind else{return ""}
        return kind == .video ? " · 含 1 条视频":" · 含 \(files.count) 张照片"
    }
    private func cancel(_ message:String="已取消语音，未提交。"){
        guard let id=target else{return}
        target=nil;active=false;stopping=false
        store.cancelVoice(id)
        microphone.cancel()
        issue=message
    }
    private func start(){
        guard !active,target==nil,scene == .active,!unavailable else{return}
        do {
            let id=try store.beginVoice(client:client,text:text,media:files)
            target=id;active=true;issue=""
            Task { @MainActor in
                guard target==id else{return}
                await microphone.start()
                if target==id && microphone.phase == .idle {cancel(microphone.failure)}
            }
        }catch {issue=error.localizedDescription}
    }
    private func stop(){
        guard let id=target,!stopping,microphone.phase == .listening else{return}
        stopping=true
        Task { @MainActor in
            guard target==id else{return}
            let result=await microphone.stop()
            guard target==id else{return}
            guard let result,scene == .active,!unavailable else {
                cancel(microphone.failure.isEmpty ? "语音已中断，未提交。":microphone.failure)
                return
            }
            target=nil;active=false;stopping=false
            submit(id,result.text,result.uncertain)
        }
    }
    var body:some View {
        VStack(alignment:.leading,spacing:8) {
            if active {
                if !microphone.preview.isEmpty {
                    Text(microphone.preview).font(.body).lineLimit(5).accessibilityLabel("识别预览，"+microphone.preview)
                }
                switch microphone.phase {
                case .permission:ProgressView("正在请求麦克风权限")
                case .model:ProgressView("正在准备普通话听写，首次可能需下载")
                case .listening:
                    Label("正在听 · \(microphone.seconds) / 60 秒",systemImage:"waveform").font(.caption.bold()).foregroundStyle(.red)
                case .finishing:ProgressView("正在完成识别")
                case .idle:EmptyView()
                }
                HStack {
                    if microphone.phase == .listening {
                        Button {stop()} label:{Label("结束并提交"+suffix,systemImage:"stop.fill")}
                            .buttonStyle(.borderedProminent).disabled(stopping)
                    }
                    Button("取消语音"){cancel()}.buttonStyle(.borderless)
                }
            } else {
                Button {start()} label:{Label("说中文"+suffix,systemImage:"mic.fill")}
                    .buttonStyle(.bordered)
                    .disabled(unavailable || !text.clean.isEmpty || store.pending != nil)
            }
            if !text.clean.isEmpty {
                Text("已输入文字。请先处理这段草稿，再用语音代回。").font(.caption).foregroundStyle(.secondary)
            } else {
                let direct=SalesReplyStatus(store.snapshot?.sync,healthy:store.healthy)
                Text("点「结束并提交」只提交识别文字，不发录音。"+(files.isEmpty ? (direct == .enabled ? "":"请在交办核对译文和发送状态。"):"附件一起提交，先核对车牌。"))
                    .font(.caption).foregroundStyle(.secondary)
            }
        }
        .onChange(of:microphone.failure){_,failure in if !failure.isEmpty {cancel(failure)}}
        .onChange(of:scene){_,state in
            if state == .background || (state == .inactive && microphone.phase != .permission) {cancel("已切出工作台，未提交语音。")}
        }
        .onChange(of:unavailable){_,disabled in if disabled {cancel("客户或同步状态已变化，未提交语音。")}}
        .onChange(of:store.session){cancel()}
        .onChange(of:client.id){cancel()}
        .onChange(of:files.map(\.id)){cancel()}
        .onChange(of:text){cancel()}
        .onReceive(NotificationCenter.default.publisher(for:AVAudioSession.interruptionNotification)){_ in
            cancel("录音被打断，未提交。")
        }
        .onReceive(NotificationCenter.default.publisher(for:AVAudioSession.routeChangeNotification)){note in
            if microphone.phase == .listening,let raw=note.userInfo?[AVAudioSessionRouteChangeReasonKey] as? UInt,
               let reason=AVAudioSession.RouteChangeReason(rawValue:raw),[.oldDeviceUnavailable,.newDeviceAvailable,.noSuitableRouteForCategory].contains(reason) {
                cancel("麦克风已切换，未提交。")
            }
        }
        .onDisappear{cancel()}
    }
}
#endif
