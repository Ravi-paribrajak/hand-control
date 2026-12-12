import AppKit

/// Sound effect for each gesture. Drop your own file into the Sounds folder with the same
/// name (e.g. Sounds/whoosh.wav) and rebuild to replace the built-in macOS sound.
enum SFX: String {
    case grab, click, whoosh, next, previous, scroll, zoom, stop, snap, done

    var systemSound: String {
        switch self {
        case .grab: return "Tink"
        case .click: return "Pop"
        case .whoosh: return "Blow"
        case .next, .previous: return "Morse"
        case .scroll: return "Purr"
        case .zoom: return "Pop"
        case .stop: return "Funk"
        case .snap: return "Submarine"
        case .done: return "Glass"
        }
    }
}

final class SoundFX {
    static let shared = SoundFX()
    private var cache: [SFX: NSSound] = [:]

    func play(_ s: SFX) {
        guard Settings.shared.sounds else { return }
        guard let sound = load(s) else { return }
        if sound.isPlaying { sound.stop() }
        sound.play()
    }

    private func load(_ s: SFX) -> NSSound? {
        if let cached = cache[s] { return cached }
        var sound: NSSound?
        for ext in ["wav", "mp3", "aiff", "m4a", "caf"] {
            if let url = Bundle.main.url(forResource: s.rawValue, withExtension: ext) {
                sound = NSSound(contentsOf: url, byReference: true)
                break
            }
        }
        if sound == nil {
            sound = NSSound(named: s.systemSound)
        }
        cache[s] = sound
        return sound
    }
}
