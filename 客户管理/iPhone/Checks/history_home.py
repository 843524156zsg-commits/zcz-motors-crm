"""Render synthetic cross-owner tail matches in an isolated, temporary iOS simulator."""
import re
from gallery_smoke import main as simulate

APP=r'''
@MainActor enum HomeProbe {
    static var rows=Set<String>()
    static func record(_ text:String) {
        try? text.write(to:URL.documentsDirectory.appending(path:"result.txt"),atomically:true,encoding:.utf8)
    }
}
@main struct TestHomeApp:App {
    @StateObject private var store=Store()
    var body:some Scene {
        WindowGroup {
            Group {
                if store.demo {NavigationStack{LatestMessages()}.environmentObject(store)}
                else {Text("Local fixture").onAppear{store.testHistory()}}
            }
        }
    }
}
'''
STORE=r'''
    func testHistory() {
        enterDemo()
        viewing = .frank
        func testRow(_ tail:String,_ phone:String,_ owner:String,_ direct:Bool)->Object {
            ["key":"999-"+tail,"code":"999","tail":tail,"phone":phone,"waLinked":true,"ver":2,
             "revision":"test","category":"waiting","salesOwner":owner,"model":"Example",
             "salesVisible":!direct,"directOnly":direct,"lookupOnly":direct,"dialog":[]]
        }
        let fixture:Object=["handoffFilter":1,"generated":"2026-12-26T08:00:00Z",
            "roles":["Frank","Derek","Henry"],
            "rows":[testRow("9566B","+99911119566","Derek",false)],
            "directRows":[testRow("9566","+99922229566","Henry",true)]]
        snapshot=try! Snapshot(Command.encode(fixture))
    }
'''
RUN=r'''
        .task {
            guard store.demo,store.scope == .frank,store.visibleRows.isEmpty else {HomeProbe.record("FAIL setup");return}
            for word in ["9566","九五六六"] {
                HomeProbe.rows=[]
                search=word
                HomeProbe.record("Looking up "+word)
                for _ in 0..<50 {
                    if HomeProbe.rows.count==2 {break}
                    try? await Task.sleep(for:.milliseconds(100))
                }
                guard HomeProbe.rows==["999-9566B +99911119566","999-9566 +99922229566"] else {
                    HomeProbe.record("FAIL "+word+" rendered: "+HomeProbe.rows.sorted().joined(separator:", "));return
                }
                search=""
                try? await Task.sleep(for:.milliseconds(600))
            }
            HomeProbe.record("PASS SwiftUI home renders both verified contacts for 9566 and 九五六六 while filtered to a third owner")
        }
'''

def fixture(name,text):
    if name=='Store.swift':
        text=re.sub('https://[^"/]+/native','https://127.0.0.1:1/native',text)
        text=text.replace('    func enterDemo(){',STORE+'    func enterDemo(){')
    if name=='ZCZCRMApp.swift':
        text=text[:text.index('@main')]+APP+text[text.index('struct PrivacyInfo:'):]
        text=text.replace('ContactNumber(row:row)\n                        Text([row.id',
                        'ContactNumber(row:row).onAppear{HomeProbe.rows.insert(row.id+" "+row.phoneLabel)}\n                        Text([row.id',1)
        marker='        .navigationTitle(store.home==store.scope ? "我的消息" : "工作台")'
        text=text.replace(marker,marker+RUN,1)
        assert 'HomeProbe.rows.insert' in text and 'PASS SwiftUI home' in text
    return text

if __name__=='__main__':
    simulate(fixture)
