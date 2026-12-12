import AppKit

/// Menu item that runs a closure.
private final class ActionItem: NSMenuItem {
    var handler: (() -> Void)?
    @objc func fire() { handler?() }
}

final class AppDelegate: NSObject, NSApplicationDelegate, NSMenuDelegate {
    private let settings = Settings.shared
    private let tracker = HandTracker()
    private let snapListener = SnapListener()
    private var overlay: OverlayController!
    private var engine: GestureEngine!
    private var preview: PreviewController?
    private var statusItem: NSStatusItem!
    private var hotkeyMonitor: Any?
    private var cameraReady = false
    private var screenLocked = false
    private var asleep = false
    private var trusted = false
    private var accessibilityTimer: Timer?
    private var activity: NSObjectProtocol?

    func applicationDidFinishLaunching(_ notification: Notification) {
        // Keep frames flowing at full speed while the app sits in the background (no App Nap).
        activity = ProcessInfo.processInfo.beginActivity(
            options: [.userInitiatedAllowingIdleSystemSleep, .latencyCritical],
            reason: "Tracking your hand to move the cursor")

        overlay = OverlayController()
        overlay.trailEnabled = settings.trail
        overlay.labelsEnabled = settings.labels
        engine = GestureEngine(overlay: overlay)
        engine.snapListener = snapListener

        statusItem = NSStatusBar.system.statusItem(withLength: NSStatusItem.variableLength)
        updateStatusIcon()
        let menu = NSMenu()
        menu.delegate = self
        statusItem.menu = menu

        trusted = InputController.hasAccessibility(prompt: true)
        if !trusted { watchForAccessibility() }

        tracker.onFrame = { [weak self] frame in
            self?.handle(frame)
        }
        tracker.onCameraChanged = { [weak self] in
            self?.preview?.refreshMirroring()
        }
        tracker.start { [weak self] status in
            guard let self = self else { return }
            switch status {
            case .ready:
                self.cameraReady = true
                self.preview = PreviewController(session: self.tracker.session)
                self.updateCapture()
            case .denied:
                self.showCameraAlert()
            case .noCamera:
                self.showNoCameraAlert()
            }
        }

        watchLockAndSleep()

        // ⌃⌥H turns hand control on/off from anywhere.
        hotkeyMonitor = NSEvent.addGlobalMonitorForEvents(matching: .keyDown) { [weak self] event in
            let mods = event.modifierFlags.intersection([.command, .control, .option, .shift])
            if mods == [.control, .option] && event.keyCode == 4 {
                DispatchQueue.main.async { self?.toggleEnabled() }
            }
        }

        if trusted {
            overlay.showLabel("🖐  Point to move · pinch to click", duration: 2.5)
        } else {
            overlay.showLabel("Turn on Hand Control in Settings → Accessibility", duration: 8, force: true)
        }
    }

    func applicationWillTerminate(_ notification: Notification) {
        engine?.releaseAll()
        snapListener.stop()
        tracker.setRunning(false)
    }

    private func handle(_ frame: HandFrame) {
        engine.process(frame)
        guard let p = preview, settings.preview else { return }
        var debug: String?
        if settings.debug {
            var text = "\(Int(frame.fps.rounded())) fps · \(engine.pose.rawValue)"
            if let i = engine.primaryIndex, i < frame.hands.count {
                text += " · pinch " + String(format: "%.2f", Double(frame.hands[i].pinchRatio))
            }
            debug = text
        }
        p.update(hands: frame.hands, primary: engine.primaryIndex, pose: engine.pose, debug: debug)
    }

    /// Camera, mic and bubble run only while hand control is on and you're at the Mac,
    /// so the green/orange privacy lights go off when it's paused, locked or asleep.
    private func updateCapture() {
        let run = cameraReady && settings.enabled && !screenLocked && !asleep
        tracker.setRunning(run)
        preview?.show(run && settings.preview)
        if run && settings.snapNeedsSound {
            snapListener.start()
        } else {
            snapListener.stop()
        }
        if !run {
            engine.releaseAll()
            overlay.setCursorVisible(false)
        }
    }

