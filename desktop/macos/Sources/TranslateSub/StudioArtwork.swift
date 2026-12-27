import SwiftUI
import AppKit
import AVFoundation

struct StudioArtwork: View {
    private static let cover: NSImage? = {
        let developmentURL = URL(fileURLWithPath: #filePath)
            .deletingLastPathComponent()
            .deletingLastPathComponent()
            .deletingLastPathComponent()
            .appendingPathComponent("Art/StudioCover.jpg")
        let bundled = Bundle.main.url(forResource: "StudioCover", withExtension: "jpg")
        return [bundled, developmentURL].compactMap { $0 }
            .compactMap { NSImage(contentsOf: $0) }.first
    }()

    var body: some View {
        GeometryReader { geometry in
            if let cover = Self.cover {
                Image(nsImage: cover)
                    .resizable()
                    .scaledToFill()
                    .frame(width: geometry.size.width, height: geometry.size.height)
                    .clipped()
            } else {
                SunsetLandscape()
            }
        }
        .clipped()
        .accessibilityHidden(true)
    }
}

private struct SunsetLandscape: View {
    private func tone(_ red: Double, _ green: Double, _ blue: Double) -> Color {
        Color(red: red, green: green, blue: blue)
    }

    var body: some View {
        Canvas { context, size in
            let w = size.width
            let h = size.height
            let sky = Path(CGRect(origin: .zero, size: size))
            context.fill(sky, with: .linearGradient(
                Gradient(colors: [tone(0.10, 0.14, 0.23), tone(0.42, 0.29, 0.32),
                                  tone(0.92, 0.52, 0.35), tone(0.32, 0.26, 0.31)]),
                startPoint: .zero, endPoint: CGPoint(x: 0, y: h)))
            let sun = CGPoint(x: w * 0.78, y: h * 0.39)
            let radius = min(w, h) * 0.12
            context.fill(sky, with: .radialGradient(
                Gradient(colors: [tone(1, 0.70, 0.43).opacity(0.8), .clear]),
                center: sun, startRadius: 0, endRadius: radius * 3))
            let disc = Path(ellipseIn: CGRect(x: sun.x - radius, y: sun.y - radius,
                                               width: radius * 2, height: radius * 2))
            context.fill(disc, with: .color(tone(1, 0.79, 0.52)))
            let ridges: [[Double]] = [
                [0.58, 0.53, 0.57, 0.49, 0.56, 0.50, 0.56, 0.47, 0.54],
                [0.66, 0.60, 0.64, 0.56, 0.62, 0.57, 0.65, 0.59, 0.63],
                [0.76, 0.68, 0.72, 0.65, 0.70, 0.65, 0.72, 0.67, 0.74],
                [0.87, 0.77, 0.80, 0.73, 0.80, 0.76, 0.84, 0.78, 0.83]
            ]
            let colors = [tone(0.55, 0.37, 0.36), tone(0.37, 0.28, 0.31),
                          tone(0.23, 0.22, 0.27), tone(0.12, 0.16, 0.21)]
            for (index, ridge) in ridges.enumerated() {
                var path = Path()
                path.move(to: CGPoint(x: 0, y: h * ridge[0]))
                for point in 1..<ridge.count {
                    let x = w * Double(point) / Double(ridge.count - 1)
                    let previousX = w * Double(point - 1) / Double(ridge.count - 1)
                    path.addQuadCurve(to: CGPoint(x: x, y: h * ridge[point]),
                                      control: CGPoint(x: (x + previousX) / 2,
                                                       y: h * ridge[point - 1]))
                }
                path.addLine(to: CGPoint(x: w, y: h))
                path.addLine(to: CGPoint(x: 0, y: h))
                path.closeSubpath()
                context.fill(path, with: .linearGradient(
                    Gradient(colors: [colors[index], tone(0.09, 0.12, 0.17)]),
                    startPoint: CGPoint(x: 0, y: h * 0.45), endPoint: CGPoint(x: 0, y: h)))
            }
        }
    }
}

struct MovieStill: View {
    let url: URL
    @State private var image: NSImage?

    var body: some View {
        GeometryReader { geometry in
            ZStack {
                Color(red: 0.10, green: 0.10, blue: 0.12)
                if let image {
                    Image(nsImage: image)
                        .resizable()
                        .scaledToFill()
                        .frame(width: geometry.size.width, height: geometry.size.height)
                        .clipped()
                } else {
                    Image(systemName: "film")
                        .font(.system(size: 22))
                        .foregroundStyle(.secondary)
                }
            }
        }
        .clipped()
        .accessibilityHidden(true)
        .task(id: url) {
            image = nil
            let generator = AVAssetImageGenerator(asset: AVURLAsset(url: url))
            generator.appliesPreferredTrackTransform = true
            generator.maximumSize = CGSize(width: 1200, height: 800)
            if let frame = try? await generator.image(at: .zero), !Task.isCancelled {
                image = NSImage(cgImage: frame.image, size: .zero)
            }
        }
    }
}
