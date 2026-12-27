"""Run the app's Store and model code in macOS WebKit, using synthetic data on loopback only."""
from pathlib import Path
import json,threading,http.server,subprocess,tempfile,re
root=Path(__file__).resolve().parent.parent
src=root/"ZCZCRM"
handler=root.parent/"手机私有版/worker/handler.mjs"
worker=handler.read_text() if handler.is_file() else """const page='<!doctype html><html><head><meta name="zcz-team-entry" content="ready-v1"></head><body>OK</body></html>';"""
marker=next(l.split("const page='")[1].rsplit("'",1)[0] for l in worker.splitlines() if "const page='<!doctype" in l and "zcz-team-entry" in l)
hits=[]
cookies=[]
posts=[]
receipts=[]
class Handler(http.server.BaseHTTPRequestHandler):
    def log_message(self,*a):pass
    def do_POST(self):
        if self.path!='/mobile':return self.send_error(404)
        raw=self.rfile.read(int(self.headers['Content-Length']))
        cmd=json.loads(raw)
        case=cmd['body']['text']
        posts.append((case,raw,self.headers.get('Origin'),self.headers.get('Referer')))
        hits.append('POST')
        code=200
        value=None
        if self.headers.get('Origin')!=origin or self.headers.get('X-Zcz-Action')!='owner-v1' or case=='rejected':
            code=422
            value=dict(error='bad origin',code='origin_rejected')
        elif case=='revoked' or case=='unknown' and sum(p[0]=='unknown' for p in posts)==1:
            code=403
            value=dict(error='unverified')
        else:
            receipts.append(dict(id=cmd['id'],key=cmd['body']['key'],stage='waiting',op='assistant'))
            if case=='unconfirmed':
                # A valid response with the correct nonce for the wrong client is not proof.
                value=dict(ok=True,items=[],history=[dict(receipts[-1],key='992-0000B')])
            if case=='receipt':
                code=401
                value=dict(error='check again')
        body=json.dumps(value or dict(ok=True,items=[],history=receipts)).encode()
        self.send_response(code)
        self.send_header('Content-Type','application/json')
        self.send_header('Content-Length',str(len(body)))
        self.end_headers()
        self.wfile.write(body)
    def do_GET(self):
        if self.path not in ['/native','/list','/mobile']:return self.send_error(404)
        hits.append(self.path)
        rev=self.headers.get('X-Zcz-Revision')
        expired=self.path=='/mobile' and hits.count('/native')==3 and posts and posts[-1][0]=='revoked'
        outage=self.path=='/list' and hits.count('/list')==3
        n=hits.count('/native')
        challenge=self.path=='/list' and n==8
        revoke=self.path=='/native' and n==11
        owner='Henry' if n>=12 else 'Derek' if n>=5 else ''
        viewer=('b' if n>=12 else 'a')*16
        self.send_response(503 if outage else 403 if expired or revoke else 401 if challenge else 204 if rev=='fixture' and self.path=='/list' else 200)
        self.send_header("Cache-Control","no-store")
        if self.path=='/native':
            self.send_header("Content-Type","application/json" if revoke else "text/html; charset=utf-8")
            self.send_header("Referrer-Policy","no-referrer" if hits.count('/native')==2 else 'same-origin')
            cookies.append(self.headers.get('Cookie',''))
            if revoke:data='{}'
            elif hits.count(self.path) in (1,4,9):
                data='<html><body>团队身份已确认</body></html>'
            else:
                if hits.count(self.path) in (2,5):
                    self.send_header('Set-Cookie','demo_session=local; Max-Age=300; Path=/; HttpOnly')
                self.send_header('X-ZCZ-Team-Entry','ready-v1')
                data=marker
        else:
            self.send_header("Content-Type","application/json")
            if self.path=='/list':
                self.send_header("X-Zcz-Revision","fixture")
                self.send_header("X-Zcz-Viewer-Key",viewer)
                if owner:self.send_header("X-Zcz-Viewer",owner)
                data='' if rev=='fixture' else json.dumps(dict(handoffFilter=1,generated="2026-12-25T21:00:00+13:00",roles=["test"],rows=[dict(salesVisible=True,key="992-0000",tail="0000",code="992",ver=1,revision="fixture",dialog=[],priority="A",salesOwner="Derek",salesStage="待首接",salesCategory="卡车",handoff=False)]))
            else:data=json.dumps(dict(ok=True,handoffFilter=1,items=[],history=receipts,viewerKey=viewer,viewerOwner=owner))
        body=data.encode()
        self.send_header('Content-Length',str(len(body)))
        self.end_headers()
        self.wfile.write(body)
