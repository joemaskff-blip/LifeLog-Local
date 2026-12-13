import AppKit
import SwiftUI
import Vision

struct Entry: Decodable, Identifiable {
    let id, device, label, kind, app, when, body, path, flags, origin, source: String
    let recognized: String?
    let digest: String?
    let received: String
    var detail: String {
        if let t = recognized, !t.isEmpty { return t }
        if ["open","close"].contains(kind) { return "" }
        return body
    }
}
struct Stat: Decodable { let device, app: String; let elapsed: Int }
struct Problem: Decodable { let path, detail: String }
struct Issue: Decodable { let device, app, why: String; let at: Int }
struct Audit: Decodable {
    let done, total, faults: Int
    let active: Bool
    let finished: Int?
}
struct Report: Decodable {
    let day: String, rows: [Entry], more: Bool, coverage: Int, stats: [Stat], counts: [String:Int]
    let audit: Audit
    let conflicts: Int
    let lastReceipt: String?
    let problems: [Problem], issues: [Issue], problemCount: Int, unpaired: Int, total: Int
}
struct Scan: Decodable { let added, remaining: Int; let changed: Bool }
struct Export: Decodable { let output: String; let missing: Int? }
struct Event: Encodable {
    let id = UUID().uuidString
    let at: Int
    let kind, app, body: String
    init(_ kind: String, _ app: String, _ body: String = "", time: Int = Int(Date().timeIntervalSince1970 * 1000)) {
        self.kind = kind; self.app = app; self.body = body; self.at = time
    }
}
struct Failure: LocalizedError {
    let message: String
    var errorDescription: String? { message }
}
let china = TimeZone(secondsFromGMT: 28800)!
func dayKey(_ d: Date) -> String {
    let f = DateFormatter()
    f.locale = Locale(identifier: "en_US_POSIX")
    f.dateFormat = "yyyy-MM-dd"; f.timeZone = china
    return f.string(from: d)
}
extension ISO8601DateFormatter {
    static func beijingTime() -> ISO8601DateFormatter {
        let f = ISO8601DateFormatter()
        f.timeZone = china
        return f
    }
}
enum Worker {
    static var testBase: URL?
    static var base: URL { testBase ?? FileManager.default.homeDirectoryForCurrentUser.appendingPathComponent("Library/Application Support/LifeLog Local") }
    static let queue = DispatchQueue(label: "LifeLogLocal.serial", qos: .utility)
    @discardableResult static func call(_ command: String, _ args: [String] = [], input: Data = Data(), home: URL? = nil) throws -> Data {
        let p = Process(), out = Pipe(), err = Pipe(), source = Pipe()
        guard let script = Bundle.main.url(forResource:"lifelog", withExtension:"py") else {
            throw Failure(message:"找不到数据程序，请重新构建。")
        }
        p.executableURL = URL(fileURLWithPath:"/usr/bin/python3")
        p.arguments = ["-X","utf8","-I","-B",script.path,command,"--home",(home ?? base).path] + args
        p.standardInput = source; p.standardOutput = out; p.standardError = err
        try p.run()
        do {
            if !input.isEmpty { try source.fileHandleForWriting.write(contentsOf:input) }
        } catch { /* Report the worker error below. */ }
        source.fileHandleForWriting.closeFile()
        let result = out.fileHandleForReading.readDataToEndOfFile()
        let why = err.fileHandleForReading.readDataToEndOfFile()
        p.waitUntilExit()
        if p.terminationStatus != 0 {
            let reason = String(decoding:why, as:UTF8.self).trimmingCharacters(in:.whitespacesAndNewlines)
            throw Failure(message:reason.isEmpty ? "本机数据进程意外退出，请重试。未确认的记录可能仍在等待写入。" : reason)
        }
        return result
    }
    static func save(_ events: [Event]) throws {
        if !events.isEmpty { try call("log",input:JSONEncoder().encode(events)) }
    }
    static func ocr(_ row: Entry) throws {
        let task = VNRecognizeTextRequest()
        task.recognitionLevel = .accurate
        task.recognitionLanguages = ["zh-Hans","en-US"]
        task.usesLanguageCorrection = true
        try VNImageRequestHandler(url:URL(fileURLWithPath:row.path),options:[:]).perform([task])
        let text = (task.results ?? []).compactMap { $0.topCandidates(1).first?.string }.joined(separator:"\n")
        guard !text.isEmpty else {throw Failure(message:"未识别到文字，可打开原图核对。")}
        try call("ocr",input:JSONEncoder().encode(["id":row.id,"content":text]))
    }
}

