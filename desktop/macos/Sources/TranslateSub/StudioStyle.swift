import SwiftUI

enum StudioStyle {
    static let base = Color(red: 17 / 255.0, green: 17 / 255.0, blue: 20 / 255.0)
    static let surface = Color(red: 32 / 255.0, green: 32 / 255.0, blue: 36 / 255.0)
    static let raised = Color(red: 44 / 255.0, green: 44 / 255.0, blue: 49 / 255.0)
    static let accent = Color(red: 1, green: 83 / 255.0, blue: 109 / 255.0)
    static let primaryButtonStart = Color(red: 199 / 255.0, green: 35 / 255.0, blue: 73 / 255.0)
    static let primaryButtonEnd = Color(red: 170 / 255.0, green: 20 / 255.0, blue: 57 / 255.0)
    static let muted = Color(red: 171 / 255.0, green: 171 / 255.0, blue: 180 / 255.0)
    static let line = Color.white.opacity(0.10)
    static let positive = Color(red: 89 / 255.0, green: 216 / 255.0, blue: 171 / 255.0)
    static let display = Font.system(size: 33, weight: .bold)
    static let heading = Font.system(size: 19, weight: .semibold)
}

extension View {
    func studioPanel(radius: CGFloat = 18) -> some View {
        let shape = RoundedRectangle(cornerRadius: radius, style: .continuous)
        return background(StudioStyle.surface, in: shape)
            .overlay { shape.strokeBorder(StudioStyle.line, lineWidth: 1) }
    }
}

struct StudioPrimaryButtonStyle: ButtonStyle {
    func makeBody(configuration: Configuration) -> some View {
        StudioButtonSurface(label: configuration.label, pressed: configuration.isPressed, primary: true)
    }
}

struct StudioQuietButtonStyle: ButtonStyle {
    func makeBody(configuration: Configuration) -> some View {
        StudioButtonSurface(label: configuration.label, pressed: configuration.isPressed, primary: false)
    }
}

private struct StudioButtonSurface<Label: View>: View {
    let label: Label
    let pressed: Bool
    let primary: Bool
    @Environment(\.isEnabled) private var enabled
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    @State private var hovering = false

    var body: some View {
        let shape = RoundedRectangle(cornerRadius: 12, style: .continuous)
        label
            .font(.system(size: primary ? 15 : 13, weight: .semibold))
            .foregroundStyle(enabled ? Color.white : StudioStyle.muted)
            .padding(.horizontal, primary ? 19 : 14)
            .padding(.vertical, primary ? 12 : 9)
            .background {
                if primary {
                    shape.fill(
                        LinearGradient(
                            colors: enabled
                                ? [StudioStyle.primaryButtonStart, StudioStyle.primaryButtonEnd]
                                : [StudioStyle.raised, StudioStyle.raised],
                            startPoint: .topLeading, endPoint: .bottomTrailing
                        )
                    )
                } else {
                    shape.fill(Color.white.opacity(enabled && hovering ? 0.13 : 0.07))
                }
            }
            .overlay {
                shape.strokeBorder(Color.white.opacity(enabled && hovering ? 0.25 : 0.10), lineWidth: 1)
            }
            .brightness(enabled && hovering && !pressed ? 0.035 : 0)
            .scaleEffect(enabled && pressed && !reduceMotion ? 0.97 : 1)
            .opacity(enabled && pressed ? 0.82 : 1)
            .contentShape(shape)
            .onHover { hovering = $0 }
            .animation(reduceMotion ? nil : .easeOut(duration: 0.16), value: hovering)
            .animation(reduceMotion ? nil : .easeOut(duration: 0.12), value: pressed)
    }
}

struct StudioMark: View {
    let size: CGFloat

    var body: some View {
        let shape = RoundedRectangle(cornerRadius: size * 0.24, style: .continuous)
        ZStack {
            shape.fill(
                LinearGradient(
                    colors: [Color(red: 1, green: 0.46, blue: 0.48), StudioStyle.accent,
                             Color(red: 0.76, green: 0.17, blue: 0.33)],
                    startPoint: .topLeading, endPoint: .bottomTrailing
                )
            )
            shape.fill(
                RadialGradient(colors: [.white.opacity(0.28), .clear],
                               center: .topLeading, startRadius: 0, endRadius: size * 0.82)
            )
            shape.strokeBorder(.white.opacity(0.20), lineWidth: 1)
            StudioWaveGlyph()
                .stroke(.white, style: StrokeStyle(lineWidth: 2, lineCap: .round, lineJoin: .round))
                .frame(width: size * 0.65, height: size * 0.65)
                .shadow(color: .white.opacity(0.25), radius: 3)
        }
        .frame(width: size, height: size)
        .accessibilityHidden(true)
    }
}

private struct StudioWaveGlyph: Shape {
    func path(in rect: CGRect) -> Path {
        let w = rect.width
        let h = rect.height
        var path = Path()
        for (x, height) in [(0.12, 0.18), (0.31, 0.38), (0.50, 0.55), (0.69, 0.32), (0.88, 0.14)] {
            path.move(to: CGPoint(x: w * x, y: h * (0.39 - height / 2)))
            path.addLine(to: CGPoint(x: w * x, y: h * (0.39 + height / 2)))
        }
        path.move(to: CGPoint(x: w * 0.12, y: h * 0.77))
        path.addLine(to: CGPoint(x: w * 0.12, y: h * 0.89))
        path.addLine(to: CGPoint(x: w * 0.88, y: h * 0.89))
        path.addLine(to: CGPoint(x: w * 0.88, y: h * 0.77))
        return path
    }
}
