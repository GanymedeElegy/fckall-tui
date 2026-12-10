import Cocoa

guard CommandLine.arguments.count == 2 else {
    fputs("Usage: generate_icon_candidates.swift <output_dir>\n", stderr)
    exit(1)
}

let outputDir = CommandLine.arguments[1]
try FileManager.default.createDirectory(atPath: outputDir, withIntermediateDirectories: true, attributes: nil)

let canvasSize: CGFloat = 1024
let inset: CGFloat = 96
let tileRect = CGRect(x: inset, y: inset, width: canvasSize - inset * 2, height: canvasSize - inset * 2)
let cornerRadius: CGFloat = 185

func renderIcon(to filename: String, drawContent: (CGContext, CGRect) -> Void) {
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

    // macOS ambient shadow
    cg.saveGState()
    cg.setShadow(
        offset: CGSize(width: 0, height: -18),
        blur: 34,
        color: NSColor(calibratedWhite: 0, alpha: 0.45).cgColor
    )
    NSColor.black.setFill()
    tilePath.fill()
    cg.restoreGState()

    // Clip to squircle and draw candidate artwork
    cg.saveGState()
    tilePath.addClip()
    drawContent(cg, tileRect)
    cg.restoreGState()

    NSGraphicsContext.restoreGraphicsState()

    guard let pngData = bitmap.representation(using: .png, properties: [:]) else {
        fputs("Failed to encode PNG\n", stderr)
        exit(1)
    }

    let outURL = URL(fileURLWithPath: outputDir).appendingPathComponent(filename)
    do {
        try pngData.write(to: outURL)
        print("Generated: \(outURL.path)")
    } catch {
        fputs("Failed to write \(outURL.path): \(error)\n", stderr)
        exit(1)
    }
}

func makeFont(size: CGFloat, weight: NSFont.Weight, monospaced: Bool = false) -> NSFont {
    if monospaced {
        return NSFont.monospacedSystemFont(ofSize: size, weight: weight)
    }
    return NSFont.systemFont(ofSize: size, weight: weight)
}

func drawCenteredText(
    _ text: String,
    in rect: CGRect,
    font: NSFont,
    color: NSColor,
    kern: CGFloat = 0
) {
    let style = NSMutableParagraphStyle()
    style.alignment = .center
    let attrs: [NSAttributedString.Key: Any] = [
        .font: font,
        .foregroundColor: color,
        .paragraphStyle: style,
        .kern: kern
    ]
    let str = NSAttributedString(string: text, attributes: attrs)
    let size = str.size()
    let drawRect = CGRect(
        x: rect.midX - size.width / 2,
        y: rect.midY - size.height / 2,
        width: size.width,
        height: size.height
    )
    str.draw(in: drawRect)
}

