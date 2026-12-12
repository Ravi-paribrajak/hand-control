import AppKit

/// Small drawing helpers. Text is rendered with AppKit so emoji always show correctly.
enum Render {
    static func textImage(_ text: String, font: NSFont, color: NSColor = .white, scale: CGFloat) -> (CGImage?, CGSize) {
        let attrs: [NSAttributedString.Key: Any] = [.font: font, .foregroundColor: color]
        let measured = (text as NSString).size(withAttributes: attrs)
        let size = CGSize(width: max(ceil(measured.width), 1), height: max(ceil(measured.height), 1))
        guard let rep = NSBitmapImageRep(bitmapDataPlanes: nil,
                                         pixelsWide: Int(size.width * scale),
                                         pixelsHigh: Int(size.height * scale),
                                         bitsPerSample: 8, samplesPerPixel: 4, hasAlpha: true, isPlanar: false,
                                         colorSpaceName: .deviceRGB, bytesPerRow: 0, bitsPerPixel: 0)
        else { return (nil, size) }
        rep.size = size
        NSGraphicsContext.saveGraphicsState()
        NSGraphicsContext.current = NSGraphicsContext(bitmapImageRep: rep)
        (text as NSString).draw(at: .zero, withAttributes: attrs)
        NSGraphicsContext.restoreGraphicsState()
        return (rep.cgImage, size)
    }

    /// Soft round glow used for particles.
    static func glowDot(_ diameter: CGFloat = 32) -> CGImage? {
        guard let rep = NSBitmapImageRep(bitmapDataPlanes: nil,
                                         pixelsWide: Int(diameter), pixelsHigh: Int(diameter),
                                         bitsPerSample: 8, samplesPerPixel: 4, hasAlpha: true, isPlanar: false,
                                         colorSpaceName: .deviceRGB, bytesPerRow: 0, bitsPerPixel: 0)
        else { return nil }
        NSGraphicsContext.saveGraphicsState()
        NSGraphicsContext.current = NSGraphicsContext(bitmapImageRep: rep)
        let gradient = NSGradient(colors: [NSColor.white, NSColor.white.withAlphaComponent(0.35), NSColor.white.withAlphaComponent(0)])
        gradient?.draw(in: NSBezierPath(ovalIn: NSRect(x: 0, y: 0, width: diameter, height: diameter)), relativeCenterPosition: .zero)
        NSGraphicsContext.restoreGraphicsState()
        return rep.cgImage
    }

    static func color(for pose: Pose) -> NSColor {
        switch pose {
        case .pinch: return NSColor(calibratedRed: 1.0, green: 0.45, blue: 0.22, alpha: 1)
        case .scroll: return NSColor(calibratedRed: 0.30, green: 1.0, blue: 0.55, alpha: 1)
        case .palm: return NSColor(calibratedRed: 0.78, green: 0.48, blue: 1.0, alpha: 1)
        case .fist: return NSColor(white: 0.75, alpha: 1)
        case .point, .none: return NSColor(calibratedRed: 0.22, green: 0.86, blue: 1.0, alpha: 1)
        }
    }
}
