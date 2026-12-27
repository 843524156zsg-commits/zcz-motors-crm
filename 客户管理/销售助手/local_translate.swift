// Only an already installed language pair may see the anonymous text on stdin.
// No download requests, language guessing, cloud fallback, logging or history.
import Foundation
import Translation

struct Input: Decodable {
    let languages: [String]
    let text: String?
    let reverse: Bool?
}

struct Result: Encodable {
    let status: String
    var engine = "Apple Translation"
    var text = ""
}

@available(macOS 26.4, *)
func translate(_ text: String?, language code: String, reverse: Bool) async -> Result {
    let source = Locale.Language(identifier: reverse ? code : "zh-Hans")
    let target = Locale.Language(identifier: reverse ? "zh-Hans" : code)
    var failure = "unsupported"
    for strategy in [TranslationSession.Strategy.highFidelity, .lowLatency] {
        let languages = LanguageAvailability(preferredStrategy: strategy)
        switch await languages.status(from: source, to: target) {
        case .unsupported:
            continue
        case .supported:
            if failure == "unsupported" { failure = "missing" }
            continue
        case .installed:
            break
        @unknown default:
            failure = "unavailable"
            continue
        }
        let session = TranslationSession(installedSource: source, target: target,
                                         preferredStrategy: strategy)
        failure = "unavailable"
        guard !session.canRequestDownloads, await session.isReady else { continue }
        let name = strategy == .highFidelity ? "Apple Translation · 高保真" : "Apple Translation · 低延迟"
        guard let text else { return Result(status: "ready", engine: name) }
        do {
            let response = try await session.translate(text)
            guard response.sourceLanguage.languageCode == source.languageCode,
                  response.targetLanguage.languageCode == target.languageCode,
                  response.sourceText == text else { continue }
            return Result(status: "ready", engine: name, text: response.targetText)
        } catch {
            // The other strategy is independently checked before any fallback.
            continue
        }
    }
    return Result(status: failure)
}

if #available(macOS 26.4, *),
   let input = try? JSONDecoder().decode(Input.self, from: FileHandle.standardInput.readDataToEndOfFile()) {
    var results = [String: Result]()
    for code in input.languages {
        results[code] = await translate(input.text, language: code, reverse: input.reverse == true)
    }
    if let data = try? JSONEncoder().encode(results) {
        FileHandle.standardOutput.write(data)
    }
}