// ============================================================================
// Candidate 1: "Brutalist Sharp Stamp" — Matte carbon + bold crimson "#" + "F#CK / ALL"
// Minimalist, bold, punchy, reads unmistakably even at 32px in Dock.
// ============================================================================
renderIcon(to: "01_brutalist_stamp.png") { cg, tile in
    // Deep matte obsidian gradient
    let bg = NSGradient(
        starting: NSColor(calibratedRed: 0.11, green: 0.11, blue: 0.125, alpha: 1.0),
        ending: NSColor(calibratedRed: 0.045, green: 0.045, blue: 0.055, alpha: 1.0)
    )
    bg?.draw(in: tile, angle: -90)

    // Subtle crimson ambient glow from upper-right
    if let glow = NSGradient(
        starting: NSColor(calibratedRed: 0.96, green: 0.22, blue: 0.26, alpha: 0.26),
        ending: NSColor(calibratedRed: 0.96, green: 0.22, blue: 0.26, alpha: 0.0)
    ) {
        let gCenter = CGPoint(x: tile.maxX - 180, y: tile.maxY - 190)
        glow.draw(fromCenter: gCenter, radius: 0, toCenter: gCenter, radius: 420, options: [])
    }

    // Precision grid lines (very subtle editorial discipline feel)
    cg.saveGState()
    NSColor(calibratedWhite: 1.0, alpha: 0.04).setStroke()
    let grid = NSBezierPath()
    grid.lineWidth = 2
    for step in stride(from: tile.minX + 104, to: tile.maxX, by: 104) {
        grid.move(to: CGPoint(x: step, y: tile.minY))
        grid.line(to: CGPoint(x: step, y: tile.maxY))
    }
    for step in stride(from: tile.minY + 104, to: tile.maxY, by: 104) {
        grid.move(to: CGPoint(x: tile.minX, y: step))
        grid.line(to: CGPoint(x: tile.maxX, y: step))
    }
    grid.stroke()
    cg.restoreGState()

    // Heavy diagonal crimson slash accent behind the typography
    cg.saveGState()
    let slash = NSBezierPath()
    slash.move(to: CGPoint(x: tile.minX + 125, y: tile.minY + 125))
    slash.line(to: CGPoint(x: tile.maxX - 125, y: tile.maxY - 125))
    slash.lineWidth = 26
    slash.lineCapStyle = .round
    NSColor(calibratedRed: 0.95, green: 0.20, blue: 0.24, alpha: 0.28).setStroke()
    slash.stroke()
    cg.restoreGState()

    // Big bold "F#CK" with crimson "#"
    let fckFont = makeFont(size: 220, weight: .black)
    let fckText = NSMutableAttributedString(string: "F#CK")
    let fckStyle = NSMutableParagraphStyle()
    fckStyle.alignment = .center
    let baseAttrs: [NSAttributedString.Key: Any] = [
        .font: fckFont,
        .foregroundColor: NSColor(calibratedRed: 0.96, green: 0.95, blue: 0.93, alpha: 1.0),
        .paragraphStyle: fckStyle,
        .kern: -4.0
    ]
    fckText.addAttributes(baseAttrs, range: NSRange(location: 0, length: 4))
    fckText.addAttribute(
        .foregroundColor,
        value: NSColor(calibratedRed: 0.98, green: 0.24, blue: 0.28, alpha: 1.0),
        range: NSRange(location: 1, length: 1)
    )
    let fckSize = fckText.size()
    cg.saveGState()
    cg.setShadow(offset: CGSize(width: 0, height: -8), blur: 18, color: NSColor(calibratedWhite: 0, alpha: 0.55).cgColor)
    fckText.draw(in: CGRect(
        x: tile.midX - fckSize.width / 2,
        y: tile.midY + 20,
        width: fckSize.width,
        height: fckSize.height
    ))
    cg.restoreGState()

    // Horizontal red accent rule
    let barW: CGFloat = 530
    let barRect = CGRect(x: tile.midX - barW / 2, y: tile.midY - 12, width: barW, height: 14)
    let barPath = NSBezierPath(roundedRect: barRect, xRadius: 7, yRadius: 7)
    NSColor(calibratedRed: 0.96, green: 0.23, blue: 0.27, alpha: 1.0).setFill()
    barPath.fill()

    // Crisp wide-tracked "ALL" below rule
    drawCenteredText(
        "ALL",
        in: CGRect(x: tile.minX, y: tile.minY + 130, width: tile.width, height: 220),
        font: makeFont(size: 190, weight: .heavy),
        color: NSColor(calibratedRed: 0.94, green: 0.92, blue: 0.89, alpha: 1.0),
        kern: 28.0
    )

    // Subtle crisp inner hairline
    let border = NSBezierPath(roundedRect: tile.insetBy(dx: 4, dy: 4), xRadius: cornerRadius - 4, yRadius: cornerRadius - 4)
    border.lineWidth = 4
    NSColor(calibratedWhite: 1.0, alpha: 0.14).setStroke()
    border.stroke()
}

