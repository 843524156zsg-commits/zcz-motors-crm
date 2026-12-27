"""Offline microphone-path tests. No device, real recording, speech assets, or external API."""
import platform
import subprocess
import tempfile
import threading
from http.server import ThreadingHTTPServer
from pathlib import Path
from reply_sync import SRC, harness, snapshot, Handler

HARNESS=r'''
import AppKit
import AVFoundation
@main struct VoiceCheck {
    static func audioSignal(_ level:Float)throws->Bool {
        let source=AVAudioFormat(standardFormatWithSampleRate:48000,channels:1)!
        let dest=AVAudioFormat(commonFormat:.pcmFormatInt16,sampleRate:16000,channels:1,interleaved:false)!
        let converter=try MandarinAudio(from:source,to:dest)
        for _ in 0..<24 {
            let input=AVAudioPCMBuffer(pcmFormat:source,frameCapacity:1024)!
            input.frameLength=1024
            let channel=input.floatChannelData![0]
            for n in 0..<1024 {channel[n]=level*Float(sin(Double(n)/13))}
            converter.accept(input)
        }
        return converter.finish()
    }
    @MainActor static func main(){
        let app=NSApplication.shared
        app.setActivationPolicy(.prohibited)
        Task { @MainActor in
            do {
                let source=AVAudioFormat(standardFormatWithSampleRate:48000,channels:1)!
                let stereo=AVAudioFormat(commonFormat:.pcmFormatInt16,sampleRate:16000,channels:2,interleaved:false)!
                guard (try? MandarinAudio(from:source,to:source))==nil,
                      (try? MandarinAudio(from:source,to:stereo))==nil,
                      try audioSignal(0)==false,try audioSignal(0.04) else {exit(12)}
                var result=VoiceTranscript()
                let expected="这辆车是四驱，价格是 12,345 美元。"
                result.accept("这辆",finalized:false)
                result.accept("这辆车",finalized:false)
                guard result.preview=="这辆车",(try? result.finished(audible:true))==nil else {exit(13)}
                result.accept("这辆车是四驱，",finalized:true)
                result.accept("价格",finalized:false)
                guard (try? result.finished(audible:true))==nil else {exit(14)}
                result.accept("价格是 12,345 美元。",finalized:true)
                guard try result.finished(audible:true)==expected,(try? result.finished(audible:false))==nil else {exit(15)}
                print("PASS synthetic PCM silence, resampling, partial replacement and final-only text")
                let s=Store()
                s.connect()
                for _ in 0..<300 {
                    if s.healthy && !s.busy {break}
                    try? await Task.sleep(for:.milliseconds(25))
                }
                guard s.healthy,let c=s.snapshot?.record("999-0001B"),s.rows.count>1 else {exit(16)}
                let other=s.rows[1]
                @MainActor func begin() throws ->UUID {try s.beginVoice(client:c,text:"",media:[])}
                @MainActor func complete(_ id:UUID,_ client:Client,_ text:String) async throws {
                    try await s.submitVoice(id,client:client,transcript:text,media:[])
                }
                s.rememberDraft("已有文字不要动",client:c,mode:"reply")
                guard (try? begin())==nil,s.draft(c,mode:"reply")?.text=="已有文字不要动" else {exit(17)}
                s.rememberDraft("",client:c,mode:"reply")
                guard (try? s.beginVoice(client:c,text:"未保存",media:[]))==nil else {exit(18)}
                let cancelled=try begin()
                guard (try? begin())==nil else {exit(19)}
                s.cancelVoice(cancelled)
                guard (try? await complete(cancelled,c,expected))==nil else {exit(20)}
                let wrong=try begin()
                guard (try? await complete(wrong,other,expected))==nil else {exit(21)}
                let silent=try begin()
                guard (try? await complete(silent,c," 。 "))==nil else {exit(22)}
                let crossed=try begin()
                s.didBackground()
                s.resume()
                guard (try? await complete(crossed,c,expected))==nil else {exit(23)}
                let changing=try begin()
                let file=ReplyMedia(key:c.id,kind:.image,bytes:Data([1]))
                try s.keepMedia([file],key:c.id,session:s.session)
                guard (try? await complete(changing,c,expected))==nil else {exit(24)}
                try s.keepMedia([],key:c.id,session:s.session)
                let old=try begin()
                s.logout();s.connect()
                for _ in 0..<300 {
                    if s.healthy && !s.busy {break}
                    try? await Task.sleep(for:.milliseconds(25))
                }
                guard s.healthy,(try? await complete(old,c,expected))==nil else {exit(25)}
                let ambiguous="明天下午3:00可以开车吗？"
                let held=try begin()
                guard (try? await complete(held,c,ambiguous))==nil,s.draft(c,mode:"reply")?.text==ambiguous,
                      s.history.isEmpty,VoiceTranscript.review("明天可以看车吗？",uncertain:false)==nil else {exit(28)}
                s.rememberDraft("",client:c,mode:"reply")
                let uncertain=try begin()
                guard (try? await s.submitVoice(uncertain,client:c,transcript:expected,media:[],uncertain:true))==nil,
                      s.draft(c,mode:"reply")?.text==expected,s.history.isEmpty else {exit(29)}
                s.rememberDraft("",client:c,mode:"reply")
                print("PASS ambiguous and low confidence transcripts held verbatim, zero requests")
                let accepted=try begin()
                let once=Task { @MainActor in try await complete(accepted,c,expected) }
                try await Task.sleep(for:.milliseconds(1))
                let duplicate:Void?=try? await complete(accepted,c,expected)
                try await once.value
                guard duplicate==nil,s.history.count==1,s.pending==nil,s.jobs.first?["text"]==expected,
                    s.draft(c,mode:"reply")==nil,(try? begin())==nil else {exit(26)}
                s.logout()
                print("PASS cancellation, cross-client, stale account, background, changed files, old draft, exact Chinese text submitted once")
                exit(0)
            }catch {print(error);exit(27)}
        }
        app.run()
    }
}
'''

def main():
    with tempfile.TemporaryDirectory(prefix="zcz-voice-") as tmp, ThreadingHTTPServer(("127.0.0.1",0),Handler) as server:
        server.origin=f"http://127.0.0.1:{server.server_port}"
        server.snapshots=(snapshot(False),snapshot(True))
        server.entries=server.posts=0
        server.post=None
        server.sent_at=0.
        server.lists,server.progress=[],[]
        src=Path(tmp)/"Harness.swift"
        src.write_text(harness(server.origin,server.server_port).split("import AppKit")[0]+HARNESS)
        binary=Path(tmp)/"probe"
        subprocess.run(["swiftc","-parse-as-library","-warnings-as-errors","-target",platform.machine()+"-apple-macosx26.0",
                        str(SRC/"Models.swift"),str(SRC/"VoiceReply.swift"),str(src),"-o",str(binary)],check=True,timeout=60)
        threading.Thread(target=server.serve_forever,daemon=True).start()
        try:
            run=subprocess.run([str(binary),str(Path(tmp)/"profile")],capture_output=True,text=True,timeout=45)
        finally:
            server.shutdown()
        if run.returncode:raise RuntimeError(f"voice check={run.returncode}, {run.stdout} {run.stderr[-450:]}")
        assert len(server.lists)==3 and server.posts==1
        assert set(server.post)=={"id","op","body","approved"}
        assert set(server.post["body"])=={"key","ver","revision","mode","text","nonce"}
        print(run.stdout.strip())

if __name__=="__main__":
    main()
