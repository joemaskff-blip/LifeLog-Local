import Foundation

extension Worker {
    /// Runs only from the native smoke fixture, after testBase points into its
    /// disposable synthetic store. Uses the actual Python worker and SQLite.
    static func researchPrivacySmoke(_ entry:Event, resultDirectory:URL)throws {
        guard testBase != nil else{throw Failure(message:"研究隐私自检要求隔离资料库")}
        let id=entry.id.lowercased()
        let request=try JSONSerialization.data(withJSONObject:["mode":"source","ref":id])
        let first=try call("statistics",input:request)
        let stamp=try ResearchPrivacy.stamp(first), content=try ResearchPrivacy.content(first)
        guard try ResearchPrivacy.verify(stamp) else{throw Failure(message:"新鲜依据无法核对")}
        // Match macOS /var alias behavior and keep refusal for a symlink DB leaf.
        guard let originalStore=testBase else{throw Failure(message:"缺少隔离资料库")}
        let alias=resultDirectory.appendingPathComponent("privacy-fixture-parent-alias")
        let fm=FileManager.default
        try fm.createSymbolicLink(at:alias,withDestinationURL:originalStore.deletingLastPathComponent())
        testBase=alias.appendingPathComponent(originalStore.lastPathComponent)
        defer{testBase=originalStore}
        guard try ResearchPrivacy.verify(stamp) else{throw Failure(message:"父目录系统别名误拒绝")}
        let rejectedStore=resultDirectory.appendingPathComponent("PrivacyRejectedLeaf")
        try fm.createDirectory(at:rejectedStore,withIntermediateDirectories:false,attributes:[.posixPermissions:0o700])
        try fm.createSymbolicLink(at:rejectedStore.appendingPathComponent("LifeLog.sqlite3"),
                                  withDestinationURL:originalStore.appendingPathComponent("LifeLog.sqlite3"))
        testBase=rejectedStore
        guard !ResearchPrivacy.matches(stamp) else{throw Failure(message:"拒绝数据库文件本身的符号链接")}
        testBase=originalStore
        let allowed=resultDirectory.appendingPathComponent("privacy-smoke-current.txt")
        try ResearchPrivacy.whilePublishing(stamp,content:content){try "合成验证".write(to:allowed,atomically:true,encoding:.utf8)}
        guard FileManager.default.fileExists(atPath:allowed.path) else{throw Failure(message:"现有证据未能发布")}
        try save([Event("note","随记","迟到的合成记录")])
        guard ResearchPrivacy.matches(stamp) else{throw Failure(message:"补录不应被误报成可见性变化")}
        let stale=resultDirectory.appendingPathComponent("privacy-smoke-stale.txt")
        var lateRefused=false
        do {try ResearchPrivacy.whilePublishing(stamp,content:content){try "不可发布".write(to:stale,atomically:true,encoding:.utf8)}}
        catch{lateRefused=true}
        guard lateRefused,!FileManager.default.fileExists(atPath:stale.path) else{throw Failure(message:"晚到数据后仍可导出旧报告")}
        let latest=try call("statistics",input:request)
        let latestStamp=try ResearchPrivacy.stamp(latest), latestContent=try ResearchPrivacy.content(latest)
        let hidden=try JSONSerialization.data(withJSONObject:["atlas":"1","mode":"review","key":id,"state":"隐藏","q":""])
        _=try call("memory",input:hidden)
        var sourceRefused=false, exportRefused=false
        do{_=try call("statistics",input:request)}catch{sourceRefused=true}
        do{try ResearchPrivacy.whilePublishing(latestStamp,content:latestContent){try "不可发布".write(to:stale,atomically:true,encoding:.utf8)}}
        catch{exportRefused=true}
        guard sourceRefused,exportRefused,!ResearchPrivacy.matches(latestStamp),
              !FileManager.default.fileExists(atPath:stale.path) else{throw Failure(message:"隐藏内容仍可呈现或导出")}
        print("PASS · 原生研究可见性版本、补录数据导出栅栏与隐藏依据拒取")
    }
}
