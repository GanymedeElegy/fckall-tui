import Cocoa

guard CommandLine.arguments.count == 2 else {
    fputs("Usage: generate_middle_finger_icon.swift <output_png_path>\n", stderr)
    exit(1)
}

let outputPath = CommandLine.arguments[1]
let canvasSize: CGFloat = 1024
let inset: CGFloat = 96
let tileRect = CGRect(x: inset, y: inset, width: canvasSize - inset * 2, height: canvasSize - inset * 2)
let cornerRadius: CGFloat = 185

guard let bitmap = NSBitmapImageRep(
    bitmapDataPlanes: nil,
    pixelsWide: Int(canvasSize),
    pixelsHigh: Int(canvasSize),
    bitsPerSample: 8,
    samplesPerPixel: 4,
    hasAlpha: true,
    isPlanar: false,
    colorSpaceName: .deviceRGB,
    bytesPerRow: 0,
    bitsPerPixel: 0
) else {
    fputs("Failed to allocate bitmap\n", stderr)
    exit(1)
}

NSGraphicsContext.saveGraphicsState()
guard let ctx = NSGraphicsContext(bitmapImageRep: bitmap) else {
    fputs("Failed to create graphics context\n", stderr)
    exit(1)
}
NSGraphicsContext.current = ctx
let cg = ctx.cgContext
cg.setAllowsAntialiasing(true)
cg.setShouldAntialias(true)
cg.interpolationQuality = .high

let tilePath = NSBezierPath(roundedRect: tileRect, xRadius: cornerRadius, yRadius: cornerRadius)

// Soft macOS dock/launchpad shadow
cg.saveGState()
cg.setShadow(
    offset: CGSize(width: 0, height: -18),
    blur: 34,
    color: NSColor(calibratedWhite: 0, alpha: 0.48).cgColor
)
NSColor.black.setFill()
tilePath.fill()
cg.restoreGState()

// Clip inside macOS squircle
cg.saveGState()
tilePath.addClip()

// 1. Deep matte obsidian background gradient (matches earlier minimalist candidates)
let bgGrad = NSGradient(
    starting: NSColor(calibratedRed: 0.125, green: 0.133, blue: 0.172, alpha: 1.0),
    ending: NSColor(calibratedRed: 0.045, green: 0.048, blue: 0.062, alpha: 1.0)
)
bgGrad?.draw(in: tileRect, angle: -90)

// 2. Subtle warm-gold radial halo behind the gesture
if let halo = NSGradient(
    starting: NSColor(calibratedRed: 0.941, green: 0.753, blue: 0.424, alpha: 0.24),
    ending: NSColor(calibratedRed: 0.941, green: 0.753, blue: 0.424, alpha: 0.0)
) {
    let center = CGPoint(x: tileRect.midX, y: tileRect.midY + 35)
    halo.draw(fromCenter: center, radius: 0, toCenter: center, radius: 380, options: [])
}

// 3. Minimalist geometric architectural ring accent
cg.saveGState()
let ringRect = CGRect(x: tileRect.midX - 285, y: tileRect.midY - 285, width: 570, height: 570)
let ringPath = NSBezierPath(ovalIn: ringRect)
ringPath.lineWidth = 3
NSColor(calibratedRed: 0.941, green: 0.753, blue: 0.424, alpha: 0.14).setStroke()
ringPath.stroke()
cg.restoreGState()

// 4. Minimalist geometric middle-finger hand glyph (bold vector capsule construction)
// Coordinate system: bottom-left origin. Center X = 512, tile Y range: 96 .. 928 (height 832).
let cx = tileRect.midX
let cy = tileRect.midY

let creamFill = NSColor(calibratedRed: 0.955, green: 0.935, blue: 0.895, alpha: 1.0)
let goldFill = NSColor(calibratedRed: 0.945, green: 0.765, blue: 0.455, alpha: 1.0)
let darkCut = NSColor(calibratedRed: 0.075, green: 0.080, blue: 0.105, alpha: 1.0)
let strokeWidth: CGFloat = 15

