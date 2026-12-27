"""Exercise the native Store, queue and foreground polling loop against localhost only.

The synthetic server supplies the English and receipt. No translator, macOS client
data, phone, live account, real queue, external messaging or iOS app build is used.
"""
import hashlib
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import threading
import time

SRC = Path(__file__).resolve().parents[1] / "ZCZCRM"
KEY = "999-0001B"
CN = "这辆车是四驱，价格是 12,345 美元。"
PENDING = sys.argv[1:] == ["--pending"]
TRANSLATION = ("این موتر چهارچرخ محرک است و قیمت آن 12,345 دالر امریکایی است." if PENDING
               else "This vehicle has four-wheel drive and costs USD 12,345.")
IDENTITY = dict(viewerOwner="Henry", viewerKey="aaaaaaaaaaaaaaaa")
ENTRY = '<!doctype html><html><head><meta name="zcz-team-entry" content="ready-v1"></head><body>Test</body></html>'


def encode(obj):
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":")).encode()


def snapshot(sent):
    # 485 fictitious records and 4,756 archived lines before the test reply.
    rows = []
    for i in range(1, 486):
        tail = f"{i:04d}" + ("B" if i == 1 else "")
        dialog = [dict(at=f"2026-12-19T09:{n:02d}", side="in", kind="对照译文",
                       original="Could you confirm the vehicle details?", zh="能确认一下车辆资料吗？")
                  for n in range(10 if i <= 391 else 9)]
        row = dict(salesVisible=True, key="999-" + tail, code="999", tail=tail, ver=1, priority="B", revision="before",
                   model="虚构车型", salesOwner="Henry", salesCategory="新车", salesStage="待人工回复",
                   lastIn=dialog[-1]["at"], lastAt=dialog[-1]["at"], lastSide="in", lastCheck="reply",
                   category="reply", replyAccess="open", handoff=True, dialog=dialog)
        if row["key"] == KEY:
            row.update(phone="+9999990001",waLinked=True)
        if PENDING and row["key"] == KEY:
            dialog[-2].update(original="این موتر چند است؟", zh="这辆车多少钱？")
            dialog[-1].update(side="out", original="عکس را دیدید؟", zh="看到照片了吗？", state="已发送")
            row.update(lastSide="out",lastIn=dialog[-2]["at"],lastCheck="protected",category="hold",
                       guard="待核",handoff=False,pendingReceipt=True,receipt="已发送",
                       salesStage="待送达",phone="+9999990001",waLinked=True,replyAccess="once")
        if sent and row["key"] == KEY:
            row.update(lastAt="2026-12-19T09:10", lastSide="out", lastCheck="out", category="waiting",
                       handoff=False, salesStage="待送达", revision="after", pendingReceipt=True)
            dialog.append(dict(at=row["lastAt"], side="out", kind="对照译文",
                               original=TRANSLATION, zh=CN, state="已发送"))
        rows.append(row)
    assert sum(len(r["dialog"]) for r in rows) == 4756 + int(sent)
    payload = encode(dict(handoffFilter=1, rows=rows, roles=["Frank", "Derek", "Henry"],
                          generated=f"2026-12-19T09:{'10' if sent else '09'}:00+13:00"))
    return payload, hashlib.sha256(payload).hexdigest()


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def reply(self, code, data, headers=None):
        self.send_response(code)
        self.send_header("Content-Type", "text/html" if self.path == "/native" else "application/json")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(data)))
        for k, v in (headers or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(data)

    def queue(self, state):
        s = self.server
        if not s.post:
            return dict(ok=True, handoffFilter=1, items=[], history=[], **IDENTITY)
        action_id = s.post["id"]
        job = dict(id="aq_test", mode="reply", key=KEY, text=CN, state=state,
                   foreign=TRANSLATION if state in ("sent", "delivered") else "",
                   updated="2026-12-19T09:10" if state in ("sent", "delivered") else "2026-12-19T09:09")
        history = dict(id=action_id, key=KEY, stage="ok", op="assistant", jobId="aq_test")
        if state == "queued":
            job.update(id=action_id, phoneStage="waiting")
            history.update(stage="waiting", jobId="")
        return dict(ok=True, handoffFilter=1, items=[job], history=[history], **IDENTITY)

    def do_POST(self):
        s = self.server
        if (self.path != "/mobile" or self.headers.get("Origin") != s.origin
                or self.headers.get("X-Zcz-Action") != "owner-v1"):
            return self.send_error(403)
        cmd = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        expected = dict(key=KEY, ver=1, revision="before", mode="reply", text=CN, nonce=cmd.get("id"))
        if PENDING:
            expected.update(reviewOnce=True)
        s.posts += 1
        if (s.post or cmd.get("op") != "assistant" or cmd.get("approved") is not True
                or cmd.get("body") != expected or not cmd.get("id")):
            return self.send_error(409)
        s.post = cmd
        self.reply(200, encode(self.queue("queued")))

    def do_GET(self):
        s = self.server
        if self.path == "/native":
            s.entries += 1
            return self.reply(200, ENTRY.encode(), {"X-ZCZ-Team-Entry": "ready-v1"})
        if self.path == "/list":
            data, revision = s.snapshots[bool(s.sent_at)]
            same = self.headers.get("X-Zcz-Revision") == revision
            s.lists.append(204 if same else 200)
            return self.reply(s.lists[-1], b"" if same else data,
                              {"X-Zcz-Revision": revision, "X-Zcz-Viewer": IDENTITY["viewerOwner"],
                               "X-Zcz-Viewer-Key": IDENTITY["viewerKey"]})
        if self.path == "/mobile":
            if not s.post:
                state = "initial"
            elif not s.sent_at:
                state = "claimed"
            elif "sent" not in s.progress:
                state = "sent"
            else:
                state = "delivered"
            s.progress.append(state)
            if state == "sent":
                # Ensure stale queue state cannot become visible against the
                # next list while the authoritative receipt is still in flight.
                time.sleep(0.20)
            self.reply(200, encode(self.queue(state)))
            # Simulate the irreversible send just after the preceding poll returned.
            if state == "claimed":
                s.sent_at = time.time()
            return
        self.send_error(404)


HARNESS = r'''
import AppKit
@main struct ReplySyncHarness {
    @MainActor static func main(){
        let app=NSApplication.shared
        app.setActivationPolicy(.prohibited)
        Task { @MainActor in
            let store=Store()
            let key="999-0001B"
            let chinese="这辆车是四驱，价格是 12,345 美元。"
            let translated="__LANGUAGE__"
            let singleTick=__PENDING__
            store.connect()
            for _ in 0..<400 {
                if store.healthy && !store.busy {break}
                try? await Task.sleep(for:.milliseconds(25))
            }
            guard store.healthy,store.rows.count==485,store.home == .henry,
                  let client=store.snapshot?.byID[key],client.handoff != singleTick,
                  client.blocked([])==nil,(client.deliveryNote != nil)==singleTick else {exit(11)}
            let profile=store.web.configuration.websiteDataStore.identifier
            let originalSession=store.session
            let input=client.assistantFields(mode:"reply",text:chinese)
            let simultaneousPoll=Task { @MainActor in await store.refresh() }
            for _ in 0..<50 {
                if store.busy {break}
                try? await Task.sleep(for:.milliseconds(1))
            }
            guard store.busy else {exit(22)}
            do {try await store.submit("assistant",input,approved:true)} catch {exit(12)}
            await simultaneousPoll.value
            print("PASS exact reply submitted during foreground refresh")
            guard store.pollSeconds==2,let operation=store.confirmedOperation,store.pending==nil,
                  store.jobs.first?.state=="等待 Mac 接收",store.jobs.first?.sent==false else {exit(13)}
            do {try await store.submit("assistant",input,approved:true);exit(14)}
            catch CRMError.rejected {} catch {exit(15)}
            let polling=Task { @MainActor in
                __FOREGROUND_LOOP__
            }
            var claimed=false, received=0.0
            for _ in 0..<2400 {
                if let job=store.jobs.first {
                    if job["state"]=="claimed" {
                        guard !job.sent,job["foreign"].isEmpty,job.id=="aq_test",
                              store.history.first?.id==operation,store.history.first?["jobId"]==job.id,
                              store.snapshot?.byID[key]?.handoff == (!singleTick) else {exit(16)}
                        claimed=true
                    }
                    if job.sent {
                        guard claimed,job.state=="已发送",job["text"]==chinese,
                              job["foreign"]==translated,job["key"]==key,
                              let row=store.snapshot?.byID[key],!row.handoff,
                              row.messages.last?["original"]==translated,row.messages.last?["zh"]==chinese,
                              row.messages.last?["state"]=="已发送",row.translationMissing==0,
                              let item=store.snapshot?.latest.first(where:{$0.id==key}),
                              item.side=="out",item.original==translated,item.translation==chinese,
                              item.at=="2026-12-19 09:10",!item.needsReply else {exit(17)}
                        received=Date().timeIntervalSince1970
                        break
                    }
                }
                try? await Task.sleep(for:.milliseconds(25))
            }
            polling.cancel()
            await polling.value
            guard received>0 else {exit(18)}
            print("SENT_AT_CLIENT",received)
            // A queue-only change must still appear when /list returns 204.
            await store.refresh()
            guard store.jobs.first?.state=="已送达",store.jobs.first?.sent==true,
                  store.snapshot?.byID[key]?.messages.last?["state"]=="已发送" else {exit(19)}
            let pause=Date()
            store.didBackground(at:pause)
            await store.refresh()
            store.webViewWebContentProcessDidTerminate(store.web)
            store.resume(at:pause.addingTimeInterval(1801))
            guard store.recovering && !store.healthy else {exit(20)}
            for _ in 0..<400 {
                if store.healthy && !store.busy {break}
                try? await Task.sleep(for:.milliseconds(25))
            }
            guard store.healthy,store.session==originalSession,profile != nil,
                  store.web.configuration.websiteDataStore.identifier==profile,
                  store.jobs.first?.state=="已送达",store.jobs.first?["foreign"]==translated,
                  store.history.first?.id==operation,store.pending==nil else {exit(21)}
            print("PASS queued -> claimed -> sent; exact bilingual messages, 204 delivery, 1801-second idle recovery")
            store.logout()
            exit(0)
        }
        app.run()
    }
}
'''


def harness(origin, port):
    src = (SRC / "Store.swift").read_text().split("struct LoginWeb:")[0]
    src = src.replace('URL.applicationSupportDirectory.appendingPathComponent("ZCZLoginContainer")',
                      'URL(fileURLWithPath:CommandLine.arguments[1])')
    src = re.sub(r'https://[^"/]+/native', origin + '/native', src)
    src = src.replace('"https://"+Self.site.host!', '"' + origin + '"').replace('"https"', '"http"')
    src = src.replace('==443', '==' + str(port))
    if ('https://' in src or origin + '/native' not in src or 'ZCZLoginContainer' in src
            or 'CommandLine.arguments[1]' not in src or 'http://' in src.replace(origin, '')):
        raise RuntimeError("test endpoints or profile not isolated")
    app = (SRC / "ZCZCRMApp.swift").read_text()
    if 'await store.watchUpdates()' not in app or 'func watchUpdates() async' not in src:
        raise RuntimeError("recheck the actual foreground poll loop before rerunning")
    return src + HARNESS.replace("__FOREGROUND_LOOP__", "await store.watchUpdates()").replace(
        "__LANGUAGE__", TRANSLATION).replace("__PENDING__", str(PENDING).lower())


def main():
    with tempfile.TemporaryDirectory(prefix="zcz-local-sync-") as local:
        path = Path(local)
        with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
            server.origin = f"http://127.0.0.1:{server.server_port}"
            server.snapshots = (snapshot(False), snapshot(True))
            server.entries = server.posts = 0
            server.post = None
            server.sent_at = 0.0
            server.lists, server.progress = [], []
            source = path / "Harness.swift"
            source.write_text(harness(server.origin, server.server_port))
            binary = path / "probe"
            subprocess.run(["swiftc", "-parse-as-library", "-warnings-as-errors", str(SRC / "Models.swift"),
                            str(source), "-o", str(binary)], check=True, timeout=60)
            threading.Thread(target=server.serve_forever, daemon=True).start()
            try:
                result = subprocess.run([str(binary), str(path / "test-profile")],
                                        text=True, capture_output=True, timeout=85)
            finally:
                server.shutdown()
            print("single-tick / Dari" if PENDING else "inbound / English")
            print("list", server.lists, "mobile", server.progress, "posts", server.posts)
            if result.returncode:
                raise RuntimeError(f"native assertion {result.returncode}: {result.stderr[-300:]}")
            assert server.entries == 2 and server.posts == 1
            assert server.lists == [200, 204, 204, 200, 204, 200]
            assert server.progress == ["initial", "initial", "claimed", "sent", "delivered", "delivered"]
            received = float(re.search(r"SENT_AT_CLIENT ([0-9.]+)", result.stdout)[1])
            elapsed = received - server.sent_at
            print(f"Fixture publish to visible native state: {elapsed:.3f} seconds, {len(server.snapshots[1][0])} bytes")
            assert 0.0 <= elapsed < 5.0
            print(result.stdout.strip().splitlines()[-1])


if __name__ == "__main__":
    main()
