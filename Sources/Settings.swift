import Foundation
import CoreGraphics

/// How much of the camera frame maps to the whole screen.
/// Smaller region = smaller hand movements move the cursor across the full screen.
enum Reach: Int, CaseIterable {
    case small, medium, large, custom

    var title: String {
        switch self {
        case .small: return "Small hand movements"
        case .medium: return "Medium"
        case .large: return "Large hand movements"
        case .custom: return "Calibrated (custom)"
        }
    }

    /// Region in the mirrored camera frame (0…1, origin top-left).
    var region: CGRect {
        switch self {
        case .small:  return CGRect(x: 0.32, y: 0.33, width: 0.36, height: 0.30)
        case .medium: return CGRect(x: 0.22, y: 0.25, width: 0.56, height: 0.45)
        case .large:  return CGRect(x: 0.10, y: 0.15, width: 0.80, height: 0.67)
        case .custom: return Settings.shared.customRegion
        }
    }
}

/// Gesture tuning. Distances are relative to palm size, so they work near or far from the camera.
enum Tune {
    static let pinchOn: CGFloat = 0.32        // thumb–index closer than this = pinch starts
    static let pinchOff: CGFloat = 0.48       // …and must open past this to release (no flicker)
    static let snapContact: CGFloat = 0.28    // thumb touching middle finger
    static let snapRelease: CGFloat = 0.55    // thumb and middle finger flew apart
    static let snapWindow: Double = 0.45      // contact → release must happen this fast
    static let clickMaxMove: CGFloat = 14     // pinch that moves less than this (points) = click
    static let clickMaxTime: Double = 0.35
    static let throwMinSpeed: CGFloat = 2200  // points per second at release to throw a window
    static let swipeMinDistance: CGFloat = 0.16 // fraction of camera width
    static let swipeWindow: Double = 0.28
    static let holdTime: Double = 0.9         // open palm held still this long = STOP
    static let scrollGain: CGFloat = 5500
    static let zoomStep: CGFloat = 1.14
    static let calibrationTimeout: Double = 30 // give up calibrating after this many seconds
}

final class Settings {
    static let shared = Settings()
    private let d = UserDefaults.standard

    private init() {
        d.register(defaults: [
            "enabled": true,
            "preview": true,
            "debug": false,
            "trail": true,
            "sounds": true,
            "labels": true,
            "snapLocks": true,
            "snapNeedsSound": true,
            "invertScroll": false,
            "palmStop": true,
            "reach": Reach.medium.rawValue,
        ])
    }

    var enabled: Bool { get { d.bool(forKey: "enabled") } set { d.set(newValue, forKey: "enabled") } }
    var preview: Bool { get { d.bool(forKey: "preview") } set { d.set(newValue, forKey: "preview") } }
    var debug: Bool { get { d.bool(forKey: "debug") } set { d.set(newValue, forKey: "debug") } }
    var trail: Bool { get { d.bool(forKey: "trail") } set { d.set(newValue, forKey: "trail") } }
    var sounds: Bool { get { d.bool(forKey: "sounds") } set { d.set(newValue, forKey: "sounds") } }
    var labels: Bool { get { d.bool(forKey: "labels") } set { d.set(newValue, forKey: "labels") } }
    var snapLocks: Bool { get { d.bool(forKey: "snapLocks") } set { d.set(newValue, forKey: "snapLocks") } }
    var snapNeedsSound: Bool { get { d.bool(forKey: "snapNeedsSound") } set { d.set(newValue, forKey: "snapNeedsSound") } }
    var invertScroll: Bool { get { d.bool(forKey: "invertScroll") } set { d.set(newValue, forKey: "invertScroll") } }
    /// Hold an open palm still to close the tab / hide the app.
    var palmStop: Bool { get { d.bool(forKey: "palmStop") } set { d.set(newValue, forKey: "palmStop") } }
    /// Camera picked in the menu (AVCaptureDevice.uniqueID). nil = automatic (built-in camera first).
    var cameraID: String? { get { d.string(forKey: "cameraID") } set { d.set(newValue, forKey: "cameraID") } }

    var reach: Reach {
        get { Reach(rawValue: d.integer(forKey: "reach")) ?? .medium }
        set { d.set(newValue.rawValue, forKey: "reach") }
    }

    var customRegion: CGRect {
        get {
            let a = d.array(forKey: "customRegion") as? [Double] ?? []
            guard a.count == 4 else { return Reach.medium.region }
            return CGRect(x: a[0], y: a[1], width: a[2], height: a[3])
        }
        set {
            d.set([Double(newValue.minX), Double(newValue.minY), Double(newValue.width), Double(newValue.height)], forKey: "customRegion")
        }
    }
}
