// Local receipt OCR using Apple's Vision framework. Outputs positioned fragments.
import Foundation
import Vision
import ImageIO

struct Fragment: Codable {
    let text: String
    let confidence: Float
    let x: Double
    let y: Double
    let width: Double
    let height: Double
}
func fail(_ message: String) -> Never {
    FileHandle.standardError.write(Data((message + "\n").utf8))
    exit(1)
}
if CommandLine.arguments.count != 2 { fail("Usage: receipt-ocr image-path") }
let url = URL(fileURLWithPath: CommandLine.arguments[1])
guard let source = CGImageSourceCreateWithURL(url as CFURL, nil),
      let image = CGImageSourceCreateImageAtIndex(source, 0, nil) else { fail("Cannot decode this image") }
if image.width > 12000 || image.height > 12000 || image.width * image.height > 40000000 {
    fail("Image is too large; resize to under 40 megapixels")
}
let properties = CGImageSourceCopyPropertiesAtIndex(source, 0, nil) as? [CFString: Any]
let orientationValue = (properties?[kCGImagePropertyOrientation] as? NSNumber)?.uint32Value ?? 1
let orientation = CGImagePropertyOrientation(rawValue: orientationValue) ?? .up
let request = VNRecognizeTextRequest()
request.recognitionLevel = .accurate
request.recognitionLanguages = ["en-US"]
request.usesLanguageCorrection = false
let handler = VNImageRequestHandler(cgImage: image, orientation: orientation, options: [:])
do {
    try handler.perform([request])
    let fragments = (request.results ?? []).compactMap { observation -> Fragment? in
        guard let candidate = observation.topCandidates(1).first else { return nil }
        let box = observation.boundingBox
        return Fragment(text: candidate.string, confidence: candidate.confidence,
                        x: box.minX, y: box.midY, width: box.width, height: box.height)
    }
    FileHandle.standardOutput.write(try JSONEncoder().encode(fragments))
} catch { fail("Vision OCR failed: \(error.localizedDescription)") }