func drawPart(_ path: NSBezierPath, fill: NSColor, stroke: NSColor = darkCut, lineWidth: CGFloat = strokeWidth, shadow: Bool = false) {
    cg.saveGState()
    if shadow {
        cg.setShadow(
            offset: CGSize(width: 0, height: -14),
            blur: 26,
            color: NSColor(calibratedWhite: 0, alpha: 0.55).cgColor
        )
    }
    fill.setFill()
    path.fill()
    cg.restoreGState()

    if lineWidth > 0 {
        stroke.setStroke()
        path.lineWidth = lineWidth
        path.lineJoinStyle = .round
        path.lineCapStyle = .round
        path.stroke()
    }
}

// Back palm silhouette (unified shadow base)
let palmRect = CGRect(x: cx - 154, y: cy - 228, width: 324, height: 226)
let palmPath = NSBezierPath(roundedRect: palmRect, xRadius: 86, yRadius: 86)

// Wrist cuff (clean minimal base)
let wristRect = CGRect(x: cx - 98, y: cy - 294, width: 204, height: 92)
let wristPath = NSBezierPath(roundedRect: wristRect, xRadius: 34, yRadius: 34)

// Extended middle finger — tall, bold, unified seamlessly with the hand
let midW: CGFloat = 88
let midH: CGFloat = 372
let midRect = CGRect(x: cx - midW / 2 - 4, y: cy - 68, width: midW, height: midH)
let midPath = NSBezierPath(roundedRect: midRect, xRadius: midW / 2, yRadius: midW / 2)

// Draw drop shadow of combined main body first
cg.saveGState()
cg.setShadow(offset: CGSize(width: 0, height: -18), blur: 32, color: NSColor(calibratedWhite: 0, alpha: 0.58).cgColor)
creamFill.setFill()
wristPath.fill()
palmPath.fill()
midPath.fill()
cg.restoreGState()

// Fill wrist with warm champagne-gold band + crisp outline
cg.saveGState()
wristPath.addClip()
let cuffGrad = NSGradient(
    starting: NSColor(calibratedRed: 0.945, green: 0.765, blue: 0.455, alpha: 1.0),
    ending: NSColor(calibratedRed: 0.805, green: 0.595, blue: 0.275, alpha: 1.0)
)
cuffGrad?.draw(in: wristRect, angle: -90)
cg.restoreGState()
darkCut.setStroke()
wristPath.lineWidth = 14
wristPath.stroke()

// Subtle cuff detail notch
let cuffBar = NSBezierPath(roundedRect: CGRect(x: cx - 44, y: cy - 268, width: 96, height: 12), xRadius: 6, yRadius: 6)
NSColor(calibratedRed: 0.14, green: 0.11, blue: 0.06, alpha: 0.35).setFill()
cuffBar.fill()

// Fill main palm first
drawPart(palmPath, fill: creamFill, lineWidth: 14)

// Middle finger: warm ivory-to-gold gradient blended cleanly into palm
cg.saveGState()
midPath.addClip()
let fingerGrad = NSGradient(
    starting: NSColor(calibratedRed: 0.985, green: 0.960, blue: 0.910, alpha: 1.0),
    ending: NSColor(calibratedRed: 0.940, green: 0.905, blue: 0.840, alpha: 1.0)
)
fingerGrad?.draw(in: midRect, angle: -90)
cg.restoreGState()

// Outline middle finger sides and top, then seamlessly merge base into palm
darkCut.setStroke()
midPath.lineWidth = 14
midPath.stroke()

// Seamless bridge patch at finger root so it grows out of the palm naturally
let bridgeRect = CGRect(x: midRect.minX + 7, y: cy - 92, width: midW - 14, height: 78)
creamFill.setFill()
NSBezierPath(rect: bridgeRect).fill()

// Subtle golden accent ring on the middle finger
let goldBandRect = CGRect(x: midRect.minX + 6, y: cy + 54, width: midW - 12, height: 28)
let goldBandPath = NSBezierPath(roundedRect: goldBandRect, xRadius: 8, yRadius: 8)
cg.saveGState()
goldBandPath.addClip()
cuffGrad?.draw(in: goldBandRect, angle: 0)
cg.restoreGState()
darkCut.setStroke()
goldBandPath.lineWidth = 8
goldBandPath.stroke()

// Subtle fingernail line near tip of middle finger
let nailRect = CGRect(x: midRect.midX - 22, y: midRect.maxY - 62, width: 44, height: 34)
let nailPath = NSBezierPath(roundedRect: nailRect, xRadius: 16, yRadius: 16)
NSColor(calibratedRed: 0.945, green: 0.765, blue: 0.455, alpha: 0.42).setFill()
nailPath.fill()

