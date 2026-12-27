"""Optional offline Mandarin transcription probe. Never captures, plays or downloads audio."""
from pathlib import Path
import platform
import subprocess
import tempfile

SOURCE=Path(__file__).resolve().parents[1]/"ZCZCRM"
PHRASE="内部测试，明天下午三点可以看车吗？"
HARNESS=r'''
import Foundation
import AVFoundation
import Speech
@main struct LocalMandarin {
    static func main() async throws {
        guard let locale=await DictationTranscriber.supportedLocale(equivalentTo:Locale(identifier:"zh-CN")) else {
            print("SKIP: Mandarin is unsupported on this machine");return
        }
        let module=MandarinAudio.transcriber(locale)
        guard await AssetInventory.status(forModules:[module]) == .installed else {
            print("SKIP: no installed local Mandarin model for "+locale.identifier);return
        }
        guard let format=await MandarinAudio.format(for:module) else {print("SKIP: no compatible Int16 mono output");return}
        let file=try AVAudioFile(forReading:URL(fileURLWithPath:CommandLine.arguments[1]),commonFormat:.pcmFormatFloat32,interleaved:false)
        let mic=try MandarinAudio(from:file.processingFormat,to:format)
        let analyzer=SpeechAnalyzer(modules:[module])
        try await MandarinAudio.addHints(to:analyzer)
        try await analyzer.prepareToAnalyze(in:format)
        let output=Task {
            var voice=VoiceTranscript()
            for try await event in module.results {
                MandarinAudio.collect(event,into:&voice)
            }
            return voice
        }
        try await analyzer.start(inputSequence:mic.stream)
        while file.framePosition<file.length {
            guard let buffer=AVAudioPCMBuffer(pcmFormat:file.processingFormat,frameCapacity:4096) else {exit(3)}
            try file.read(into:buffer)
            if buffer.frameLength>0 {mic.accept(buffer)}
        }
        let audible=mic.finish()
        try await analyzer.finalizeAndFinishThroughEndOfInput()
        let result=try await output.value
        guard let transcript=try? result.finished(audible:audible) else {print("FAIL incomplete result");exit(4)}
        print("Local "+locale.identifier+" Int16 mono "+String(Int(format.sampleRate))+" Hz")
        print("Transcript: "+transcript)
        if let issue=VoiceTranscript.review(transcript,uncertain:result.uncertain) {
            print("HELD as editable draft: "+issue)
        } else if transcript.contains("看车") {
            print("PASS viewing phrase recognized")
        } else {print("FAIL unexpected wording not flagged");exit(5)}
    }
}
'''

def main():
    with tempfile.TemporaryDirectory(prefix="zcz-mandarin-") as tmp:
        audio=Path(tmp)/"test.aiff"
        src=Path(tmp)/"LocalMandarin.swift"
        src.write_text(HARNESS)
        binary=Path(tmp)/"probe"
        subprocess.run(['/usr/bin/say','-v','Tingting','-o',str(audio),PHRASE],check=True,timeout=25)
        print('Generated Mandarin AIFF fixture, bytes',audio.stat().st_size,flush=True)
        subprocess.run(['/usr/bin/swiftc','-parse-as-library','-warnings-as-errors','-target',platform.machine()+'-apple-macosx26.0',
                        str(SOURCE/'Models.swift'),str(SOURCE/'VoiceReply.swift'),str(src),'-o',str(binary)],check=True,timeout=60)
        subprocess.run([str(binary),str(audio)],check=True,timeout=35)

if __name__=='__main__':
    main()