// ============================================================================
// Candidate 2: "Obsidian Gold Calendar-Crosshair" — Evolves user's image.png
// calendar + checkmark motif into the app's dark-slate & warm-gold aesthetic
// with a bold metallic ring & precision check mark.
// ============================================================================
renderIcon(to: "02_obsidian_gold_check.png") { cg, tile in
    // Dark midnight slate gradient (matches app's --hero / --bg palette)
    let bg = NSGradient(
        starting: NSColor(calibratedRed: 0.145, green: 0.157, blue: 0.215, alpha: 1.0),
        ending: NSColor(calibratedRed: 0.055, green: 0.059, blue: 0.078, alpha: 1.0)
    )
    bg?.draw(in: tile, angle: -90)

    // Warm champagne-gold radial halo
    if let glow = NSGradient(
        starting: NSColor(calibratedRed: 0.941, green: 0.761, blue: 0.455, alpha: 0.28),
        ending: NSColor(calibratedRed: 0.941, green: 0.761, blue: 0.455, alpha: 0.0)
    ) {
        let c = CGPoint(x: tile.midX, y: tile.midY - 20)
        glow.draw(fromCenter: c, radius: 0, toCenter: c, radius: 390, options: [])
    }

    // Calendar sheet card inside tile
    let cardW: CGFloat = 510
    let cardH: CGFloat = 460
    let cardRect = CGRect(
        x: tile.midX - cardW / 2,
        y: tile.midY - cardH / 2 - 22,
        width: cardW,
        height: cardH
    )
    let cardPath = NSBezierPath(roundedRect: cardRect, xRadius: 72, yRadius: 72)

    // Card drop shadow & fill
    cg.saveGState()
    cg.setShadow(offset: CGSize(width: 0, height: -18), blur: 32, color: NSColor(calibratedWhite: 0, alpha: 0.55).cgColor)
    NSColor(calibratedRed: 0.09, green: 0.098, blue: 0.13, alpha: 1.0).setFill()
    cardPath.fill()
    cg.restoreGState()

    // Card header band (warm amber-gold gradient)
    cg.saveGState()
    cardPath.addClip()
    let headerH: CGFloat = 128
    let headerRect = CGRect(x: cardRect.minX, y: cardRect.maxY - headerH, width: cardRect.width, height: headerH)
    let headerGrad = NSGradient(
        starting: NSColor(calibratedRed: 0.965, green: 0.82, blue: 0.54, alpha: 1.0),
        ending: NSColor(calibratedRed: 0.84, green: 0.62, blue: 0.30, alpha: 1.0)
    )
    headerGrad?.draw(in: headerRect, angle: -90)

    // Subtle dark divider under header
    NSColor(calibratedRed: 0.05, green: 0.055, blue: 0.075, alpha: 0.45).setFill()
    NSBezierPath(rect: CGRect(x: cardRect.minX, y: cardRect.maxY - headerH - 4, width: cardRect.width, height: 4)).fill()
    cg.restoreGState()

    // Crisp gold outline around calendar card
    cardPath.lineWidth = 10
    NSColor(calibratedRed: 0.941, green: 0.761, blue: 0.455, alpha: 0.78).setStroke()
    cardPath.stroke()

    // Two metallic calendar rings on top
    let ringW: CGFloat = 46
    let ringH: CGFloat = 114
    let ringY = cardRect.maxY - 54
    for offsetX in [-132.0, 132.0] as [CGFloat] {
        let rRect = CGRect(x: tile.midX + offsetX - ringW / 2, y: ringY, width: ringW, height: ringH)
        let rPath = NSBezierPath(roundedRect: rRect, xRadius: ringW / 2, yRadius: ringW / 2)
        cg.saveGState()
        cg.setShadow(offset: CGSize(width: 0, height: -6), blur: 12, color: NSColor(calibratedWhite: 0, alpha: 0.5).cgColor)
        NSColor(calibratedRed: 0.97, green: 0.94, blue: 0.87, alpha: 1.0).setFill()
        rPath.fill()
        cg.restoreGState()
    }

    // Bold golden checkmark in center of card body
    let bodyMidY = cardRect.minY + (cardRect.height - headerH) / 2
    let check = NSBezierPath()
    check.move(to: CGPoint(x: tile.midX - 110, y: bodyMidY + 6))
    check.line(to: CGPoint(x: tile.midX - 28, y: bodyMidY - 76))
    check.line(to: CGPoint(x: tile.midX + 118, y: bodyMidY + 76))
    check.lineWidth = 44
    check.lineCapStyle = .round
    check.lineJoinStyle = .round

    cg.saveGState()
    cg.setShadow(offset: CGSize(width: 0, height: -8), blur: 20, color: NSColor(calibratedRed: 0.94, green: 0.76, blue: 0.45, alpha: 0.35).cgColor)
    NSColor(calibratedRed: 0.97, green: 0.85, blue: 0.58, alpha: 1.0).setStroke()
    check.stroke()
    cg.restoreGState()

    // Subtle inner hairline on tile
    let border = NSBezierPath(roundedRect: tile.insetBy(dx: 5, dy: 5), xRadius: cornerRadius - 4, yRadius: cornerRadius - 4)
    border.lineWidth = 4
    NSColor(calibratedRed: 0.941, green: 0.761, blue: 0.455, alpha: 0.30).setStroke()
    border.stroke()
}