// Knuckle crease on upper middle finger
let crease1 = NSBezierPath()
crease1.move(to: CGPoint(x: midRect.midX - 18, y: cy + 162))
crease1.line(to: CGPoint(x: midRect.midX + 18, y: cy + 162))
crease1.lineWidth = 7
crease1.lineCapStyle = .round
NSColor(calibratedRed: 0.25, green: 0.24, blue: 0.28, alpha: 0.22).setStroke()
crease1.stroke()

// Curled index finger (left of middle)
let indexRect = CGRect(x: midRect.minX - 82, y: cy - 58, width: 82, height: 124)
let indexPath = NSBezierPath(roundedRect: indexRect, xRadius: 38, yRadius: 38)
drawPart(indexPath, fill: creamFill, lineWidth: 14)

// Curled ring finger (right of middle)
let ringFingRect = CGRect(x: midRect.maxX, y: cy - 64, width: 80, height: 120)
let ringFingPath = NSBezierPath(roundedRect: ringFingRect, xRadius: 38, yRadius: 38)
drawPart(ringFingPath, fill: creamFill, lineWidth: 14)

// Curled pinky finger (far right, aligned tightly with palm edge)
let pinkyRect = CGRect(x: ringFingRect.maxX - 12, y: cy - 90, width: 70, height: 108)
let pinkyPath = NSBezierPath(roundedRect: pinkyRect, xRadius: 34, yRadius: 34)
drawPart(pinkyPath, fill: creamFill, lineWidth: 14)

// Folded thumb across the left/front palm (angled capsule)
cg.saveGState()
let thumbCenter = CGPoint(x: midRect.minX - 42, y: cy - 92)
let transform = NSAffineTransform()
transform.translateX(by: thumbCenter.x, yBy: thumbCenter.y)
transform.rotate(byDegrees: -30)
transform.concat()

let thumbRect = CGRect(x: -42, y: -84, width: 84, height: 168)
let thumbPath = NSBezierPath(roundedRect: thumbRect, xRadius: 40, yRadius: 40)
drawPart(thumbPath, fill: creamFill, lineWidth: 14)
cg.restoreGState()

// Small crimson & gold spark rays flanking the raised finger (minimal attitude accent)
let crimson = NSColor(calibratedRed: 0.96, green: 0.30, blue: 0.34, alpha: 0.92)
let leftRay = NSBezierPath()
leftRay.move(to: CGPoint(x: midRect.midX - 96, y: cy + 236))
leftRay.line(to: CGPoint(x: midRect.midX - 132, y: cy + 266))
leftRay.lineWidth = 14
leftRay.lineCapStyle = .round
crimson.setStroke()
leftRay.stroke()

let rightRay = NSBezierPath()
rightRay.move(to: CGPoint(x: midRect.midX + 96, y: cy + 236))
rightRay.line(to: CGPoint(x: midRect.midX + 132, y: cy + 266))
rightRay.lineWidth = 14
rightRay.lineCapStyle = .round
crimson.setStroke()
rightRay.stroke()

let topRay = NSBezierPath()
topRay.move(to: CGPoint(x: midRect.midX, y: cy + 336))
topRay.line(to: CGPoint(x: midRect.midX, y: cy + 366))
topRay.lineWidth = 14
topRay.lineCapStyle = .round
goldFill.setStroke()
topRay.stroke()

// Subtle inner hairline border on tile
let border = NSBezierPath(roundedRect: tileRect.insetBy(dx: 4, dy: 4), xRadius: cornerRadius - 4, yRadius: cornerRadius - 4)
border.lineWidth = 4
NSColor(calibratedRed: 0.941, green: 0.761, blue: 0.455, alpha: 0.28).setStroke()
border.stroke()

cg.restoreGState()
NSGraphicsContext.restoreGraphicsState()

guard let pngData = bitmap.representation(using: .png, properties: [:]) else {
    fputs("Failed to encode PNG\n", stderr)
    exit(1)
}

do {
    let outURL = URL(fileURLWithPath: outputPath)
    try FileManager.default.createDirectory(at: outURL.deletingLastPathComponent(), withIntermediateDirectories: true, attributes: nil)
    try pngData.write(to: outURL)
    print("Generated: \(outURL.path)")
} catch {
    fputs("Failed to write PNG: \(error)\n", stderr)
    exit(1)
}
