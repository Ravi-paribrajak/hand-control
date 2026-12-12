import AppKit
import QuartzCore

/// Full-screen, click-through layer on top of everything:
/// glowing cursor + trail, Dynamic-Island-style action labels, hold-to-stop ring, snap dust effect.
final class OverlayController {
    var trailEnabled = true
    var labelsEnabled = true

    private let window: NSWindow
    private let root = CALayer()
    private let trail = CAEmitterLayer()
    private let ring = CAShapeLayer()
    private let core = CAShapeLayer()
    private let holdRing = CAShapeLayer()
    private let dim = CALayer()
    private let dust = CAEmitterLayer()
    private let island = CAShapeLayer()
    private let islandText = CALayer()
    /// The camera notch: its size (zero on screens without one) and where its centre is.
    private var notch = CGSize.zero
    private var notchCenterX: CGFloat = 0
    private var size: CGSize
    private var scale: CGFloat
    private var screenObserver: NSObjectProtocol?

    private var target = CGPoint.zero
    private var shown = CGPoint.zero
    private var hasCursor = false
    private var cursorVisible = false
    private var currentPose: Pose = .none
    private var timer: Timer?
    private var hideWork: DispatchWorkItem?
    private var lastLabelText = ""
    private var lastLabelTime: CFTimeInterval = 0

    init() {
        let screen = NSScreen.screens.first ?? NSScreen.main!
        size = screen.frame.size
        scale = screen.backingScaleFactor
        notchCenterX = size.width / 2

        window = NSWindow(contentRect: screen.frame, styleMask: .borderless, backing: .buffered, defer: false)
        window.isOpaque = false
        window.backgroundColor = .clear
        window.hasShadow = false
        window.ignoresMouseEvents = true
        window.level = .screenSaver
        window.collectionBehavior = [.canJoinAllSpaces, .stationary, .fullScreenAuxiliary, .ignoresCycle]

        let view = NSView(frame: NSRect(origin: .zero, size: size))
        root.frame = CGRect(origin: .zero, size: size)
        view.layer = root
        view.wantsLayer = true
        window.contentView = view

        setupDim()
        setupTrail()
        setupCursor()
        measureNotch(screen)
        setupIsland()
        root.addSublayer(dust)

        window.orderFrontRegardless()
        let t = Timer(timeInterval: 1.0 / 60.0, repeats: true) { [weak self] _ in
            self?.tick()
        }
        // .common so the glow cursor keeps following your hand while a menu is open.
        RunLoop.main.add(t, forMode: .common)
        timer = t

        // Resolution changed, or a display was plugged in / unplugged: cover the main screen again.
        screenObserver = NotificationCenter.default.addObserver(
            forName: NSApplication.didChangeScreenParametersNotification, object: nil, queue: .main
        ) { [weak self] _ in
            self?.relayout()
        }
    }

    private func relayout() {
        guard let screen = NSScreen.screens.first else { return }
        size = screen.frame.size
        scale = screen.backingScaleFactor
        window.setFrame(screen.frame, display: false)
        CATransaction.begin()
        CATransaction.setDisableActions(true)
        root.frame = CGRect(origin: .zero, size: size)
        dim.frame = root.bounds
        trail.frame = root.bounds
        dust.frame = root.bounds
        measureNotch(screen)
        // Snap the label shut at the new notch; the next label grows from there.
        hideWork?.cancel()
        lastLabelText = ""
        island.removeAllAnimations()
        islandText.removeAllAnimations()
        island.path = collapsedIsland()
        island.opacity = 0
        islandText.opacity = 0
        islandText.contentsScale = scale
        CATransaction.commit()
    }

    private func measureNotch(_ screen: NSScreen) {
        let height = screen.safeAreaInsets.top
        if height > 0, let left = screen.auxiliaryTopLeftArea, let right = screen.auxiliaryTopRightArea {
            notch = CGSize(width: max(right.minX - left.maxX, 0), height: height)
            notchCenterX = (left.maxX + right.minX) / 2 - screen.frame.minX
        } else {
            notch = .zero
            notchCenterX = size.width / 2
        }
    }

    // MARK: Setup

    private func setupDim() {
        dim.frame = root.bounds
        dim.backgroundColor = NSColor.black.cgColor
        dim.opacity = 0
        root.addSublayer(dim)
    }

    private func setupTrail() {
        let cell = CAEmitterCell()
        cell.name = "spark"
        cell.contents = Render.glowDot()
        cell.birthRate = 260
        cell.lifetime = 0.45
        cell.scale = 0.28
        cell.scaleSpeed = -0.5
        cell.alphaSpeed = -2.1
        cell.velocity = 8
        cell.emissionRange = .pi * 2
        cell.color = Render.color(for: .point).cgColor
        trail.emitterCells = [cell]
        trail.emitterShape = .point
        trail.renderMode = .additive
        trail.frame = root.bounds
        trail.birthRate = 0
        root.addSublayer(trail)
    }

