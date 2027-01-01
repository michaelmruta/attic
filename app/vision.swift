// attic-vision: reads photos and videos for the Photos tab. Everything runs on this Mac.
//   attic-vision serve <models folder>     JSON lines in, JSON lines out:
//       {"id":1,"do":"meta","path":...}    what the file says about itself (no recognition)
//       {"id":1,"do":"look","path":...,"want":["people","things","nsfw"]}
//       {"id":1,"do":"thumb","path":...,"size":240,"box":[x,y,w,h]?}
//   attic-vision cluster <file> <known> <faces>   groups 512-number face prints into people
import Accelerate
import AVFoundation
import CoreImage
import CoreML
import Foundation
import ImageIO
import UniformTypeIdentifiers
import Vision

typealias Dict = [String: Any]
let videoTypes: Set<String> = ["mp4", "mov", "m4v", "3gp", "avi", "mkv", "mts", "m2ts", "wmv", "webm", "mpg", "mpeg", "flv"]
func isVideo(_ p: String) -> Bool { videoTypes.contains((p as NSString).pathExtension.lowercased()) }

// MARK: what the file says

func source(_ path: String) -> CGImageSource? {
    CGImageSourceCreateWithURL(URL(fileURLWithPath: path) as CFURL, [kCGImageSourceShouldCache: false] as CFDictionary)
}

func names(in meta: CGImageMetadata) -> [String] {
    var out: [String] = []
    CGImageMetadataEnumerateTagsUsingBlock(meta, nil, [kCGImageMetadataEnumerateRecursively: true] as CFDictionary) { path, tag in
        let p = path as String
        if p.contains("PersonInImage[") || (p.contains("egionList[") && p.hasSuffix(":Name")) || p.hasSuffix("PersonDisplayName") {
            if let s = CGImageMetadataTagCopyValue(tag) as? String { out.append(s) }
        }
        return true
    }
    return out
}

func meta(_ path: String) -> Dict {
    var o: Dict = [:]
    let url = URL(fileURLWithPath: path)
    if let tags = try? url.resourceValues(forKeys: [.tagNamesKey]).tagNames, !tags.isEmpty { o["tags"] = tags }
    if isVideo(path) {
        let a = AVURLAsset(url: url)
        let d = CMTimeGetSeconds(a.duration)
        if d.isFinite && d > 0 { o["seconds"] = d }
        if let t = a.tracks(withMediaType: .video).first {
            let s = t.naturalSize.applying(t.preferredTransform)
            o["w"] = Int(abs(s.width)); o["h"] = Int(abs(s.height))
        }
        let all = a.commonMetadata + a.metadata
        func text(_ id: AVMetadataIdentifier) -> String? { AVMetadataItem.metadataItems(from: all, filteredByIdentifier: id).first?.stringValue }
        o["taken"] = text(.quickTimeMetadataCreationDate) ?? text(.commonIdentifierCreationDate)
        o["model"] = text(.quickTimeMetadataModel); o["make"] = text(.quickTimeMetadataMake); o["software"] = text(.quickTimeMetadataSoftware)
        o["iso6709"] = text(.quickTimeMetadataLocationISO6709)
        return o
    }
    guard let s = source(path), CGImageSourceGetCount(s) > 0, let p = CGImageSourceCopyPropertiesAtIndex(s, 0, nil) as? Dict else { o["bad"] = true; return o }
    o["w"] = p[kCGImagePropertyPixelWidth as String]; o["h"] = p[kCGImagePropertyPixelHeight as String]
    if let r = p[kCGImagePropertyOrientation as String] as? Int, r > 4 { let w = o["w"]; o["w"] = o["h"]; o["h"] = w }
    o["frames"] = CGImageSourceGetCount(s)
    let ex = p[kCGImagePropertyExifDictionary as String] as? Dict ?? [:], tf = p[kCGImagePropertyTIFFDictionary as String] as? Dict ?? [:]
    let ip = p[kCGImagePropertyIPTCDictionary as String] as? Dict ?? [:], png = p[kCGImagePropertyPNGDictionary as String] as? Dict ?? [:]
    o["taken"] = ex[kCGImagePropertyExifDateTimeOriginal as String] ?? ex[kCGImagePropertyExifDateTimeDigitized as String]
    o["make"] = tf[kCGImagePropertyTIFFMake as String]; o["model"] = tf[kCGImagePropertyTIFFModel as String]
    o["software"] = tf[kCGImagePropertyTIFFSoftware as String] ?? png["Software"]
    if let c = ex[kCGImagePropertyExifUserComment as String] as? String { o["comment"] = String(c.prefix(200)) }
    o["keywords"] = ip[kCGImagePropertyIPTCKeywords as String]
    if let g = p[kCGImagePropertyGPSDictionary as String] as? Dict, let la = g["Latitude"] as? Double, let lo = g["Longitude"] as? Double, la != 0 || lo != 0 {
        o["lat"] = (g["LatitudeRef"] as? String) == "S" ? -la : la
        o["lon"] = (g["LongitudeRef"] as? String) == "W" ? -lo : lo
    }
    if let m = CGImageSourceCopyMetadataAtIndex(s, 0, nil) { let n = names(in: m); if !n.isEmpty { o["people"] = Array(Set(n)) } }
    if path.lowercased().hasSuffix("png"), let f = FileHandle(forReadingAtPath: path) {
        let head = f.readData(ofLength: 4096); try? f.close()
        for w in ["workflow", "parameters", "prompt"] where head.range(of: ("tEXt" + w).data(using: .utf8)!) != nil { o["generated"] = true }
    }
    return o
}

