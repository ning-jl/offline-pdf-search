import Foundation
import Vision
import ImageIO

struct OCRResult: Codable {
    let path: String
    let text: String
    let confidence: Float
    let lineCount: Int
    let error: String?
}

func recognize(_ path: String) -> OCRResult {
    let url = URL(fileURLWithPath: path) as CFURL
    guard let source = CGImageSourceCreateWithURL(url, nil),
          let image = CGImageSourceCreateImageAtIndex(source, 0, nil) else {
        return OCRResult(path: path, text: "", confidence: 0, lineCount: 0, error: "Cannot read image")
    }

    let request = VNRecognizeTextRequest()
    request.recognitionLevel = .accurate
    request.usesLanguageCorrection = true
    request.recognitionLanguages = ["zh-Hans", "en-US"]
    request.minimumTextHeight = 0.006

    do {
        let handler = VNImageRequestHandler(cgImage: image, options: [:])
        try handler.perform([request])
        let observations = (request.results ?? []).sorted {
            let verticalGap = abs($0.boundingBox.midY - $1.boundingBox.midY)
            if verticalGap < 0.008 { return $0.boundingBox.minX < $1.boundingBox.minX }
            return $0.boundingBox.midY > $1.boundingBox.midY
        }
        let candidates = observations.compactMap { $0.topCandidates(1).first }
        let text = candidates.map(\.string).joined(separator: "\n")
        let confidence = candidates.isEmpty ? 0 : candidates.reduce(0) { $0 + $1.confidence } / Float(candidates.count)
        return OCRResult(path: path, text: text, confidence: confidence, lineCount: candidates.count, error: nil)
    } catch {
        return OCRResult(path: path, text: "", confidence: 0, lineCount: 0, error: error.localizedDescription)
    }
}

let paths = Array(CommandLine.arguments.dropFirst())
if paths.isEmpty {
    fputs("Usage: vision_ocr image1 [image2 ...]\n", stderr)
    exit(2)
}

var results = Array<OCRResult?>(repeating: nil, count: paths.count)
let lock = NSLock()
let queue = OperationQueue()
queue.maxConcurrentOperationCount = min(3, max(1, ProcessInfo.processInfo.activeProcessorCount / 2))

for (index, path) in paths.enumerated() {
    queue.addOperation {
        let result = autoreleasepool { recognize(path) }
        lock.lock()
        results[index] = result
        lock.unlock()
    }
}
queue.waitUntilAllOperationsAreFinished()

let encoder = JSONEncoder()
encoder.outputFormatting = [.withoutEscapingSlashes]
for result in results.compactMap({ $0 }) {
    if let data = try? encoder.encode(result), let line = String(data: data, encoding: .utf8) {
        print(line)
    }
}