    private func setupCursor() {
        ring.path = CGPath(ellipseIn: CGRect(x: -17, y: -17, width: 34, height: 34), transform: nil)
        ring.fillColor = NSColor.clear.cgColor
        ring.lineWidth = 3
        ring.shadowRadius = 10
        ring.shadowOpacity = 1
        ring.shadowOffset = .zero
        ring.opacity = 0

        core.path = CGPath(ellipseIn: CGRect(x: -5, y: -5, width: 10, height: 10), transform: nil)
        core.shadowRadius = 8
        core.shadowOpacity = 1
        core.shadowOffset = .zero
        core.opacity = 0

        let arc = CGMutablePath()
        arc.addArc(center: .zero, radius: 40, startAngle: .pi / 2, endAngle: .pi / 2 - 2 * .pi, clockwise: true)
        holdRing.path = arc
        holdRing.fillColor = NSColor.clear.cgColor
        holdRing.lineWidth = 5
        holdRing.lineCap = .round
        holdRing.strokeColor = Render.color(for: .palm).cgColor
        holdRing.shadowColor = Render.color(for: .palm).cgColor
        holdRing.shadowRadius = 10
        holdRing.shadowOpacity = 1
        holdRing.shadowOffset = .zero
        holdRing.strokeEnd = 0
        holdRing.opacity = 0

        root.addSublayer(ring)
        root.addSublayer(core)
        root.addSublayer(holdRing)
        applyColors(.point)
    }

    private func setupIsland() {
        island.fillColor = NSColor.black.cgColor
        island.path = collapsedIsland()
        island.opacity = 0
        islandText.contentsScale = scale
        islandText.opacity = 0
        root.addSublayer(island)
        root.addSublayer(islandText)
    }

    // MARK: Cursor

    /// p is in global screen coordinates (origin top-left).
    func setCursor(_ p: CGPoint, pose: Pose) {
        target = p
        if !hasCursor { shown = p; hasCursor = true }
        if pose != currentPose {
            currentPose = pose
            applyColors(pose)
            CATransaction.begin()
            CATransaction.setAnimationDuration(0.12)
            let s: CGFloat = pose == .pinch ? 0.65 : (pose == .fist ? 0.8 : 1.0)
            ring.transform = CATransform3DMakeScale(s, s, 1)
            CATransaction.commit()
        }
        setCursorVisible(true)
    }

    func setCursorVisible(_ visible: Bool) {
        guard visible != cursorVisible else { return }
        cursorVisible = visible
        CATransaction.begin()
        CATransaction.setAnimationDuration(0.2)
        ring.opacity = visible ? 1 : 0
        core.opacity = visible ? 1 : 0
        CATransaction.commit()
        if !visible {
            trail.birthRate = 0
            hasCursor = false
        }
    }

    private func applyColors(_ pose: Pose) {
        let c = Render.color(for: pose).cgColor
        CATransaction.begin()
        CATransaction.setDisableActions(true)
        ring.strokeColor = c
        ring.shadowColor = c
        core.fillColor = c
        core.shadowColor = c
        trail.setValue(c, forKeyPath: "emitterCells.spark.color")
        CATransaction.commit()
    }

    /// Ripple when you click (quick pinch).
    func pulse() {
        let p = layerPoint(target)
        let ripple = CAShapeLayer()
        ripple.path = CGPath(ellipseIn: CGRect(x: -17, y: -17, width: 34, height: 34), transform: nil)
        ripple.fillColor = NSColor.clear.cgColor
        ripple.strokeColor = Render.color(for: .pinch).cgColor
        ripple.lineWidth = 2.5
        ripple.position = p
        ripple.opacity = 0
        root.addSublayer(ripple)

        let grow = CABasicAnimation(keyPath: "transform.scale")
        grow.fromValue = 0.6
        grow.toValue = 2.8
        let fade = CABasicAnimation(keyPath: "opacity")
        fade.fromValue = 1
        fade.toValue = 0
        let group = CAAnimationGroup()
        group.animations = [grow, fade]
        group.duration = 0.4
        group.timingFunction = CAMediaTimingFunction(name: .easeOut)
        ripple.add(group, forKey: "pulse")
        DispatchQueue.main.asyncAfter(deadline: .now() + 0.45) { ripple.removeFromSuperlayer() }
    }

    /// Progress ring for the "hold open palm to STOP" gesture. nil hides it.
    func setHold(_ progress: CGFloat?) {
        CATransaction.begin()
        CATransaction.setDisableActions(true)
        if let p = progress {
            holdRing.opacity = 1
            holdRing.strokeEnd = max(0, min(1, p))
        } else {
            holdRing.opacity = 0
            holdRing.strokeEnd = 0
        }
        CATransaction.commit()
    }