// MARK: pictures

func picture(_ s: CGImageSource, _ size: Int) -> CGImage? {
    CGImageSourceCreateThumbnailAtIndex(s, 0, [kCGImageSourceCreateThumbnailFromImageAlways: true, kCGImageSourceCreateThumbnailWithTransform: true,
        kCGImageSourceThumbnailMaxPixelSize: size, kCGImageSourceShouldCacheImmediately: true] as CFDictionary)
}

func frames(_ path: String, _ size: Int, _ at: [Double]) -> [CGImage] {
    if !isVideo(path) { return source(path).flatMap { picture($0, size) }.map { [$0] } ?? [] }
    let a = AVURLAsset(url: URL(fileURLWithPath: path)), g = AVAssetImageGenerator(asset: a), d = CMTimeGetSeconds(a.duration)
    guard d.isFinite, d > 0 else { return [] }
    g.appliesPreferredTrackTransform = true
    g.maximumSize = CGSize(width: size, height: size)
    return at.compactMap { try? g.copyCGImage(at: CMTime(seconds: d * $0, preferredTimescale: 600), actualTime: nil) }
}

/// Plain RGBA pixels, top row first.
struct Pixels {
    let w: Int, h: Int
    var data: [UInt8]
    init?(_ i: CGImage, _ w: Int? = nil, _ h: Int? = nil) {
        self.w = w ?? i.width; self.h = h ?? i.height
        data = [UInt8](repeating: 0, count: self.w * self.h * 4)
        guard let c = CGContext(data: &data, width: self.w, height: self.h, bitsPerComponent: 8, bytesPerRow: self.w * 4,
                                space: CGColorSpace(name: CGColorSpace.sRGB)!, bitmapInfo: CGImageAlphaInfo.noneSkipLast.rawValue) else { return nil }
        c.interpolationQuality = .medium
        c.draw(i, in: CGRect(x: 0, y: 0, width: self.w, height: self.h))
    }
}

func tensor(_ side: Int, _ f: (Int, Int, Int) -> Float) -> MLMultiArray {
    let a = try! MLMultiArray(shape: [1, 3, side as NSNumber, side as NSNumber], dataType: .float32)
    let p = a.dataPointer.bindMemory(to: Float.self, capacity: 3 * side * side)
    for c in 0..<3 { for y in 0..<side { for x in 0..<side { p[(c * side + y) * side + x] = f(c, x, y) / 127.5 - 1 } } }
    return a
}

/// 64-bit fingerprint of the picture's light and dark pattern. Resized copies share it. nil for near-blank images.
func fingerprint(_ i: CGImage) -> String? {
    guard let p = Pixels(i, 9, 8) else { return nil }
    let g: [Int] = (0..<72).map { (i: Int) -> Int in
        let r = Int(p.data[i * 4]), gr = Int(p.data[i * 4 + 1]), b = Int(p.data[i * 4 + 2])
        return r * 3 + gr * 6 + b
    }
    guard g.max()! - g.min()! > 300 else { return nil }
    var v: UInt64 = 0
    for y in 0..<8 { for x in 0..<8 { v = v << 1 | (g[y * 9 + x] > g[y * 9 + x + 1] ? 1 : 0) } }
    return v.nonzeroBitCount < 6 || v.nonzeroBitCount > 58 ? nil : String(format: "%016llx", v)
}

// MARK: recognition

