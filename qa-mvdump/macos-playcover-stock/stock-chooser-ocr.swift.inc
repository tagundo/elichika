func stockChooserOCR(_ arguments: [String]) throws {
    let tokenDetail = arguments.count == 3 && arguments[2] == "--token-detail"
    try require(arguments.count == 2 || tokenDetail, "Chooser OCR requires one authenticated image and its SHA256")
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
    var status = "query_failed"
    var boxes: [[Double]] = []
    var tokenMatches: [String] = []
    if let supported = try? probe.supportedRecognitionLanguages() {
        status = "unsupported"
        if languages.allSatisfy({ supported.contains($0) }) {
            status = "recognition_failed"
            let requests = languages.map { language -> VNRecognizeTextRequest in
                let request = VNRecognizeTextRequest()
                request.recognitionLevel = .accurate
                request.usesLanguageCorrection = false
                request.automaticallyDetectsLanguage = false
                request.minimumTextHeight = 0.008
                request.recognitionLanguages = [language]
                return request
            }
            let handler = VNImageRequestHandler(cgImage: image, options: [:])
            do {
                try handler.perform(requests)
                status = "complete"
                for (request, caption) in zip(requests, captions) {
                    let matches = (request.results ?? []).filter { observation in
                        guard let c = observation.topCandidates(1).first,
                              (0.75...1).contains(c.confidence) else { return false }
                        let rect = observation.boundingBox
                        return normalized(c.string) == caption && rect.width > 0 && rect.height > 0 &&
                            rect.minX >= 0 && rect.minY >= 0 && rect.maxX <= 1 && rect.maxY <= 1
                    }
                    if tokenDetail {
                        tokenMatches.append(matches.isEmpty ? "absent" : matches.count == 1 ? "unique" : "multiple")
                    }
                    guard matches.count == 1, let hit = matches.first else {
                        if tokenDetail { continue }
                        boxes = []
                        break
                    }
                    let rect = hit.boundingBox
                    boxes.append([Double(rect.minX), Double(rect.minY), Double(rect.width), Double(rect.height)])
                }
            } catch {
                // Preserve the fixed recognition_failed status without any error text.
            }
        }
    }
    if boxes.count != 2 { boxes = [] }
    var receipt: [String: Any] = ["status": status, "option_boxes": boxes]
    if tokenDetail && status == "complete" {
        receipt["token_matches"] = tokenMatches
    }
    FileHandle.standardOutput.write(try JSONSerialization.data(withJSONObject: receipt))
}