    private func layerPoint(_ p: CGPoint) -> CGPoint {
        CGPoint(x: p.x, y: size.height - p.y)
    }

    private func tick() {
        guard cursorVisible else { return }
        let previous = shown
        shown.x += (target.x - shown.x) * 0.5
        shown.y += (target.y - shown.y) * 0.5
        let p = layerPoint(shown)
        let moving = hypot(shown.x - previous.x, shown.y - previous.y) > 0.8
        CATransaction.begin()
        CATransaction.setDisableActions(true)
        ring.position = p
        core.position = p
        holdRing.position = p
        trail.emitterPosition = p
        trail.birthRate = (trailEnabled && cursorVisible && moving) ? 1 : 0
        CATransaction.commit()
    }

    // MARK: Labels (Dynamic Island: the notch grows down into a black label)

    /// Height of the label part under the notch.
    private static let islandBody: CGFloat = 46

    /// Black shape that grows out of the notch: as wide as the notch at the top (so the menu bar
    /// beside it stays visible), then a body `width` wide and `body` tall underneath, with rounded
    /// bottom corners and curved "shoulders" where it is wider than the notch. Always built from
    /// the same path elements, so Core Animation can morph smoothly between any two of them.
    /// On a screen without a notch it simply hangs from the top edge.
    private func islandPath(width: CGFloat, body: CGFloat) -> CGPath {
        let top = size.height
        let cx = notchCenterX
        let n = notch.height
        let a = notch.width / 2
        let b = max(width / 2, a)
        let bottom = top - n - body
        let r = min(22, body / 2, b)
        let t = n > 0 ? min(10, (b - a) / 2, body / 2) : 0
        let p = CGMutablePath()
        p.move(to: CGPoint(x: cx - a, y: top))
        p.addLine(to: CGPoint(x: cx + a, y: top))
        p.addLine(to: CGPoint(x: cx + a, y: top - n + t))
        p.addQuadCurve(to: CGPoint(x: cx + a + t, y: top - n), control: CGPoint(x: cx + a, y: top - n))
        p.addLine(to: CGPoint(x: cx + b - t, y: top - n))
        p.addQuadCurve(to: CGPoint(x: cx + b, y: top - n - t), control: CGPoint(x: cx + b, y: top - n))
        p.addLine(to: CGPoint(x: cx + b, y: bottom + r))
        p.addQuadCurve(to: CGPoint(x: cx + b - r, y: bottom), control: CGPoint(x: cx + b, y: bottom))
        p.addLine(to: CGPoint(x: cx - b + r, y: bottom))
        p.addQuadCurve(to: CGPoint(x: cx - b, y: bottom + r), control: CGPoint(x: cx - b, y: bottom))
        p.addLine(to: CGPoint(x: cx - b, y: top - n - t))
        p.addQuadCurve(to: CGPoint(x: cx - b + t, y: top - n), control: CGPoint(x: cx - b, y: top - n))
        p.addLine(to: CGPoint(x: cx - a - t, y: top - n))
        p.addQuadCurve(to: CGPoint(x: cx - a, y: top - n + t), control: CGPoint(x: cx - a, y: top - n))
        p.closeSubpath()
        return p
    }

    /// Exactly the notch (hidden behind it), or a thin line at the top edge without one.
    private func collapsedIsland() -> CGPath {
        islandPath(width: notch.width > 0 ? notch.width : 120, body: 0)
    }

    /// force: show even when "Show Action Labels" is off (instructions, warnings).
    func showLabel(_ text: String, duration: Double = 1.4, force: Bool = false) {
        guard labelsEnabled || force else { return }
        let now = CACurrentMediaTime()
        let repeated = text == lastLabelText && now - lastLabelTime < 1.2
        lastLabelText = text
        lastLabelTime = now
        scheduleHide(after: duration)
        if repeated { return }

        let font = NSFont.systemFont(ofSize: 21, weight: .semibold)
        let (image, textSize) = Render.textImage(text, font: font, scale: scale)
        let body = Self.islandBody
        let width = min(max(textSize.width + 56, notch.width), size.width - 40)
        let target = islandPath(width: width, body: body)
        let wasHidden = island.opacity == 0 || island.animation(forKey: "fade") != nil
        let from = island.presentation()?.path ?? island.path ?? collapsedIsland()

        CATransaction.begin()
        CATransaction.setDisableActions(true)
        island.removeAnimation(forKey: "fade")
        island.opacity = 1
        islandText.contents = image
        islandText.frame = CGRect(x: notchCenterX - textSize.width / 2,
                                  y: size.height - notch.height - body + (body - textSize.height) / 2 - 1,
                                  width: textSize.width, height: textSize.height)
        CATransaction.commit()

        let spring = CASpringAnimation(keyPath: "path")
        spring.fromValue = from
        spring.toValue = target
        spring.damping = 16
        spring.stiffness = 240
        spring.mass = 1
        spring.duration = spring.settlingDuration
        island.path = target
        island.add(spring, forKey: "shape")

        // Text fades in once the shape has opened up enough to hold it.
        let fadeIn = CABasicAnimation(keyPath: "opacity")
        fadeIn.fromValue = wasHidden ? 0 : (islandText.presentation()?.opacity ?? 0)
        fadeIn.toValue = 1
        fadeIn.duration = 0.18
        if wasHidden {
            fadeIn.beginTime = islandText.convertTime(CACurrentMediaTime(), from: nil) + 0.08
            fadeIn.fillMode = .backwards
        }
        islandText.opacity = 1
        islandText.add(fadeIn, forKey: "fade")
    }