final class Models {
    var face: MLModel?, nsfw: MLModel?
    init(_ dir: String) {
        func load(_ n: String) -> MLModel? { try? MLModel(contentsOf: URL(fileURLWithPath: "\(dir)/\(n).mlmodelc")) }
        face = load("Face"); nsfw = load("NSFW")
    }
    func run(_ m: MLModel?, _ x: MLMultiArray) -> [Float]? {
        guard let m, let y = try? m.prediction(from: MLDictionaryFeatureProvider(dictionary: ["x": x])).featureValue(for: "y")?.multiArrayValue else { return nil }
        return (0..<y.count).map { y[$0].floatValue }
    }
}

let template: [(Double, Double)] = [(38.2946, 51.6963), (73.5318, 51.5014), (56.0252, 71.7366), (41.5493, 92.3655), (70.7299, 92.2041)]

/// Turns, scales and crops a face so eyes, nose and mouth sit where the face model expects them.
func aligned(_ f: VNFaceObservation, _ px: Pixels) -> MLMultiArray? {
    guard let l = f.landmarks, let e1 = l.leftEye, let e2 = l.rightEye, let lips = l.outerLips, let crest = l.noseCrest ?? l.nose else { return nil }
    let size = CGSize(width: px.w, height: px.h)
    func pts(_ r: VNFaceLandmarkRegion2D) -> [(Double, Double)] { r.pointsInImage(imageSize: size).map { (Double($0.x), Double(px.h) - Double($0.y)) } }
    func mid(_ p: [(Double, Double)]) -> (Double, Double) { (p.map(\.0).reduce(0, +) / Double(p.count), p.map(\.1).reduce(0, +) / Double(p.count)) }
    var a = mid(pts(e1)), b = mid(pts(e2))
    let lip = pts(lips), mouth = mid(lip), eyes = ((a.0 + b.0) / 2, (a.1 + b.1) / 2)
    if (b.0 - a.0) * (mouth.1 - eyes.1) - (b.1 - a.1) * (mouth.0 - eyes.0) < 0 { swap(&a, &b) }
    let ux = b.0 - a.0, uy = b.1 - a.1
    let along = lip.sorted { $0.0 * ux + $0.1 * uy < $1.0 * ux + $1.1 * uy }
    let nose = pts(crest).min { hypot($0.0 - mouth.0, $0.1 - mouth.1) < hypot($1.0 - mouth.0, $1.1 - mouth.1) }!
    let from = [a, b, nose, along.first!, along.last!]
    let cf = mid(from), ct = mid(template)
    var re = 0.0, im = 0.0, n = 0.0
    for (p, q) in zip(from, template) {   // best similarity transform, template -> picture
        let zx = q.0 - ct.0, zy = q.1 - ct.1, wx = p.0 - cf.0, wy = p.1 - cf.1
        re += zx * wx + zy * wy; im += zx * wy - zy * wx; n += zx * zx + zy * zy
    }
    re /= n; im /= n
    return tensor(112) { c, x, y in
        let zx = Double(x) - ct.0, zy = Double(y) - ct.1
        let sx = re * zx - im * zy + cf.0, sy = im * zx + re * zy + cf.1
        let x0 = Int(floor(sx)), y0 = Int(floor(sy)), fx = Float(sx - floor(sx)), fy = Float(sy - floor(sy))
        func at(_ x: Int, _ y: Int) -> Float { x < 0 || y < 0 || x >= px.w || y >= px.h ? 0 : Float(px.data[(y * px.w + x) * 4 + c]) }
        return (at(x0, y0) * (1 - fx) + at(x0 + 1, y0) * fx) * (1 - fy) + (at(x0, y0 + 1) * (1 - fx) + at(x0 + 1, y0 + 1) * fx) * fy
    }
}

