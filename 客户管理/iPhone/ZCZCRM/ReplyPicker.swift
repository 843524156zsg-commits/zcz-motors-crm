import SwiftUI
import PhotosUI
import UniformTypeIdentifiers
import AVFoundation
import ImageIO

// File-provider callbacks may be delayed by iCloud or arrive after a user
// cancellation. Complete only once and discard all late callbacks.
final class ProviderRead:@unchecked Sendable {
    typealias Outcome=Result<PickedFile,Error>
    private let lock=NSLock()
    private var continuation:CheckedContinuation<Outcome,Never>?
    private var closed=false
    private var progress:Progress?
    private var worker:Task<Void,Never>?
    private var timer:Task<Void,Never>?
    var active:Bool {lock.withLock{!closed}}
    func start(_ callback:CheckedContinuation<Outcome,Never>,limit:Duration)->Bool {
        lock.withLock {
            guard !closed else{return false}
            continuation=callback
            timer=Task { [weak self] in
                do {try await Task.sleep(for:limit)} catch {return}
                self?.cancel(CRMError.rejected("读取附件超时。请在相册中下载原件后重新选择。"))
            }
            return true
        }
    }
    func track(_ p:Progress){
        if lock.withLock({if closed {return true};progress=p;return false}) {p.cancel()}
    }
    func track(_ job:Task<Void,Never>){
        if lock.withLock({if closed {return true};worker=job;return false}) {job.cancel()}
    }
    func finish(_ result:Outcome,cancelling:Bool=false) {
        lock.lock()
        guard !closed else {lock.unlock();return}
        closed=true
        let callback=continuation,p=progress,job=worker,timeout=timer
        continuation=nil;progress=nil;worker=nil;timer=nil
        lock.unlock()
        timeout?.cancel()
        if cancelling {p?.cancel();job?.cancel()}
        callback?.resume(returning:result)
    }
    func cancel(_ error:Error=CancellationError()){finish(.failure(error),cancelling:true)}
}

