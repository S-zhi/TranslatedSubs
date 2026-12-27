import AppKit
import Foundation

// Run with: swift desktop/macos/Art/GenerateIcon.swift
let directory = URL(fileURLWithPath: #filePath).deletingLastPathComponent()
let temporary = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
let iconset = temporary.appendingPathComponent("AppIcon.iconset")
try FileManager.default.createDirectory(at: iconset, withIntermediateDirectories: true)
defer { try? FileManager.default.removeItem(at: temporary) }

func color(_ r: CGFloat, _ g: CGFloat, _ b: CGFloat, _ a: CGFloat = 1) -> NSColor {
    NSColor(srgbRed: r, green: g, blue: b, alpha: a)
}

func gradient(_ colors: [NSColor], from: NSPoint, to: NSPoint, in path: NSBezierPath) {
    NSGraphicsContext.saveGraphicsState()
    path.addClip()
    NSGradient(colors: colors)!.draw(from: from, to: to, options: [.drawsBeforeStartingLocation, .drawsAfterEndingLocation])
    NSGraphicsContext.restoreGraphicsState()
}

func render(_ pixels: Int, to url: URL) throws {
    let bitmap = NSBitmapImageRep(bitmapDataPlanes: nil, pixelsWide: pixels, pixelsHigh: pixels,
                                  bitsPerSample: 8, samplesPerPixel: 4, hasAlpha: true, isPlanar: false,
                                  colorSpaceName: .deviceRGB, bytesPerRow: 0, bitsPerPixel: 0)!
    NSGraphicsContext.saveGraphicsState()
    NSGraphicsContext.current = NSGraphicsContext(bitmapImageRep: bitmap)
    let context = NSGraphicsContext.current!.cgContext
    context.scaleBy(x: CGFloat(pixels) / 1024, y: CGFloat(pixels) / 1024)
    let tile = NSBezierPath(roundedRect: NSRect(x: 100, y: 100, width: 824, height: 824),
                            xRadius: 194, yRadius: 194)
    gradient([color(1, 0.49, 0.48), color(1, 0.32, 0.43), color(0.68, 0.13, 0.29)],
             from: NSPoint(x: 180, y: 920), to: NSPoint(x: 850, y: 100), in: tile)
    NSGraphicsContext.saveGraphicsState()
    tile.addClip()
    NSGradient(colors: [color(1, 0.82, 0.73, 0.38), color(1, 0.64, 0.58, 0)])!
        .draw(fromCenter: NSPoint(x: 260, y: 930), radius: 0,
              toCenter: NSPoint(x: 260, y: 930), radius: 650,
              options: [.drawsBeforeStartingLocation, .drawsAfterEndingLocation])
    NSGraphicsContext.restoreGraphicsState()
    color(1, 0.87, 0.82, 0.42).setStroke()
    let edge = NSBezierPath(roundedRect: NSRect(x: 101.5, y: 101.5, width: 821, height: 821),
                            xRadius: 193, yRadius: 193)
    edge.lineWidth = 3
    edge.stroke()

    let glyph = NSBezierPath()
    glyph.lineCapStyle = .round
    glyph.lineJoinStyle = .round
    glyph.lineWidth = 23
    // Match StudioMark's five bars and subtitle bracket in a shared coordinate system.
    let originX: CGFloat = 248
    let originY: CGFloat = 238
    let size: CGFloat = 528
    for (x, height) in [(0.12, 0.18), (0.31, 0.38), (0.50, 0.55), (0.69, 0.32), (0.88, 0.14)] as [(CGFloat, CGFloat)] {
        glyph.move(to: NSPoint(x: originX + size * x, y: originY + size * (1 - 0.39 + height / 2)))
        glyph.line(to: NSPoint(x: originX + size * x, y: originY + size * (1 - 0.39 - height / 2)))
    }
    glyph.move(to: NSPoint(x: originX + size * 0.12, y: originY + size * 0.23))
    glyph.line(to: NSPoint(x: originX + size * 0.12, y: originY + size * 0.11))
    glyph.line(to: NSPoint(x: originX + size * 0.88, y: originY + size * 0.11))
    glyph.line(to: NSPoint(x: originX + size * 0.88, y: originY + size * 0.23))
    NSGraphicsContext.saveGraphicsState()
    let shadow = NSShadow()
    shadow.shadowColor = color(0.40, 0.05, 0.17, 0.32)
    shadow.shadowBlurRadius = 14
    shadow.shadowOffset = NSSize(width: 0, height: -7)
    shadow.set()
    NSColor.white.setStroke()
    glyph.stroke()
    NSGraphicsContext.restoreGraphicsState()
    NSGraphicsContext.restoreGraphicsState()
    try bitmap.representation(using: .png, properties: [:])!.write(to: url)
}

for points in [16, 32, 128, 256, 512] {
    for scale in [1, 2] {
        let suffix = scale == 2 ? "@2x" : ""
        try render(points * scale, to: iconset.appendingPathComponent("icon_\(points)x\(points)\(suffix).png"))
    }
}
let process = Process()
process.executableURL = URL(fileURLWithPath: "/usr/bin/iconutil")
process.arguments = ["-c", "icns", "-o", directory.appendingPathComponent("AppIcon.icns").path, iconset.path]
try process.run()
process.waitUntilExit()
guard process.terminationStatus == 0 else { fatalError("iconutil failed") }