    private func toggleEnabled() {
        settings.enabled.toggle()
        if !settings.enabled { engine.cancelCalibration() }
        updateCapture()
        updateStatusIcon()
        overlay.showLabel(settings.enabled ? "🖐  Hand Control on" : "⏸  Hand Control off", force: true)
    }

    private func updateStatusIcon() {
        statusItem.button?.title = settings.enabled ? "🖐" : "✋🏻"
        statusItem.button?.toolTip = settings.enabled ? "Hand Control: on (⌃⌥H)" : "Hand Control: paused (⌃⌥H)"
    }

    // MARK: Lock / sleep

    private func watchLockAndSleep() {
        let distributed = DistributedNotificationCenter.default()
        distributed.addObserver(forName: Notification.Name("com.apple.screenIsLocked"), object: nil, queue: .main) { [weak self] _ in
            self?.screenLocked = true
            self?.updateCapture()
        }
        distributed.addObserver(forName: Notification.Name("com.apple.screenIsUnlocked"), object: nil, queue: .main) { [weak self] _ in
            self?.screenLocked = false
            self?.updateCapture()
        }
        let workspace = NSWorkspace.shared.notificationCenter
        for name in [NSWorkspace.willSleepNotification, NSWorkspace.screensDidSleepNotification] {
            workspace.addObserver(forName: name, object: nil, queue: .main) { [weak self] _ in
                self?.asleep = true
                self?.updateCapture()
            }
        }
        for name in [NSWorkspace.didWakeNotification, NSWorkspace.screensDidWakeNotification] {
            workspace.addObserver(forName: name, object: nil, queue: .main) { [weak self] _ in
                self?.asleep = false
                self?.updateCapture()
            }
        }
    }

    // MARK: Accessibility

    /// Wait for the user to switch on Accessibility, then restart once: a running process may not
    /// pick up the new permission for the ⌃⌥H shortcut and synthetic mouse events.
    private func watchForAccessibility() {
        accessibilityTimer = Timer.scheduledTimer(withTimeInterval: 1.5, repeats: true) { [weak self] timer in
            guard InputController.hasAccessibility(prompt: false) else { return }
            timer.invalidate()
            self?.relaunch()
        }
    }

    private func relaunch() {
        overlay.showLabel("✅  Accessibility on, restarting Hand Control…", duration: 2, force: true)
        let url = Bundle.main.bundleURL
        guard url.pathExtension == "app" else { return }
        DispatchQueue.main.asyncAfter(deadline: .now() + 1.2) {
            let config = NSWorkspace.OpenConfiguration()
            config.createsNewApplicationInstance = true
            NSWorkspace.shared.openApplication(at: url, configuration: config) { _, error in
                if error == nil {
                    DispatchQueue.main.async { NSApp.terminate(nil) }
                }
            }
        }
    }

    private func openPrivacySettings(_ pane: String) {
        if let url = URL(string: "x-apple.systempreferences:com.apple.preference.security?\(pane)") {
            NSWorkspace.shared.open(url)
        }
    }

    // MARK: Menu

