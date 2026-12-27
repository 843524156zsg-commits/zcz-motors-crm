import Foundation
// Package the official square artwork unchanged at each macOS icon size.
let target=URL(fileURLWithPath:CommandLine.arguments[1])
let source=URL(fileURLWithPath:#filePath).deletingLastPathComponent().deletingLastPathComponent()
    .appendingPathComponent("品牌/ZCZ-Motors-Facebook.jpg")
for size in [16,32,128,256,512] {
    for scale in [1,2] {
        let out=target.appendingPathComponent("icon_\(size)x\(size)"+(scale==2 ? "@2x":"")+".png")
        let p=Process()
        p.executableURL=URL(fileURLWithPath:"/usr/bin/sips")
        p.arguments=["-s","format","png","-Z",String(size*scale),source.path,"--out",out.path]
        p.standardOutput=FileHandle.nullDevice
        try p.run()
        p.waitUntilExit()
        precondition(p.terminationStatus==0)
    }
}