// Read only the asset chosen in the system picker. Export a flattened copy
// before the picker revokes access. Never retain the file URL or asset ID.
struct PickedFile {
    let kind:ReplyMedia.Kind
    let bytes:Data
    var thumbnail:Data?=nil
    static func load(_ provider:NSItemProvider,limit:Duration = .seconds(120)) async throws -> PickedFile {
        try Task.checkCancellation()
        let kind:ReplyMedia.Kind=provider.hasItemConformingToTypeIdentifier(UTType.image.identifier) ? .image:.video
        let type:UTType=kind == .image ? .image:.movie
        guard provider.hasItemConformingToTypeIdentifier(type.identifier) else {
            throw CRMError.rejected("无法读取此格式，请重新选择照片或视频。")
        }
        // NSItemProvider only guarantees its URL during the callback. Process
        // photos there; stage movies under a private random name for AVFoundation.
        let read=ProviderRead()
        let result:ProviderRead.Outcome=await withTaskCancellationHandler {
          await withCheckedContinuation { continuation in
            guard read.start(continuation,limit:limit) else {
                continuation.resume(returning:.failure(CancellationError()));return
            }
            let loading=provider.loadFileRepresentation(forTypeIdentifier:type.identifier){ url,error in
                guard read.active else{return}
                guard let url,error==nil else {
                    read.finish(.failure(CRMError.rejected("无法读取所选文件。请确认已从 iCloud 下载，或重新选择。")))
                    return
                }
                do {
                    if kind == .image {
                        let image=try autoreleasepool {try jpeg(url)}
                        read.finish(.success(PickedFile(kind:.image,bytes:image,thumbnail:preview(image))))
                    } else {
                        let file=FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString+".mov")
                        do {try FileManager.default.copyItem(at:url,to:file)}
                        catch {try? FileManager.default.removeItem(at:file);throw error}
                        read.track(Task {
                            defer {try? FileManager.default.removeItem(at:file)}
                            guard read.active else{return}
                            do {read.finish(.success(try await video(file)))}
                            catch {read.finish(.failure(error))}
                        })
                    }
                } catch {read.finish(.failure(error))}
            }
            read.track(loading)
          }
        } onCancel:{read.cancel()}
        try Task.checkCancellation()
        return try result.get()
    }
    private static func preview(_ data:Data)->Data? {
        let options:[CFString:Any]=[kCGImageSourceCreateThumbnailFromImageAlways:true,kCGImageSourceThumbnailMaxPixelSize:240]
        guard let source=CGImageSourceCreateWithData(data as CFData,nil),
              let image=CGImageSourceCreateThumbnailAtIndex(source,0,options as CFDictionary) else{return nil}
        return thumbnail(image)
    }
    private static func thumbnail(_ image:CGImage)->Data? {
        let buffer=NSMutableData()
        guard let dest=CGImageDestinationCreateWithData(buffer,UTType.jpeg.identifier as CFString,1,nil) else{return nil}
        CGImageDestinationAddImage(dest,image,nil)
        guard CGImageDestinationFinalize(dest) else{return nil}
        return buffer as Data
    }
    static func jpeg(_ url:URL)throws->Data {
        let options:[CFString:Any]=[kCGImageSourceCreateThumbnailFromImageAlways:true,
                                    kCGImageSourceCreateThumbnailWithTransform:true,
                                    kCGImageSourceThumbnailMaxPixelSize:2560]
        guard let source=CGImageSourceCreateWithURL(url as CFURL,nil),
              let input=CGImageSourceCreateThumbnailAtIndex(source,0,options as CFDictionary),
              let context=CGContext(data:nil,width:input.width,height:input.height,bitsPerComponent:8,
                    bytesPerRow:0,space:CGColorSpaceCreateDeviceRGB(),bitmapInfo:CGImageAlphaInfo.noneSkipLast.rawValue)
        else {throw CRMError.rejected("无法读取照片，请换一张重试。")}
        let rect=CGRect(x:0,y:0,width:input.width,height:input.height)
        context.setFillColor(gray:1,alpha:1)
        context.fill(rect)
        context.draw(input,in:rect)
        let buffer=NSMutableData()
        guard let image=context.makeImage(),
              let dest=CGImageDestinationCreateWithData(buffer,UTType.jpeg.identifier as CFString,1,nil) else {
            throw CRMError.rejected("照片处理失败。")
        }
        CGImageDestinationAddImage(dest,image,[kCGImageDestinationLossyCompressionQuality:0.88] as CFDictionary)
        guard CGImageDestinationFinalize(dest) else {throw CRMError.rejected("照片处理失败。")}
        return buffer as Data
    }
    static func video(_ url:URL)async throws->PickedFile {
        let asset=AVURLAsset(url:url)
        let exportError=CRMError.rejected("无法完整转换视频，请换一条较短的视频。")
        let duration=try await asset.load(.duration)
        guard duration.isNumeric,duration.seconds>0 else {throw exportError}
        let composition=AVMutableComposition()
        // Copy only picture and sound. Ignore location, subtitles, timed data,
        // artwork and the original filename. Render orientation into the movie.
        for kind:AVMediaType in [.video,.audio] {
            guard let track=try await asset.loadTracks(withMediaType:kind).first else {
                if kind == .video {throw exportError}
                continue
            }
            guard let dst=composition.addMutableTrack(withMediaType:kind,preferredTrackID:kCMPersistentTrackID_Invalid) else {
                throw exportError
            }
            let sourceRange=try await track.load(.timeRange)
            try dst.insertTimeRange(sourceRange,of:track,at:sourceRange.start)
            if kind == .video {dst.preferredTransform=try await track.load(.preferredTransform)}
        }
        guard let job=AVAssetExportSession(asset:composition,presetName:AVAssetExportPreset1280x720),
              job.supportedFileTypes.contains(.mp4) else {throw exportError}
        let file=FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString+".mp4")
        defer {try? FileManager.default.removeItem(at:file)}
        job.metadata=[]
        job.metadataItemFilter=AVMetadataItemFilter.forSharing()
        job.outputURL=file
        job.outputFileType = .mp4
        job.shouldOptimizeForNetworkUse=true
        try Task.checkCancellation()
        await withTaskCancellationHandler {await job.export()} onCancel:{job.cancelExport()}
        try Task.checkCancellation()
        guard job.status == .completed else {throw exportError}
        let size=try file.resourceValues(forKeys:[.fileSizeKey]).fileSize ?? 0
        guard size>0,size<=32*ReplyMedia.mib else {throw CRMError.rejected("视频转换后超过 32 MB，请先剪短再选。")}
        let output=AVURLAsset(url:file)
        let outputDuration=try await output.load(.duration)
        guard abs(outputDuration.seconds-duration.seconds)<0.25 else {throw exportError}
        let generator=AVAssetImageGenerator(asset:output)
        generator.appliesPreferredTrackTransform=true
        generator.maximumSize=CGSize(width:240,height:240)
        let frame=try? await generator.image(at:.zero).image
        return PickedFile(kind:.video,bytes:try Data(contentsOf:file),thumbnail:frame.flatMap(thumbnail))
    }
}

