import SwiftUI
import AppKit
import AVFoundation
import Combine

@MainActor
enum TaskArtwork {
    private static let cache: NSCache<NSString, NSImage> = {
        let cache = NSCache<NSString, NSImage>()
        cache.totalCostLimit = 24 * 1024 * 1024
        return cache
    }()
    private static var pending = Set<String>()
    fileprivate static let updated = Notification.Name("TaskArtworkUpdated")

    static func image(for id: String) -> NSImage? {
        cache.object(forKey: id as NSString)
    }

    static func capture(_ url: URL, for id: String) {
        guard url.isFileURL, image(for: id) == nil, pending.insert(id).inserted else { return }
        Task {
            defer { pending.remove(id) }
            let generator = AVAssetImageGenerator(asset: AVURLAsset(url: url))
            generator.appliesPreferredTrackTransform = true
            generator.maximumSize = CGSize(width: 960, height: 600)
            let frame = (try? await generator.image(at: CMTime(seconds: 1, preferredTimescale: 600)))
            let fallback = frame == nil ? (try? await generator.image(at: .zero)) : nil
            guard let cgImage = (frame ?? fallback)?.image else { return }
            let image = NSImage(cgImage: cgImage, size: .zero)
            cache.setObject(image, forKey: id as NSString, cost: cgImage.bytesPerRow * cgImage.height)
            NotificationCenter.default.post(name: updated, object: id)
        }
    }
}

struct TaskPoster<Placeholder: View>: View {
    let id: String
    @ViewBuilder let placeholder: () -> Placeholder
    @State private var thumbnail: NSImage?

    var body: some View {
        GeometryReader { geometry in
            if let thumbnail = thumbnail ?? TaskArtwork.image(for: id) {
                Image(nsImage: thumbnail)
                    .resizable()
                    .scaledToFill()
                    .frame(width: geometry.size.width, height: geometry.size.height)
                    .clipped()
            } else {
                placeholder()
            }
        }
        .clipped()
        .onAppear { thumbnail = TaskArtwork.image(for: id) }
        .onChange(of: id) { _, newID in thumbnail = TaskArtwork.image(for: newID) }
        .onReceive(NotificationCenter.default.publisher(for: TaskArtwork.updated)) { notification in
            guard let updatedID = notification.object as? String, updatedID == id else { return }
            thumbnail = TaskArtwork.image(for: id)
        }
    }
}
