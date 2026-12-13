import Foundation

extension Worker {
    // Exercise the signed app's own resources and Codable protocol without touching user data.
    static func smokeTest() throws {
        let fm = FileManager.default
        let root = fm.temporaryDirectory.appendingPathComponent("LifeLog-test-" + UUID().uuidString)
        try fm.createDirectory(at: root, withIntermediateDirectories: false)
        defer { testBase = nil; try? fm.removeItem(at:root) }
        testBase = root.appendingPathComponent("Store")
        let phone = root.appendingPathComponent("Phone")
        try fm.createDirectory(at:phone,withIntermediateDirectories:false)
        let share = phone.appendingPathComponent("share_20250115_120000_010.txt")
        try "模拟分享".write(to:share,atomically:true,encoding:.utf8)
        try fm.setAttributes([.modificationDate:Date(timeIntervalSince1970:946684800)],ofItemAtPath:share.path)
        let decode = JSONDecoder()
        let entry = Event("note","随记","模拟随记")
        try save([entry,entry])
        let first = try decode.decode(Scan.self,from:call("scan",["--inbox",phone.path]))
        let second = try decode.decode(Scan.self,from:call("scan",["--inbox",phone.path,"--auto"]))
        let audit = try decode.decode(Audit.self,from:call("audit"))
        let report = try decode.decode(Report.self,from:call("list",["--all-days"]))
        let daily = try decode.decode(Export.self,from:call("daily",["--day","2025-01-15"]))
        let backup = try decode.decode(Export.self,from:call("backup"))
        let target = root.appendingPathComponent("Restored")
        try call("restore",["--snapshot",backup.output],home:target)
        let copy = try decode.decode(Report.self,from:call("list",["--all-days"],home:target))
        guard report.rows.count == 2, copy.rows.map({$0.id}) == report.rows.map({$0.id}),
              first.added == 1, second.added == 0, audit.done == 1, audit.faults == 0,
              fm.fileExists(atPath:daily.output+"/Timeline.html") else {
            throw Failure(message:"程序包数据自检未通过")
        }
        print("PASS · 应用资源、收件、原件巡检、日报、备份及恢复")
    }
}
