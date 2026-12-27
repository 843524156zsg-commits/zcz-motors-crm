"""The actual idle foreground loop with synthetic API health and a loopback-only site."""
from hashlib import sha256
from http.server import ThreadingHTTPServer
from pathlib import Path
import subprocess
import tempfile
import threading
import time
from reply_sync import Handler, IDENTITY, ENTRY, SRC, KEY, encode, harness


class Mock(Handler):
    def do_POST(self):
        self.server.unexpected = True
        self.send_error(405)

    def do_GET(self):
        s = self.server
        if self.path == '/native':
            return self.reply(200, ENTRY.encode(), {'X-ZCZ-Team-Entry': 'ready-v1'})
        if self.path == '/mobile':
            body = dict(ok=True, handoffFilter=1, items=[], history=[], **IDENTITY)
        elif self.path == '/list':
            s.reads.append(time.monotonic())
            n = len(s.reads)
            if n == 4:
                return self.reply(503, b'')
            if n == 6:
                # Hold the read while the reply action captures the old number.
                time.sleep(0.30)
            api = dict(checkedAt=s.tick-40, lastEventAt=s.tick-4, testAt=0, testMs=-1)
            if n >= 3:
                api.update(testAt=s.tick-30, testMs=347)
            if n >= 7:
                api.update(testAt=s.tick-8, testMs=-1)
            row = dict(key=KEY, code="999", tail="0001B", priority="B", salesVisible=True,
                       ver=1, revision="test", waLinked=True, phone="+9991110001" if n<6 else "+9992220001",
                       salesOwner="Henry", salesCategory="新车", salesStage="等客户",
                       replyAccess="open", dialog=[])
            body = dict(handoffFilter=1, rows=[row], roles=["Henry"], syncState=dict(api=api),
                        generated="2026-12-25T21:01:00+13:00")
        else:
            return self.send_error(404)
        payload = encode(body)
        rev = sha256(payload).hexdigest()
        same = self.headers.get('X-Zcz-Revision') == rev
        return self.reply(204 if same else 200, b'' if same else payload, {
            'X-Zcz-Revision': rev, 'X-Zcz-Viewer-Key': IDENTITY['viewerKey'],
            'X-Zcz-Viewer': IDENTITY['viewerOwner']})


CHECK = r'''
import AppKit
@main struct HealthCheck {
    @MainActor static func main() {
        let app=NSApplication.shared
        app.setActivationPolicy(.prohibited)
        Task { @MainActor in
            let s=Store()
            @MainActor func loaded() async {
                for _ in 0..<300 {
                    if s.healthy && !s.busy {return}
                    try? await Task.sleep(for:.milliseconds(25))
                }
                exit(51)
            }
            s.connect()
            await loaded()
            guard s.firstTestRead==nil,s.snapshot?.api != nil,s.pollSeconds==5,
                  let row=s.rows.first else {exit(52)}
            let monitor=Task { @MainActor in await s.watchUpdates() }
            for _ in 0..<450 {
                if s.firstTestRead != nil && !s.busy {break}
                try? await Task.sleep(for:.milliseconds(25))
            }
            monitor.cancel()
            await monitor.value
            guard let first=s.firstTestRead,s.lastRead==first,s.snapshot?.api?.testMS==347,
                  s.rows.count==1,s.jobs.isEmpty,s.snapshot?.numberLookup("5701")?.isEmpty==true else {exit(53)}
            await s.refresh()
            guard !s.healthy,s.pollSeconds==5,s.lastRead==first else {exit(54)}
            await s.refresh()
            guard s.healthy,s.firstTestRead==first,s.lastRead != first else {exit(55)}
            let file=ReplyMedia(key:row.id,kind:.image,bytes:Data([1,2,3]))
            s.rememberDraft("本机虚构配文",client:row,mode:"reply")
            do {
                try s.keepMedia([file],key:row.id,session:s.session)
                for _ in 0..<12 {
                    let id=try s.openGallery(row,media:[file])
                    await s.refresh()
                    guard s.closeGallery(id),s.mediaDraft(row.id).count==1 else {exit(56)}
                }
            } catch {exit(57)}
            let rebinding=Task { @MainActor in await s.refresh() }
            for _ in 0..<100 {
                if s.busy {break}
                try? await Task.sleep(for:.milliseconds(1))
            }
            guard s.busy else {exit(62)}
            do {
                try await s.submit("assistant",row.assistantFields(mode:"reply",text:"虚构测试内容"),approved:true)
                exit(63)
            } catch CRMError.conflict {} catch {exit(64)}
            await rebinding.value
            guard s.firstTestRead==first,s.mediaDraft(row.id).isEmpty,
                  let changed=s.rows.first,changed.verifiedPhone != row.verifiedPhone,
                  s.draft(changed,mode:"reply")==nil,s.pollSeconds==2 else {exit(58)}
            let start=Date(),session=s.session
            s.didBackground(at:start)
            await s.refresh()
            guard s.firstTestRead==first else {exit(59)}
            s.resume(at:start.addingTimeInterval(1801))
            await loaded()
            guard s.session==session,s.firstTestRead != nil,s.firstTestRead != first,
                  s.snapshot?.api?.testMS==nil,s.snapshot?.api?.estimateLabel=="耗时未知",
                  s.firstTestRead==s.lastRead,s.rows.count==1 else {exit(60)}
            s.logout()
            guard s.firstTestRead==nil,s.snapshot==nil else {exit(61)}
            exit(0)
        }
        app.run()
    }
}
'''


def main():
    with tempfile.TemporaryDirectory(prefix='zcz-health-') as tmp, ThreadingHTTPServer(('127.0.0.1',0),Mock) as server:
        server.reads = []
        server.tick = int(time.time())
        server.unexpected = False
        server.origin = f'http://127.0.0.1:{server.server_port}'
        source = Path(tmp)/'Health.swift'
        source.write_text(harness(server.origin,server.server_port).split('import AppKit')[0]+CHECK)
        exe = Path(tmp)/'probe'
        subprocess.run(['swiftc','-parse-as-library','-warnings-as-errors',str(SRC/'Models.swift'),
                        str(source),'-o',str(exe)],check=True,timeout=60)
        threading.Thread(target=server.serve_forever,daemon=True).start()
        try:
            subprocess.run([str(exe),str(Path(tmp)/'profile')],check=True,timeout=35)
        finally:
            server.shutdown()
        assert not server.unexpected and len(server.reads)==7, len(server.reads)
        idle=server.reads[2]-server.reads[1]
        assert 4.9 <= idle < 10, idle
        print(f'PASS {idle:.2f}s idle refresh, test isolated, 503 and 204, twelve gallery visits, phone rebind during submit with zero writes, 1801s recovery, logout')


if __name__ == '__main__':
    main()
