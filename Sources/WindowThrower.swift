import AppKit
import ApplicationServices

/// Flings a window with momentum after you release a fast drag, bouncing off the screen edges.
final class WindowThrower {
    private var timer: Timer?
    private var window: AXUIElement?
    private var position = CGPoint.zero
    private var size = CGSize.zero
    private var velocity = CGVector.zero
    private var lastTick: CFTimeInterval = 0

    init() {
        // Accessibility calls wait up to 6 s by default for a frozen app to answer, which would
        // freeze the cursor too. Give up quickly instead (this sets the timeout for every element).
        AXUIElementSetMessagingTimeout(AXUIElementCreateSystemWide(), 0.25)
    }

    /// The window under a point (global coordinates, origin top-left).
    func window(at point: CGPoint) -> AXUIElement? {
        let system = AXUIElementCreateSystemWide()
        var element: AXUIElement?
        guard AXUIElementCopyElementAtPosition(system, Float(point.x), Float(point.y), &element) == .success,
              let el = element else { return nil }
        if stringAttribute(el, kAXRoleAttribute as String) == (kAXWindowRole as String) {
            return el
        }
        var value: CFTypeRef?
        if AXUIElementCopyAttributeValue(el, kAXWindowAttribute as CFString, &value) == .success,
           let v = value, CFGetTypeID(v) == AXUIElementGetTypeID() {
            return (v as! AXUIElement)
        }
        return nil
    }

    func position(of w: AXUIElement) -> CGPoint? {
        var value: CFTypeRef?
        guard AXUIElementCopyAttributeValue(w, kAXPositionAttribute as CFString, &value) == .success,
              let v = value, CFGetTypeID(v) == AXValueGetTypeID() else { return nil }
        var p = CGPoint.zero
        _ = AXValueGetValue(v as! AXValue, .cgPoint, &p)
        return p
    }

    private func size(of w: AXUIElement) -> CGSize? {
        var value: CFTypeRef?
        guard AXUIElementCopyAttributeValue(w, kAXSizeAttribute as CFString, &value) == .success,
              let v = value, CFGetTypeID(v) == AXValueGetTypeID() else { return nil }
        var s = CGSize.zero
        _ = AXValueGetValue(v as! AXValue, .cgSize, &s)
        return s
    }

    private func setPosition(_ w: AXUIElement, _ p: CGPoint) {
        var q = p
        if let v = AXValueCreate(.cgPoint, &q) {
            _ = AXUIElementSetAttributeValue(w, kAXPositionAttribute as CFString, v)
        }
    }

    private func stringAttribute(_ el: AXUIElement, _ attribute: String) -> String? {
        var value: CFTypeRef?
        guard AXUIElementCopyAttributeValue(el, attribute as CFString, &value) == .success else { return nil }
        return value as? String
    }

    func fling(_ w: AXUIElement, velocity v: CGVector) {
        stop()
        guard let p = position(of: w), let s = size(of: w) else { return }
        window = w
        position = p
        size = s
        let maxSpeed: CGFloat = 7000
        let speed = hypot(v.dx, v.dy)
        let k = speed > maxSpeed ? maxSpeed / speed : 1
        velocity = CGVector(dx: v.dx * k, dy: v.dy * k)
        lastTick = CACurrentMediaTime()
        let t = Timer(timeInterval: 1.0 / 60.0, repeats: true) { [weak self] _ in
            self?.tick()
        }
        RunLoop.main.add(t, forMode: .common)   // keep flying while a menu is open
        timer = t
    }

    func stop() {
        timer?.invalidate()
        timer = nil
        window = nil
    }

    private func tick() {
        guard let w = window else { stop(); return }
        let now = CACurrentMediaTime()
        let dt = CGFloat(min(now - lastTick, 0.05))
        lastTick = now

        let b = InputController.screenBounds
        let top = b.minY + 25   // stay below the menu bar
        position.x += velocity.dx * dt
        position.y += velocity.dy * dt

        let bounce: CGFloat = 0.55
        if size.width < b.width {
            if position.x < b.minX { position.x = b.minX; velocity.dx = -velocity.dx * bounce }
            if position.x + size.width > b.maxX { position.x = b.maxX - size.width; velocity.dx = -velocity.dx * bounce }
        }
        if size.height < b.height - 25 {
            if position.y < top { position.y = top; velocity.dy = -velocity.dy * bounce }
            if position.y + size.height > b.maxY { position.y = b.maxY - size.height; velocity.dy = -velocity.dy * bounce }
        }

        let friction = pow(CGFloat(0.06), dt)   // loses ~94% of its speed per second
        velocity.dx *= friction
        velocity.dy *= friction
        setPosition(w, position)
        if hypot(velocity.dx, velocity.dy) < 40 { stop() }
    }
}
