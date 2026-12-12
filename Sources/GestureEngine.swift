import AppKit
import ApplicationServices

/// Turns hand poses into actions.
///
///  ☝️ Point (index up)          → move the cursor
///  🤏 Pinch                     → click · pinch twice = double-click · hold = drag
///  🚀 Drag a window + let go fast → the window gets thrown and bounces off the edges
///  ✌️ Two fingers up, move       → scroll (reels, pages)
///  🖐 Open palm, swipe →/←      → next / previous track (Spotify, Music, YouTube)
///  ✋ Open palm, hold still       → STOP: closes the browser tab (doomscroll killer)
///  🤏🤏 Pinch with both hands     → pull apart to zoom in, push together to zoom out
///  🫰 Snap                       → screen turns to dust, Mac locks
///  ✊ Fist                       → freeze the cursor
final class GestureEngine {
    let input = InputController()
    let thrower = WindowThrower()
    let overlay: OverlayController
    var snapListener: SnapListener?

    private let settings = Settings.shared
    private let sfx = SoundFX.shared

    private(set) var pose: Pose = .none
    private(set) var primaryIndex: Int?
    private var candidate: Pose = .none
    private var candidateCount = 0
    private var primaryWrist: CGPoint?
    private var missingFrames = 0

    private let fx = OneEuroFilter(minCutoff: 1.0, beta: 0.015)
    private let fy = OneEuroFilter(minCutoff: 1.0, beta: 0.015)
    private(set) var cursor: CGPoint = .zero
    private var cursorReady = false

    // Pinch / drag / throw
    private var pinching = false
    /// The mouse stays where you pinched until you clearly move, so clicks land exactly.
    private var dragUnlocked = false
    /// After a two-hand zoom or a calibration pinch, a still-closed pinch is ignored until the hand
    /// opens, so letting go doesn't click wherever the cursor happens to be.
    private var pinchLatch = false
    private var pinchStartPoint = CGPoint.zero
    private var pinchStartTime: Double = 0
    private var pinchWindow: AXUIElement?
    private var pinchWindowStart: CGPoint?
    private var maxDragDistance: CGFloat = 0
    private var announcedDrag = false
    private var dragSamples: [(p: CGPoint, t: Double)] = []

    // Scroll
    private var scrollLastY: CGFloat?

    // Open palm
    private var palmSamples: [(p: CGPoint, t: Double)] = []
    private var holdStart: Double?
    private var lastSwipe: Double = 0
    private var lastStop: Double = 0

    // Zoom
    private var zooming = false
    private var zoomBase: CGFloat?

    // Snap
    private var snapArmedAt: Double?
    private var pendingSnap: Double?
    private var lastSnap: Double = 0
    private var snapping = false

    // Calibration
    private var calibrationStep = 0
    private var calibrationStarted: Double = 0
    private var calibrationTopLeft: CGPoint?
    private var calibrationLatch = false

    var isCalibrating: Bool { calibrationStep > 0 }

    init(overlay: OverlayController) {
        self.overlay = overlay
    }

    // MARK: Frame

    func process(_ frame: HandFrame) {
        let t = frame.time
        guard settings.enabled, !snapping else { return }

        if let pending = pendingSnap {
            if let listener = snapListener, listener.lastClick > pending - 0.45 {
                pendingSnap = nil
                fireSnap()
                return
            }
            if t - pending > 0.45 { pendingSnap = nil }
        }

        if calibrationStep > 0, t - calibrationStarted > Tune.calibrationTimeout {
            cancelCalibration()
        }

        let hands = frame.hands
        if hands.isEmpty {
            missingFrames += 1
            primaryIndex = nil
            if missingFrames == 9 {
                releaseAll()
                overlay.setCursorVisible(false)
                cursorReady = false
                fx.reset()
                fy.reset()
            }
            return
        }
        missingFrames = 0

        if pinchLatch, hands.allSatisfy({ $0.pinchRatio > Tune.pinchOff }) {
            pinchLatch = false
        }
        if !cursorReady {
            // Start from wherever the mouse is now, so the glow ring never flashes in a corner.
            cursor = CGEvent(source: nil)?.location ?? cursor
            cursorReady = true
        }

        if calibrationStep == 0, handleZoom(hands) {
            primaryIndex = nil
            return
        }

        let index = pickPrimary(hands)
        primaryIndex = index
        let hand = hands[index]
        primaryWrist = hand.points[.wrist]

        if calibrationStep > 0 {
            calibrate(hand)
            return
        }

        if detectSnap(hand, t: t) { return }

        // Pose with a 2-frame debounce (pinch already has hysteresis, so it switches instantly).
        let raw = classify(hand)
        var next = pose
        if raw == .pinch || pose == .pinch || raw == pose {
            next = raw
            candidate = raw
            candidateCount = 0
        } else if raw == candidate {
            candidateCount += 1
            if candidateCount >= 2 { next = raw }
        } else {
            candidate = raw
            candidateCount = 1
        }

        if next == .point || next == .pinch {
            let target = map(hand.anchor)
            cursor = CGPoint(x: fx.filter(target.x, t: t), y: fy.filter(target.y, t: t))
        }
        if next != pose {
            poseChanged(from: pose, to: next, t: t)
            pose = next
        }
        if pose == .pinch { updateDrag(t: t) }
        let pointer = pointerPosition
        if pose == .point || pose == .pinch {
            input.move(to: pointer)
        }
        overlay.setCursor(pointer, pose: pose)

        switch pose {
        case .scroll: updateScroll(hand)
        case .palm: updatePalm(hand, t: t)
        default: break
        }
    }