func look(_ path: String, _ want: Set<String>, _ models: Models) -> Dict {
    let pics = frames(path, 1600, [0.15, 0.5, 0.85])
    guard !pics.isEmpty else { return ["bad": true] }
    var labels: [String: Float] = [:], faces: [Dict] = [], nsfw: Float = 0
    for (k, pic) in pics.enumerated() {
        let h = VNImageRequestHandler(cgImage: pic)
        let c = VNClassifyImageRequest(), f = VNDetectFaceLandmarksRequest()
        try? h.perform((want.contains("things") ? [c] : []) + (want.contains("people") ? [f] : []))
        for o in c.results ?? [] where o.confidence > 0.12 { labels[o.identifier] = max(labels[o.identifier] ?? 0, o.confidence) }
        if let found = f.results, !found.isEmpty, let px = Pixels(pic) {
            let q = VNDetectFaceCaptureQualityRequest(); q.inputFaceObservations = found
            try? h.perform([q])
            for (n, o) in found.enumerated() where o.confidence > 0.5 && o.boundingBox.width * CGFloat(px.w) >= 36 {
                guard let x = aligned(o, px), var e = models.run(models.face, x) else { continue }
                var norm: Float = 0
                vDSP_svesq(e, 1, &norm, vDSP_Length(e.count)); norm = 1 / max(sqrt(norm), 1e-6)
                e = e.map { $0 * norm }
                let b = o.boundingBox
                faces.append(["box": [b.minX, 1 - b.maxY, b.width, b.height].map { Double($0) }, "frame": k,
                              "quality": q.results?[safe: n]?.faceCaptureQuality ?? 0.3, "print": e.withUnsafeBytes { Data($0) }.base64EncodedString()])
            }
        }
        if want.contains("nsfw"), let p = Pixels(pic, 224, 224), let y = models.run(models.nsfw, tensor(224) { c, x, y in Float(p.data[(y * 224 + x) * 4 + c]) }), y.count == 2 {
            nsfw = max(nsfw, y[1])
        }
    }
    var o: Dict = ["faces": faces, "labels": labels.mapValues { Double(($0 * 100).rounded() / 100) }]
    if want.contains("nsfw"), models.nsfw != nil { o["nsfw"] = Double(nsfw) }
    if !isVideo(path) { o["print"] = fingerprint(pics[0]) }
    return o
}

extension Array { subscript(safe i: Int) -> Element? { indices.contains(i) ? self[i] : nil } }

func thumb(_ path: String, _ size: Int, _ box: [Double]?) -> Dict {
    guard var i = frames(path, box == nil ? size : 1600, [0.5]).first else { return ["bad": true] }
    if let b = box, b.count == 4 {
        let w = Double(i.width), h = Double(i.height), side = max(b[2] * w, b[3] * h) * 1.5
        let r = CGRect(x: (b[0] + b[2] / 2) * w - side / 2, y: (b[1] + b[3] / 2) * h - side / 2, width: side, height: side).intersection(CGRect(x: 0, y: 0, width: w, height: h))
        if let c = i.cropping(to: r) { i = c }
    }
    let out = NSMutableData()
    guard let d = CGImageDestinationCreateWithData(out, UTType.jpeg.identifier as CFString, 1, nil) else { return ["bad": true] }
    CGImageDestinationAddImage(d, i, [kCGImageDestinationLossyCompressionQuality: 0.72, kCGImageDestinationImageMaxPixelSize: size] as CFDictionary)
    CGImageDestinationFinalize(d)
    return ["jpeg": (out as Data).base64EncodedString()]
}

// MARK: grouping faces

func dot(_ a: [Float], _ na: Int, _ b: [Float], _ nb: Int) -> [Float] {
    var o = [Float](repeating: 0, count: na * nb)
    if na > 0 && nb > 0 { cblas_sgemm(CblasRowMajor, CblasNoTrans, CblasTrans, Int32(na), Int32(nb), 512, 1, a, 512, b, 512, 0, &o, Int32(nb)) }
    return o
}