server=http.server.ThreadingHTTPServer(("127.0.0.1",0),Handler)
threading.Thread(target=server.serve_forever,daemon=True).start()
port=server.server_port
origin=f"http://127.0.0.1:{port}"
store=(src/'Store.swift').read_text().split('struct LoginWeb:')[0]
store=store.replace('URL.applicationSupportDirectory.appendingPathComponent("ZCZLoginContainer")','URL(fileURLWithPath:CommandLine.arguments[1])')
assert 'ZCZLoginContainer' not in store and 'CommandLine.arguments[1]' in store
store=re.sub(r'https://[^"/]+/native',origin+'/native',store).replace('"https://"+Self.site.host!',f'"{origin}"').replace('"https"','"http"').replace('==443',f'=={port}')
if 'https://' in store or origin+'/native' not in store:
    raise RuntimeError('Cannot isolate test endpoints')
test='''
import AppKit
@main struct Harness {
    @MainActor static func main(){
        let app=NSApplication.shared
        app.setActivationPolicy(.prohibited)
        Task { @MainActor in
            let s=Store()
            s.restoreIfNeeded()
            guard !s.ready && !s.demo && !s.signInStarted else {exit(5)}
            s.enterDemo()
            guard s.ready && s.demo && s.healthy && s.rows.count==2 && !s.signInStarted else {exit(6)}
            let fixture=s.rows[0]
            var fields=fixture.identity
            fields["mode"]="reply"; fields["text"]="Local example"
            let count=s.jobs.count
            try? await s.submit("assistant",fields,approved:true)
            s.connect()
            await s.refresh()
            guard s.jobs.count==count+1 && s.demo && !s.signInStarted &&
                s.jobs.contains(where:{$0["state"]=="demo" && $0["text"]=="Local example"}) else {exit(7)}
            s.logout()
            guard !s.demo && !s.ready && s.rows.isEmpty && s.queue==nil else {exit(8)}
            print("PASS in-memory demo, simulated reply, no sign-in, exit")
            s.connect()
            for _ in 0..<60 {
                try? await Task.sleep(for:.milliseconds(100))
                if s.web.url != nil && !s.web.isLoading {break}
            }
            try? await Task.sleep(for:.milliseconds(500))
            guard !s.ready && s.rows.isEmpty else {exit(2)}
            s.continueLogin()
            for _ in 0..<70 {
                try? await Task.sleep(for:.milliseconds(150))
                if s.healthy && !s.busy && s.rows.count==1 {
                    await s.refresh()
                    guard s.healthy && s.rows.count==1 else {exit(3)}
                    guard s.home==nil && s.needsHome else {exit(51)}
                    s.selectHome(.henry)
                    s.viewing = .derek
                    guard s.home == .henry && s.scope == .derek && s.visibleRows.count==1 else {exit(52)}
                    var input=s.rows[0].identity
                    input["mode"]="ask"
                    input["text"]="success"
                    let firstRead=s.lastRead
                    await s.refresh()
                    guard !s.healthy && s.ready && s.rows.count==1 && s.lastRead==firstRead else {exit(36)}
                    do {try await s.submit("assistant",input);exit(37)}
                    catch CRMError.rejected {} catch {exit(38)}
                    await s.refresh()
                    guard s.healthy && s.lastRead != firstRead else {exit(39)}
                    var stale=input
                    stale["revision"]="old"
                    do {try await s.submit("assistant",stale);exit(40)}
                    catch CRMError.conflict {} catch {exit(41)}
                    print("PASS temporary read failure, submission lock, recovery and stale form")
                    do {try await s.submit("assistant",input)} catch {print(error);exit(20)}
                    guard s.history.count==1 && s.pending==nil else {exit(21)}
                    let old=s.web.configuration.websiteDataStore.identifier
                    let resumed=Store()
                    resumed.restoreIfNeeded()
                    guard resumed.signInStarted, !resumed.ready, resumed.rows.isEmpty,
                          old != nil, resumed.web.configuration.websiteDataStore.identifier==old else {exit(10)}
                    for _ in 0..<50 {
                        try? await Task.sleep(for:.milliseconds(100))
                        if resumed.healthy && !resumed.busy {break}
                    }
                    guard resumed.healthy && resumed.rows.count==1 else {exit(11)}
                    guard resumed.home == .henry && resumed.scope == .henry && resumed.visibleRows.isEmpty else {exit(53)}
                    print("PASS isolated profile preference and temporary viewing scope")
                    let session=resumed.session
                    input["text"]="rejected"
                    do {try await resumed.submit("assistant",input);exit(22)}
                    catch CRMError.rejected(let reason) {guard reason.contains("未提交") else {exit(23)}}
                    catch {exit(24)}
                    guard resumed.healthy && resumed.pending==nil && session==resumed.session else {exit(25)}
                    input["text"]="unknown"
                    do {try await resumed.submit("assistant",input);exit(26)}
                    catch CRMError.uncertain {}
                    catch {exit(27)}
                    guard let held=resumed.pending, resumed.healthy, resumed.session==session else {exit(28)}
                    await resumed.refresh()
                    guard resumed.pending?.id==held.id else {exit(29)}
                    do {try await resumed.retry()} catch {exit(30)}
                    guard resumed.pending==nil && resumed.confirmedOperation==held.id else {exit(31)}
                    input["text"]="receipt"
                    do {try await resumed.submit("assistant",input)} catch {exit(32)}
                    guard resumed.healthy && resumed.history.count==3 && resumed.pending==nil else {exit(33)}
                    input["text"]="unconfirmed"
                    do {try await resumed.submit("assistant",input);exit(42)}
                    catch CRMError.uncertain {} catch {exit(43)}
                    guard let missing=resumed.pending, !resumed.healthy else {exit(44)}
                    await resumed.refresh()
                    guard resumed.pending==nil && resumed.confirmedOperation==missing.id &&
                        resumed.healthy && resumed.history.count==4 else {exit(45)}
                    print("PASS wrong receipt held and resolved without reposting")
                    input["text"]="revoked"
                    do {try await resumed.submit("assistant",input);exit(34)}
                    catch CRMError.signIn {}
                    catch {exit(35)}
                    guard !resumed.ready && resumed.rows.isEmpty && resumed.queue==nil else {exit(12)}
                    s.logout()
                    guard !s.ready && s.rows.isEmpty && s.queue==nil else {exit(4)}
                    let next=Store()
                    next.restoreIfNeeded()
                    guard !next.signInStarted else {exit(13)}
                    next.connect()
                    guard next.web.configuration.websiteDataStore.identifier != old else {exit(14)}
                    for _ in 0..<50 {
                        try? await Task.sleep(for:.milliseconds(100))
                        if next.web.url != nil && !next.web.isLoading {break}
                    }
                    guard !next.ready && next.rows.isEmpty else {exit(15)}
                    next.continueLogin()
                    for _ in 0..<70 {
                        try? await Task.sleep(for:.milliseconds(100))
                        if next.healthy && !next.busy {break}
                    }
                    guard next.healthy && next.rows.count==1 && next.pending==nil else {exit(46)}
                    guard next.home == .derek && next.accountOwner == .derek else {exit(54)}
                    print("PASS login after expiration with a new profile")
                    let before=next.web
                    let secondID=before.configuration.websiteDataStore.identifier
                    let profileSession=next.session
                    let message="本机草稿，保留字句。"
                    let info=next.rows[0]
                    next.rememberDraft(message,client:info,mode:"reply")
                    let paused=Date()
                    next.didBackground(at:paused)
                    next.resume(at:paused.addingTimeInterval(1799))
                    guard next.web===before && next.ready && next.healthy else {exit(55)}
                    next.didBackground(at:paused)
                    next.resume(at:paused.addingTimeInterval(1801))
                    guard next.recovering && !next.healthy && !next.ready && next.web !== before else {exit(56)}
                    for _ in 0..<70 {
                        try? await Task.sleep(for:.milliseconds(100))
                        if next.healthy && !next.busy {break}
                    }
                    guard next.session==profileSession && next.healthy && next.home == .derek &&
                        next.web.configuration.websiteDataStore.identifier==secondID &&
                        next.draft(info,mode:"reply")?.text==message else {exit(57)}
                    print("PASS idle 1799 seconds and 1801 seconds, same verified profile and unsent text")
                    let recovered=next.web
                    next.didBackground()
                    next.webViewWebContentProcessDidTerminate(recovered)
                    guard next.recovering && !next.healthy && next.web===recovered else {exit(58)}
                    next.resume()
                    for _ in 0..<70 {
                        try? await Task.sleep(for:.milliseconds(100))
                        if next.healthy && !next.busy {break}
                    }
                    guard next.web !== recovered && next.session==profileSession && next.healthy &&
                        next.web.configuration.websiteDataStore.identifier==secondID &&
                        next.draft(info,mode:"reply")?.text==message else {exit(59)}
                    print("PASS suspended WebKit process reclamation, no logout or duplicate write")
                    next.didBackground(at:paused)
                    next.resume(at:paused.addingTimeInterval(3600))
                    for _ in 0..<70 {
                        try? await Task.sleep(for:.milliseconds(100))
                        if next.rows.isEmpty && !next.web.isLoading && next.session != profileSession {break}
                    }
                    guard !next.ready && !next.recovering && next.signInStarted && next.rows.isEmpty &&
                        next.web.configuration.websiteDataStore.identifier==secondID && next.draft(info,mode:"reply")==nil else {exit(60)}
                    next.continueLogin()
                    for _ in 0..<70 {
                        try? await Task.sleep(for:.milliseconds(100))
                        if next.healthy && !next.busy {break}
                    }
                    guard next.healthy && next.draft(info,mode:"reply")?.text==message && next.draft(info,mode:"ask")==nil else {exit(61)}
                    print("PASS actual 401, reuse existing sign-in store, restore only to same verified viewer")
                    next.didBackground(at:paused)
                    next.resume(at:paused.addingTimeInterval(1800))
                    for _ in 0..<70 {
                        try? await Task.sleep(for:.milliseconds(100))
                        if !next.recovering && !next.signInStarted {break}
                    }
                    guard !next.ready && !next.signInStarted && next.rows.isEmpty && next.draft(info,mode:"reply")==nil else {exit(62)}
                    next.connect()
                    for _ in 0..<70 {
                        try? await Task.sleep(for:.milliseconds(100))
                        if next.healthy && !next.busy {break}
                    }
                    guard next.healthy && next.accountOwner == .henry && next.scope == .henry &&
                        next.web.configuration.websiteDataStore.identifier != secondID &&
                        next.draft(info,mode:"reply")==nil else {exit(63)}
                    print("PASS revoked access at 1800 seconds and no private draft leakage to another member")
                    next.logout()
                    s.enterDemo()
                    guard s.demo && s.rows.count==2 && !s.rows.contains(where:{$0.id=="992-0000"}) else {exit(9)}
                    s.logout()
                    print("PASS challenge, fresh verification, refresh, restore, 403 clearance, logout, account isolation")
                    exit(0)
                }
            }
            print("FAIL",s.ready,s.entering,s.problem)
            exit(1)
        }
        app.run()
    }
}
'''
with tempfile.TemporaryDirectory() as d:
    path=Path(d)/'Harness.swift'
    path.write_text(store+test)
    exe=Path(d)/'run'
    subprocess.run(['swiftc','-parse-as-library','-warnings-as-errors',str(src/'Models.swift'),str(path),'-o',str(exe)],check=True)
    try:subprocess.run([str(exe),str(Path(d)/'test-profile')],check=True,timeout=32)
    finally:
        server.shutdown()
        server.server_close()
        print('Requests',hits)
        print('Origin matches fixed local service', [p[2]==origin for p in posts])
    assert hits==['/native','/native','/list','/mobile','/list','/mobile','/list','/list','/mobile','POST','/native','/list','/mobile',
                  'POST','POST','/list','/mobile','/list','/mobile','POST','POST','/list','/mobile','POST','/list','/mobile',
                  'POST','/list','/mobile','/native','/native','/list','/mobile',
                  '/native','/list','/mobile','/native','/list','/mobile','/native','/list',
                  '/native','/native','/list','/mobile','/native','/native','/list','/mobile']
    assert [p[0] for p in posts]==['success','rejected','unknown','unknown','receipt','unconfirmed','revoked']
    assert posts[2][1]==posts[3][1]
    assert all(p[2]==origin and p[3] in (None,origin+'/',origin+'/native') for p in posts)
    print('PASS WKWebView Origin, 422 refusal, 403 safe retry, 401 receipt, revocation')
    assert cookies==['','','demo_session=local','',''] + ['demo_session=local']*6 + ['']
