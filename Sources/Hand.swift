import Vision
import CoreGraphics

typealias Joint = VNHumanHandPoseObservation.JointName

enum Pose: String {
    case none = "none"
    case point = "point"
    case pinch = "pinch"
    case scroll = "two fingers"
    case palm = "open palm"
    case fist = "fist"
}

/// One detected hand. Points are normalized 0…1, mirrored like a selfie, origin top-left.
struct Hand {
    let points: [Joint: CGPoint]
    let aspect: CGFloat

    static let bones: [[Joint]] = [
        [.wrist, .thumbCMC, .thumbMP, .thumbIP, .thumbTip],
        [.wrist, .indexMCP, .indexPIP, .indexDIP, .indexTip],
        [.wrist, .middleMCP, .middlePIP, .middleDIP, .middleTip],
        [.wrist, .ringMCP, .ringPIP, .ringDIP, .ringTip],
        [.wrist, .littleMCP, .littlePIP, .littleDIP, .littleTip],
        [.indexMCP, .middleMCP, .ringMCP, .littleMCP],
    ]

    static let tips: [Joint] = [.thumbTip, .indexTip, .middleTip, .ringTip, .littleTip]

    init?(observation: VNHumanHandPoseObservation, aspect: CGFloat) {
        guard let raw = try? observation.recognizedPoints(.all) else { return nil }
        var p: [Joint: CGPoint] = [:]
        for (joint, point) in raw where point.confidence > 0.3 {
            // Vision: origin bottom-left, not mirrored. Convert to selfie view, origin top-left.
            p[joint] = CGPoint(x: 1 - point.location.x, y: 1 - point.location.y)
        }
        guard p[.wrist] != nil, p[.indexMCP] != nil, p[.middleMCP] != nil, p[.littleMCP] != nil else { return nil }
        points = p
        self.aspect = aspect
    }

    /// Point in a space where x is scaled by the aspect ratio, so distances are equal in both axes.
    private func geo(_ j: Joint) -> CGPoint? {
        guard let q = points[j] else { return nil }
        return CGPoint(x: q.x * aspect, y: q.y)
    }

    func distance(_ a: Joint, _ b: Joint) -> CGFloat? {
        guard let p = geo(a), let q = geo(b) else { return nil }
        return hypot(p.x - q.x, p.y - q.y)
    }

    var palmSize: CGFloat { max(distance(.wrist, .middleMCP) ?? 0.1, 0.01) }

    private func isExtended(_ tip: Joint, _ pip: Joint) -> Bool {
        guard let t = distance(.wrist, tip), let p = distance(.wrist, pip) else { return false }
        return t > p * 1.12
    }

    var indexUp: Bool { isExtended(.indexTip, .indexPIP) }
    var middleUp: Bool { isExtended(.middleTip, .middlePIP) }
    var ringUp: Bool { isExtended(.ringTip, .ringPIP) }
    var littleUp: Bool { isExtended(.littleTip, .littlePIP) }
    var fingersUp: Int { [indexUp, middleUp, ringUp, littleUp].filter { $0 }.count }

    /// Thumb–index distance relative to palm size.
    var pinchRatio: CGFloat { (distance(.thumbTip, .indexTip) ?? 9) / palmSize }
    /// Thumb–middle distance relative to palm size (snap).
    var snapRatio: CGFloat { (distance(.thumbTip, .middleTip) ?? 9) / palmSize }

    /// Knuckles: drives the cursor. Doesn't jump when you pinch, unlike the fingertip.
    var anchor: CGPoint { average([.indexMCP, .middleMCP]) }
    var palmCenter: CGPoint { average([.wrist, .indexMCP, .middleMCP, .littleMCP]) }
    var indexTip: CGPoint { points[.indexTip] ?? anchor }

    private func average(_ joints: [Joint]) -> CGPoint {
        let ps = joints.compactMap { points[$0] }
        guard !ps.isEmpty else { return .zero }
        let n = CGFloat(ps.count)
        return CGPoint(x: ps.reduce(0) { $0 + $1.x } / n, y: ps.reduce(0) { $0 + $1.y } / n)
    }
}
