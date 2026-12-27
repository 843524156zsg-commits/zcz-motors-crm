"""Run the actual Store against a local fixture. Payloads are inert test bytes."""
import json
import hashlib
import re
import subprocess
import tempfile
import threading
import time
import urllib.parse
from http.server import ThreadingHTTPServer
from pathlib import Path
from reply_sync import SRC, IDENTITY, KEY, ENTRY, Handler, encode, harness

def data(expanded):
    rows=[dict(key=KEY,tail="0001B",ver=1,code="999",revision="before",priority="B",salesVisible=True,
               salesOwner="Henry",salesStage="等客户",salesCategory="新车",handoff=False,replyAccess="open",dialog=[]),
          dict(key="999-0002",tail="0002",ver=1,code="999",revision="second",priority="A",salesVisible=True,
               salesOwner="Derek",salesStage="待人工回复",salesCategory="卡车",handoff=True,replyAccess="open",dialog=[])]
    direct=rows.pop(0)
    direct.update(salesVisible=False,directOnly=True,phone="+9999990001",waLinked=True)
    return dict(handoffFilter=1,roles=["Henry","Derek"],rows=rows if expanded else [],directRows=[direct] if expanded else [],
                generated=f"2026-12-25T21:{expanded:02d}:00+13:00")

class Mobile(Handler):
    def do_GET(self):
        s=self.server
        if self.path=="/native":
            return self.reply(200,ENTRY.encode(),{"X-ZCZ-Team-Entry":"ready-v1"})
        if self.path=="/list":
            s.lists+=1
            n=s.lists-1 if s.lists>3 else s.lists
            if n==2:
                time.sleep(0.24)
            body=data(1)
            if n in [5,6]:
                body=data(0)
                body.pop("roles")
                body["generated"]="2026-12-25T21:02:00+13:00"
            if n==7:
                body=data(1)  # old snapshot must not bring a removed customer back
            if n>=8:
                body=data(3)
            if n==9:
                body.pop("handoffFilter")
        elif self.path=="/mobile":
            if s.lists==6:
                return self.reply(503,b"")
            body=self.jobs()
        else:
            return self.send_error(404)
        payload=encode(body)
        rev=hashlib.sha256(payload).hexdigest()
        incoming=self.headers.get("X-Zcz-Revision")
        same=incoming==rev
        if same:s.unchanged.add(self.path)
        return self.reply(204 if same else 200,b"" if same else payload,
            {"X-Zcz-Revision":rev,"X-Zcz-Viewer-Key":IDENTITY["viewerKey"],"X-Zcz-Viewer":IDENTITY["viewerOwner"]})

    def jobs(self):
        s=self.server
        jobs=[dict(key="999-0002",id="old",state="needs_info",mode="ask"),dict(key=KEY,id="direct",state="needs_info",mode="ask")]
        return dict(handoffFilter=1,ok=True,**IDENTITY,items=jobs,history=s.receipts)

    def do_POST(self):
        s=self.server
        if (self.headers.get("Origin")!=s.origin or self.headers.get("X-Zcz-Action")!="owner-v1"
            or self.headers.get("X-Zcz-Revision")):
            return self.send_error(403)
        raw=self.rfile.read(int(self.headers["Content-Length"]))
        if self.path.startswith("/media?"):
            params=dict(urllib.parse.parse_qsl(self.path.split("?")[1]))
            uid=params["uploadId"]
            n=int(params["part"])
            assert self.headers.get("Content-Type")=="application/octet-stream"
            assert set(params)=={"key","kind","part","total","size","mime","uploadId"}
            assert params["key"]==KEY and re.fullmatch("[0-9a-f-]{36}",uid)
            size=int(params["size"])
            total=int(params["total"])
            assert params["mime"]==("image/jpeg" if params["kind"]=="image" else "video/mp4")
            assert total==(size+262143)//262144
            assert len(raw)==min(262144,size-n*262144)
            assert set(raw)=={size%256}
            s.parts.append((uid,n))
            # A response acknowledging the wrong file must never create an action.
            if len(s.parts)==2:uid="wrong"
            return self.reply(200,encode(dict(ok=True,mediaId=uid,part=n,total=total)))
        if self.path!="/mobile":
            return self.send_error(404)
        req=json.loads(raw)
        assert self.headers.get("Content-Type")=="application/json"
        assert req["op"]=="assistant" and req["approved"] and req["body"]["nonce"]==req["id"]
        fields=req["body"]
        ids=list(dict.fromkeys(uid for uid,n in s.parts))
        assert fields["key"]==KEY
        if not s.receipts:
            assert fields["text"]=="中文说明，12,345 美元。" and fields["mediaIds"]==ids and len(ids)==2
        else:
            assert fields["text"]=="" and fields["mediaIds"]==ids[-1:] and len(ids)==3
        s.receipts.append(dict(id=req["id"],key=KEY,stage="waiting",op="assistant",mediaIds=fields["mediaIds"]))
        return self.reply(200,encode(self.jobs()))

