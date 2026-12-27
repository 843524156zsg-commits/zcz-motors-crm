import AVFoundation
import UniformTypeIdentifiers
import ImageIO

// AVFoundation reads verified MP4/MOV bytes through this one private URL.
// No customer identifiers, file on disk, Photos entry, or shared URL cache.
final class HistoryMovie:NSObject,AVAssetResourceLoaderDelegate {
    private let contents:Data
    private let address:URL
    private let mime:String
    let asset:AVURLAsset
    init?(_ data:Data,mime:String) {
        let mov=mime=="video/quicktime"
        guard data.count>=12,(mov ? ["ftyp","moov","wide","mdat"]:["ftyp"]).contains(String(decoding:data[4..<8],as:UTF8.self)),
              let url=URL(string:"zcz-preview://local/"+UUID().uuidString+(mov ? ".mov":".mp4")) else {return nil}
        contents=data;self.mime=mime;address=url
        asset=AVURLAsset(url:url)
        super.init()
        asset.resourceLoader.setDelegate(self,queue:DispatchQueue(label:"ZCZCRM.history-video"))
    }
    func resourceLoader(_ resourceLoader:AVAssetResourceLoader,shouldWaitForLoadingOfRequestedResource request:AVAssetResourceLoadingRequest)->Bool {
        guard request.request.url==address else {return false}
        if let info=request.contentInformationRequest {
            info.contentType=(mime=="video/quicktime" ? UTType.quickTimeMovie:UTType.mpeg4Movie).identifier
            info.contentLength=Int64(contents.count)
            info.isByteRangeAccessSupported=true
        }
        if let bytes=request.dataRequest {
            let offset=bytes.currentOffset,first=bytes.requestedOffset
            guard first>=0,offset>=first,offset<=contents.count,bytes.requestedLength>=0 else {
                request.finishLoading(with:URLError(.badServerResponse));return true
            }
            let end=bytes.requestsAllDataToEndOfResource ? contents.count :
                Int(first)+min(bytes.requestedLength,contents.count-Int(first))
            var start=Int(offset)
            while start<end && !request.isCancelled {
                let next=min(start+ReplyMedia.chunk,end)
                bytes.respond(with:contents.subdata(in:start..<next))
                start=next
            }
        }
        if !request.isCancelled {request.finishLoading()}
        return true
    }
}

enum HistoryImage {
    static func thumbnail(_ data:Data,mime:String)->CGImage? {
        let options=[kCGImageSourceCreateThumbnailFromImageAlways:true,
                     kCGImageSourceCreateThumbnailWithTransform:true,
                     kCGImageSourceThumbnailMaxPixelSize:3072,
                     kCGImageSourceShouldCacheImmediately:true] as CFDictionary
        guard let source=CGImageSourceCreateWithData(data as CFData,nil),
              let format=CGImageSourceGetType(source) as String?,
              UTType(format)?.preferredMIMEType==mime else {return nil}
        return CGImageSourceCreateThumbnailAtIndex(source,0,options)
    }
}

#if os(iOS)
import SwiftUI
import AVKit

private struct ArchivePlayer:UIViewControllerRepresentable {
    let player:AVPlayer
    func makeUIViewController(context:Context)->AVPlayerViewController {
        let view=AVPlayerViewController()
        view.allowsPictureInPicturePlayback=false
        view.updatesNowPlayingInfoCenter=false
        view.player=player
        return view
    }
    func updateUIViewController(_ view:AVPlayerViewController,context:Context) {}
    static func dismantleUIViewController(_ view:AVPlayerViewController,coordinator:()) {
        view.player?.pause()
        view.player=nil
    }
}

struct HistoryPreview:View {
    let target:HistoryRequest
    @EnvironmentObject private var store:Store
    @Environment(\.dismiss) private var dismiss
    @Environment(\.scenePhase) private var scene
    @State private var image:CGImage?
    @State private var movie:HistoryMovie?
    @State private var player:AVPlayer?
    @State private var fraction=0.0
    @State private var problem=""
    @State private var attempt=UUID()
    @State private var closed=false

    private var allowed:Bool {!closed && scene == .active && store.permitsHistory(target)}
    private func clear() {
        closed=true
        player?.pause()
        player?.replaceCurrentItem(with:nil)
        movie?.asset.cancelLoading()
        movie?.asset.resourceLoader.setDelegate(nil,queue:nil)
        player=nil;movie=nil;image=nil
    }
    private func close() {clear();dismiss()}
    private func load() async {
        guard allowed else {close();return}
        let token=attempt
        do {
            let data=try await store.fetchHistory(target){value in
                if !closed && token==attempt {fraction=value}
            }
            guard !Task.isCancelled,token==attempt,allowed else {return}
            let mime=target.file.mime
            if target.file.kind == .image {
                let preview=await Task.detached(priority:.userInitiated){HistoryImage.thumbnail(data,mime:mime)}.value
                guard let preview else {throw CRMError.invalid}
                guard !Task.isCancelled,token==attempt,allowed else {return}
                image=preview
            } else {
                guard let loader=HistoryMovie(data,mime:mime) else {throw CRMError.invalid}
                movie=loader
                guard try await loader.asset.load(.isPlayable),!Task.isCancelled,token==attempt,allowed else {throw CRMError.invalid}
                let video=AVPlayer(playerItem:AVPlayerItem(asset:loader.asset))
                video.allowsExternalPlayback=false
                player=video
                video.play()
            }
        } catch {
            guard !Task.isCancelled,token==attempt,allowed else {return}
            movie=nil
            if case CRMError.rejected(let reason)=error {problem=reason}
            else {problem=target.file.label+"暂时无法打开，请检查网络或文件格式。"}
        }
    }
    var body:some View {
        NavigationStack {
            Group {
                if !allowed {Color.clear}
                else if let image {
                    Image(decorative:image,scale:1).resizable().scaledToFit()
                        .frame(maxWidth:.infinity,maxHeight:.infinity).background(Color.black)
                } else if let player {
                    ArchivePlayer(player:player)
                } else if !problem.isEmpty {
                    ContentUnavailableView {
                        Label("未能打开"+target.file.label,systemImage:"exclamationmark.circle")
                    } description:{Text(problem)} actions:{
                        Button("重新读取"){fraction=0;problem="";attempt=UUID()}.buttonStyle(.bordered)
                    }
                } else {
                    ProgressView(value:fraction){Text(fraction<1 ? "正在读取"+target.file.label:"正在打开"+target.file.label)}
                        .padding(32)
                }
            }
            .navigationTitle(target.file.label+" · "+target.key)
            .navigationBarTitleDisplayMode(.inline)
            .toolbar{ToolbarItem(placement:.confirmationAction){Button("关闭"){close()}}}
        }
        .privacySensitive()
        .task(id:attempt){await load()}
        .onChange(of:allowed){_,valid in if !valid && !closed {close()}}
        .onDisappear{clear()}
    }
}
#endif
