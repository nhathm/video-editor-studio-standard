// Apple Vision person / foreground masks for nve (macOS 14+). Built by nve on first use (swiftc -O).
//
//   vision_matte <video> <person|instance|both> <W> <H>
//
// Writes raw 8-bit gray masks to stdout, W*H bytes per frame ("both": person then instance, per frame).
// The person request is stateful (one request object for the whole clip), which Apple uses to keep the
// mask steady from frame to frame.
import AVFoundation
import CoreImage
import Foundation
import Vision

let args = CommandLine.arguments
guard args.count == 5, let W = Int(args[3]), let H = Int(args[4]), ["person", "instance", "both"].contains(args[2]) else {
    FileHandle.standardError.write("usage: vision_matte <video> <person|instance|both> <W> <H>\n".data(using: .utf8)!)
    exit(2)
}
let mode = args[2]
let asset = AVURLAsset(url: URL(fileURLWithPath: args[1]))
let sema = DispatchSemaphore(value: 0)
var track: AVAssetTrack?
Task { track = try? await asset.loadTracks(withMediaType: .video).first; sema.signal() }
sema.wait()
guard let vt = track, let reader = try? AVAssetReader(asset: asset) else {
    FileHandle.standardError.write("cannot read the video\n".data(using: .utf8)!)
    exit(1)
}
let output = AVAssetReaderTrackOutput(track: vt, outputSettings: [kCVPixelBufferPixelFormatTypeKey as String: kCVPixelFormatType_32BGRA])
reader.add(output)
reader.startReading()

let ctx = CIContext()
let seq = VNSequenceRequestHandler()
let person = VNGeneratePersonSegmentationRequest()
person.qualityLevel = .accurate
person.outputPixelFormat = kCVPixelFormatType_OneComponent8
let instance = VNGenerateForegroundInstanceMaskRequest()
let stdout = FileHandle.standardOutput
let empty = Data(count: W * H)
var gray = [UInt8](repeating: 0, count: W * H)
let cs = CGColorSpaceCreateDeviceGray()

func emit(_ pb: CVPixelBuffer?) {
    guard let pb = pb else { stdout.write(empty); return }
    let img = CIImage(cvPixelBuffer: pb)
    let t = CGAffineTransform(scaleX: CGFloat(W) / img.extent.width, y: CGFloat(H) / img.extent.height)
    ctx.render(img.transformed(by: t), toBitmap: &gray, rowBytes: W, bounds: CGRect(x: 0, y: 0, width: W, height: H),
               format: .L8, colorSpace: cs)
    stdout.write(Data(gray))
}

while let sb = output.copyNextSampleBuffer() {
    guard let pb = CMSampleBufferGetImageBuffer(sb) else { continue }
    autoreleasepool {
        if mode != "instance" {
            try? seq.perform([person], on: pb)
            emit(person.results?.first?.pixelBuffer)
        }
        if mode != "person" {
            let h = VNImageRequestHandler(cvPixelBuffer: pb)
            try? h.perform([instance])
            if let r = instance.results?.first {
                emit(try? r.generateScaledMaskForImage(forInstances: r.allInstances, from: h))
            } else {
                emit(nil)
            }
        }
    }
}
if reader.status == .failed {
    FileHandle.standardError.write("video read failed\n".data(using: .utf8)!)
    exit(1)
}
