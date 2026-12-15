// Build-time AppKit drawing. No helper code ships in the application.
import AppKit

let args = CommandLine.arguments
guard args.count == 4 else { exit(2) }
let op = args[1], volumeRoot = URL(fileURLWithPath: args[2])
let destination = URL(fileURLWithPath: args[3])
_ = NSApplication.shared
let guideURL = volumeRoot.appendingPathComponent("安装说明.rtf")

func png(width: Int, height: Int, draw: () throws -> Void) throws {
    guard let rep = NSBitmapImageRep(bitmapDataPlanes: nil, pixelsWide: width,
                                    pixelsHigh: height, bitsPerSample: 8,
                                    samplesPerPixel: 4, hasAlpha: true, isPlanar: false,
                                    colorSpaceName: .deviceRGB, bytesPerRow: 0, bitsPerPixel: 0),
          let context = NSGraphicsContext(bitmapImageRep: rep) else { exit(3) }
    NSGraphicsContext.saveGraphicsState()
    defer { NSGraphicsContext.restoreGraphicsState() }
    NSGraphicsContext.current = context
    try draw()
    context.flushGraphics()
    guard let data = rep.representation(using: .png, properties: [:]) else { exit(4) }
    try data.write(to: destination, options: .withoutOverwriting)
}

switch op {
case "prepare":
    // Keep the icon & file-label area clear for Finder in both appearance modes.
    try png(width: 680, height: 420) {
        let blue = NSColor(srgbRed: 0.05, green: 0.31, blue: 0.57, alpha: 1)
        NSColor(srgbRed: 0.90, green: 0.94, blue: 0.98, alpha: 1).setFill()
        NSBezierPath(rect: NSRect(x: 0, y: 0, width: 680, height: 420)).fill()
        func title(_ text: String, _ y: CGFloat, _ size: CGFloat) {
            let attrs: [NSAttributedString.Key: Any] = [.foregroundColor: blue,
              .font: NSFont.systemFont(ofSize: size, weight: .semibold)]
            let x = (680 - (text as NSString).size(withAttributes: attrs).width) / 2
            (text as NSString).draw(at: NSPoint(x: x, y: y), withAttributes: attrs)
        }
        title("安装 LifeLog", 352, 26)
        title("退出旧版后，将左侧应用拖到右侧「应用程序」，升级时选择「替换」。", 317, 15)
        title("⟶", 205, 44)
    }
    let content = NSMutableAttributedString(string: "")
    func add(_ text: String, _ size: CGFloat, _ weight: NSFont.Weight) {
        content.append(NSAttributedString(string: text + "\n\n", attributes: [
            .font: NSFont.systemFont(ofSize: size, weight: weight),
            .foregroundColor: NSColor.black]))
    }
    add("安装 LifeLog  ·  候选版", 24, .bold)
    add("Apple Silicon  /  macOS 26 或更高版本", 15, .semibold)
    add("1   等待后台任务结束，锁定资料库并正常退出所有旧版。升级前请先验证独立备份。", 16, .regular)
    add("2   将 LifeLog 拖入「应用程序」。如已安装，选择「替换」，不要保留两份。", 16, .regular)
    add("3   推出磁盘映像，从 /Applications/LifeLog.app 打开，核对运行版本及资料。不要直接在磁盘映像中运行。", 16, .regular)
    add("此候选版仅临时签名，未经 Apple 公证。如果系统阻止打开，请停止安装，勿关闭系统安全保护。", 15, .semibold)
    let rtf = try content.data(from: NSRange(location: 0, length: content.length),
                               documentAttributes: [.documentType: NSAttributedString.DocumentType.rtf])
    try rtf.write(to: guideURL, options: .withoutOverwriting)
case "guide":
    // Render only the exact RTF reopened from the final read-only volume. Never call it Finder.
    let content = try NSAttributedString(url: guideURL, options: [:], documentAttributes: nil)
    try png(width: 680, height: 530) {
        NSColor.white.setFill()
        NSBezierPath(rect: NSRect(x: 0, y: 0, width: 680, height: 530)).fill()
        let options: NSString.DrawingOptions = [.usesLineFragmentOrigin, .usesFontLeading]
        let measured = content.boundingRect(with: NSSize(width: 600, height: 2000), options: options)
        guard measured.height <= 450 else { exit(5) }
        content.draw(with: NSRect(x: 40, y: 40, width: 600, height: 450), options: options)
    }
case "window":
    // No permission request, title guessing, desktop capture or Apple Events.
    guard CGPreflightScreenCaptureAccess(),
          let windows = CGWindowListCopyWindowInfo([.optionOnScreenOnly, .excludeDesktopElements],
                                                     kCGNullWindowID) as? [[String: Any]] else { exit(6) }
    let candidates = windows.filter {
        ($0[kCGWindowOwnerName as String] as? String) == "Finder" &&
        ($0[kCGWindowLayer as String] as? Int) == 0 &&
        ($0[kCGWindowName as String] as? String) == volumeRoot.lastPathComponent
    }
    guard candidates.count == 1, let id = candidates[0][kCGWindowNumber as String] as? UInt32,
          id > 0 else { exit(7) }
    print(id)
default:
    exit(2)
}
