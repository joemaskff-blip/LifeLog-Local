// Render just the public SwiftUI view, never the desktop or a user's store.
import SwiftUI
import AppKit

@main
struct Preview {
    @MainActor static func main() throws {
        let app = NSApplication.shared
        app.setActivationPolicy(.regular)
        app.finishLaunching()
        app.activate(ignoringOtherApps: true)
        let log = Journal()
        log.inbox = "iCloud Drive / LifeLog / Demo"
        log.date = ISO8601DateFormatter().date(from: "2025-01-15T12:04:02Z")!
        log.tracking = true
        log.status = "模拟数据 · 仅供体验"
        let rect = NSRect(x:0,y:0,width:1040,height:720)
        let window = NSWindow(contentRect:rect,styleMask:[.titled,.closable,.miniaturizable,.resizable],backing:.buffered,defer:false)
        window.isReleasedWhenClosed = false
        window.title = "LifeLog Local"
        for (name, appearance) in [("timeline",NSAppearance.Name.aqua),("search",.darkAqua)] {
            log.query = name == "timeline" ? "" : "阅读"
            log.report = try JSONDecoder().decode(Report.self,from:Data(contentsOf:URL(fileURLWithPath:name+".json")))
            window.appearance = NSAppearance(named:appearance)
            let host = NSHostingView(rootView:Dashboard(log:log).background(Color(nsColor:.windowBackgroundColor)))
            host.frame = rect
            window.contentView = host
            window.center()
            window.makeKeyAndOrderFront(nil)
            window.makeFirstResponder(nil)
            RunLoop.main.run(until:Date(timeIntervalSinceNow:1))
            host.layoutSubtreeIfNeeded()
            window.display()
            let bitmap = host.bitmapImageRepForCachingDisplay(in:host.bounds)!
            host.cacheDisplay(in:host.bounds,to:bitmap)
            let data = bitmap.representation(using:.png,properties:[:])!
            print(name,bitmap.pixelsWide,bitmap.pixelsHigh,data.count)
            try data.write(to:URL(fileURLWithPath:name+".png"))
        }
        window.orderOut(nil)
    }
}
