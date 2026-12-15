import Foundation
import ImageIO
import Vision

extension Worker {
    // Short-lived helper invoked only on a private, checksum-verified copy.
    static func visionOCR(_ path: String) -> Int32 {
        let url = URL(fileURLWithPath:path, isDirectory:false)
        let options = [kCGImageSourceShouldCache as String: false] as CFDictionary
        guard let source = CGImageSourceCreateWithURL(url as CFURL, options),
              let properties = CGImageSourceCopyPropertiesAtIndex(source,0,options) as? [String: Any],
              let width = (properties[kCGImagePropertyPixelWidth as String] as? NSNumber)?.intValue,
              let height = (properties[kCGImagePropertyPixelHeight as String] as? NSNumber)?.intValue,
              width > 0, height > 0 else {return 2}
        guard width <= 20000, height <= 20000, width <= 20_000_000 / height else {return 3}
        let request = VNRecognizeTextRequest()
        request.recognitionLevel = .accurate
        request.recognitionLanguages = ["zh-Hans","en-US"]
        request.usesLanguageCorrection = true
        do {
            try VNImageRequestHandler(url:url, options:[:]).perform([request])
            let lines = (request.results ?? []).compactMap { $0.topCandidates(1).first?.string }
            var count = 0
            for line in lines {
                count += line.unicodeScalars.count + 1
                if count > 200000 {return 3}
            }
            let output = lines.joined(separator:"\n")
            FileHandle.standardOutput.write(Data(output.utf8))
            return 0
        } catch {return 2}
    }
}

