"""Private history GET, authorization and integrity checks. Synthetic data on loopback only."""
import hashlib
from http.server import ThreadingHTTPServer
from pathlib import Path
import subprocess
import tempfile
import threading
import time
import urllib.parse
from reply_sync import SRC, IDENTITY, KEY, ENTRY, Handler, encode, harness

UNIT=256*1024
MEDIA=bytes(range(256))*1024+b'abcdefghijkl'
DIGEST=hashlib.sha256(MEDIA).hexdigest()
HEADERS={"X-Zcz-Viewer-Key":IDENTITY["viewerKey"],"X-Zcz-Viewer":IDENTITY["viewerOwner"]}

class History(Handler):
    def do_GET(self):
        server=self.server
        if self.path=="/native":
            return self.reply(200,ENTRY.encode(),{"X-ZCZ-Team-Entry":"ready-v1"})
        if self.path=="/list":
            media=dict(kind="image",mime="image/jpeg",size=len(MEDIA),id=DIGEST)
            row=dict(key=KEY,tail="0001B",code="999",ver=3,revision="one",salesVisible=False,
                     directOnly=True,lookupOnly=True,replyAccess="open",waLinked=True,phone="+99912340001",
                     dialog=[dict(side="in",kind="图片配文",original="Test",zh="测试",media=[media])])
            return self.reply(200,encode(dict(handoffFilter=1,generated="2026-12-25T01:02:03Z",roles=["Henry"],
                rows=[],directRows=[row])),HEADERS)
        if self.path=="/mobile":
            return self.reply(200,encode(dict(handoffFilter=1,ok=True,**IDENTITY,items=[],history=[])),HEADERS)
        if not self.path.startswith("/history-media?"):
            return self.send_error(404)
        params=dict(urllib.parse.parse_qsl(self.path.split("?")[1]))
        n=int(params['part'])
        assert params==dict(key=KEY,id=DIGEST,part=str(n)) and n in (0,1)
        if n==0:server.fetches+=1
        run=server.fetches
        server.parts.append((run,n))
        if run==5:return self.reply(404,b'{}')
        if run==7:return self.reply(403,b'{}')
        if run==6:time.sleep(.19)
        blob=MEDIA[n*UNIT:(n+1)*UNIT]
        if run==2:blob=blob[:-1]
        if run==4 and n==1:blob=b'X'*len(blob)
        digest=hashlib.sha256(blob).hexdigest() if run!=3 else "1"*64
        self.send_response(200)
        self.send_header("Content-Type","application/octet-stream")
        self.send_header("Cache-Control","private, no-store")
        self.send_header("Content-Length",str(len(blob)))
        self.send_header("X-Zcz-Digest",digest)
        self.send_header("X-Zcz-Viewer-Key",IDENTITY["viewerKey"])
        self.end_headers()
        self.wfile.write(blob)

    def do_POST(self):
        self.server.writes+=1
        return self.send_error(403)

HARNESS=r'''
import AppKit
@main struct HistoryProbe {
    @MainActor static func main() {
        let app=NSApplication.shared
        app.setActivationPolicy(.prohibited)
        Task { @MainActor in
            let s=Store()
            s.connect()
            for _ in 0..<300 {
                if s.healthy && !s.busy {break}
                try? await Task.sleep(for:.milliseconds(25))
            }
            guard s.healthy,s.rows.isEmpty,s.jobs.isEmpty,
                  let row=s.snapshot?.numberLookup("零零零一")?.first,
                  row.lookupOnly,let file=row.messages.first?.media.first else {exit(70)}
            let key=row.id
            let target=HistoryRequest(key:key,phone:row.verifiedPhone,session:s.session,file:file)
            guard s.permitsHistory(target),!s.permitsHistory(HistoryRequest(key:key,phone:nil,session:s.session,file:file)),
                  !s.permitsHistory(HistoryRequest(key:"999-0001",phone:row.verifiedPhone,session:s.session,file:file)),
                  !s.permitsHistory(HistoryRequest(key:key,phone:row.verifiedPhone,session:UUID(),file:file))
            else {exit(71)}
            if (try? s.beginVoice(client:row,text:"",media:[])) != nil ||
               (try? s.openGallery(row,media:[])) != nil {exit(72)}
            for mode in ["ask","reply"] {
                if (try? await s.submit("assistant",row.assistantFields(mode:mode,text:"测试"),approved:true)) != nil {exit(73)}
            }
            if (try? await s.submit("save",row.identity)) != nil {exit(74)}
            var updates=[Double]()
            do {
                let bytes=try await s.fetchHistory(target){updates.append($0)}
                guard updates.count==2,updates.last==1,bytes.count==262156,bytes.first==0,bytes[255]==255,
                      bytes.last==108 else {exit(75)}
            } catch {print(error);exit(76)}
            for _ in 2...5 {
                if (try? await s.fetchHistory(target){_ in }) != nil || !s.healthy {exit(77)}
            }
            let interrupted=Task{@MainActor in try await s.fetchHistory(target){_ in }}
            try? await Task.sleep(for:.milliseconds(70))
            s.didBackground()
            if (try? await interrupted.value) != nil || s.permitsHistory(target) {exit(78)}
            s.resume()
            if (try? await s.fetchHistory(target){_ in }) != nil || s.ready || s.snapshot != nil || s.permitsHistory(target) {exit(79)}
            print("PASS history retrieval, read-only, chunk size, chunk and whole hash, offline file, background and revoked session")
            exit(0)
        }
        app.run()
    }
}
'''

def main():
    with tempfile.TemporaryDirectory(prefix="zcz-history-") as tmp,ThreadingHTTPServer(("127.0.0.1",0),History) as server:
        server.fetches=server.writes=0
        server.parts=[]
        source=Path(tmp)/"History.swift"
        origin=f"http://127.0.0.1:{server.server_port}"
        source.write_text(harness(origin,server.server_port).split("import AppKit")[0]+HARNESS)
        binary=Path(tmp)/"probe"
        subprocess.run(["swiftc","-parse-as-library","-warnings-as-errors",str(SRC/"Models.swift"),str(source),
                        "-o",str(binary)],check=True,timeout=60)
        threading.Thread(target=server.serve_forever,daemon=True).start()
        try:
            r=subprocess.run([str(binary),str(Path(tmp)/"profile")],capture_output=True,text=True,timeout=45)
        finally:
            server.shutdown()
        if r.returncode:raise RuntimeError(f"check={r.returncode} parts={server.parts} {r.stdout} {r.stderr[-200:]}")
        assert server.writes==0 and server.parts==[(1,0),(1,1),(2,0),(3,0),(4,0),(4,1),(5,0),(6,0),(7,0)]
        print(r.stdout.strip())

if __name__=="__main__":
    main()