final class Journal: NSObject, ObservableObject {
    @Published var report: Report?
    @Published var inbox = UserDefaults.standard.string(forKey:"phoneFolder") ?? ""
    @Published var date = Date()
    @Published var query = ""
    @Published var draft = ""
    @Published var status = "准备本地记录"
    @Published var warning = ""
    @Published var allDays = false
    @Published var busy = false
    @Published var paused = UserDefaults.standard.bool(forKey:"paused")
    @Published var conflictsOnly = false
    @Published var auditHeld = UserDefaults.standard.bool(forKey:"auditHeld")
    var lastAudit = Date.distantPast
    @Published var reserve = (UserDefaults.standard.object(forKey:"reserveMiB") as? Int) ?? 512 {
        didSet {UserDefaults.standard.set(reserve,forKey:"reserveMiB")}
    }
    @Published var excluded = UserDefaults.standard.string(forKey:"excludedApps") ?? "Bitwarden,1Password,Passwords,密码,Keychain Access,钥匙串访问,Wallet" {
        didSet {UserDefaults.standard.set(excluded,forKey:"excludedApps"); reconcile()}
    }
    func isExcluded(_ name: String) -> Bool {
        excluded.split(whereSeparator: {$0 == "," || $0 == "，"}).contains {
            String($0).trimmingCharacters(in:.whitespacesAndNewlines)
                .caseInsensitiveCompare(name) == .orderedSame
        }
    }
    @Published var tracking = UserDefaults.standard.bool(forKey:"watchApps")
    @Published var offset = 0
    var current = "", pending = [Event](), inflight = [Event]()
    var blockers = Set<String>()
    var lastScan = Date.distantPast, day = dayKey(Date())
    var timer: Timer?
    func start() {
        let n = NSWorkspace.shared.notificationCenter
        for name in [NSWorkspace.didActivateApplicationNotification, NSWorkspace.willSleepNotification,
            NSWorkspace.didWakeNotification, NSWorkspace.screensDidSleepNotification, NSWorkspace.screensDidWakeNotification,
            NSWorkspace.sessionDidResignActiveNotification,NSWorkspace.sessionDidBecomeActiveNotification] {
            n.addObserver(self,selector:#selector(observe(_:)),name:name,object:nil)
        }
        if tracking && !paused { pending.append(Event("gap","","开始新一轮记录")); reconcile() }
        refresh(scan: !paused && !inbox.isEmpty, automatic:true)
        timer = Timer.scheduledTimer(withTimeInterval:12,repeats:true) { [weak self] _ in self?.tick() }
        timer?.tolerance = 2
    }
    @objc private func observe(_ n: Notification) {
        if !Thread.isMainThread {DispatchQueue.main.async {self.observe(n)};return}
        switch n.name {
        case NSWorkspace.willSleepNotification: blockers.insert("sleep")
        case NSWorkspace.didWakeNotification: blockers.remove("sleep")
        case NSWorkspace.screensDidSleepNotification: blockers.insert("screen")
        case NSWorkspace.screensDidWakeNotification: blockers.remove("screen")
        case NSWorkspace.sessionDidResignActiveNotification: blockers.insert("session")
        case NSWorkspace.sessionDidBecomeActiveNotification: blockers.remove("session")
        default: break
        }
        reconcile()
    }
    func reconcile() {
        let candidate = tracking && !paused && blockers.isEmpty ? (NSWorkspace.shared.frontmostApplication?.localizedName ?? "") : ""
        let next = candidate.isEmpty || isExcluded(candidate) ? "" : candidate
        if next == current {return}
        let t = Int(Date().timeIntervalSince1970*1000)
        if !current.isEmpty {pending.append(Event("close",current,time:t))}
        if !next.isEmpty {pending.append(Event("open",next,time:t))}
        current = next
    }
    func setTracking(_ enabled: Bool) {
        tracking = enabled; UserDefaults.standard.set(enabled,forKey:"watchApps")
        reconcile()
        if !busy {refresh()}
    }
    func pause() {
        paused.toggle()
        UserDefaults.standard.set(paused,forKey:"paused")
        reconcile()
        if !busy {refresh(scan:!paused && !inbox.isEmpty)}
    }
    func tick() {
        if busy {return}
        let today = dayKey(Date())
        let changed = day != today && dayKey(date) == day
        if changed {date = Date(); offset = 0}
        day = today
        reconcile()
        let due = !paused && !inbox.isEmpty && Date().timeIntervalSince(lastScan)>=60
        let check = !paused && !auditHeld && report?.audit.active == true &&
            Date().timeIntervalSince(lastAudit) >= 10
        if due || !pending.isEmpty || changed || check {
            refresh(scan:due,automatic:true,audit:check)
        }
    }
    func choose() {
        let panel = NSOpenPanel()
        panel.canChooseDirectories = true; panel.canChooseFiles = false; panel.allowsMultipleSelection = false
        panel.message = "请选择 iCloud 云盘中的 LifeLog 专用文件夹。该目录内可识别的图片也会复制到本机。"
        panel.prompt = "接入此目录"
        if panel.runModal() == .OK, let url = panel.url {
            inbox = url.path
            UserDefaults.standard.set(inbox,forKey:"phoneFolder")
            refresh(scan:!paused)
        }
    }
    func disconnect() {
        inbox = ""; UserDefaults.standard.removeObject(forKey:"phoneFolder")
        status = "已断开手机目录，本机历史保留"
    }
    func toggleAudit() {
        if report?.audit.active == true && !auditHeld {
            auditHeld = true
        } else {
            auditHeld = false
            refresh(audit:true)
        }
        UserDefaults.standard.set(auditHeld,forKey:"auditHeld")
    }
    func showConflicts() {
        conflictsOnly.toggle()
        query = ""; offset = 0
        allDays = conflictsOnly
        refresh()
    }
    func recover() {
        let panel = NSOpenPanel()
        panel.canChooseDirectories = true
        panel.canChooseFiles = false
        panel.allowsMultipleSelection = false
        panel.message = "选取自己生成的 Backup 快照。仅在本机新建独立副本，不替换当前数据库。"
        panel.prompt = "恢复到新目录"
        if panel.runModal() == .OK, let url = panel.url {refresh(snapshot:url)}
    }
    func submit() {
        let text = draft.trimmingCharacters(in:.whitespacesAndNewlines)
        if text.isEmpty || busy {return}
        if text.count>20000 {warning="单条随记请控制在两万字以内";return}
        pending.append(Event("note","随记",text))
        draft = ""; query = ""; conflictsOnly = false; offset = 0; date = Date()
        refresh()
    }
    func refresh(scan: Bool = false, image: Entry? = nil, export: String? = nil, verify: Bool = false,
                 automatic: Bool = false, audit: Bool = false, snapshot: URL? = nil) {
        guard !busy else {return}
        busy = true; warning = ""
        let folder = inbox, q = query.trimmingCharacters(in:.whitespacesAndNewlines), key = dayKey(date)
        let reserved = String(reserve)
        let previous = automatic && scan && !audit && pending.isEmpty && report?.day == key ? report : nil
        let batch = pending
        inflight = batch; pending = []
        var options = ["--day",key,"--offset",String(offset)]
        if allDays {options.append("--all-days")}
        if conflictsOnly {options.append("--conflicts")}
        if !q.isEmpty {options.append("--query")}
        let args = options
        if audit {lastAudit = Date()}
        if scan {lastScan = Date()}
        Worker.queue.async {
            var saved = false, msg = "", failure = ""
            var result: Report?, output: URL?
            do {
                try Worker.save(batch); saved = true
                if !batch.isEmpty {msg = "本机新增 \(batch.count) 条"}
                if scan && !folder.isEmpty {
                    var params = ["--inbox",folder,"--reserve-mib",reserved]
                    if verify {params += ["--verify","--limit","0"]}
                    else if automatic {params.append("--auto")}
                    let s = try JSONDecoder().decode(Scan.self,from:Worker.call("scan",params))
                    if !s.changed {result = previous}
                    let stamp = String(ISO8601DateFormatter.beijingTime().string(from:Date()).dropFirst(11).prefix(8))
                    msg = "\(stamp) 已扫描 · 新增 \(s.added) 条" + (s.remaining>0 ? " · 余 \(s.remaining) 条待收" : "")
                }
                if audit {
                    let a = try JSONDecoder().decode(Audit.self,from:Worker.call("audit",["--limit","32"]))
                    msg = "巡检 \(a.done)/\(a.total) · 异常 \(a.faults) 件"
                }
                if let src = snapshot {
                    let dest = Worker.base.appendingPathComponent("Restored-" + UUID().uuidString)
                    let data = try Worker.call("restore",["--snapshot",src.path],home:dest)
                    let ex = try JSONDecoder().decode(Export.self,from:data)
                    output = URL(fileURLWithPath:ex.output)
                    msg = "恢复校验通过，已打开独立副本。当前库未切换"
                }
                if let row = image {try Worker.ocr(row); msg = "已在本机识别，文字可以搜索"}
                if let action = export {
                    let ex = try JSONDecoder().decode(Export.self,from:Worker.call(action,["--day",key]))
                    output = URL(fileURLWithPath:ex.output)
                    msg = action == "backup" ? "备份校验通过" : "已导出 \(key) 全日记录 · 缺失原件 \(ex.missing ?? 0) 件"
                }
            } catch {failure = error.localizedDescription}
            do {
                if result == nil {
                    result = try JSONDecoder().decode(Report.self,from:Worker.call("list",args,input:Data(q.utf8)))
                }
            } catch {failure += " " + error.localizedDescription}
            let delivery = (saved,msg,failure,result,output)
            DispatchQueue.main.async {
                self.inflight = []
                if !delivery.0 {self.pending.insert(contentsOf:batch,at:0)}
                if !delivery.1.isEmpty {self.status = delivery.1}
                self.warning = delivery.2
                if let r = delivery.3 {self.report = r}
                else {self.report = nil}
                if let url = delivery.4 {NSWorkspace.shared.open(url)}
                self.busy = false
            }
        }
    }
    func finish() -> Bool {
        let tail = current.isEmpty ? [] : [Event("close",current)]
        let batch = inflight + pending + tail
        do {try Worker.queue.sync {try Worker.save(batch)};return true}
        catch {
            let a = NSAlert(); a.messageText = "有未写入的记录"; a.informativeText = error.localizedDescription
            a.addButton(withTitle:"返回重试");a.addButton(withTitle:"放弃未保存记录并退出")
            return a.runModal() == .alertSecondButtonReturn
        }
    }
}
