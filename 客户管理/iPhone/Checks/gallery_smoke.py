"""Opt-in iOS simulator-only system gallery presentation test, no real device or account.
The local test app invokes the production open action and delegate. The first session
cancels, the second supplies a synthetic item provider and the third cancels again.
"""
import plistlib
import re
import subprocess
import tempfile
import uuid
from pathlib import Path

SRC=Path(__file__).resolve().parents[1]/'ZCZCRM'
BUNDLE='invalid.example.test.LocalGalleryCheck'
APP=r'''
@MainActor enum Probe {
    static weak var picker:PHPickerViewController?
    static var count=0
    static var started=false
    static func record(_ text:String) {
        let url=URL.documentsDirectory.appending(path:"result.txt")
        try? text.write(to:url,atomically:true,encoding:.utf8)
    }
    static func provider() -> NSItemProvider {
        let url=URL.temporaryDirectory.appending(path:"test.jpg")
        let image=UIGraphicsImageRenderer(size:CGSize(width:192,height:120)).image{c in
            UIColor.blue.setFill();c.fill(CGRect(x:0,y:0,width:192,height:120))
        }
        try? image.jpegData(compressionQuality:0.8)?.write(to:url)
        return NSItemProvider(contentsOf:url) ?? NSItemProvider()
    }
}
@main struct TestGalleryApp:App {
    @StateObject private var store=Store()
    @State private var shown=false
    var body:some Scene {
        WindowGroup {
            Text("Local photo picker test").onAppear {
                guard !Probe.started else{return}
                store.enterDemo()
                shown=true
            }.sheet(isPresented:$shown){
                if let row=store.rows.first {AssistantForm(client:row,mode:"reply").environmentObject(store)}
            }
        }
    }
}
'''
RUN=r'''
                if !Probe.started {
                    Probe.started=true
                    Task { @MainActor in
                        for attempt in 1...3 {
                            Probe.record("opening \(attempt)")
                            try? await Task.sleep(for:.seconds(1))
                            openGallery()
                            openGallery()
                            try? await Task.sleep(for:.seconds(1))
                            guard let picker=Probe.picker,Probe.count==attempt else {Probe.record("FAIL present \(attempt), \(issue)");return}
                            for _ in 0..<12 {
                                store.lastReadForTest()
                                await store.refresh()
                                try? await Task.sleep(for:.milliseconds(200))
                                guard Probe.picker===picker,picker.viewIfLoaded?.window != nil,
                                      picker.view.alpha==1,picker.view.isUserInteractionEnabled,
                                      gallery != nil,Probe.count==attempt else {Probe.record("FAIL flicker \(attempt)");return}
                            }
                            let delegate=picker.delegate
                            delegate?.picker(picker,didFinishPicking:[])
                            delegate?.picker(picker,didFinishPicking:[])
                            for _ in 0..<80 {
                                if !importing {break}
                                try? await Task.sleep(for:.milliseconds(100))
                            }
                            guard !importing,gallery==nil,galleryOwner==nil,issue.isEmpty,
                                  files.count==(attempt==1 ? 0:1) else {
                                Probe.record("FAIL close \(attempt) \(files.count) \(issue)");return
                            }
                        }
                        Probe.record("PASS 3 presentations, 36 redraws, duplicate taps, two cancels, one synthetic JPEG import")
                    }
                }
'''

def call(*args,timeout=120):
    return subprocess.run(['/usr/bin/xcrun',*map(str,args)],check=True,timeout=timeout,capture_output=True,
                          text=True).stdout.strip()

def main(customize=None):
    with tempfile.TemporaryDirectory(prefix='ZCZ-gallery-test-') as tmp:
        root=Path(tmp)
        app=root/'LocalGallery.app';app.mkdir()
        sdk=call('--sdk','iphonesimulator','--show-sdk-path')
        runtime='com.apple.CoreSimulator.SimRuntime.iOS-27-0'
        simulator=call('simctl','create','ZCZ gallery temporary '+uuid.uuid4().hex[:6],
                       'com.apple.CoreSimulator.SimDeviceType.iPhone-16-Pro-Max',runtime)
        try:
            call('simctl','boot',simulator)
            for source in SRC.glob('*.swift'):
                text=source.read_text()
                if customize is not None:
                    text=customize(source.name,text)
                    assert 'https://crm.example.invalid' not in text
                    (root/source.name).write_text(text)
                    continue
                if source.name=='ZCZCRMApp.swift':
                    text=text[:text.index('@main')]+'import PhotosUI\n'+APP+text[text.index('struct PrivacyInfo:'):]
                if source.name=='Store.swift':
                    text=re.sub('https://[^"/]+/native','https://127.0.0.1:1/native',text)
                    text=text.replace('guard !demo,ready,!writing,backgroundAt','guard demo,ready,!writing,backgroundAt')
                    text=text.replace('guard session==expected,!demo,let client=snapshot','guard session==expected,demo,let client=snapshot')
                    assert 'guard session==expected,demo,let client=snapshot' in text
                    text=text.replace('    func refresh() async {','    func lastReadForTest(){lastRead=Date()}\n    func refresh() async {')
                if source.name=='Actions.swift':
                    text=text.replace('mode=="reply" && !store.demo','mode=="reply" && store.demo')
                    text=text.replace('.onAppear{store.recentInteraction()}\n            .onChange(of:phase)',
                                      '.onAppear{store.recentInteraction()\n'+RUN+'}\n            .onChange(of:phase)')
                    assert 'FAIL flicker' in text
                if source.name=='ReplyPicker.swift':
                    text=text.replace('picker.delegate=context.coordinator','picker.delegate=context.coordinator\n        Probe.picker=picker;Probe.count+=1')
                    text=text.replace('callback(results.map(\\.itemProvider))','callback(Probe.count==2 ? [Probe.provider()] : [])')
                (root/source.name).write_text(text)
            info=dict(CFBundleIdentifier=BUNDLE,CFBundleExecutable='LocalGallery',CFBundleName='LocalGallery',
                      CFBundleShortVersionString='1.0',CFBundleVersion='1',CFBundlePackageType='APPL',
                      CFBundleSupportedPlatforms=['iPhoneSimulator'],UIDeviceFamily=[1,2],MinimumOSVersion='17.0',
                      UILaunchScreen={},UIApplicationSceneManifest={'UIApplicationSupportsMultipleScenes':False})
            (app/'Info.plist').write_bytes(plistlib.dumps(info))
            subprocess.run(['/usr/bin/xcrun','--sdk','iphonesimulator','swiftc','-sdk',sdk,
                            '-target','arm64-apple-ios17.0-simulator','-swift-version','5','-parse-as-library',
                            *map(str,root.glob('*.swift')),'-o',str(app/'LocalGallery')],check=True,timeout=150)
            subprocess.run(['/usr/bin/codesign','-s','-',str(app)],check=True,timeout=20)
            call('simctl','bootstatus',simulator,'-b',timeout=180)
            call('simctl','install',simulator,app)
            location=Path(call('simctl','get_app_container',simulator,BUNDLE,'data'))/'Documents/result.txt'
            call('simctl','launch',simulator,BUNDLE)
            import time
            last=''
            for _ in range(90):
                time.sleep(0.5)
                if location.is_file():
                    state=location.read_text()
                    if state!=last:print(state,flush=True);last=state
                    if state.startswith('PASS'):return
                    if state.startswith('FAIL'):break
            raise RuntimeError("Simulator gallery check failed: "+last)
        finally:
            try:call('simctl','shutdown',simulator)
            finally:call('simctl','delete',simulator)

if __name__=='__main__':
    main()