    private func scheduleHide(after seconds: Double) {
        hideWork?.cancel()
        let work = DispatchWorkItem { [weak self] in self?.hideLabel() }
        hideWork = work
        DispatchQueue.main.asyncAfter(deadline: .now() + seconds, execute: work)
    }

    private func hideLabel() {
        lastLabelText = ""

        let textOut = CABasicAnimation(keyPath: "opacity")
        textOut.fromValue = islandText.presentation()?.opacity ?? 1
        textOut.toValue = 0
        textOut.duration = 0.12
        islandText.opacity = 0
        islandText.add(textOut, forKey: "fade")

        // Shrink back into the notch, then vanish (so screen recordings, which show the area
        // behind the notch, don't keep a black block at the top).
        let shrink = CABasicAnimation(keyPath: "path")
        shrink.fromValue = island.presentation()?.path ?? island.path
        shrink.toValue = collapsedIsland()
        shrink.duration = 0.3
        shrink.timingFunction = CAMediaTimingFunction(name: .easeIn)
        island.path = collapsedIsland()
        island.add(shrink, forKey: "shape")

        let fade = CABasicAnimation(keyPath: "opacity")
        fade.fromValue = 1
        fade.toValue = 0
        fade.beginTime = island.convertTime(CACurrentMediaTime(), from: nil) + 0.22
        fade.duration = 0.1
        fade.fillMode = .backwards
        island.opacity = 0
        island.add(fade, forKey: "fade")
    }

    // MARK: Snap — the screen turns to dust, then the Mac locks

    func snap(onPeak: @escaping () -> Void, onDone: @escaping () -> Void) {
        setCursorVisible(false)
        setHold(nil)

        let cell = CAEmitterCell()
        cell.contents = Render.glowDot(14)
        cell.birthRate = 5000
        cell.lifetime = 1.6
        cell.lifetimeRange = 0.6
        cell.velocity = 140
        cell.velocityRange = 90
        cell.emissionLongitude = .pi / 5
        cell.emissionRange = .pi / 6
        cell.xAcceleration = 60
        cell.yAcceleration = 40
        cell.scale = 0.35
        cell.scaleRange = 0.25
        cell.scaleSpeed = -0.15
        cell.alphaSpeed = -0.55
        cell.color = NSColor(calibratedRed: 0.62, green: 0.48, blue: 0.36, alpha: 1).cgColor
        cell.redRange = 0.15
        cell.greenRange = 0.1
        cell.blueRange = 0.08

        dust.frame = root.bounds
        dust.emitterShape = .rectangle
        dust.emitterMode = .surface
        dust.emitterSize = size
        dust.emitterPosition = CGPoint(x: size.width / 2, y: size.height / 2)
        dust.emitterCells = [cell]
        dust.beginTime = CACurrentMediaTime()
        dust.birthRate = 1

        let darken = CABasicAnimation(keyPath: "opacity")
        darken.fromValue = 0
        darken.toValue = 0.94
        darken.duration = 1.6
        darken.timingFunction = CAMediaTimingFunction(name: .easeIn)
        dim.opacity = 0.94
        dim.add(darken, forKey: "darken")

        DispatchQueue.main.asyncAfter(deadline: .now() + 1.1) { [weak self] in
            self?.dust.birthRate = 0
        }
        DispatchQueue.main.asyncAfter(deadline: .now() + 1.7) {
            onPeak()
        }
        DispatchQueue.main.asyncAfter(deadline: .now() + 2.9) { [weak self] in
            self?.fadeBack()
        }
        DispatchQueue.main.asyncAfter(deadline: .now() + 3.6) {
            onDone()
        }
    }

    private func fadeBack() {
        let lighten = CABasicAnimation(keyPath: "opacity")
        lighten.fromValue = 0.94
        lighten.toValue = 0
        lighten.duration = 0.6
        dim.opacity = 0
        dim.add(lighten, forKey: "lighten")
    }
}
