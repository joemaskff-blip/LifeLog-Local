import AppKit
import SwiftUI

enum RuntimeIdentity {
    static var version:String { Bundle.main.object(forInfoDictionaryKey:"CFBundleShortVersionString") as? String ?? "未知" }
    static var build:String { Bundle.main.object(forInfoDictionaryKey:"CFBundleVersion") as? String ?? "未知" }
    static var location:String { Bundle.main.bundleURL.path }
    static var commit:String? {
        guard let url=Bundle.main.url(forResource:"BuildProvenance",withExtension:"txt"),
              let data=try? String(contentsOf:url,encoding:.ascii) else{return nil}
        let value=data.trimmingCharacters(in:.whitespacesAndNewlines)
        guard value.utf8.count==40 && value.utf8.allSatisfy({(48...57).contains($0)||(97...102).contains($0)}) else{return nil}
        return value
    }
    static var vault:String { (try? Worker.checkStore()) != nil ? "加密库可用" : "已锁定或不可用" }
}

@MainActor struct RuntimeStatusPanel: View {
    let report:Report?
    @ObservedObject private var archive=Archive.shared
    var body:some View {
        VStack(alignment:.leading,spacing:7) {
            Text("版本与运行状态").font(.headline)
            Text(verbatim:"LifeLog \(RuntimeIdentity.version) · 构建 \(RuntimeIdentity.build)")
            Text(verbatim:RuntimeIdentity.location).font(.caption).textSelection(.enabled)
            if let sha=RuntimeIdentity.commit {
                Text(verbatim:"源码 "+sha).font(.caption2).textSelection(.enabled)
            } else {Text("此构建没有附带源码版本号。").font(.caption)}
            if RuntimeIdentity.location != "/Applications/LifeLog.app" {
                Text("当前运行的不是标准安装位置。如果功能与预期不同，退出后从 /Applications 重新打开。").font(.caption).foregroundStyle(.orange)
            }
            Text(RuntimeIdentity.vault).font(.caption)
            Text(archive.status).font(.caption)
            if RuntimeIdentity.location == "/Applications/LifeLog.app" { ResourceLine().font(.caption) }
            if let report {
                Text("待审核 \(report.reviewCount) · 收件异常 \(report.problemCount) · 配对待核 \(report.unpaired) · 已用 \(ByteCountFormatter.string(fromByteCount:Int64(report.usedBytes),countStyle:.file))").font(.caption)
            }
        }.frame(maxWidth:.infinity,alignment:.leading)
    }
}
