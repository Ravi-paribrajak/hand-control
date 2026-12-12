import Foundation
import CoreGraphics

/// One Euro filter: smooths jitter when the hand is still, stays responsive when it moves fast.
/// This is what keeps the cursor from looking "laggy/twitchy" like most webcam demos.
final class OneEuroFilter {
    var minCutoff: Double
    var beta: Double
    var dCutoff: Double

    private var xPrev: Double?
    private var dxPrev: Double = 0
    private var tPrev: Double?

    init(minCutoff: Double = 1.0, beta: Double = 0.015, dCutoff: Double = 1.0) {
        self.minCutoff = minCutoff
        self.beta = beta
        self.dCutoff = dCutoff
    }

    private func alpha(_ cutoff: Double, _ dt: Double) -> Double {
        let tau = 1.0 / (2.0 * Double.pi * cutoff)
        return 1.0 / (1.0 + tau / dt)
    }

    func filter(_ value: CGFloat, t: Double) -> CGFloat {
        let x = Double(value)
        guard let xp = xPrev, let tp = tPrev else {
            xPrev = x
            tPrev = t
            return value
        }
        let dt = max(t - tp, 1e-3)
        let dx = (x - xp) / dt
        let ad = alpha(dCutoff, dt)
        let dxHat = ad * dx + (1 - ad) * dxPrev
        let cutoff = minCutoff + beta * abs(dxHat)
        let a = alpha(cutoff, dt)
        let xHat = a * x + (1 - a) * xp
        xPrev = xHat
        dxPrev = dxHat
        tPrev = t
        return CGFloat(xHat)
    }

    func reset() {
        xPrev = nil
        tPrev = nil
        dxPrev = 0
    }
}
