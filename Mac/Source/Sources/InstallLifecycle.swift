import AppKit
import Security
import ServiceManagement
import SwiftUI

enum InstallLifecycle {
    static let bundleIdentifier = "local.personal.LifeLog"
    static let preferred = URL(fileURLWithPath:"/Applications/LifeLog.app",isDirectory:true)
    static let candidatePage = URL(string:"https://github.com/joemaskff-blip/LifeLog-Local/actions/workflows/checks.yml?query=branch%3Adevelopment%2Fcp36-40-local-intelligence")!

    static func isStandard(_ bundle: URL, identifier: String?, preferred destination: URL = InstallLifecycle.preferred) -> Bool {
        let exact=bundle.standardizedFileURL
        guard identifier == bundleIdentifier,exact.path == destination.standardizedFileURL.path,
              let app=try? exact.resourceValues(forKeys:[.isDirectoryKey,.isSymbolicLinkKey]),
              app.isDirectory == true,app.isSymbolicLink == false,
              let container=try? exact.deletingLastPathComponent().resourceValues(forKeys:[.isDirectoryKey,.isSymbolicLinkKey])
        else {return false}
        // APFS firmlinks are not POSIX symlinks. Do not reject a normal
        // /Applications merely for its underlying data-volume location.
        return container.isDirectory == true && container.isSymbolicLink == false
    }

    static var standardInstall: Bool {
        isStandard(Bundle.main.bundleURL,identifier:Bundle.main.bundleIdentifier)
    }

    static func testPolicy() throws {
        let fm=FileManager.default
        let root=fm.temporaryDirectory.appendingPathComponent("LifeLog-install-policy-"+UUID().uuidString)
        try fm.createDirectory(at:root,withIntermediateDirectories:false)
        defer {try? fm.removeItem(at:root)}
        let canonicalRoot=root.resolvingSymlinksInPath()
        let standard=canonicalRoot.appendingPathComponent("LifeLog.app",isDirectory:true)
        let old=canonicalRoot.appendingPathComponent("LifeLog-0.10.0.app",isDirectory:true)
        func check(_ ok: Bool, _ message: String) throws {
            if !ok { throw NSError(domain:"InstallLifecycle",code:1,userInfo:[NSLocalizedDescriptionKey:message]) }
        }
        try fm.createDirectory(at:standard,withIntermediateDirectories:false)
        try fm.createDirectory(at:old,withIntermediateDirectories:false)
        try check(isStandard(standard,identifier:bundleIdentifier,preferred:standard),"standard path refused")
        try check(!isStandard(old,identifier:bundleIdentifier,preferred:standard),"old copy allowed")
        try check(!isStandard(standard,identifier:"com.example.NotLifeLog",preferred:standard),"foreign identifier allowed")
        try fm.removeItem(at:standard)
        try fm.createSymbolicLink(at:standard,withDestinationURL:old)
        try check(!isStandard(standard,identifier:bundleIdentifier,preferred:standard),"path alias allowed")
        try check(signatureLabel(canonicalRoot) == "应用签名未通过核验","unverified fixture mislabeled")
        try check(signatureLabel(Bundle.main.bundleURL) == "临时签名 · 未经 Apple 公证","CI temporary signature mislabeled")
    }

    static func signatureLabel(_ bundle: URL) -> String {
        var code: SecStaticCode?
        guard SecStaticCodeCreateWithPath(bundle as CFURL,SecCSFlags(rawValue:0),&code) == errSecSuccess,
              let code,
              SecStaticCodeCheckValidity(code,SecCSFlags(rawValue:0),nil) == errSecSuccess else {
            return "应用签名未通过核验"
        }
        var info: CFDictionary?
        guard SecCodeCopySigningInformation(code,SecCSFlags(rawValue:UInt32(kSecCSSigningInformation)),&info) == errSecSuccess,
              let detail=info as? [String:Any],
              let flags=detail[kSecCodeInfoFlags as String] as? NSNumber else {
            return "签名已核验，类型未确认"
        }
        // Apple's Code Signing flags: kSecCodeSignatureAdhoc (0x0002).
        if flags.uint32Value & 0x2 != 0 { return "临时签名 · 未经 Apple 公证" }
        return "签名已核验 · Apple 公证状态未确认"
    }
}

struct CandidateVersionPanel: View {
    @State private var signature = "检查中"
    var body: some View {
        VStack(alignment:.leading,spacing:7) {
            Text(verbatim:"已运行：\(RuntimeIdentity.version)（Build \(RuntimeIdentity.build)）")
            Text(verbatim:"实际位置：\(RuntimeIdentity.location)").textSelection(.enabled)
            Text("渠道：候选版；不会自动切换到开发版或正式版。")
            Text(signature)
            Link("检查候选更新与下载…",destination:InstallLifecycle.candidatePage)
            Text("打开候选构建页查看最新通过的版本和校验文件。应用不会自动下载或替换。")
                .foregroundStyle(.secondary)
            if !InstallLifecycle.standardInstall {
                Text("日常只从「应用程序 → LifeLog」打开。不要从 DMG、下载目录或旧 Dock 图标启动。")
                    .foregroundStyle(.orange)
            }
        }.font(.caption)
        .task { signature = await Task.detached(priority:.utility) {
            InstallLifecycle.signatureLabel(Bundle.main.bundleURL)
        }.value }
    }
}
