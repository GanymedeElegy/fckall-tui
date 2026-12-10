import Cocoa

guard CommandLine.arguments.count == 2 else {
    fputs("Usage: generate_icon.swift <output_png_path>\n", stderr)
    exit(1)
}

let outputPath = CommandLine.arguments[1]
let canvasSize: CGFloat = 1024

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

// macOS Big Sur / Monterey icon grid: inset ~100px on 1024 canvas, corner radius ~185px.
let inset: CGFloat = 96
let tileRect = CGRect(x: inset, y: inset, width: canvasSize - inset * 2, height: canvasSize - inset * 2)
let cornerRadius: CGFloat = 185
let tilePath = NSBezierPath(roundedRect: tileRect, xRadius: cornerRadius, yRadius: cornerRadius)

// Soft ambient drop shadow
cg.saveGState()
cg.setShadow(offset: CGSize(width: 0, height: -18), blur: 34, color: NSColor(calibratedWhite: 0, alpha: 0.45).cgColor)
NSColor(calibratedRed: 0.082, green: 0.086, blue: 0.114, alpha: 1.0).setFill()
tilePath.fill()
cg.restoreGState()

// Clip to rounded tile
cg.saveGState()
tilePath.addClip()

// Background gradient matching style.css (--hero -> --bg)
let bgGradient = NSGradient(
    starting: NSColor(calibratedRed: 0.129, green: 0.141, blue: 0.200, alpha: 1.0),
    ending: NSColor(calibratedRed: 0.063, green: 0.067, blue: 0.086, alpha: 1.0)
)
bgGradient?.draw(in: tileRect, angle: -90)

// Subtle warm radial glow behind the crosshair emblem
let glowCenter = CGPoint(x: canvasSize / 2, y: canvasSize / 2)
if let glow = NSGradient(
    starting: NSColor(calibratedRed: 0.941, green: 0.761, blue: 0.455, alpha: 0.22),
    ending: NSColor(calibratedRed: 0.941, green: 0.761, blue: 0.455, alpha: 0.0)
) {
    glow.draw(fromCenter: glowCenter, radius: 10, toCenter: glowCenter, radius: 380, options: [])
}

// Subtle top highlight / border inside tile
let borderRect = tileRect.insetBy(dx: 5, dy: 5)
let borderPath = NSBezierPath(roundedRect: borderRect, xRadius: cornerRadius - 4, yRadius: cornerRadius - 4)
borderPath.lineWidth = 4
NSColor(calibratedRed: 0.941, green: 0.761, blue: 0.455, alpha: 0.28).setStroke()
borderPath.stroke()

// Brand emblem from templates/base.html:
// <svg viewBox="0 0 32 32"><circle cx="16" cy="16" r="9"/><path d="M16 3v6m0 14v6M3 16h6m14 0h6"/><circle cx="16" cy="16" r="2"/></svg>
let emblemScale: CGFloat = 19.5
let center = CGPoint(x: canvasSize / 2, y: canvasSize / 2)
let accentColor = NSColor(calibratedRed: 0.941, green: 0.761, blue: 0.455, alpha: 1.0) // #f0c274
let accentBright = NSColor(calibratedRed: 0.965, green: 0.835, blue: 0.576, alpha: 1.0) // #f6d593

// Outer ring (r = 9)
let ringRadius = 9.0 * emblemScale
let ringRect = CGRect(
    x: center.x - ringRadius,
    y: center.y - ringRadius,
    width: ringRadius * 2,
    height: ringRadius * 2
)
let ringPath = NSBezierPath(ovalIn: ringRect)
ringPath.lineWidth = 34
accentColor.setStroke()
ringPath.stroke()

// Crosshair ticks: (16, 3..9), (16, 23..29), (3..9, 16), (23..29, 16)
let tickInner: CGFloat = 7.0 * emblemScale
let tickOuter: CGFloat = 13.0 * emblemScale
let ticks = NSBezierPath()
ticks.lineWidth = 34
ticks.lineCapStyle = .round

ticks.move(to: CGPoint(x: center.x, y: center.y + tickInner))
ticks.line(to: CGPoint(x: center.x, y: center.y + tickOuter))

ticks.move(to: CGPoint(x: center.x, y: center.y - tickInner))
ticks.line(to: CGPoint(x: center.x, y: center.y - tickOuter))

ticks.move(to: CGPoint(x: center.x - tickOuter, y: center.y))
ticks.line(to: CGPoint(x: center.x - tickInner, y: center.y))

ticks.move(to: CGPoint(x: center.x + tickInner, y: center.y))
ticks.line(to: CGPoint(x: center.x + tickOuter, y: center.y))

accentBright.setStroke()
ticks.stroke()

// Center dot (r = 2.3)
let dotRadius: CGFloat = 2.35 * emblemScale
let dotRect = CGRect(
    x: center.x - dotRadius,
    y: center.y - dotRadius,
    width: dotRadius * 2,
    height: dotRadius * 2
)
let dotPath = NSBezierPath(ovalIn: dotRect)
accentBright.setFill()
dotPath.fill()

cg.restoreGState()
NSGraphicsContext.restoreGraphicsState()

guard let pngData = bitmap.representation(using: .png, properties: [:]) else {
    fputs("Failed to encode PNG\n", stderr)
    exit(1)
}

do {
    try pngData.write(to: URL(fileURLWithPath: outputPath))
} catch {
    fputs("Failed to write PNG: \(error)\n", stderr)
    exit(1)
}