    func menuNeedsUpdate(_ menu: NSMenu) {
        menu.removeAllItems()

        if !InputController.hasAccessibility(prompt: false) {
            menu.addItem(item("⚠️ Turn On Accessibility…") { [unowned self] in
                self.openPrivacySettings("Privacy_Accessibility")
            })
            menu.addItem(.separator())
        }

        menu.addItem(item("Hand Control On   ⌃⌥H", on: settings.enabled) { [unowned self] in self.toggleEnabled() })
        menu.addItem(.separator())

        menu.addItem(item("Show Camera Bubble", on: settings.preview) { [unowned self] in
            self.settings.preview.toggle()
            self.updateCapture()
        })
        menu.addItem(item("Show Action Labels", on: settings.labels) { [unowned self] in
            self.settings.labels.toggle()
            self.overlay.labelsEnabled = self.settings.labels
        })
        menu.addItem(item("Glow Cursor Trail", on: settings.trail) { [unowned self] in
            self.settings.trail.toggle()
            self.overlay.trailEnabled = self.settings.trail
        })
        menu.addItem(item("Sound Effects", on: settings.sounds) { [unowned self] in
            self.settings.sounds.toggle()
        })
        menu.addItem(.separator())

        menu.addItem(item("Hold Palm to Close Tab / Hide App", on: settings.palmStop) { [unowned self] in
            self.settings.palmStop.toggle()
        })
        menu.addItem(item("Snap Locks the Mac (off = effect only)", on: settings.snapLocks) { [unowned self] in
            self.settings.snapLocks.toggle()
        })
        menu.addItem(item("Snap Needs a Real Snap Sound (mic)", on: settings.snapNeedsSound) { [unowned self] in
            self.settings.snapNeedsSound.toggle()
            self.updateCapture()
        })
        menu.addItem(item("Invert Scroll", on: settings.invertScroll) { [unowned self] in
            self.settings.invertScroll.toggle()
        })
        menu.addItem(.separator())

        let reachItem = NSMenuItem(title: "Reach", action: nil, keyEquivalent: "")
        let reachMenu = NSMenu()
        for reach in Reach.allCases {
            if reach == .custom && settings.reach != .custom { continue }
            reachMenu.addItem(item(reach.title, on: settings.reach == reach) { [unowned self] in
                self.engine.cancelCalibration()
                self.settings.reach = reach
            })
        }
        reachItem.submenu = reachMenu
        menu.addItem(reachItem)
        if engine.isCalibrating {
            menu.addItem(item("Cancel Calibration") { [unowned self] in self.engine.cancelCalibration() })
        } else {
            menu.addItem(item("Calibrate Reach…") { [unowned self] in
                if !self.settings.enabled { self.toggleEnabled() }
                self.engine.startCalibration()
            })
        }

        let cameraItem = NSMenuItem(title: "Camera", action: nil, keyEquivalent: "")
        let cameraMenu = NSMenu()
        cameraMenu.addItem(item("Automatic (built-in first)", on: settings.cameraID == nil) { [unowned self] in
            self.tracker.selectCamera(nil)
        })
        let cameras = HandTracker.cameras()
        if !cameras.isEmpty { cameraMenu.addItem(.separator()) }
        for camera in cameras {
            let inUse = camera.uniqueID == tracker.currentCameraID ? "  (in use)" : ""
            cameraMenu.addItem(item(camera.localizedName + inUse, on: settings.cameraID == camera.uniqueID) { [unowned self] in
                self.tracker.selectCamera(camera.uniqueID)
            })
        }
        cameraItem.submenu = cameraMenu
        menu.addItem(cameraItem)

        menu.addItem(item("Show Debug Info", on: settings.debug) { [unowned self] in self.settings.debug.toggle() })
        menu.addItem(.separator())
        menu.addItem(item("Quit Hand Control", key: "q") { NSApp.terminate(nil) })
    }

    private func item(_ title: String, on: Bool? = nil, key: String = "", _ handler: @escaping () -> Void) -> NSMenuItem {
        let i = ActionItem(title: title, action: #selector(ActionItem.fire), keyEquivalent: key)
        i.target = i
        i.handler = handler
        if let on = on { i.state = on ? .on : .off }
        return i
    }

    // MARK: Alerts

    private func showCameraAlert() {
        let alert = NSAlert()
        alert.messageText = "Hand Control needs the camera"
        alert.informativeText = "Open System Settings → Privacy & Security → Camera, turn on Hand Control, then open the app again."
        alert.addButton(withTitle: "Open Settings")
        alert.addButton(withTitle: "Quit")
        NSApp.activate(ignoringOtherApps: true)
        if alert.runModal() == .alertFirstButtonReturn {
            openPrivacySettings("Privacy_Camera")
        }
        NSApp.terminate(nil)
    }

    private func showNoCameraAlert() {
        let alert = NSAlert()
        alert.messageText = "No camera found"
        alert.informativeText = "Hand Control needs a camera. Open the MacBook lid or plug in a webcam, then open the app again."
        alert.addButton(withTitle: "Quit")
        NSApp.activate(ignoringOtherApps: true)
        alert.runModal()
        NSApp.terminate(nil)
    }
}