HARNESS=r'''
import AppKit
@main struct LocalCheck{
    @MainActor static func main(){
        let app=NSApplication.shared
        app.setActivationPolicy(.prohibited)
        Task { @MainActor in
            let s=Store()
            s.connect()
            for _ in 0..<300 {
                if s.healthy && !s.busy {break}
                try? await Task.sleep(for:.milliseconds(25))
            }
            guard s.healthy,s.rows.count==1,s.visibleRows.isEmpty,s.jobs.count==1,s.pollSeconds==5,
                let client=s.snapshot?.exactClient("999-0001B"),s.activity(for:client.id).count==1,
                s.snapshot?.exactClient("0001B")==nil,s.snapshot?.exactClient("999-0001")==nil,
                s.snapshot?.byID[client.id]==nil else {exit(30)}
            let other=s.rows[0],key=client.id
            let tasks=(0..<12).map{_ in Task { @MainActor in await s.refresh() } }
            for task in tasks {await task.value}
            let caption="中文说明，12,345 美元。"
            let reply=client.assistantFields(mode:"reply",text:caption)
            let images=[ReplyMedia(key:key,kind:.image,bytes:Data(repeating:13,count:262157)),
                        ReplyMedia(key:key,kind:.image,bytes:Data(repeating:1,count:257))]
            let clip=ReplyMedia(key:key,kind:.video,bytes:Data(repeating:2,count:258))
            do {
                let chooser=try s.openGallery(client,media:[])
                if (try? s.openGallery(client,media:[])) != nil || s.closeGallery(UUID()) {exit(49)}
                for _ in 0..<5 {await s.refresh()}
                guard s.closeGallery(chooser),!s.closeGallery(chooser) else {exit(50)}
                let again=try s.openGallery(client,media:[])
                guard s.closeGallery(again),chooser != again else {exit(51)}
                s.rememberDraft(caption,client:client,mode:"reply")
                try s.keepMedia(images,key:key,session:s.session)
                if (try? s.keepMedia(images,key:other.id,session:s.session)) != nil {exit(31)}
                if (try? s.keepMedia(images+[clip],key:key,session:s.session)) != nil {exit(32)}
                if (try? s.keepMedia([clip,clip],key:key,session:s.session)) != nil {exit(33)}
                if (try? s.keepMedia(images,key:key,session:UUID())) != nil {exit(34)}
                if (try? await s.submit("assistant",other.assistantFields(mode:"reply",text:""),approved:true,media:images)) != nil {exit(35)}
                if (try? await s.submit("assistant",client.assistantFields(mode:"ask",text:"test"),media:images)) != nil {exit(36)}
                do {try await s.submit("assistant",reply,approved:true,media:images);exit(37)}
                catch CRMError.rejected {}
                guard s.pending==nil,s.mediaDraft(key).count==2,s.history.isEmpty,s.draft(client,mode:"reply")?.text==caption else {exit(38)}
                // Preserve the existing media retry scenario. Now complete a
                // spoken caption with those same files and no pre-existing text.
                s.rememberDraft("",client:client,mode:"reply")
                let voice=try s.beginVoice(client:client,text:"",media:images)
                try await s.submitVoice(voice,client:client,transcript:caption,media:images)
                guard s.history.isEmpty,s.activity(for:key,history:true).count==1,s.mediaDraft(key).isEmpty,s.draft(client,mode:"reply")==nil else {exit(39)}
                try s.keepMedia([clip],key:key,session:s.session)
                try await s.submit("assistant",client.assistantFields(mode:"reply",text:""),approved:true,media:[clip])
                guard s.history.isEmpty,s.activity(for:key,history:true).count==2,s.mediaDraft(key).isEmpty,s.uploadProgress.isEmpty else {exit(40)}
                s.rememberDraft("保留",client:client,mode:"ask")
                try s.keepMedia(images,key:key,session:s.session)
                s.favorites=[key,other.id]
                await s.refresh() // zero eligible, mobile unavailable
                guard !s.healthy,s.rows.isEmpty,s.favorites.isEmpty,s.jobs.isEmpty,s.history.isEmpty,s.mediaDraft(key).isEmpty else {exit(41)}
                await s.refresh() // zero eligible, mobile restored
                guard s.healthy,s.rows.isEmpty,s.jobs.isEmpty,s.history.isEmpty,s.home == .henry else {exit(42)}
                await s.refresh() // older data rejected
                guard !s.healthy,s.rows.isEmpty,s.jobs.isEmpty else {exit(43)}
                await s.refresh() // re-eligible
                guard s.healthy,s.rows.count==1,s.draft(client,mode:"ask")?.text=="保留",
                      s.mediaDraft(key).map(\.id)==images.map(\.id),s.favorites.isEmpty else {exit(44)}
                await s.refresh() // old protocol
                guard !s.healthy,s.rows.isEmpty,s.queue==nil,s.lastRead==nil else {exit(45)}
                await s.refresh()
                guard s.healthy,s.rows.count==1,s.mediaDraft(key).count==2 else {exit(46)}
                s.logout()
                guard s.rows.isEmpty,s.mediaDraft(key).isEmpty,s.draft(client,mode:"ask")==nil else {exit(47)}
            }catch {print(error);exit(48)}
            print("PASS exact-code reply without aggregate counts, private media, bad ack, same-ID retry, optional caption, double 204, shrink, stale response, re-entry, logout")
            exit(0)
        }
        app.run()
    }
}
'''

