import AVFoundation
import QuartzCore

/// Listens for the sharp "click" of a finger snap, so the snap gesture only fires when it's real.
final class SnapListener {
    private let engine = AVAudioEngine()
    /// True while the mic is actually being listened to.
    private(set) var isRunning = false
    private var wanted = false
    private var tapInstalled = false
    private var configObserver: NSObjectProtocol?
    private var noiseFloor: Float = 0.02          // audio thread only
    private let lock = NSLock()
    private var lastClickTime: CFTimeInterval = 0

    var lastClick: CFTimeInterval {
        lock.lock()
        defer { lock.unlock() }
        return lastClickTime
    }

    func start() {
        wanted = true
        switch AVCaptureDevice.authorizationStatus(for: .audio) {
        case .authorized:
            begin()
        case .notDetermined:
            AVCaptureDevice.requestAccess(for: .audio) { granted in
                if granted { DispatchQueue.main.async { self.begin() } }
            }
        default:
            break
        }
    }

    func stop() {
        wanted = false
        if let o = configObserver {
            NotificationCenter.default.removeObserver(o)
            configObserver = nil
        }
        tearDown()
    }

    private func begin() {
        guard wanted, !isRunning else { return }
        if configObserver == nil {
            // Plugging in AirPods / a USB mic stops the engine. Start it again on the new device.
            configObserver = NotificationCenter.default.addObserver(
                forName: .AVAudioEngineConfigurationChange, object: engine, queue: .main
            ) { [weak self] _ in
                self?.restart()
            }
        }
        isRunning = startEngine()
    }

    private func restart() {
        guard wanted else { return }
        tearDown()
        isRunning = startEngine()
    }

    private func startEngine() -> Bool {
        let input = engine.inputNode
        let format = input.outputFormat(forBus: 0)
        guard format.sampleRate > 0, format.channelCount > 0 else { return false }
        input.installTap(onBus: 0, bufferSize: 512, format: format) { [weak self] buffer, _ in
            self?.analyze(buffer)
        }
        tapInstalled = true
        do {
            try engine.start()
            return true
        } catch {
            input.removeTap(onBus: 0)
            tapInstalled = false
            return false
        }
    }

    private func tearDown() {
        if tapInstalled {
            engine.inputNode.removeTap(onBus: 0)
            tapInstalled = false
        }
        engine.stop()
        isRunning = false
    }

    private func analyze(_ buffer: AVAudioPCMBuffer) {
        guard let data = buffer.floatChannelData?[0] else { return }
        let n = Int(buffer.frameLength)
        var peak: Float = 0
        for i in 0..<n {
            peak = max(peak, abs(data[i]))
        }
        if peak > max(0.12, noiseFloor * 6) {
            lock.lock()
            lastClickTime = CACurrentMediaTime()
            lock.unlock()
        }
        noiseFloor = noiseFloor * 0.97 + min(peak, 0.2) * 0.03
    }
}
