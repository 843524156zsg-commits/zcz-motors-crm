"""仅用合成音频和文本验证原生听写。不会启动工作台或访问真实输入设备。"""
import platform
from pathlib import Path
import subprocess
import tempfile
import unittest

MAIN = Path(__file__).with_name('main.swift')
FLAGS = ['/usr/bin/swiftc', '-swift-version', '5', '-target', platform.machine()+'-apple-macosx13.0']


@unittest.skipUnless(platform.system() == 'Darwin', '仅支持 macOS')
class NativeSpeechTests(unittest.TestCase):
    def test_desk_build(self):
        subprocess.run(FLAGS + ['-warnings-as-errors', '-typecheck', str(MAIN)], check=True)

    def test_synthetic_input(self):
        source = MAIN.read_text(encoding='utf-8')
        code, marker, _ = source.partition('@available(macOS 26.0, *)\n@MainActor final class DeskSpeech')
        self.assertTrue(marker)
        with tempfile.TemporaryDirectory() as tmp:
            main, binary = Path(tmp)/'main.swift', Path(tmp)/'sample'
            main.write_text(code + """
var t=VoiceTranscript()
t.accept("临时",finalized:false)
precondition((try? t.finished(audible:true)) == nil)
t.accept("运费",finalized:true)
t.accept("500 美元。",finalized:true)
precondition((try? t.finished(audible:true)) == "运费500 美元。")
precondition((try? t.finished(audible:false)) == nil)
t.accept("未完成",finalized:false)
precondition((try? t.finished(audible:true)) == nil)
for s in ["。"," ","无效\\0内容",String(repeating:"车",count:2401)] {
    var a=VoiceTranscript()
    a.accept(s,finalized:true)
    precondition((try? a.finished(audible:true)) == nil)
}
if #available(macOS 26.0, *) {
    let input=AVAudioFormat(standardFormatWithSampleRate:48000,channels:1)!
    let output=AVAudioFormat(commonFormat:.pcmFormatInt16,sampleRate:16000,channels:1,interleaved:false)!
    precondition((try? MandarinAudio(from:input,to:input)) == nil)
    func testBlock(_ sample:Float, repeats:Int,dc:Bool=false)->Bool {
        let tap=try! MandarinAudio(from:input,to:output)
        let buffer=AVAudioPCMBuffer(pcmFormat:input,frameCapacity:1024)!
        buffer.frameLength=1024
        for i in 0..<1024 {buffer.floatChannelData![0][i]=dc ? sample : sample*Float(sin(Double(i)/11))}
        for _ in 0..<repeats {tap.accept(buffer)}
        return tap.finish()
    }
    precondition(!testBlock(0,repeats:16))
    precondition(!testBlock(0.1,repeats:16,dc:true))
    precondition(!testBlock(0.1,repeats:2))
    precondition(testBlock(0.1,repeats:16))
    precondition(!testBlock(0.1,repeats:50))
}
for (top,alt,review) in [
    ("可以开车吗？","",true),("明天看车。","",true),("请打开车门","",false),
    ("车况很好","车况很好。",false),("不含运费","含运费",true),
    ("车价12,300美元","车价12300美元",false),("车价12300美元","车价12000美元",true),
    ("尾款500美元","尾款500欧元",true),("这是视频","这是视频！",false)] {
    var a=VoiceTranscript()
    a.accept(top,finalized:true,alternatives:[top,alt])
    precondition(a.needsReview==review,top)
    precondition((try? a.finished(audible:true))==top)
}
var split=VoiceTranscript()
split.accept("今天提",finalized:true,alternatives:["今天交"])
split.accept("车",finalized:true)
precondition(split.needsReview)
""", encoding='utf-8')
            subprocess.run(FLAGS + [str(main), '-o', str(binary)], check=True)
            subprocess.run([str(binary)], cwd=tmp, check=True)

    def test_mac_file_selection(self):
        code=MAIN.read_text().split('@MainActor final class DeskApp:')[0]
        with tempfile.TemporaryDirectory() as tmp:
            main, binary = Path(tmp)/'main.swift', Path(tmp)/'sample'
            main.write_text(code+r"""
let root=URL(fileURLWithPath:FileManager.default.currentDirectoryPath,isDirectory:true)
let cache=root.appendingPathComponent("converted",isDirectory:true)
func stub(_ name:String,_ count:Int=8) throws ->URL {
    let url=root.appendingPathComponent(name)
    try Data(repeating:0,count:count).write(to:url)
    return url
}
let jpg=try stub("A.jpg"),video=try stub("B.mov"),png=try stub("C.png"),mp4=try stub("D.mp4")
let wrong=try stub("E.txt"),large=try stub("F.jpg",11*PickerFiles.megabyte),bad=try stub("G.heic")
for valid in [[jpg,png],[video],[mp4],Array(repeating:jpg,count:6)] {
    precondition((try? PickerFiles.prepare(valid,in:cache))==valid)
}
for invalid in [[],[video,jpg],[mp4,video],Array(repeating:jpg,count:7),[wrong],[large],[bad],
                [URL(string:"https://example.invalid/image.jpg")!]] {
    precondition((try? PickerFiles.prepare(invalid,in:cache))==nil)
}
let bitmap=CGContext(data:nil,width:128,height:128,bitsPerComponent:8,bytesPerRow:512,
                     space:CGColorSpaceCreateDeviceRGB(),bitmapInfo:CGImageAlphaInfo.noneSkipLast.rawValue)!
let heic=root.appendingPathComponent("sample.heic")
let out=CGImageDestinationCreateWithURL(heic as CFURL,UTType.heic.identifier as CFString,1,nil)!
CGImageDestinationAddImage(out,bitmap.makeImage()!,[kCGImagePropertyGPSDictionary:
    [kCGImagePropertyGPSLatitude:0.123,kCGImagePropertyGPSLatitudeRef:"N"]] as CFDictionary)
precondition(CGImageDestinationFinalize(out))
let files=try PickerFiles.prepare([jpg,heic,png],in:cache)
precondition(files[0]==jpg && files[2]==png && files[1].pathExtension=="jpg" && !files[1].lastPathComponent.contains("sample"))
let check=CGImageSourceCreateWithURL(files[1] as CFURL,nil)!
let properties=CGImageSourceCopyPropertiesAtIndex(check,0,nil) as! [CFString:Any]
precondition(properties[kCGImagePropertyGPSDictionary]==nil)
precondition(CGImageSourceGetType(check) as String?==UTType.jpeg.identifier)
""",encoding='utf-8')
            subprocess.run(FLAGS + [str(main), '-o', str(binary)], check=True)
            subprocess.run([str(binary)], cwd=tmp, check=True)

    def test_offline_mandarin(self):
        """Use only the installed system voice and recognizer. No asset downloads."""
        if int(platform.mac_ver()[0].split('.')[0])<26:
            self.skipTest('macOS 26+ only')
        code=MAIN.read_text().split('@available(macOS 26.0, *)\n@MainActor final class DeskSpeech')[0]
        with tempfile.TemporaryDirectory() as tmp:
            main, binary = Path(tmp)/'Probe.swift', Path(tmp)/'sample'
            main.write_text(code+r"""
@main struct SpeechFixture {
 static func main() async throws {
    guard let locale=await DictationTranscriber.supportedLocale(equivalentTo:Locale(identifier:"zh-CN")) else {exit(77)}
    for arg in CommandLine.arguments.dropFirst() {
        let module=MandarinAudio.dictation(locale)
        guard await DictationTranscriber.installedLocales.contains(locale) else {exit(77)}
        guard let format=await MandarinAudio.format(for:module) else {exit(3)}
        let file=try AVAudioFile(forReading:URL(fileURLWithPath:arg),commonFormat:.pcmFormatFloat32,interleaved:false)
        let source=try MandarinAudio(from:file.processingFormat,to:format)
        let analyzer=SpeechAnalyzer(modules:[module])
        try await MandarinAudio.addHints(to:analyzer)
        try await analyzer.prepareToAnalyze(in:format)
        let output=Task {
            var transcript=VoiceTranscript()
            for try await event in module.results {
                transcript.accept(event)
            }
            return transcript
        }
        try await analyzer.start(inputSequence:source.stream)
        while file.framePosition<file.length {
            let buffer=AVAudioPCMBuffer(pcmFormat:file.processingFormat,frameCapacity:4096)!
            try file.read(into:buffer)
            if buffer.frameLength>0 {source.accept(buffer)}
        }
        let audible=source.finish()
        try await analyzer.finalizeAndFinishThroughEndOfInput()
        let transcript=try await output.value
        let text=try transcript.finished(audible:audible)
        print(transcript.needsReview ? "review" : "result",text)
    }
 }
}
""",encoding='utf-8')
            args=[]
            for i,phrase in enumerate(["内部测试，明天下午三点可以看车吗？","明天可以开车吗？",
                                        "这辆车不含运费，价格是一万两千三百美元。","这是实拍视频，可以看一下。"]):
                file=Path(tmp)/(str(i)+'.aiff')
                subprocess.run(['/usr/bin/say','-v','Tingting','-o',str(file),phrase],check=True,timeout=25)
                args.append(str(file))
            subprocess.run(FLAGS[:-1]+[platform.machine()+'-apple-macosx26.0','-parse-as-library',
                            str(main), '-o', str(binary)],check=True,timeout=60)
            p=subprocess.run([str(binary)]+args,cwd=tmp,capture_output=True,text=True,timeout=60)
            if p.returncode==77:self.skipTest('本机未安装中文听写资源')
            self.assertEqual(p.returncode,0,p.stderr[-500:])
            lines=p.stdout.strip().splitlines()
            print(p.stdout.strip())
            self.assertEqual(len(lines),4)
            for line in lines[:2]:self.assertTrue(line.startswith('review '),line)
            self.assertIn('不含运费',lines[2])
            self.assertIn('12300美元',lines[2].replace(',','').replace(' ',''))
            self.assertTrue(lines[3].startswith('result '),lines[3])
            self.assertIn('实拍视频',lines[3])


if __name__ == '__main__':
    unittest.main()
