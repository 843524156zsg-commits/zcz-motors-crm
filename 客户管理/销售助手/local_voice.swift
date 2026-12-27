// Local-only Mandarin dictation for the simulated sales desk. stdin is raw
// 16 kHz, mono, little-endian signed Int16. No files, microphone or downloads.
import Foundation
import AVFoundation
import Speech

struct Transcript: Encodable {
    var text = ""
    var unclear = false
    var alternatives = false
    var error = ""
    // These short-lived segments are for conflict checks in the local helper.
    // The desk receives the original DictationTranscriber text and hints only.
    var segments = [[String]]()
    var comparison = [[String]]()
}
enum Failure: Error { case resource, format, incomplete }

func significant(_ text: String) -> String {
    String(text.filter { $0.isLetter || $0.isNumber })
}

@available(macOS 26.0, *)
func recognize(_ audio: Data) async throws -> Transcript {
    guard audio.count.isMultiple(of: 2), (6400...1920000).contains(audio.count) else {
        throw Failure.format
    }
    let mandarin = Locale(identifier: "zh-CN")
    guard let locale = await DictationTranscriber.supportedLocale(equivalentTo: mandarin),
          await DictationTranscriber.installedLocales.contains(locale) else {
        throw Failure.resource
    }
    var preset = DictationTranscriber.Preset.progressiveLongDictation
    preset.attributeOptions.insert(.transcriptionConfidence)
    preset.reportingOptions.insert(.alternativeTranscriptions)
    let dictation = DictationTranscriber(locale: locale, preset: preset)
    guard let format = await dictation.availableCompatibleAudioFormats.first(where: {
        $0.sampleRate == 16000 && $0.channelCount == 1 && $0.commonFormat == .pcmFormatInt16
    }) else { throw Failure.format }

    let analyzer = SpeechAnalyzer(modules: [dictation])
    let context = AnalysisContext()
    // Bias with generic vocabulary only. Never supply a customer, an amount,
    // a sentence of expected output, or a post-processing substitution.
    context.contextualStrings[.general] = [
        "看车", "看车吗", "可以看车", "试车", "验车", "提车", "车况", "里程",
        "车源", "二手车", "新车", "卡车", "实拍", "报价", "运费", "口岸", "交车"
    ]
    try await analyzer.setContext(context)
    try await analyzer.prepareToAnalyze(in: format)
    let result = Task {
        var output = Transcript()
        var partial = false
        for try await event in dictation.results {
            partial = !event.isFinal
            guard event.isFinal else { continue }
            let text = String(event.text.characters)
            output.text += text
            output.segments.append(segment(text, event.alternatives))
            for run in event.text.runs {
                if let value = run.transcriptionConfidence, value < 0.65 {
                    output.unclear = true
                }
            }
            if event.alternatives.contains(where: {
                significant(String($0.characters)) != significant(text)
            }) {
                output.alternatives = true
            }
        }
        output.text = output.text.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !partial, !significant(output.text).isEmpty, output.text.utf16.count <= 2400 else {
            throw Failure.incomplete
        }
        return output
    }
    do {
        try await analyze(audio, analyzer, format)
        var primary = try await result.value
        // Separate recognizer only when its language files are already installed.
        // Never substitute its words, including on a partial or failed first pass.
        primary.comparison = (try? await compare(audio, mandarin)) ?? []
        return primary
    } catch {
        result.cancel()
        throw error
    }
}

func segment(_ text: String, _ choices: [AttributedString]) -> [String] {
    [text] + choices.prefix(8).map { String($0.characters) }.filter { $0 != text }
}

@available(macOS 26.0, *)
func compare(_ audio: Data, _ mandarin: Locale) async throws -> [[String]] {
    guard let locale = await SpeechTranscriber.supportedLocale(equivalentTo: mandarin),
          await SpeechTranscriber.installedLocales.contains(locale) else { return [] }
    let module = SpeechTranscriber(locale: locale, preset: .transcriptionWithAlternatives)
    guard let format = await module.availableCompatibleAudioFormats.first(where: {
        $0.sampleRate == 16000 && $0.channelCount == 1 && $0.commonFormat == .pcmFormatInt16
    }) else { return [] }
    let analyzer = SpeechAnalyzer(modules: [module])
    try await analyzer.prepareToAnalyze(in: format)
    let result = Task {
        var segments = [[String]]()
        var partial = false
        for try await event in module.results {
            partial = !event.isFinal
            if event.isFinal {
                segments.append(segment(String(event.text.characters), event.alternatives))
            }
        }
        return partial ? [] : segments
    }
    do {
        try await analyze(audio, analyzer, format)
        return try await result.value
    } catch {
        result.cancel()
        throw error
    }
}

@available(macOS 26.0, *)
func analyze(_ audio: Data, _ analyzer: SpeechAnalyzer, _ format: AVAudioFormat) async throws {
    // The full input is bounded to 60 seconds before allocation. Do not reuse a
    // live microphone queue here. Bursting a file into one can drop its tail.
    let (stream, feed) = AsyncStream.makeStream(of: AnalyzerInput.self)
    do {
        try await analyzer.start(inputSequence: stream)
        for offset in stride(from: 0, to: audio.count, by: 8192) {
            let count = min(8192, audio.count - offset)
            let frames = AVAudioFrameCount(count / 2)
            guard let pcm = AVAudioPCMBuffer(pcmFormat: format, frameCapacity: frames),
                  let samples = pcm.int16ChannelData?[0] else { throw Failure.format }
            pcm.frameLength = frames
            let target = UnsafeMutableRawBufferPointer(start: samples, count: count)
            guard audio.copyBytes(to: target, from: offset..<(offset+count)) == count,
                  case .enqueued = feed.yield(AnalyzerInput(buffer: pcm)) else {
                throw Failure.incomplete
            }
        }
        feed.finish()
        try await analyzer.finalizeAndFinishThroughEndOfInput()
    } catch {
        feed.finish()
        await analyzer.cancelAndFinishNow()
        throw error
    }
}

var response = Transcript()
do {
    if #available(macOS 26.0, *) {
        response = try await recognize(FileHandle.standardInput.readDataToEndOfFile())
    } else { throw Failure.resource }
} catch Failure.resource {
    response.error = "resource"
} catch {
    response.error = "incomplete"
}
print(String(decoding: try JSONEncoder().encode(response), as: UTF8.self))