    /// Where the real mouse goes. During a pinch it stays put until you clearly start dragging,
    /// so a quick pinch clicks exactly where you aimed instead of making a tiny accidental drag.
    private var pointerPosition: CGPoint {
        pinching && !dragUnlocked ? pinchStartPoint : cursor
    }

    private func classify(_ h: Hand) -> Pose {
        let pinchNow = pinching ? h.pinchRatio < Tune.pinchOff : h.pinchRatio < Tune.pinchOn
        if pinchNow && !pinchLatch { return .pinch }
        let up = h.fingersUp
        if up == 0 { return .fist }
        if up == 4 { return .palm }
        if h.indexUp && h.middleUp && !h.ringUp && !h.littleUp { return .scroll }
        return .point
    }

    private func poseChanged(from old: Pose, to new: Pose, t: Double) {
        if old == .pinch { endPinch(t: t) }
        if old == .scroll { scrollLastY = nil }
        if old == .palm {
            palmSamples.removeAll()
            holdStart = nil
            overlay.setHold(nil)
        }
        switch new {
        case .pinch:
            beginPinch(t: t)
        case .scroll:
            overlay.showLabel("✌️  Scroll")
            sfx.play(.scroll)
        default:
            break
        }
    }

    private func pickPrimary(_ hands: [Hand]) -> Int {
        if hands.count == 1 { return 0 }
        func wristX(_ h: Hand) -> CGFloat { h.points[.wrist]?.x ?? 0 }
        if let previous = primaryWrist {
            func distance(_ h: Hand) -> CGFloat {
                guard let w = h.points[.wrist] else { return .greatestFiniteMagnitude }
                return hypot(w.x - previous.x, w.y - previous.y)
            }
            return hands.indices.min { distance(hands[$0]) < distance(hands[$1]) } ?? 0
        }
        // First time: the hand on the right side of the selfie view (usually your right hand).
        return hands.indices.max { wristX(hands[$0]) < wristX(hands[$1]) } ?? 0
    }

    /// Camera point (mirrored, 0…1, top-left) → screen point (global, top-left).
    private func map(_ p: CGPoint) -> CGPoint {
        let r = settings.reach.region
        let u = min(max((p.x - r.minX) / max(r.width, 0.01), 0), 1)
        let v = min(max((p.y - r.minY) / max(r.height, 0.01), 0), 1)
        let b = InputController.screenBounds
        return CGPoint(x: b.minX + u * (b.width - 1), y: b.minY + v * (b.height - 1))
    }

    // MARK: Pinch → click / drag / throw

    private func beginPinch(t: Double) {
        pinching = true
        pinchStartPoint = cursor
        pinchStartTime = t
        dragUnlocked = false
        maxDragDistance = 0
        announcedDrag = false
        dragSamples = [(cursor, t)]
        thrower.stop()
        pinchWindow = thrower.window(at: cursor)
        pinchWindowStart = pinchWindow.flatMap { thrower.position(of: $0) }
        input.mouseDown(at: cursor)
        sfx.play(.grab)
    }

    private func updateDrag(t: Double) {
        guard pinching else { return }
        dragSamples.append((cursor, t))
        dragSamples.removeAll { t - $0.t > 0.12 }
        let moved = hypot(cursor.x - pinchStartPoint.x, cursor.y - pinchStartPoint.y)
        maxDragDistance = max(maxDragDistance, moved)
        if maxDragDistance >= Tune.clickMaxMove { dragUnlocked = true }
        if maxDragDistance > 60 && !announcedDrag {
            announcedDrag = true
            overlay.showLabel("🤏  Drag")
        }
    }

