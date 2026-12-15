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

enum InstallProbe {
    struct Copy:Identifiable {
        let id:String
        let version:String
        let build:String
    }
    static func scan(_ roots:[URL],current:String)->[Copy] {
        let fm=FileManager.default
        var copies:[Copy]=[]
        var seen=Set<String>()
        func ordinaryDirectory(_ url:URL)->Bool {
            guard let v=try? url.resourceValues(forKeys:[.isDirectoryKey,.isSymbolicLinkKey]) else{return false}
            return v.isDirectory==true && v.isSymbolicLink != true
        }
        func inspect(_ url:URL){
            guard copies.count<12,url.pathExtension=="app",ordinaryDirectory(url),
                  ordinaryDirectory(url.appendingPathComponent("Contents")) else{return}
            let file=url.appendingPathComponent("Contents/Info.plist")
            guard let v=try? file.resourceValues(forKeys:[.isRegularFileKey,.isSymbolicLinkKey,.fileSizeKey]),
                  v.isRegularFile==true,v.isSymbolicLink != true,(v.fileSize ?? 0)<=64*1024,
                  let data=try? Data(contentsOf:file),data.count<=64*1024,
                  let p=(try? PropertyListSerialization.propertyList(from:data,format:nil)) as? [String:Any],
                  p["CFBundleIdentifier"] as? String=="local.personal.LifeLog" else{return}
            let path=url.resolvingSymlinksInPath().standardized.path
            guard path != URL(fileURLWithPath:current).resolvingSymlinksInPath().standardized.path,
                  seen.insert(path).inserted else{return}
            copies.append(Copy(id:path,version:p["CFBundleShortVersionString"] as? String ?? "未知",
                               build:p["CFBundleVersion"] as? String ?? "未知"))
        }
        for root in roots.prefix(2) {
            guard ordinaryDirectory(root) else{continue}
            inspect(root.appendingPathComponent("LifeLog.app"))
            let urls=(try? fm.contentsOfDirectory(at:root,includingPropertiesForKeys:[.isDirectoryKey,.isSymbolicLinkKey],
                                                  options:[.skipsHiddenFiles])) ?? []
            for url in urls.filter({$0.lastPathComponent.hasPrefix("LifeLog-")}).prefix(24) {
                if url.pathExtension=="app" {inspect(url)}
                else if ordinaryDirectory(url){inspect(url.appendingPathComponent("LifeLog.app"))}
            }
        }
        return copies.sorted{$0.id<$1.id}
    }
}
@MainActor struct RuntimeStatusPanel: View {
    let report:Report?
    @ObservedObject private var archive=Archive.shared
    @State private var installed:[InstallProbe.Copy]?
    @State private var checking=false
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
            Button("核对是否还装有其他 LifeLog"){
                checking=true
                let path=RuntimeIdentity.location
                DispatchQueue.global(qos:.utility).async {
                    let result=InstallProbe.scan([URL(fileURLWithPath:"/Applications"),
                        FileManager.default.homeDirectoryForCurrentUser.appendingPathComponent("Applications")],current:path)
                    DispatchQueue.main.async {installed=result;checking=false}
                }
            }.disabled(checking)
            if let installed {
                if installed.isEmpty {
                    Text("在标准目录和已知 LifeLog 命名位置未发现另一份。Dock 和登录项仍需自行核对。").font(.caption)
                } else {
                    Text("发现另一份 LifeLog。没有删除或修改任何程序。若重启后打开了旧版，请检查 Dock 与系统设置的登录项。").font(.caption).foregroundStyle(.orange)
                    ForEach(installed){copy in
                        Text(verbatim:copy.version+" · "+copy.build+" · "+copy.id).font(.caption2).textSelection(.enabled)
                    }
                }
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