def main():
    with tempfile.TemporaryDirectory(prefix="zcz-media-") as tmp, ThreadingHTTPServer(("127.0.0.1",0),Mobile) as server:
        server.origin=f"http://127.0.0.1:{server.server_port}"
        server.lists=0
        server.receipts,server.parts,server.unchanged=[],[],set()
        source=Path(tmp)/"Media.swift"
        source.write_text(harness(server.origin,server.server_port).split("import AppKit")[0]+HARNESS)
        binary=Path(tmp)/"probe"
        subprocess.run(["swiftc","-parse-as-library","-warnings-as-errors",str(SRC/"Models.swift"),str(source),
                        "-o",str(binary)],check=True,timeout=60)
        threading.Thread(target=server.serve_forever,daemon=True).start()
        try:
            r=subprocess.run([str(binary),str(Path(tmp)/"profile")],capture_output=True,text=True,timeout=45)
        finally:
            server.shutdown()
        if r.returncode:raise RuntimeError(f"check={r.returncode} lists={server.lists} parts={len(server.parts)} {r.stdout} {r.stderr[-200:]}")
        assert server.lists==11 and len(server.receipts)==2 and len(server.parts)==6
        assert server.parts[:2]==server.parts[2:4] and server.unchanged=={"/list","/mobile"}
        print(r.stdout.strip())

if __name__=="__main__":
    main()