// ============================================================================
// Candidate 3: "Strike-Through Discipline" — Sharp geometric "#" monogram built
// from crossed razor bars + glowing emerald/amber checkmark strike on deep charcoal.
// ============================================================================
renderIcon(to: "03_hashtag_discipline.png") { cg, tile in
    // Rich dark graphite to near-black diagonal gradient
    let bg = NSGradient(
        starting: NSColor(calibratedRed: 0.125, green: 0.135, blue: 0.155, alpha: 1.0),
        ending: NSColor(calibratedRed: 0.035, green: 0.039, blue: 0.047, alpha: 1.0)
    )
    bg?.draw(in: tile, angle: -45)

    // Radial amber-orange spark in center
    if let glow = NSGradient(
        starting: NSColor(calibratedRed: 1.0, green: 0.58, blue: 0.18, alpha: 0.25),
        ending: NSColor(calibratedRed: 1.0, green: 0.58, blue: 0.18, alpha: 0.0)
    ) {
        let c = CGPoint(x: tile.midX, y: tile.midY)
        glow.draw(fromCenter: c, radius: 0, toCenter: c, radius: 390, options: [])
    }

    // Subtle outer circular compass ring (nod to discipline / target)
    let ringR: CGFloat = 335
    let ringRect = CGRect(x: tile.midX - ringR, y: tile.midY - ringR, width: ringR * 2, height: ringR * 2)
    let ring = NSBezierPath(ovalIn: ringRect)
    ring.lineWidth = 6
    NSColor(calibratedWhite: 1.0, alpha: 0.10).setStroke()
    ring.stroke()

    // Bold slanted "#" glyph constructed from 4 crisp geometric bars
    let cx = tile.midX
    let cy = tile.midY + 12
    let slant: CGFloat = 34
    let barThickness: CGFloat = 54

    func drawBar(from p1: CGPoint, to p2: CGPoint, color: NSColor) {
        let p = NSBezierPath()
        p.move(to: p1)
        p.line(to: p2)
        p.lineWidth = barThickness
        p.lineCapStyle = .round
        color.setStroke()
        p.stroke()
    }

    cg.saveGState()
    cg.setShadow(offset: CGSize(width: 0, height: -12), blur: 24, color: NSColor(calibratedWhite: 0, alpha: 0.55).cgColor)

    let offWhite = NSColor(calibratedRed: 0.95, green: 0.94, blue: 0.92, alpha: 1.0)
    let flameOrange = NSColor(calibratedRed: 1.0, green: 0.46, blue: 0.16, alpha: 1.0)

    // Vertical slanted pillars
    drawBar(
        from: CGPoint(x: cx - 108 - slant, y: cy - 220),
        to: CGPoint(x: cx - 108 + slant, y: cy + 220),
        color: offWhite
    )
    drawBar(
        from: CGPoint(x: cx + 108 - slant, y: cy - 220),
        to: CGPoint(x: cx + 108 + slant, y: cy + 220),
        color: offWhite
    )

    // Horizontal crossbars in vivid electric amber-orange
    drawBar(
        from: CGPoint(x: cx - 230, y: cy + 90),
        to: CGPoint(x: cx + 230, y: cy + 90),
        color: flameOrange
    )
    drawBar(
        from: CGPoint(x: cx - 230, y: cy - 90),
        to: CGPoint(x: cx + 230, y: cy - 90),
        color: flameOrange
    )
    cg.restoreGState()

    // Small crisp "F#CK ALL" micro-badge at bottom center of tile
    let badgeW: CGFloat = 186
    let badgeH: CGFloat = 52
    let badgeRect = CGRect(x: cx - badgeW / 2, y: tile.minY + 56, width: badgeW, height: badgeH)
    let badgePath = NSBezierPath(roundedRect: badgeRect, xRadius: 26, yRadius: 26)
    NSColor(calibratedRed: 0.08, green: 0.085, blue: 0.10, alpha: 0.95).setFill()
    badgePath.fill()
    badgePath.lineWidth = 2.5
    NSColor(calibratedRed: 1.0, green: 0.54, blue: 0.24, alpha: 0.65).setStroke()
    badgePath.stroke()

    drawCenteredText(
        "F#CK ALL",
        in: badgeRect,
        font: makeFont(size: 24, weight: .bold, monospaced: true),
        color: NSColor(calibratedRed: 0.96, green: 0.94, blue: 0.90, alpha: 0.95),
        kern: 1.5
    )

    // Crisp inner hairline
    let border = NSBezierPath(roundedRect: tile.insetBy(dx: 4, dy: 4), xRadius: cornerRadius - 4, yRadius: cornerRadius - 4)
    border.lineWidth = 4
    NSColor(calibratedWhite: 1.0, alpha: 0.13).setStroke()
    border.stroke()
}
