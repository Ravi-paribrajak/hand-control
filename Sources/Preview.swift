import AppKit
import AVFoundation

/// Small floating camera bubble with a neon hand skeleton.
/// Mirrored like a selfie, no fps/debug text unless you turn on "Show Debug Info".
final class PreviewController {
    let panel: NSPanel
    private let size: NSSize
    private let previewLayer: AVCaptureVideoPreviewLayer
    private let bones = CAShapeLayer()
    private let otherBones = CAShapeLayer()
    private let dots = CAShapeLayer()
    private let debugLayer = CALayer()
    private let scale: CGFloat
    private var frameCount = 0

    init(session: AVCaptureSession) {
        let size = NSSize(width: 352, height: 198)
        self.size = size
        let screen = NSScreen.main ?? NSScreen.screens[0]
        scale = screen.backingScaleFactor
        let visible = screen.visibleFrame
        let frame = NSRect(x: visible.maxX - size.width - 18, y: visible.maxY - size.height - 18,
                           width: size.width, height: size.height)

        let panel = NSPanel(contentRect: frame, styleMask: [.borderless, .nonactivatingPanel], backing: .buffered, defer: false)
        panel.isOpaque = false
        panel.backgroundColor = .clear
        panel.hasShadow = true
        panel.level = .floating
        panel.isMovableByWindowBackground = true
        panel.hidesOnDeactivate = false
        panel.collectionBehavior = [.canJoinAllSpaces, .fullScreenAuxiliary]
        // Remember where you drag the bubble. If that spot is gone (display unplugged), go back to the corner.
        _ = panel.setFrameAutosaveName("HandControlCameraBubble")
        if !NSScreen.screens.contains(where: { $0.visibleFrame.intersects(panel.frame) }) {
            panel.setFrame(frame, display: false)
        }
        self.panel = panel

        let previewLayer = AVCaptureVideoPreviewLayer(session: session)
        self.previewLayer = previewLayer

        let radius: CGFloat = 20
        let root = CALayer()
        root.frame = CGRect(origin: .zero, size: size)
        root.cornerRadius = radius
        root.cornerCurve = .continuous
        root.masksToBounds = true
        root.backgroundColor = NSColor.black.cgColor

        // Our layers live inside the view's own layer. Using `root` as the window's content-view
        // layer let AppKit reset its corner mask, which left the bubble with square corners.
        let host = NSView(frame: NSRect(origin: .zero, size: size))
        host.wantsLayer = true
        host.layer?.backgroundColor = NSColor.clear.cgColor
        host.layer?.addSublayer(root)
        panel.contentView = host

        previewLayer.frame = root.bounds
        previewLayer.videoGravity = .resizeAspectFill
        // Round the video itself too: it is drawn by the camera service, so don't rely only on
        // the parent's mask.
        previewLayer.cornerRadius = radius
        previewLayer.cornerCurve = .continuous
        previewLayer.masksToBounds = true
        root.addSublayer(previewLayer)

        for layer in [otherBones, bones] {
            layer.frame = root.bounds
            layer.fillColor = NSColor.clear.cgColor
            layer.lineWidth = 3
            layer.lineCap = .round
            layer.lineJoin = .round
            layer.shadowRadius = 6
            layer.shadowOpacity = 1
            layer.shadowOffset = .zero
            root.addSublayer(layer)
        }
        otherBones.strokeColor = NSColor(white: 1, alpha: 0.55).cgColor
        otherBones.shadowColor = NSColor.white.cgColor

        dots.frame = root.bounds
        dots.shadowRadius = 6
        dots.shadowOpacity = 1
        dots.shadowOffset = .zero
        root.addSublayer(dots)

        debugLayer.contentsScale = scale
        debugLayer.isHidden = true
        root.addSublayer(debugLayer)

        // Thin glass edge, on top of everything so the video can't cover it.
        let edge = CALayer()
        edge.frame = root.bounds
        edge.cornerRadius = radius
        edge.cornerCurve = .continuous
        edge.borderWidth = 1.5
        edge.borderColor = NSColor(white: 1, alpha: 0.22).cgColor
        root.addSublayer(edge)

        refreshMirroring()
    }

    /// Selfie view. Call again after switching cameras (the new camera gets a new connection).
    func refreshMirroring() {
        guard let connection = previewLayer.connection, connection.isVideoMirroringSupported else { return }
        connection.automaticallyAdjustsVideoMirroring = false
        connection.isVideoMirrored = true
    }

    /// Where the video sits inside the bubble. .resizeAspectFill crops whatever doesn't fit,
    /// so a 4:3 webcam in this 16:9 bubble loses some top and bottom.
    private func videoRect(aspect: CGFloat) -> CGRect {
        let w = size.width, h = size.height
        var vw = w
        var vh = w / max(aspect, 0.01)
        if vh < h {
            vh = h
            vw = h * aspect
        }
        return CGRect(x: (w - vw) / 2, y: (h - vh) / 2, width: vw, height: vh)
    }

    func show(_ visible: Bool) {
        if visible {
            panel.orderFrontRegardless()
            panel.invalidateShadow()   // shadow follows the rounded bubble
        } else {
            panel.orderOut(nil)
        }
    }

    func update(hands: [Hand], primary: Int?, pose: Pose, debug: String?) {
        let main = CGMutablePath()
        let other = CGMutablePath()
        let tipDots = CGMutablePath()

        for (i, hand) in hands.enumerated() {
            let path = (i == primary) ? main : other
            let video = videoRect(aspect: hand.aspect)
            func place(_ p: CGPoint) -> CGPoint {
                CGPoint(x: video.minX + p.x * video.width, y: video.minY + (1 - p.y) * video.height)
            }
            for chain in Hand.bones {
                var started = false
                for joint in chain {
                    guard let p = hand.points[joint] else { started = false; continue }
                    let q = place(p)
                    if started { path.addLine(to: q) } else { path.move(to: q); started = true }
                }
            }
            for joint in Hand.tips {
                if let p = hand.points[joint] {
                    let q = place(p)
                    tipDots.addEllipse(in: CGRect(x: q.x - 4, y: q.y - 4, width: 8, height: 8))
                }
            }
        }

        let color = Render.color(for: pose).cgColor
        CATransaction.begin()
        CATransaction.setDisableActions(true)
        bones.path = main
        bones.strokeColor = color
        bones.shadowColor = color
        otherBones.path = other
        dots.path = tipDots
        dots.fillColor = color
        dots.shadowColor = color

        frameCount += 1
        if let text = debug {
            if frameCount % 10 == 0 || debugLayer.isHidden {
                let font = NSFont.monospacedSystemFont(ofSize: 11, weight: .medium)
                let (image, textSize) = Render.textImage(text, font: font, scale: scale)
                debugLayer.contents = image
                debugLayer.frame = CGRect(x: 12, y: 10, width: textSize.width, height: textSize.height)
            }
            debugLayer.isHidden = false
        } else {
            debugLayer.isHidden = true
        }
        CATransaction.commit()
    }
}