    private func releaseMouse() {
        guard pinching else { return }
        let at = pointerPosition
        pinching = false
        input.mouseUp(at: at)
    }

    private func endPinch(t: Double) {
        guard pinching else { return }
        releaseMouse()

        let duration = t - pinchStartTime
        if maxDragDistance < Tune.clickMaxMove && duration < Tune.clickMaxTime {
            overlay.pulse()
            sfx.play(.click)
            return
        }

        // Did this drag actually move a window? Then a fast release throws it.
        guard let window = pinchWindow, let start = pinchWindowStart,
              let now = thrower.position(of: window),
              hypot(now.x - start.x, now.y - start.y) > 20,
              let first = dragSamples.first, let last = dragSamples.last,
              last.t - first.t > 0.02
        else { return }

        let dt = CGFloat(last.t - first.t)
        let velocity = CGVector(dx: (last.p.x - first.p.x) / dt, dy: (last.p.y - first.p.y) / dt)
        if hypot(velocity.dx, velocity.dy) > Tune.throwMinSpeed {
            thrower.fling(window, velocity: velocity)
            overlay.showLabel("🚀  Thrown")
            sfx.play(.whoosh)
        }
    }

    // MARK: Two fingers → scroll

    private func updateScroll(_ h: Hand) {
        let y = h.anchor.y
        defer { scrollLastY = y }
        guard let last = scrollLastY else { return }
        var dy = (y - last) * Tune.scrollGain
        if abs(dy) < 1.5 { return }
        if settings.invertScroll { dy = -dy }
        input.scroll(pixels: dy)
    }

    // MARK: Open palm → swipe for tracks, hold to STOP

    private func updatePalm(_ h: Hand, t: Double) {
        let c = h.palmCenter
        palmSamples.append((c, t))
        palmSamples.removeAll { t - $0.t > Tune.swipeWindow }
        guard let first = palmSamples.first else { return }
        let dx = c.x - first.p.x
        let dy = c.y - first.p.y

        if abs(dx) > Tune.swipeMinDistance && abs(dx) > abs(dy) * 1.8 && t - lastSwipe > 0.8 {
            lastSwipe = t
            holdStart = nil
            overlay.setHold(nil)
            palmSamples.removeAll()
            if dx > 0 {
                input.media(.next)
                overlay.showLabel("⏭  Next track")
                sfx.play(.next)
            } else {
                input.media(.previous)
                overlay.showLabel("⏮  Previous track")
                sfx.play(.previous)
            }
            return
        }

        guard settings.palmStop else { return }
        let still = hypot(dx * h.aspect, dy) < 0.035
        if !still || t - lastSwipe < 0.6 || t - lastStop < 2 {
            holdStart = nil
            overlay.setHold(nil)
            return
        }
        let started = holdStart ?? t
        holdStart = started
        let progress = CGFloat((t - started) / Tune.holdTime)
        overlay.setHold(progress)
        if progress >= 1 {
            lastStop = t
            holdStart = nil
            overlay.setHold(nil)
            performStop()
        }
    }

    private func performStop() {
        sfx.play(.stop)
        if InputController.frontmostIsBrowser {
            input.closeTab()
            overlay.showLabel("✋  Stop doomscrolling — tab closed")
        } else if let app = NSWorkspace.shared.frontmostApplication {
            _ = app.hide()
            overlay.showLabel("✋  Stop — \(app.localizedName ?? "app") hidden")
        }
    }

    // MARK: Two hands pinched → zoom

    private func handleZoom(_ hands: [Hand]) -> Bool {
        // Both hands must clearly pinch to start zooming (so a relaxed second hand can't hijack a
        // one-hand drag), then may relax a little without dropping out.
        let threshold = zooming ? Tune.pinchOff : Tune.pinchOn
        let pinched = hands.filter { $0.pinchRatio < threshold }
        guard pinched.count >= 2 else {
            if zooming {
                zooming = false
                zoomBase = nil
                pinchLatch = true   // the hand that's still pinched must open before it can click
            }
            return false
        }
        let a = pinched[0].indexTip
        let b = pinched[1].indexTip
        let distance = hypot((a.x - b.x) * pinched[0].aspect, a.y - b.y)

        guard zooming, let base = zoomBase else {
            releaseAll()   // let go of any drag, scroll or palm hold
            zooming = true
            zoomBase = distance
            overlay.showLabel("🔍  Zoom")
            sfx.play(.zoom)
            return true
        }
        if distance > base * Tune.zoomStep {
            input.zoom(in: true)
            zoomBase = distance
            overlay.showLabel("🔍  Zoom in")
        } else if distance < base / Tune.zoomStep {
            input.zoom(in: false)
            zoomBase = distance
            overlay.showLabel("🔎  Zoom out")
        }
        return true
    }

