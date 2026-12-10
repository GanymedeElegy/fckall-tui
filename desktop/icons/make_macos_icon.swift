import Cocoa

guard CommandLine.arguments.count == 3 else {
    fputs("Usage: make_macos_icon.swift <input_image_path> <output_png_path>\n", stderr)
    exit(1)
}

let inputPath = CommandLine.arguments[1]
let outputPath = CommandLine.arguments[2]

guard let sourceImage = NSImage(contentsOfFile: inputPath),
      let sourceCG = sourceImage.cgImage(forProposedRect: nil, context: nil, hints: nil) else {
    fputs("Failed to load image at \(inputPath)\n", stderr)
    exit(1)
}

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
cg.interpolationQuality = .high

// macOS Big Sur / Monterey icon grid: ~96px inset on 1024px canvas, ~185px corner radius.
let inset: CGFloat = 96
let tileRect = CGRect(x: inset, y: inset, width: canvasSize - inset * 2, height: canvasSize - inset * 2)
let cornerRadius: CGFloat = 185
let tilePath = NSBezierPath(roundedRect: tileRect, xRadius: cornerRadius, yRadius: cornerRadius)

// Soft macOS dock/app-grid drop shadow.
cg.saveGState()
cg.setShadow(
    offset: CGSize(width: 0, height: -16),
    blur: 30,
    color: NSColor(calibratedWhite: 0, alpha: 0.42).cgColor
)
NSColor.black.setFill()
tilePath.fill()
cg.restoreGState()

// Clip to squircle and draw source image with aspect-fill.
cg.saveGState()
tilePath.addClip()

let srcW = CGFloat(sourceCG.width)
let srcH = CGFloat(sourceCG.height)
let scale = max(tileRect.width / srcW, tileRect.height / srcH)
let drawW = srcW * scale
let drawH = srcH * scale
let drawRect = CGRect(
    x: tileRect.midX - drawW / 2,
    y: tileRect.midY - drawH / 2,
    width: drawW,
    height: drawH
)
cg.draw(sourceCG, in: drawRect)

// Subtle inner hairline so dark icons remain defined on dark wallpapers/Dock.
let borderRect = tileRect.insetBy(dx: 2.5, dy: 2.5)
let borderPath = NSBezierPath(roundedRect: borderRect, xRadius: cornerRadius - 2, yRadius: cornerRadius - 2)
borderPath.lineWidth = 4
NSColor(calibratedWhite: 1.0, alpha: 0.14).setStroke()
borderPath.stroke()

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
