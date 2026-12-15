import Foundation

enum BundledPython {
    static func executableURL(bundle: Bundle = .main) throws -> URL {
        // Release candidates deliberately carry their own pinned runtime so
        // /usr/bin/python3 cannot summon the Command Line Tools installer.
        // Only explicitly unbundled source builds may use the developer Python.
        guard bundle.object(forInfoDictionaryKey:"LifeLogBundledPython") as? Bool == true else {
            return URL(fileURLWithPath:"/usr/bin/python3")
        }
        let root=bundle.bundleURL.resolvingSymlinksInPath()
        let relative="Contents/Frameworks/Python/bin/python3.11"
        let expected=root.appendingPathComponent(relative)
        let measured=expected.resolvingSymlinksInPath()
        guard measured.path == expected.path,
              let values=try? measured.resourceValues(forKeys:[.isRegularFileKey,.isSymbolicLinkKey]),
              values.isRegularFile == true,values.isSymbolicLink == false,
              FileManager.default.isExecutableFile(atPath:measured.path) else {
            throw Failure(message:"候选应用内的 Python 运行时缺失或损坏。请用已验证的安装包重新替换，不会改动资料库。")
        }
        return measured
    }
}
