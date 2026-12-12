import AVFoundation
import Vision
import QuartzCore

struct HandFrame {
    let hands: [Hand]
    let time: CFTimeInterval
    let fps: Double
}

enum CameraStatus {
    case ready, denied, noCamera
}

/// Camera + Apple Vision hand pose (on-device, no Python, no MediaPipe).
final class HandTracker: NSObject, AVCaptureVideoDataOutputSampleBufferDelegate {
    let session = AVCaptureSession()
    /// Called on the main thread for every processed frame.
    var onFrame: ((HandFrame) -> Void)?
    /// Called on the main thread after the camera in use changes.
    var onCameraChanged: (() -> Void)?
    /// The camera in use (AVCaptureDevice.uniqueID). Main thread only.
    private(set) var currentCameraID: String?

    /// All session work (configure, start, stop) is serialized here.
    private let sessionQueue = DispatchQueue(label: "handcontrol.session")
    private let videoQueue = DispatchQueue(label: "handcontrol.video", qos: .userInteractive)
    private let request: VNDetectHumanHandPoseRequest = {
        let r = VNDetectHumanHandPoseRequest()
        r.maximumHandCount = 2
        return r
    }()
    private var lastTime: CFTimeInterval = 0          // videoQueue
    private var fps: Double = 0                       // videoQueue
    private var input: AVCaptureDeviceInput?          // sessionQueue
    private var configured = false                    // main thread
    private var observers: [NSObjectProtocol] = []

    /// Cameras that can be used for hand tracking (Desk View is left out on purpose).
    static func cameras() -> [AVCaptureDevice] {
        var types: [AVCaptureDevice.DeviceType] = [.builtInWideAngleCamera]
        if #available(macOS 14.0, *) {
            types += [.external, .continuityCamera]
        } else {
            types += [.externalUnknown]
        }
        return AVCaptureDevice.DiscoverySession(deviceTypes: types, mediaType: .video, position: .unspecified).devices
    }

    func start(_ completion: @escaping (CameraStatus) -> Void) {
        switch AVCaptureDevice.authorizationStatus(for: .video) {
        case .authorized:
            completion(configure() ? .ready : .noCamera)
        case .notDetermined:
            AVCaptureDevice.requestAccess(for: .video) { granted in
                DispatchQueue.main.async {
                    guard granted else { completion(.denied); return }
                    completion(self.configure() ? .ready : .noCamera)
                }
            }
        default:
            completion(.denied)
        }
    }

    /// Starts or pauses the camera (the green light goes off while paused).
    func setRunning(_ on: Bool) {
        guard configured else { return }
        sessionQueue.async {
            if on && !self.session.isRunning {
                self.videoQueue.async {
                    self.lastTime = 0
                    self.fps = 0
                }
                self.session.startRunning()
            }
            if !on && self.session.isRunning { self.session.stopRunning() }
        }
    }

    /// nil = automatic. Remembered across launches.
    func selectCamera(_ id: String?) {
        Settings.shared.cameraID = id
        reselect()
    }

    // MARK: Setup

    /// Returns false if there is no camera to use.
    private func configure() -> Bool {
        if !configured {
            configured = true
            let output = AVCaptureVideoDataOutput()
            output.alwaysDiscardsLateVideoFrames = true
            output.videoSettings = [kCVPixelBufferPixelFormatTypeKey as String: kCVPixelFormatType_32BGRA]
            output.setSampleBufferDelegate(self, queue: videoQueue)
            let device = pickDevice()
            var ok = false
            // Synchronous so the session has its camera before the preview bubble is built.
            sessionQueue.sync {
                self.session.beginConfiguration()
                if self.session.canAddOutput(output) {
                    self.session.addOutput(output)
                }
                self.session.commitConfiguration()
                ok = self.use(device)
            }
            currentCameraID = ok ? device?.uniqueID : nil
            watchDevices()
        }
        return currentCameraID != nil
    }

    private func pickDevice() -> AVCaptureDevice? {
        let all = Self.cameras()
        if let id = Settings.shared.cameraID, let chosen = all.first(where: { $0.uniqueID == id }) {
            return chosen
        }
        // Automatic: the Mac's own camera first, so an iPhone (Continuity Camera) on a tripod
        // behind you is never picked by accident.
        return all.first(where: { $0.deviceType == .builtInWideAngleCamera })
            ?? AVCaptureDevice.default(for: .video)
            ?? all.first
    }

    /// Swaps the session's camera. Runs on sessionQueue.
    private func use(_ device: AVCaptureDevice?) -> Bool {
        if let device, device.uniqueID == input?.device.uniqueID { return true }
        session.beginConfiguration()
        defer { session.commitConfiguration() }
        let old = input
        if let old { session.removeInput(old) }
        input = nil
        if let device, let newInput = try? AVCaptureDeviceInput(device: device), session.canAddInput(newInput) {
            session.addInput(newInput)
            input = newInput
        } else if let old, old.device.isConnected, session.canAddInput(old) {
            session.addInput(old)   // keep the old camera if the new one won't open
            input = old
        }
        if session.canSetSessionPreset(.hd1280x720) {
            session.sessionPreset = .hd1280x720
        } else if session.canSetSessionPreset(.high) {
            session.sessionPreset = .high
        }
        return input != nil && input?.device.uniqueID == device?.uniqueID
    }

    private func reselect() {
        guard configured else { return }
        let device = pickDevice()
        sessionQueue.async {
            _ = self.use(device)
            let id = self.input?.device.uniqueID
            DispatchQueue.main.async {
                self.currentCameraID = id
                self.onCameraChanged?()
            }
        }
    }

    /// Follow cameras being unplugged / plugged back in.
    private func watchDevices() {
        let center = NotificationCenter.default
        observers.append(center.addObserver(forName: .AVCaptureDeviceWasDisconnected, object: nil, queue: .main) { [weak self] note in
            guard let self, let device = note.object as? AVCaptureDevice, device.uniqueID == self.currentCameraID else { return }
            self.reselect()
        })
        observers.append(center.addObserver(forName: .AVCaptureDeviceWasConnected, object: nil, queue: .main) { [weak self] note in
            guard let self, let device = note.object as? AVCaptureDevice, device.hasMediaType(.video) else { return }
            if self.currentCameraID == nil || device.uniqueID == Settings.shared.cameraID {
                self.reselect()
            }
        })
    }

    // MARK: Frames

    func captureOutput(_ output: AVCaptureOutput, didOutput sampleBuffer: CMSampleBuffer, from connection: AVCaptureConnection) {
        guard let buffer = CMSampleBufferGetImageBuffer(sampleBuffer) else { return }
        let width = CGFloat(CVPixelBufferGetWidth(buffer))
        let height = CGFloat(max(CVPixelBufferGetHeight(buffer), 1))
        let aspect = width / height

        var hands: [Hand] = []
        let handler = VNImageRequestHandler(cvPixelBuffer: buffer, orientation: .up, options: [:])
        do {
            try handler.perform([request])
            for observation in request.results ?? [] {
                if let hand = Hand(observation: observation, aspect: aspect) {
                    hands.append(hand)
                }
            }
        } catch {
            // Skip this frame.
        }

        let now = CACurrentMediaTime()
        if lastTime > 0 {
            let instant = 1.0 / max(now - lastTime, 0.001)
            fps = fps == 0 ? instant : fps * 0.9 + instant * 0.1
        }
        lastTime = now

        let frame = HandFrame(hands: hands, time: now, fps: fps)
        DispatchQueue.main.async { [weak self] in
            self?.onFrame?(frame)
        }
    }
}
