import Foundation

extension Worker {
    // Exercise the signed app's own resources and Codable protocol without touching user data.
    static func smokeTest() throws {
        for flags in [Set<String>(),["lock"],["screen"],["screen","lock"],["sleep"],["session","lock"],["sleep","screen"],["unknown"]] {
            guard Journal.permitsStoredWork(flags,optedIn:false)==flags.isEmpty,
                  Journal.permitsStoredWork(flags,optedIn:true)==flags.isDisjoint(with:["sleep","session","unknown"])
            else {throw Failure(message:"离屏整理范围错误")}
        }
        print("PASS · 锁屏、息屏、睡眠、会话隔离与退出授权")
        for state in ["model_rejected","failed","unknown","no_supported_spans"] {
            let (text,_)=BackgroundUnderstanding.outcome(state,reason:nil)
            guard !text.contains("已保存") else {throw Failure(message:"未通过的理解结果被标记为成功")}
        }
        let lease=IdleWorkLease(),pipe=Pipe()
        try lease.attach(pipe.fileHandleForWriting)
        lease.revoke()
        guard !lease.valid,(try? lease.attach(Pipe().fileHandleForWriting))==nil,
              pipe.fileHandleForReading.readDataToEndOfFile().isEmpty
        else {throw Failure(message:"已撤销的后台任务再次获得授权")}
        print("PASS · 后台撤权、禁重启与模型失败状态")
        let paragraph=String(repeating:"网页上的长段文字用于验证新闻提取结果。",count:8)
        guard Article.link(URL(string:"https://news.example.org/story?utm=123#part")!)=="https://news.example.org/story",
              Article.link(URL(string:"https://news.example.org/path?token=secret")!)==nil,
              Page.parse("https://bank.example.com/card\n账单",titles:true,excluded:"")==nil,
              Article.clean(["银行卡号 4111 1111 1111 1111"+paragraph])==nil,
              Article.permitted(URL(string:"https://news.example.com/topic")!,hosts:"news.example.com"),
              !Article.permitted(URL(string:"https://evil.news.example.com/topic")!,hosts:"news.example.com"),
              !Article.permitted(URL(string:"https://news.example.com/login")!,hosts:"news.example.com"),
              Article.clean([paragraph,paragraph,"验证码"+paragraph])==paragraph else {throw Failure(message:"网页正文过滤失败")}
        print("PASS · 正文域名范围、敏感行及去重")
        let example="https://news.example.org/story?secret=hidden#anchor\n标题"
        guard let page=Page.parse(example,titles:false,excluded:""),
              page.host=="news.example.org",page.title.isEmpty,
              Page.parse(example,titles:true,excluded:"example.org")==nil,
              Page.parse("file:///Users/demo\ntitle",titles:true,excluded:"")==nil,
              Page.parse("https://a:b@test.example.org/\ntitle",titles:true,excluded:"")==nil,
              Page.parse("https://example.org/\n验证码 123456",titles:true,excluded:"")?.title==""
        else {throw Failure(message:"Dia 隐私过滤失败")}
        var span=SiteSpan()
        let midnight=86400000-28800000
        _=span.sample(page,midnight-2000)
        let split=span.sample(nil,midnight+3000)
        guard split.map({$0.body})==["\n前台采样 2000 ms","\n前台采样 3000 ms"] else {throw Failure(message:"网站跨日切分失败")}
        _=span.sample(page,1000)
        _=span.sample(page,7000)
        guard span.sample(nil,40000).first?.body=="\n前台采样 6000 ms" else{throw Failure(message:"中断时长异常")}
        print("PASS · 网站过滤、跨日及中断")
        let fm = FileManager.default
        let root = fm.temporaryDirectory.appendingPathComponent("LifeLog-test-" + UUID().uuidString)
        try fm.createDirectory(at: root, withIntermediateDirectories: false)
        defer { testBase = nil; try? fm.removeItem(at:root) }
        let stamp="20261201_000000_001"
        try storeRecording(Data([1]),root,stamp)
        try storeRecording(Data([2]),root,stamp)
        try storeRecording(Data([2]),root,stamp)
        guard try Data(contentsOf:root.appendingPathComponent("voice_"+stamp+".m4a")) == Data([1]),
              try Data(contentsOf:root.appendingPathComponent("voice_"+stamp+"-1.m4a")) == Data([2]),
              !fm.fileExists(atPath:root.appendingPathComponent("voice_"+stamp+"-2.m4a").path)
        else {throw Failure(message:"同时间录音冲突或重试重复")}
        print("PASS · 同毫秒录音并存及中断重试")
        testBase = root.appendingPathComponent("Store")
        let phone = root.appendingPathComponent("Phone")
        try fm.createDirectory(at:phone,withIntermediateDirectories:false)
        let share = phone.appendingPathComponent("share_20250115_120000_010.txt")
        try "模拟分享".write(to:share,atomically:true,encoding:.utf8)
        try fm.setAttributes([.modificationDate:Date(timeIntervalSince1970:946684800)],ofItemAtPath:share.path)
        let decode = JSONDecoder()
        let entry = Event("note","随记","模拟随记")
        try stage([entry])
        try save([entry]) // Simulate interruption after commit, before acknowledgement.
        try stage([entry])
        guard try drain() == 0 else {throw Failure(message:"重复写入")}
        let reopened = Event("gap","","合成重启")
        try stage([reopened])
        guard try drain() == 1, try drain() == 0 else {throw Failure(message:"断点重放失败")}
        print("PASS · 本地持久队列、重复回执及重放")
        let first = try decode.decode(Scan.self,from:call("scan",["--inbox",phone.path]))
        let second = try decode.decode(Scan.self,from:call("scan",["--inbox",phone.path,"--auto"]))
        let audit = try decode.decode(Audit.self,from:call("audit"))
        let report = try decode.decode(Report.self,from:call("list",["--all-days"]))
        let daily = try decode.decode(Export.self,from:call("daily",["--day","2025-01-15"]))
        let backup = try decode.decode(Export.self,from:call("backup"))
        let target = root.appendingPathComponent("Restored")
        try call("restore",["--snapshot",backup.output],home:target)
        let copy = try decode.decode(Report.self,from:call("list",["--all-days"],home:target))
        guard report.rows.count == 3, copy.rows.map({$0.id}) == report.rows.map({$0.id}),
              first.added == 1, second.added == 0, audit.done == 1, audit.faults == 0,
              fm.fileExists(atPath:daily.output+"/Timeline.html") else {
            throw Failure(message:"程序包数据自检未通过")
        }
        print("PASS · 应用资源、收件、原件巡检、日报、备份及恢复")
        do {
            let liveFixture=testBase
            testBase=root.appendingPathComponent("PrivacyFixture")
            defer {testBase=liveFixture}
            let privacyEntry=Event("note","随记","合成研究隐私样本")
            try save([privacyEntry])
            try researchPrivacySmoke(privacyEntry,resultDirectory:root)
        }
        // Generated black-on-white English word; contains no personal image or metadata.
        guard let png = Data(base64Encoded:"iVBORw0KGgoAAAANSUhEUgAAAeAAAACgCAAAAADxkOCRAAAAAnRSTlMAAHaTzTgAAANLSURBVHja7d3bdtowFABRq6v//8vqS0IcdLFUMDqaNfutruTQDHJcME7Kh8j+rH4AupeB4QwMZ2A4A8MZGM7AcAaGMzCcgeEMDGdgOAPDGRjOwHAGhjMwnIHhDAxnYDgDwxkYzsBwBoYzMJyB4QwMZ2A4A8MZGM7AcAaGMzCcgeEMDGdgOAPDGRjOwHAGhjMwnIHhDAxnYDgDwxkYzsBwBoYzMJyB4QwMZ2A4A8MZGM7AcH9XfNF0HMeRJ4ek9uD53/008AiqX3p0yq8Hu/RXU60InN4yZHpaHhzX22UayZXKP69rvGQF7yPVNg0ceyobFzU2cE9qbM2TM65m3ciTrLbUrJWmZ/Rm3Wq7Ffy5ZXDqkZ83pXwx4/Q4l3R92C3wSN/3PAceXU67y4+ttcKNk+28tPFugT+m1vc4JS4LN2Z8bVnV2J/BfbmoVRyuWwNGtt7PwHVf+WpZGoW/Z7RK5jWJDVw1+orJ4IzOvLsZuCd3N6fxGesYuGOiVpqe8SEGrrk63sbr2GTgFxTPg4DhDdw2f4QOyMAV17kCLtUGA78i7sJ92C1w6G9pxHW93WvRZeF8PaQ67ErEXPN2W8GaZGC47Q7RWwnwH2VXMNxuK3hoCTBOj96DuILte0IMrJPdDtF7CXBppSu4KfSLZsMM/EYRnxIGfsUGp3MG/i8R12qdgSs6F9X1ZwRk4BcMvo+1lIFrrhbkwHuWURi4Y35BxlvCBu5J3c15fMY6Bq7qHnFTb0a0wgau65xIp99DnmZEK2zgvvKmDI2+5YAY1gW+7/swuuexjxA+3Uep3TcXYz7xj72y8N2kN138OLznycsvc/oZVR5+qx8cTkc5ZfWK9u3Cpp9eo9dW5aMzpT3tVv4Mbmt/Jn/+L/r7u5EruCdPr8PcPCJ7p7uI8vyVr9XE617JTGFfRA1k/m6ztbuoLXrsBmbzJAvOwHAGhjMwnIHhDAxnYDgDwxkYzsBwBoYzMJyB4QwMZ2A4A8MZGM7AcAaGMzCcgeEMDGdgOAPDGRjOwHAGhjMwnIHhDAxnYDgDwxkYzsBwBoYzMJyB4QwMZ2A4A8MZGM7AcAaGMzCcgeEMDGdgOAPDGRjOwHAGhjMwnIHhDAxnYDgDw/0Di/RsXtpecocAAAAASUVORK5CYII=") else {
            throw Failure(message:"识别自检图损坏")
        }
        let image = phone.appendingPathComponent("IMG_smoke.png")
        try png.write(to:image)
        try fm.setAttributes([.modificationDate:Date(timeIntervalSince1970:946684800)],ofItemAtPath:image.path)
        try call("scan",["--inbox",phone.path])
        let withImage = try decode.decode(Report.self,from:call("list",["--all-days"]))
        guard withImage.ocrPaused, let imageRow = withImage.rows.first(where:{$0.kind == "image"}),
              try ocr(imageRow).state == "paused" else {throw Failure(message:"识别默认暂停自检失败")}
        try call("ocr-control",["--ocr-control","resume"])
        let recognized = try ocr(imageRow)
        let matches = try decode.decode(Report.self,from:call("list",["--query","--all-days"],input:Data("LIFELOG".utf8)))
        guard recognized.state == "done", recognized.has_text == true,
              let result = matches.rows.first(where:{$0.id == imageRow.id}),
              result.body.isEmpty, result.method == "Apple Vision" else {
            throw Failure(message:"程序包 Vision 识别自检未通过")
        }
        print("PASS · 本机 Vision、默认暂停、独立识别搜索")

        // Exercise the same note submission path used by the composer. Never
        // start observers or scan a configured inbox in this synthetic process.
        let journal = Journal()
        journal.inbox = ""
        journal.query = "查找词"
        journal.allDays = true
        journal.conflictsOnly = true
        journal.offset = 100
        journal.date = Date().addingTimeInterval(-86400)
        let draft = "离线随记-" + UUID().uuidString
        journal.draft = draft
        let normal = testBase
        testBase = share // A regular file cannot be an outbox directory.
        journal.submit()
        testBase = normal
        guard journal.draft == draft, !journal.queueWarning.isEmpty, journal.allDays,
              journal.query == "查找词", journal.conflictsOnly, journal.offset == 100 else {
            throw Failure(message:"写入失败时未保留草稿或搜索范围")
        }
        journal.submit()
        let deadline = Date().addingTimeInterval(20)
        while journal.busy && Date() < deadline {
            RunLoop.current.run(until:Date().addingTimeInterval(0.02))
        }
        guard !journal.busy, journal.draft.isEmpty, journal.query.isEmpty,
              !journal.allDays, !journal.conflictsOnly, journal.offset == 0,
              journal.report?.day == dayKey(journal.date),
              journal.report?.rows.filter({$0.body == draft}).count == 1 else {
            throw Failure(message:"保存后未返回当天或随记核对失败")
        }
        print("PASS · 草稿写入失败保留、重试只保存一次、退出跨日搜索")
    }
}