/// The first `known` prints are people who already have a name; they never merge with each other.
func cluster(_ path: String, _ known: Int, _ count: Int) -> [Int] {
    let raw = FileManager.default.contents(atPath: path)!
    let all: [Float] = raw.withUnsafeBytes { Array($0.bindMemory(to: Float.self)) }
    var cent = Array(all[0..<known * 512]), sums = cent.map { $0 * 8 }, k = known
    var who = [Int](repeating: -1, count: count)
    func face(_ i: Int) -> ArraySlice<Float> { all[(known + i) * 512..<(known + i + 1) * 512] }
    func refresh(_ c: Int) {
        var n: Float = 0
        for d in 0..<512 { n += sums[c * 512 + d] * sums[c * 512 + d] }
        n = 1 / max(sqrt(n), 1e-6)
        for d in 0..<512 { cent[c * 512 + d] = sums[c * 512 + d] * n }
    }
    for start in stride(from: 0, to: count, by: 256) {
        let n = min(256, count - start), before = k
        let s = dot(Array(all[(known + start) * 512..<(known + start + n) * 512]), n, cent, before)
        for i in 0..<n {
            var best = -1, top: Float = 0.42
            for c in 0..<before where s[i * before + c] > top { top = s[i * before + c]; best = c }
            let f = face(start + i)
            for c in before..<k {
                var v: Float = 0
                f.withUnsafeBufferPointer { a in cent.withUnsafeBufferPointer { b in vDSP_dotpr(a.baseAddress!, 1, b.baseAddress! + c * 512, 1, &v, 512) } }
                if v > top { top = v; best = c }
            }
            if best < 0 { best = k; k += 1; sums += f; cent += f } else {
                for (d, v) in f.enumerated() { sums[best * 512 + d] += v }
                if best >= before { refresh(best) }
            }
            who[start + i] = best
        }
        for c in Set(who[start..<start + n]) { refresh(c) }
    }
    // Join groups that turned out to be the same person, then settle every face on its closest group.
    var parent = Array(0..<k)
    func root(_ a: Int) -> Int { var a = a; while parent[a] != a { a = parent[a] }; return a }
    for start in stride(from: 0, to: k, by: 512) {
        let n = min(512, k - start), s = dot(Array(cent[start * 512..<(start + n) * 512]), n, cent, k)
        for i in 0..<n { for c in 0..<(start + i) where s[i * k + c] > 0.5 {
            let a = root(c), b = root(start + i)
            if a != b && !(a < known && b < known) { parent[max(a, b)] = min(a, b) }
        } }
    }
    for c in 0..<k where root(c) != c { let r = root(c); for d in 0..<512 { sums[r * 512 + d] += sums[c * 512 + d] } }
    for c in 0..<k { if root(c) == c { refresh(c) } else { for d in 0..<512 { cent[c * 512 + d] = 0 } } }
    for start in stride(from: 0, to: count, by: 512) {
        let n = min(512, count - start), s = dot(Array(all[(known + start) * 512..<(known + start + n) * 512]), n, cent, k)
        for i in 0..<n {
            var best = root(who[start + i]), top = s[i * k + best] + 0.02
            for c in 0..<k where s[i * k + c] > top { top = s[i * k + c]; best = c }
            who[start + i] = best
        }
    }
    return who
}

// MARK: main

let args = CommandLine.arguments
if args.count == 5, args[1] == "cluster" {
    print(String(data: try! JSONSerialization.data(withJSONObject: cluster(args[2], Int(args[3])!, Int(args[4])!)), encoding: .utf8)!)
} else if args.count == 3, args[1] == "serve" {
    let models = Models(args[2]), out = NSLock()
    let work = OperationQueue(), quick = OperationQueue()
    work.maxConcurrentOperationCount = max(2, ProcessInfo.processInfo.activeProcessorCount - 2)
    work.qualityOfService = .utility
    quick.maxConcurrentOperationCount = 4
    quick.qualityOfService = .userInitiated
    while let line = readLine() {
        guard let q = try? JSONSerialization.jsonObject(with: Data(line.utf8)) as? Dict, let id = q["id"], let what = q["do"] as? String, let path = q["path"] as? String else { continue }
        (what == "thumb" ? quick : work).addOperation {
            autoreleasepool {
                var o = what == "meta" ? meta(path) : what == "look" ? look(path, Set(q["want"] as? [String] ?? []), models) : thumb(path, q["size"] as? Int ?? 240, q["box"] as? [Double])
                o["id"] = id
                guard JSONSerialization.isValidJSONObject(o), var d = try? JSONSerialization.data(withJSONObject: o) else { return }
                d.append(10)
                out.lock(); FileHandle.standardOutput.write(d); out.unlock()
            }
        }
    }
    work.cancelAllOperations()
} else if args.count == 3, args[1] == "qr", let f = CIFilter(name: "CIQRCodeGenerator") {
    // One line of 0 and 1 per row, so the page can draw it itself.
    f.setValue(Data(args[2].utf8), forKey: "inputMessage")
    f.setValue("M", forKey: "inputCorrectionLevel")
    let image: CIImage = f.outputImage!, w: Int = Int(image.extent.width), h: Int = Int(image.extent.height)
    var px: [UInt8] = [UInt8](repeating: 0, count: w * h * 4)
    CIContext(options: [.workingColorSpace: NSNull()]).render(image, toBitmap: &px, rowBytes: w * 4, bounds: image.extent, format: .RGBA8, colorSpace: nil)
    for y in 0..<h { var line = ""; for x in 0..<w { line += px[(y * w + x) * 4] < 128 ? "1" : "0" }; print(line) }
} else {
    FileHandle.standardError.write(Data("attic-vision serve <models> | cluster <file> <known> <faces>\n".utf8)); exit(2)
}
