import AppKit
import SwiftUI

/// Inventory is on demand. Only a selected, freshly verified older bundle is movable.
@MainActor struct InstallManagerView: View {
    struct Entry: Decodable, Identifiable {
        let id, version, build, reason: String
        let running: Bool
        let ticket: String?
    }
    struct Reply: Decodable {
        let copies: [Entry]?
        let warnings: [String]?
        let saved: String?
        let error: String?
    }
    @State private var rows: [Entry]?
    @State private var selected: Entry?
    @State private var busy = false
    @State private var notice = ""
    @State private var saved = ""

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            HStack {
                Button(rows == nil ? "管理旧版" : "重新核对安装位置") { request() }
                    .disabled(busy)
                if busy { ProgressView().controlSize(.small) }
            }
            Text("只核对 /Applications、~/Applications 和已知版本目录。移走旧程序不会清理资料库或备份。")
                .font(.caption).foregroundStyle(.secondary)
            if let rows {
                if rows.isEmpty { Text("未找到可确认的安装。").font(.caption) }
                ForEach(rows) { row in
                    VStack(alignment: .leading, spacing: 4) {
                        Text(verbatim: "\(row.version) (\(row.build))" + (row.running ? " · 运行中" : ""))
                            .font(.callout.bold())
                        Text(verbatim: row.id).font(.caption).textSelection(.enabled)
                        Text(verbatim: row.reason).font(.caption)
                        if row.ticket != nil {
                            Button("移走此旧版…") { selected = row }.disabled(busy)
                        }
                    }.padding(.vertical, 3)
                }
                Text("旧 Dock 项请从 Dock 移除，再从 /Applications 打开并保留新图标。登录项请在系统设置 → 通用 → 登录项与扩展中核对。")
                    .font(.caption).foregroundStyle(.secondary)
            }
            if !notice.isEmpty {
                Text(verbatim: notice).font(.caption).foregroundStyle(.orange).textSelection(.enabled)
            }
            if !saved.isEmpty {
                Text(verbatim: "已保留在回滚目录：\n" + saved).font(.caption).textSelection(.enabled)
            }
        }
        .alert(item: $selected) { row in
            Alert(title: Text("移走旧版 \(row.version)（\(row.build)）？"),
                  message: Text(verbatim: row.id + "\n\n请确认所有旧版和后台任务均已退出。程序会移到用户「资源库 → Application Support → LifeLog Rollback」，不永久删除。临时签名不能证明发布者身份，仅处理你认识的安装。恢复时需先确认资料格式兼容。"),
                  primaryButton: .destructive(Text("确认移走")) {
                      if let ticket = row.ticket { request(ticket) }
                  }, secondaryButton: .cancel(Text("取消")))
        }
    }

    private func request(_ ticket: String? = nil) {
        guard !busy else { return }
        let live = ["local.personal.LifeLog","org.lifeloglocal.desktop","local.personal.LifeLogVoice"]
            .flatMap { NSRunningApplication.runningApplications(withBundleIdentifier:$0) }
            .filter { !$0.isTerminated }
        if ticket != nil && (RuntimeIdentity.location != "/Applications/LifeLog.app"
            || live.contains(where: { $0.processIdentifier != ProcessInfo.processInfo.processIdentifier })) {
            notice = "请退出其他版本，确认从标准位置启动后再操作。"
            rows = nil
            return
        }
        let paths = live.compactMap { $0.bundleURL?.path } + [RuntimeIdentity.location]
        busy = true
        notice = ""
        rows = nil
        DispatchQueue.global(qos: .utility).async {
            let reply = try? Self.invoke(ticket, live: paths)
            // If the isolated helper is unavailable, keep the R1 metadata-only
            // indicator. Never mint a move ticket on this fallback path.
            let fallback = reply == nil ? InstallProbe.scan([
                URL(fileURLWithPath: "/Applications"),
                FileManager.default.homeDirectoryForCurrentUser.appendingPathComponent("Applications")
            ], current: RuntimeIdentity.location).map { copy in
                Entry(id: copy.id, version: copy.version, build: copy.build,
                      reason: "仅元数据，无法验证程序身份", running: paths.contains(copy.id), ticket: nil)
            } : []
            DispatchQueue.main.async {
                busy = false
                if let msg = reply?.error { notice = msg }
                else if let target = reply?.saved { saved = target }
                else if let copies = reply?.copies {
                    rows = copies
                    notice = (reply?.warnings ?? []).joined(separator: "\n")
                } else {
                    if !fallback.isEmpty { rows = fallback }
                    notice = "未能确认操作结果，请核对安装及回滚目录。"
                }
            }
        }
    }

    nonisolated private static func invoke(_ ticket: String?, live: [String]) throws -> Reply? {
        guard let script = Bundle.main.url(forResource: "install_inventory", withExtension: "py"),
              script.path == Bundle.main.bundleURL.appendingPathComponent("Contents/Resources/install_inventory.py").path,
              script.resolvingSymlinksInPath().path == script.path else { return nil }
        let p = Process(), source = Pipe(), out = Pipe()
        p.executableURL = try BundledPython.executableURL()
        p.arguments = ["-X", "utf8", "-IB", script.path, ticket == nil ? "inventory" : "confirmed-move",
                       RuntimeIdentity.version, RuntimeIdentity.build] + live
        p.environment = ["PATH": "/usr/bin:/bin:/usr/sbin"]
        p.currentDirectoryURL = URL(fileURLWithPath: "/")
        p.standardInput = source
        p.standardOutput = out
        p.standardError = FileHandle.nullDevice
        try p.run()
        if let ticket { try? source.fileHandleForWriting.write(contentsOf: Data(ticket.utf8)) }
        source.fileHandleForWriting.closeFile()
        let raw = out.fileHandleForReading.readDataToEndOfFile()
        p.waitUntilExit()
        guard p.terminationStatus == 0, raw.count <= 524288 else { return nil }
        return try JSONDecoder().decode(Reply.self, from: raw)
    }
}