// One configuration and one delegate per explicit tap. No SwiftUI Form
// cell owns the sheet, and body updates never present, dismiss or reconfigure it.
struct GalleryRequest:Identifiable {
    let id:UUID,session:UUID,key:String,previous:[String]
}
struct SystemGallery:UIViewControllerRepresentable {
    let request:GalleryRequest
    let completed:([NSItemProvider])->Void
    @MainActor final class Coordinator:NSObject,PHPickerViewControllerDelegate {
        private var callback:(([NSItemProvider])->Void)?
        init(_ callback:@escaping ([NSItemProvider])->Void){self.callback=callback}
        func picker(_ picker:PHPickerViewController,didFinishPicking results:[PHPickerResult]){
            guard let callback else{return}
            self.callback=nil
            // The cover binding is the only dismissal owner, including Cancel.
            callback(results.map(\.itemProvider))
        }
    }
    func makeCoordinator()->Coordinator {Coordinator(completed)}
    func makeUIViewController(context:Context)->PHPickerViewController {
        // PHPickerConfiguration() grants access only to selected files.
        // Full-screen presentation needs no popover anchor on iPad.
        var config=PHPickerConfiguration()
        config.selectionLimit=max(1,6-request.previous.count)
        config.filter=request.previous.isEmpty ? .any(of:[.images,.videos]):.images
        if config.selectionLimit>1 {config.selection = .ordered}
        config.preferredAssetRepresentationMode = .current
        let picker=PHPickerViewController(configuration:config)
        picker.modalPresentationStyle = .fullScreen
        picker.delegate=context.coordinator
        return picker
    }
    func updateUIViewController(_ controller:PHPickerViewController,context:Context){}
    static func dismantleUIViewController(_ controller:PHPickerViewController,coordinator:Coordinator){
        controller.delegate=nil
    }
}

struct ReplyPicker:View {
    @EnvironmentObject var store:Store
    let client:Client
    @Binding var files:[ReplyMedia]
    @Binding var importing:Bool
    @Binding var issue:String
    let open:()->Void
    private func commit(_ items:[ReplyMedia],session:UUID)throws {
        guard client.matchesVersion(of:store.snapshot?.record(client.id)),
              files.map(\.id)==store.mediaDraft(client.id).map(\.id) else {throw CRMError.conflict}
        try store.keepMedia(items,key:client.id,session:session)
        files=items
        issue=""
    }
    var body:some View {
        if files.first?.kind != .video && files.count<6 {
            Button(action:open) {
                Label(files.isEmpty ? "选择照片或视频":"添加照片",systemImage:"photo.on.rectangle.angled")
                    .frame(maxWidth:.infinity,alignment:.leading).contentShape(Rectangle())
            }.buttonStyle(.borderless).disabled(importing).accessibilityIdentifier("reply-choose-media")
        }
        if importing {ProgressView("正在处理所选附件…")}
        if !files.isEmpty {
            Text("已选 \(files.count) 个附件 · \(ByteCountFormatter.string(fromByteCount:Int64(files.reduce(0){$0+$1.bytes.count}),countStyle:.file))")
                .font(.caption.weight(.medium))
            ForEach(files){file in
                HStack {
                    if let preview=file.thumbnail,let image=UIImage(data:preview) {
                        Image(uiImage:image).resizable().scaledToFit().frame(width:74,height:64)
                            .overlay{if file.kind == .video {Image(systemName:"play.circle.fill").foregroundStyle(.white)}}
                    } else {Image(systemName:"film").font(.title2).frame(width:74,height:48)}
                    Text(file.label+" "+String((files.firstIndex(where:{$0.id==file.id}) ?? 0)+1)).font(.subheadline)
                    Spacer()
                    Button("移除",role:.destructive){
                        do {try commit(files.filter{$0.id != file.id},session:store.session)}
                        catch {issue=error.localizedDescription}
                    }.disabled(importing).buttonStyle(.borderless)
                }
            }
        }
        Text("最多 6 张照片或 1 条视频。二手车请选已完整遮住所有车牌的副本，发送前还会核查。")
            .font(.caption).foregroundStyle(.secondary)
    }
}
