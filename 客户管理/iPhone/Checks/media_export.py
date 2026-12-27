"""Test the same ImageIO and AVFoundation conversion code with generated test data."""
from pathlib import Path
import platform
import subprocess
import tempfile

SOURCE=Path(__file__).resolve().parents[1]/"ZCZCRM"
HARNESS=r'''
@main struct ExportCheck {
    static func main() async throws {
        let dir=URL(fileURLWithPath:CommandLine.arguments[1],isDirectory:true)
        let marker="SyntheticPrivateMetadata"
        let image=dir.appendingPathComponent(marker+".jpg")
        let context=CGContext(data:nil,width:128,height:64,bitsPerComponent:8,bytesPerRow:0,
            space:CGColorSpaceCreateDeviceRGB(),bitmapInfo:CGImageAlphaInfo.noneSkipLast.rawValue)!
        context.setFillColor(gray:0.5,alpha:1)
        context.fill(CGRect(x:0,y:0,width:128,height:64))
        let dest=CGImageDestinationCreateWithURL(image as CFURL,UTType.jpeg.identifier as CFString,1,nil)!
        CGImageDestinationAddImage(dest,context.makeImage()!,
            [kCGImagePropertyOrientation:6,kCGImagePropertyTIFFDictionary:[kCGImagePropertyTIFFImageDescription:marker],
             kCGImagePropertyGPSDictionary:[kCGImagePropertyGPSLatitude:12.5,kCGImagePropertyGPSLatitudeRef:"N"]] as CFDictionary)
        guard CGImageDestinationFinalize(dest) else {exit(2)}
        let before=try Data(contentsOf:image)
        let data=try PickedFile.jpeg(image)
        let decoded=CGImageSourceCreateWithData(data as CFData,nil)!
        let fields=CGImageSourceCopyPropertiesAtIndex(decoded,0,nil) as! [CFString:Any]
        guard before.range(of:Data(marker.utf8)) != nil,data.range(of:Data(marker.utf8))==nil,
              fields[kCGImagePropertyGPSDictionary]==nil,fields[kCGImagePropertyPixelWidth] as? Int==64,
              fields[kCGImagePropertyPixelHeight] as? Int==128 else {exit(3)}
        print("PASS flattened JPEG orientation and metadata")
        let stalled=NSItemProvider()
        stalled.registerFileRepresentation(forTypeIdentifier:UTType.jpeg.identifier,fileOptions:[],visibility:.all){_ in
            Progress(totalUnitCount:1)
        }
        do {_=try await PickedFile.load(stalled,limit:.milliseconds(85));exit(12)}
        catch CRMError.rejected(let description) {guard description.contains("超时") else {exit(13)}}
        let interrupted=Task {try await PickedFile.load(stalled)}
        try await Task.sleep(for:.milliseconds(45))
        interrupted.cancel()
        do {_=try await interrupted.value;exit(14)}
        catch is CancellationError {}
        guard let imageProvider=NSItemProvider(contentsOf:image),
              let imported=try? await PickedFile.load(imageProvider),imported.kind == .image,
              imported.thumbnail != nil else {exit(15)}
        print("PASS timed out and cancelled providers release controls, subsequent photo imports successfully")
        let clip=dir.appendingPathComponent(marker+".mov")
        let writer=try AVAssetWriter(outputURL:clip,fileType:.mov)
        let title=AVMutableMetadataItem()
        title.identifier = .commonIdentifierTitle
        title.value=marker as NSString
        writer.metadata=[title]
        let input=AVAssetWriterInput(mediaType:.video,outputSettings:[AVVideoCodecKey:AVVideoCodecType.h264,
                                  AVVideoWidthKey:320,AVVideoHeightKey:240])
        let options:[String:Any]=[kCVPixelBufferWidthKey as String:320,kCVPixelBufferHeightKey as String:240,
                                   kCVPixelBufferPixelFormatTypeKey as String:kCVPixelFormatType_32BGRA]
        let adaptor=AVAssetWriterInputPixelBufferAdaptor(assetWriterInput:input,sourcePixelBufferAttributes:options)
        writer.add(input)
        guard writer.startWriting() else {exit(4)}
        writer.startSession(atSourceTime:.zero)
        for i in 0..<30 {
            while !input.isReadyForMoreMediaData {try await Task.sleep(for:.milliseconds(5))}
            var maybe:CVPixelBuffer?
            guard CVPixelBufferPoolCreatePixelBuffer(nil,adaptor.pixelBufferPool!,&maybe)==kCVReturnSuccess,let buffer=maybe else {exit(5)}
            CVPixelBufferLockBaseAddress(buffer,[])
            memset(CVPixelBufferGetBaseAddress(buffer),Int32(40+i),CVPixelBufferGetDataSize(buffer))
            CVPixelBufferUnlockBaseAddress(buffer,[])
            guard adaptor.append(buffer,withPresentationTime:CMTime(value:Int64(i),timescale:30)) else {exit(6)}
        }
        input.markAsFinished()
        await writer.finishWriting()
        guard writer.status == .completed else {exit(7)}
        let file=try await PickedFile.video(clip)
        guard file.kind == .video,file.thumbnail != nil,file.bytes.count>12,
              file.bytes[4..<8]==Data("ftyp".utf8),file.bytes.range(of:Data(marker.utf8))==nil else {exit(8)}
        print("PASS short MP4 export, duration, thumbnail and no original private title")
        guard let movieProvider=NSItemProvider(contentsOf:clip),
              let importedClip=try? await PickedFile.load(movieProvider),importedClip.kind == .video,
              importedClip.thumbnail != nil else {exit(16)}
        print("PASS video through system file provider and preview creation")
        guard let preview=HistoryImage.thumbnail(data,mime:"image/jpeg"),preview.width==64,preview.height==128,
              HistoryImage.thumbnail(data,mime:"image/png")==nil,
              HistoryMovie(data,mime:"video/mp4")==nil else {exit(9)}
        for (bytes,mime) in [(file.bytes,"video/mp4"),(try Data(contentsOf:clip),"video/quicktime")] {
            guard let video=HistoryMovie(bytes,mime:mime),try await video.asset.load(.isPlayable) else {exit(10)}
            let generator=AVAssetImageGenerator(asset:video.asset)
            let frame=try await generator.image(at:.zero)
            guard frame.image.width>0,frame.image.height>0 else {exit(11)}
            withExtendedLifetime(video) {}
        }
        print("PASS private history image preview, MP4 and MOV decoded from memory")
    }
}
'''

def main():
    code=(SOURCE/"ReplyPicker.swift").read_text().split("struct GalleryRequest:Identifiable")[0]
    with tempfile.TemporaryDirectory(prefix="zcz-export-") as tmp:
        app=Path(tmp)/"probe"
        source=Path(tmp)/"export.swift"
        source.write_text(code+HARNESS)
        subprocess.run(["swiftc","-target",platform.machine()+"-apple-macosx14.0","-warnings-as-errors",
                        "-parse-as-library",str(SOURCE/"Models.swift"),str(SOURCE/"HistoryMedia.swift"),str(source),"-o",str(app)],timeout=60,check=True)
        subprocess.run([str(app),tmp],check=True,timeout=45)

if __name__=="__main__":
    main()