    // MARK: Snap → dust → lock

    private func detectSnap(_ h: Hand, t: Double) -> Bool {
        let contact = h.snapRatio < Tune.snapContact && h.pinchRatio > Tune.pinchOff
        if contact {
            snapArmedAt = t
            return false
        }
        guard let armed = snapArmedAt else { return false }
        if t - armed > Tune.snapWindow {
            snapArmedAt = nil
            return false
        }
        // Thumb and middle finger flew apart and the middle finger slapped down into the palm.
        guard h.snapRatio > Tune.snapRelease, !h.middleUp, t - lastSnap > 3 else { return false }
        snapArmedAt = nil
        if settings.snapNeedsSound {
            // The setting promises the snap needs a real sound. If the mic isn't available,
            // don't silently skip that check (a false snap can lock the Mac). Say why instead.
            guard let listener = snapListener, listener.isRunning else {
                overlay.showLabel("🎤  Snap needs mic access, or turn off the mic check in the menu",
                                  duration: 3, force: true)
                return false
            }
            if listener.lastClick > t - 0.45 {
                fireSnap()
                return true
            }
            pendingSnap = t   // the click sound may arrive a moment after the video frame
            return false
        }
        fireSnap()
        return true
    }

    private func fireSnap() {
        lastSnap = CACurrentMediaTime()
        releaseAll()
        snapping = true
        sfx.play(.snap)
        overlay.showLabel("🫰  Snap", duration: 1.6)
        let lock = settings.snapLocks
        overlay.snap(onPeak: { [weak self] in
            if lock { self?.input.lockScreen() }
        }, onDone: { [weak self] in
            self?.snapping = false
            self?.lastSnap = CACurrentMediaTime()
        })
    }

    // MARK: Calibration

    func startCalibration() {
        releaseAll()
        calibrationStep = 1
        calibrationStarted = CACurrentMediaTime()
        calibrationTopLeft = nil
        calibrationLatch = true   // wait for the hand to open first
        overlay.setCursorVisible(false)
        overlay.showLabel("Calibrate: point at the TOP-LEFT corner and pinch",
                          duration: Tune.calibrationTimeout, force: true)
    }

    /// Also called on timeout, so a forgotten calibration can't leave the cursor stuck forever.
    func cancelCalibration() {
        guard calibrationStep > 0 else { return }
        calibrationStep = 0
        calibrationTopLeft = nil
        pinchLatch = true
        overlay.showLabel("Calibration cancelled", force: true)
    }

    private func calibrate(_ h: Hand) {
        let ratio = h.pinchRatio
        if ratio > Tune.pinchOff { calibrationLatch = false }
        guard ratio < Tune.pinchOn, !calibrationLatch else { return }
        calibrationLatch = true

        if calibrationStep == 1 {
            calibrationTopLeft = h.anchor
            calibrationStep = 2
            calibrationStarted = CACurrentMediaTime()
            sfx.play(.click)
            overlay.showLabel("Now the BOTTOM-RIGHT corner and pinch",
                              duration: Tune.calibrationTimeout, force: true)
        } else if let a = calibrationTopLeft {
            let b = h.anchor
            let region = CGRect(x: min(a.x, b.x), y: min(a.y, b.y), width: abs(b.x - a.x), height: abs(b.y - a.y))
            calibrationStep = 0
            pinchLatch = true   // this pinch shouldn't also click
            if region.width > 0.08 && region.height > 0.06 {
                settings.customRegion = region
                settings.reach = .custom
                fx.reset()
                fy.reset()
                sfx.play(.done)
                overlay.showLabel("✅  Calibrated", force: true)
            } else {
                overlay.showLabel("Too small — choose Calibrate again and move further", force: true)
            }
        }
    }

    // MARK: Reset

    func releaseAll() {
        releaseMouse()
        pose = .none
        candidate = .none
        candidateCount = 0
        holdStart = nil
        palmSamples.removeAll()
        overlay.setHold(nil)
        if zooming { pinchLatch = true }
        zooming = false
        zoomBase = nil
        scrollLastY = nil
        snapArmedAt = nil
    }
}
