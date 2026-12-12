import AppKit
import CoreGraphics
import ApplicationServices

/// Sends mouse, scroll, keyboard and media-key events. Needs Accessibility permission.
final class InputController {
    private let source = CGEventSource(stateID: .hidSystemState)
    private var lastDownTime: CFTimeInterval = 0
    private var lastDownPoint = CGPoint.zero
    private var clickState: Int64 = 1
    private(set) var isDown = false

    static func hasAccessibility(prompt: Bool) -> Bool {
        let key = kAXTrustedCheckOptionPrompt.takeUnretainedValue() as String
        return AXIsProcessTrustedWithOptions([key: prompt] as CFDictionary)
    }

    /// Main display in global coordinates (origin top-left).
    static var screenBounds: CGRect { CGDisplayBounds(CGMainDisplayID()) }

    static let browsers: Set<String> = [
        "com.apple.Safari", "com.google.Chrome", "company.thebrowser.Browser", "company.thebrowser.dia",
        "com.brave.Browser", "org.mozilla.firefox", "com.microsoft.edgemac", "com.operasoftware.Opera",
        "com.vivaldi.Vivaldi",
    ]

    static var frontmostIsBrowser: Bool {
        guard let id = NSWorkspace.shared.frontmostApplication?.bundleIdentifier else { return false }
        return browsers.contains(id)
    }

    // MARK: Mouse

    func move(to p: CGPoint) {
        post(isDown ? .leftMouseDragged : .mouseMoved, at: p)
    }

    func mouseDown(at p: CGPoint) {
        let now = CACurrentMediaTime()
        if now - lastDownTime < 0.4 && hypot(p.x - lastDownPoint.x, p.y - lastDownPoint.y) < 20 {
            clickState += 1   // pinch twice quickly = double-click
        } else {
            clickState = 1
        }
        lastDownTime = now
        lastDownPoint = p
        isDown = true
        post(.leftMouseDown, at: p)
    }

    func mouseUp(at p: CGPoint) {
        guard isDown else { return }
        isDown = false
        post(.leftMouseUp, at: p)
    }

    private func post(_ type: CGEventType, at p: CGPoint) {
        guard let e = CGEvent(mouseEventSource: source, mouseType: type, mouseCursorPosition: p, mouseButton: .left) else { return }
        if type == .leftMouseDown || type == .leftMouseUp || type == .leftMouseDragged {
            e.setIntegerValueField(.mouseEventClickState, value: clickState)
        }
        e.post(tap: .cghidEventTap)
    }

    func scroll(pixels dy: CGFloat) {
        let v = Int32(max(-400, min(400, dy)))
        guard v != 0,
              let e = CGEvent(scrollWheelEvent2Source: source, units: .pixel, wheelCount: 1, wheel1: v, wheel2: 0, wheel3: 0)
        else { return }
        e.post(tap: .cghidEventTap)
    }

    // MARK: Keyboard

    func key(_ code: CGKeyCode, _ flags: CGEventFlags = []) {
        for down in [true, false] {
            guard let e = CGEvent(keyboardEventSource: source, virtualKey: code, keyDown: down) else { continue }
            e.flags = flags
            e.post(tap: .cghidEventTap)
        }
    }

    enum MediaKey: Int {
        case play = 16, next = 17, previous = 18
    }

    /// Same as pressing the ⏭ / ⏮ keys: works with Spotify, Apple Music, YouTube in a browser.
    func media(_ k: MediaKey) {
        for down in [true, false] {
            let flags = NSEvent.ModifierFlags(rawValue: down ? 0xa00 : 0xb00)
            let data1 = (k.rawValue << 16) | ((down ? 0xa : 0xb) << 8)
            let event = NSEvent.otherEvent(with: .systemDefined, location: .zero, modifierFlags: flags,
                                           timestamp: 0, windowNumber: 0, context: nil,
                                           subtype: 8, data1: data1, data2: -1)
            event?.cgEvent?.post(tap: .cghidEventTap)
        }
    }

    func zoom(in zoomIn: Bool) { key(zoomIn ? 24 : 27, .maskCommand) }   // ⌘= / ⌘-
    func closeTab() { key(13, .maskCommand) }                           // ⌘W
    func lockScreen() { key(12, [.maskCommand, .maskControl]) }         // ⌃⌘Q
}
