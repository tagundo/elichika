func stockChooserOCR(_ arguments: [String]) throws {
    try require(arguments.count == 2, "Chooser OCR requires one authenticated image and its SHA256")
    let imageURL = URL(fileURLWithPath: arguments[0])
    let imageSize = try imageURL.resourceValues(forKeys: [.fileSizeKey, .isRegularFileKey, .isSymbolicLinkKey])
    try require(imageSize.isRegularFile == true && imageSize.isSymbolicLink == false &&
                (1...33554432).contains(imageSize.fileSize ?? 0), "Invalid chooser OCR image")
    let data = try Data(contentsOf: imageURL)
    let digest = SHA256.hash(data: data).map { String(format: "%02x", $0) }.joined()
    try require(data.count == imageSize.fileSize && digest == arguments[1], "Chooser OCR digest mismatch")
    guard let source = CGImageSourceCreateWithData(data as CFData, nil),
          let image = CGImageSourceCreateImageAtIndex(source, 0, nil) else {
        throw QAError.invalid("Invalid chooser OCR image data")
    }

    let languages = ["zh-Hant", "ko-KR"]
    let captions = ["繁體中文", "한국어"]
    let probe = VNRecognizeTextRequest()
    probe.recognitionLevel = .accurate
    let supported = Set((try? probe.supportedRecognitionLanguages()) ?? [])
    let available = languages.allSatisfy { supported.contains($0) }
    var confirmed = false
    if available {
        let requests = languages.map { language -> VNRecognizeTextRequest in
            let request = VNRecognizeTextRequest()
            request.recognitionLevel = .accurate
            request.usesLanguageCorrection = false
            request.automaticallyDetectsLanguage = false
            request.minimumTextHeight = 0.008
            request.recognitionLanguages = [language]
            return request
        }
        try VNImageRequestHandler(cgImage: image, options: [:]).perform(requests)
        confirmed = zip(requests, captions).allSatisfy { pair in
            let (request, caption) = pair
            return (request.results ?? []).contains { observation in
                guard let candidate = observation.topCandidates(1).first,
                      candidate.confidence >= 0.75 && candidate.confidence <= 1 else { return false }
                let bounds = observation.boundingBox
                return normalized(candidate.string) == caption &&
                    bounds.width > 0 && bounds.height > 0 &&
                    bounds.minX >= 0 && bounds.minY >= 0 && bounds.maxX <= 1 && bounds.maxY <= 1
            }
        }
    }
    let receipt = ["languages_supported": available, "other_options_observed": confirmed]
    FileHandle.standardOutput.write(try JSONSerialization.data(withJSONObject: receipt))
}
