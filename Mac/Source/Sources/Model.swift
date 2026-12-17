import AppKit
import ServiceManagement
import SwiftUI
import UniformTypeIdentifiers

struct Entry: Decodable, Identifiable {
    let id, device, label, kind, app, when, body, path, flags, origin, source: String
    let recognized, method, ocr_state, ocr_problem, transcript: String?
    let digest: String?
    let received: String
    var detail: String {
        if ["open","close"].contains(kind) { return "" }
        return body
    }
}
struct Stat: Decodable {
    let device, app: String
    let elapsed: Int
    let observed_through_ms: Int64?
}
struct ActivitySidebarScope: Decodable {
    let timezone,status:String
    let observed_ms,observed_through_ms,snapshot_at_ms:Int64?
}

struct Problem: Decodable { let path, detail: String }
struct Issue: Decodable { let device, app, why: String; let at: Int }
struct Audit: Decodable {
    let done, total, faults: Int
    let active: Bool
    let finished: Int?
}
struct Review: Decodable, Identifiable {
    let path, token: String
    var id: String {token}
}
struct TradingSummary: Decodable {
    let observed_app: Bool
    let sources: [TradingSource]
}
struct TradingSource: Decodable, Identifiable {
    let source: String
    let imported_deals: Int
    let total_deals: Int?
    var id: String {source}
}
struct Report: Decodable {
    let trading: TradingSummary
    let usedBytes, reviewCount, heldBatches: Int
    let reviews: [Review]
    let day: String, rows: [Entry], more: Bool, coverage: Int, stats: [Stat], counts: [String:Int]
    let statScope: ActivitySidebarScope?
    let audit: Audit
    let ocrPaused: Bool
    let conflicts: Int
    let lastReceipt: String?
    let problems: [Problem], issues: [Issue], problemCount: Int, unpaired: Int, total: Int
}
struct OCRResult: Decodable {
    let state: String
    let problem: String?
    let has_text: Bool?
    var message: String {
        switch state {
        case "paused": return "已加入识别队列。启用图片识别后，再点这张图运行。"
        case "done": return (has_text ?? true) ? "已在本机识别，文字可以搜索" : "识别完成，未发现文字"
        case "running": return "识别任务未释放，请稍后再试"
        case "interrupted": return "这次识别未写入，请稍后再试"
        default:
            if let problem = problem {return ocrIssue(problem) + "。原图保留。"}
            return "识别在等待，请稍后重试"
        }
    }
}
func ocrIssue(_ code: String) -> String {
    switch code {
    case "too_large": return "图片或识别结果超出单次限制"
    case "unreadable": return "原件无法读取或校验不符"
    case "missing": return "归档原件缺失"
    case "permission": return "没有读取原件的权限"
    case "interrupted": return "上次任务中断"
    default: return "本机识别失败，可稍后重试"
    }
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
    static var base: URL { testBase ?? liveStore }
    static let queue = DispatchQueue(label: "LifeLogLocal.serial", qos: .utility)
    @discardableResult static func call(_ command: String, _ args: [String] = [], input: Data = Data(), home: URL? = nil, idleLease:IdleWorkLease?=nil) throws -> Data {
        let control = ["vault-create","vault-lock","vault-open"].contains(command)
        if !control {try checkStore()}
        let sealed = !control && testBase == nil ? ["--vault-id",vaultID ?? ""] : []
        let p = Process(), out = Pipe(), err = Pipe(), source = Pipe()
        guard let script = Bundle.main.url(forResource:"lifelog", withExtension:"py") else {
            throw Failure(message:"找不到数据程序，请重新构建。")
        }
        p.executableURL = try BundledPython.executableURL()
        p.arguments = ["-X","utf8","-I","-B",script.path,command,"--home",(home ?? base).path] + args + sealed
        if control || testBase == nil {
            let inode = try sessionInode(lockFD)
            p.arguments = (p.arguments ?? []) + ["--session-parent",String(ProcessInfo.processInfo.processIdentifier),
                                                 "--session-inode",inode]
        }
        if control {p.currentDirectoryURL = URL(fileURLWithPath:"/")}
        p.standardInput = source; p.standardOutput = out; p.standardError = err
        if let idleLease {
            guard ["analyze","memory"].contains(command),args.contains("--auto"),input.isEmpty else {
                throw Failure(message:"后台授权仅允许无输入的自动整理任务")
            }
            try idleLease.attach(source.fileHandleForWriting)
            var env=ProcessInfo.processInfo.environment
            env["LIFELOG_IDLE_CHANNEL"]="1"
            p.environment=env
        }
        defer {idleLease?.detach(source.fileHandleForWriting)}
        try p.run()
        do {
            if !input.isEmpty { try source.fileHandleForWriting.write(contentsOf:input) }
        } catch { /* Report the worker error below. */ }
        if idleLease == nil {source.fileHandleForWriting.closeFile()}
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
    static func ocr(_ row: Entry) throws -> OCRResult {
        let args = ["--item",row.id] + (row.ocr_state == "failed" ? ["--restart"] : [])
        return try JSONDecoder().decode(OCRResult.self,from:call("ocr-run",args))
    }
}

final class Journal: NSObject, ObservableObject {
    @Published var atLogin = false
    @Published var loginMessage = ""
    @Published var idleMinutes = UserDefaults.standard.integer(forKey:"idleMinutes") {
        didSet {
            UserDefaults.standard.set(idleMinutes,forKey:"idleMinutes")
            reconcile()
        }
    }
    @Published var idle = false
    func loginState() {
        guard InstallLifecycle.standardInstall else {
            atLogin = false
            loginMessage = "只有 /Applications/LifeLog.app 可以更改本应用的登录启动设置。"
            return
        }
        switch SMAppService.mainApp.status {
        case .enabled:
            atLogin = true
            loginMessage = "系统已允许在登录时启动。"
        case .requiresApproval:
            atLogin = true
            loginMessage = "已登记，须在系统设置的登录项中允许 LifeLog 才会启动。"
        case .notRegistered:
            atLogin = false
            loginMessage = ""
        case .notFound:
            atLogin = false
            loginMessage = "系统未找到此登录服务。请确认从「应用程序」打开 LifeLog。"
        @unknown default:
            atLogin = false
            loginMessage = "系统返回未知状态，请在登录项设置中核对。"
        }
    }
    func setLogin(_ enable: Bool) {
        guard InstallLifecycle.standardInstall else { loginState(); return }
        let state = SMAppService.mainApp.status
        do {
            if enable && state == .notRegistered {try SMAppService.mainApp.register()}
            if !enable && (state == .enabled || state == .requiresApproval) {try SMAppService.mainApp.unregister()}
            loginState()
        } catch {
            loginState()
            loginMessage = "系统未完成此更改。请在登录项设置中核对 LifeLog。"
        }
    }
    @Published var report: Report?
    @Published var inbox = UserDefaults.standard.string(forKey:"vaultPhoneFolder") ?? ""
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
    @Published var reviewMedia = (UserDefaults.standard.object(forKey:"reviewMedia") as? Bool) ?? true {
        didSet {UserDefaults.standard.set(reviewMedia,forKey:"reviewMedia")}
    }
    @Published var cap = UserDefaults.standard.integer(forKey:"archiveCapMiB") {
        didSet {UserDefaults.standard.set(cap,forKey:"archiveCapMiB")}
    }
    @Published var reserve = (UserDefaults.standard.object(forKey:"reserveMiB") as? Int) ?? 512 {
        didSet {UserDefaults.standard.set(reserve,forKey:"reserveMiB")}
    }
    @Published var excluded = UserDefaults.standard.string(forKey:"excludedApps") ?? "Bitwarden,1Password,Passwords,密码,Keychain Access,钥匙串访问,支付宝" {
        didSet {UserDefaults.standard.set(excluded,forKey:"excludedApps"); reconcile()}
    }
    func isExcluded(_ name: String) -> Bool {
        excluded.split(whereSeparator: {$0 == "," || $0 == "，"}).contains {
            String($0).trimmingCharacters(in:.whitespacesAndNewlines)
                .caseInsensitiveCompare(name) == .orderedSame
        }
    }
    @Published var tracking = UserDefaults.standard.bool(forKey:"vaultWatchApps")
    @Published var offset = 0
    var current = "", pending = [Event]()
    var needsDrain = true
    var retryDrain = Date.distantPast
    @Published var blockedBatches = 0
    @Published var queueWarning = ""
    func holdBlocked() {
        let a = NSAlert()
        a.messageText = "隔离无法写入的批次？"
        a.informativeText = "先把原始字节保存到加密库，再解除队列阻塞。隔离项会随备份保留，不会计入时间线或日报。"
        a.addButton(withTitle:"隔离并保留")
        a.addButton(withTitle:"取消")
        if a.runModal() == .alertFirstButtonReturn {refresh(recovery:"hold-batches")}
    }
    func selfCheck() {
        guard !busy else {return}
        busy=true;warning=""
        Worker.queue.async {
            var ok=false
            if let url=Bundle.main.executableURL {
                let task=Process()
                task.executableURL=url
                task.arguments=["--smoke-test"]
                task.standardInput=FileHandle.nullDevice
                task.standardOutput=FileHandle.nullDevice
                task.standardError=FileHandle.nullDevice
                do {try task.run();task.waitUntilExit();ok=task.terminationStatus==0} catch {}
            }
            let passed=ok
            DispatchQueue.main.async {
                self.busy=false
                if passed {self.status="自检通过 · 合成收件、识别、备份与恢复正常"}
                else {self.warning="隔离自检失败，请核对应用包完整性和可用空间。"}
            }
        }
    }
    @discardableResult func record(_ actions: [Event]) -> Bool {
        if actions.isEmpty {return true}
        do {
            try Worker.stage(actions)
            needsDrain = true
            return true
        } catch {
            queueWarning = "未能持久保存，请重试。"+error.localizedDescription
            return false
        }
    }
    func capture(_ actions: [Event]) {
        if !record(actions) {pending.append(contentsOf:actions)}
    }
    var blockers = Set<String>()
    // This exception is only for existing records. Capture, Dia and Voice
    // continue to require an empty blocker set.
    static func permitsStoredWork(_ flags:Set<String>, optedIn:Bool) -> Bool {
        flags.isEmpty || (optedIn && flags.isSubset(of:["lock","screen"]))
    }
    var canProcessStored:Bool {
        Self.permitsStoredWork(blockers, optedIn:UserDefaults.standard.bool(forKey:"backgroundUnderstandingOptIn"))
    }
    var lastScan = Date.distantPast, day = dayKey(Date())
    var timer: Timer?
    func start() {
        loginState()
        let signals = DistributedNotificationCenter.default()
        for key in ["com.apple.screenIsLocked","com.apple.screenIsUnlocked"] {
            signals.addObserver(self,selector:#selector(observe(_:)),name:Notification.Name(key),object:nil)
        }
        let n = NSWorkspace.shared.notificationCenter
        for name in [NSWorkspace.didActivateApplicationNotification, NSWorkspace.willSleepNotification,
            NSWorkspace.didWakeNotification, NSWorkspace.screensDidSleepNotification, NSWorkspace.screensDidWakeNotification,
            NSWorkspace.sessionDidResignActiveNotification,NSWorkspace.sessionDidBecomeActiveNotification] {
            n.addObserver(self,selector:#selector(observe(_:)),name:name,object:nil)
        }
        if tracking && !paused { capture([Event("gap","","开始新一轮记录，之前的未配对时段未知")]); reconcile() }
        refresh(scan: !paused && !inbox.isEmpty, automatic:true)
        timer = Timer.scheduledTimer(withTimeInterval:12,repeats:true) { [weak self] _ in self?.tick() }
        timer?.tolerance = 2
    }
    @objc private func observe(_ n: Notification) {
        if !Thread.isMainThread {DispatchQueue.main.async {self.observe(n)};return}
        switch n.name {
        case Notification.Name("com.apple.screenIsLocked"): blockers.insert("lock")
        case Notification.Name("com.apple.screenIsUnlocked"): blockers.remove("lock")
        case NSWorkspace.willSleepNotification: blockers.insert("sleep")
        case NSWorkspace.didWakeNotification: blockers.remove("sleep")
        case NSWorkspace.screensDidSleepNotification: blockers.insert("screen")
        case NSWorkspace.screensDidWakeNotification: blockers.remove("screen")
        case NSWorkspace.sessionDidResignActiveNotification: blockers.insert("session")
        case NSWorkspace.sessionDidBecomeActiveNotification: blockers.remove("session")
        default: break
        }
        if !canProcessStored || n.name == Notification.Name("com.apple.screenIsUnlocked") {
            Task { @MainActor in BackgroundUnderstanding.shared.suspend();Archive.shared.suspend();LocalReportSchedule.shared.suspend() }
        }
        reconcile()
    }
    func reconcile() {
        defer {DiaWatch.shared.update(self)}
        let inactive = tracking && !paused && blockers.isEmpty && idleMinutes > 0 &&
            LifeLogIdleSeconds() >= Double(idleMinutes * 60)
        if inactive != idle {idle = inactive}
        let candidate = tracking && !paused && blockers.isEmpty && !inactive ? (NSWorkspace.shared.frontmostApplication?.localizedName ?? "") : ""
        let next = candidate.isEmpty || isExcluded(candidate) ? "" : candidate
        if next == current {return}
        let t = Int(Date().timeIntervalSince1970*1000)
        var pair = [Event]()
        if !current.isEmpty {pair.append(Event("close",current,time:t))}
        if !next.isEmpty {pair.append(Event("open",next,time:t))}
        capture(pair)
        current = next
    }
    func setTracking(_ enabled: Bool) {
        tracking = enabled; UserDefaults.standard.set(enabled,forKey:"vaultWatchApps")
        reconcile()
        if !busy {refresh()}
    }
    func pause() {
        paused.toggle()
        if paused {Task { @MainActor in BackgroundUnderstanding.shared.suspend();Archive.shared.suspend();LocalReportSchedule.shared.suspend() }}
        UserDefaults.standard.set(paused,forKey:"paused")
        reconcile()
        if !busy {refresh(scan:!paused && !inbox.isEmpty)}
    }
    func tick() {
        Task { @MainActor in Archive.shared.step(self); await VoiceSync.shared.scanIfDue() }
        Task { @MainActor in TradingReviewStore.shared.step(paused:self.paused);LocalReportSchedule.shared.step(self);BackgroundUnderstanding.shared.step(self) }
        reconcile()
        if busy {return}
        let today = dayKey(Date())
        let changed = day != today && dayKey(date) == day
        if changed {date = Date(); offset = 0}
        day = today
        let due = !paused && !inbox.isEmpty && Date().timeIntervalSince(lastScan)>=60
        let check = !paused && !auditHeld && report?.audit.active == true &&
            Date().timeIntervalSince(lastAudit) >= 10
        if due || (needsDrain && Date() >= retryDrain) || (!pending.isEmpty && Date() >= retryDrain) || changed || check {
            refresh(scan:due,automatic:true,audit:check)
        }
    }
    func choose() {
        let panel = NSOpenPanel()
        panel.canChooseDirectories = true; panel.canChooseFiles = false; panel.allowsMultipleSelection = false
        panel.message = "请选择 iCloud 云盘中的 LifeLog 专用文件夹。该目录内可识别的图片也会复制到本机。"
        panel.prompt = "确认并开始扫描"
        if panel.runModal() == .OK, let url = panel.url {
            inbox = url.path
            UserDefaults.standard.set(inbox,forKey:"vaultPhoneFolder")
            refresh(scan:!paused)
        }
    }
    func disconnect() {
        inbox = ""; UserDefaults.standard.removeObject(forKey:"vaultPhoneFolder")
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
    func review(_ row: Review,approve: Bool) {
        if !paused && !inbox.isEmpty {refresh(decision:row,approve:approve)}
    }
    func encrypted(restore: Bool) {
        var image: URL?
        if restore {
            let panel = NSOpenPanel()
            panel.canChooseDirectories = false
            panel.allowedContentTypes = [.diskImage]
            panel.message = "仅选择自己生成的可信 LifeLog.dmg，恢复到独立的新目录。"
            guard panel.runModal() == .OK, let url = panel.url else {return}
            image = url
        }
        let alert = NSAlert()
        alert.messageText = restore ? "打开加密备份" : "创建加密备份"
        alert.informativeText = restore ? "恢复到加密卷内独立目录，当前库保持不变。" : "口令至少 12 个字符，请妥善保管。程序不保存口令，遗失后无法恢复。"
        let box = NSStackView()
        box.orientation = .vertical
        box.frame = NSRect(x:0,y:0,width:300,height:restore ? 30 : 68)
        let first = NSSecureTextField(frame:NSRect(x:0,y:0,width:300,height:24))
        let second = NSSecureTextField(frame:first.frame)
        first.placeholderString = "备份口令"
        second.placeholderString = "再次输入"
        box.addArrangedSubview(first)
        first.widthAnchor.constraint(equalToConstant:300).isActive = true
        if !restore {
            box.addArrangedSubview(second)
            second.widthAnchor.constraint(equalToConstant:300).isActive = true
        }
        alert.accessoryView = box
        alert.window.initialFirstResponder = first
        alert.addButton(withTitle:restore ? "恢复到新目录" : "创建备份")
        alert.addButton(withTitle:"取消")
        guard alert.runModal() == .alertFirstButtonReturn else {return}
        let secret = first.stringValue
        guard !secret.isEmpty, restore || (secret.count >= 12 && secret.utf8.elementsEqual(second.stringValue.utf8)) else {
            warning = "请检查口令长度，两次输入须一致。"
            return
        }
        first.stringValue = ""; second.stringValue = ""
        refresh(export:restore ? nil : "seal",snapshot:image,passphrase:Data(secret.utf8))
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
        if text.count>20000 || text.unicodeScalars.count>100000 {warning="单条随记请控制在两万字以内";return}
        guard record([Event("note","随记",text)]) else {return}
        draft = ""; query = ""; conflictsOnly = false; allDays = false; offset = 0; date = Date()
        refresh()
    }
    func refresh(scan: Bool = false, image: Entry? = nil, export: String? = nil, verify: Bool = false,
                 automatic: Bool = false, audit: Bool = false, snapshot: URL? = nil,
                 passphrase: Data = Data(), decision: Review? = nil, approve: Bool = false,
                 ocrPause: Bool? = nil, recovery: String? = nil) {
        guard !busy else {return}
        busy = true; warning = ""
        let folder = inbox, q = query.trimmingCharacters(in:.whitespacesAndNewlines), key = dayKey(date)
        let safeOptions = ["--inbox",folder,"--reserve-mib",String(reserve),"--cap-mib",String(cap)]
        let protect = reviewMedia
        if !pending.isEmpty {
            if record(pending) {pending = []}
            else {
                retryDrain = Date().addingTimeInterval(60)
                if export != nil {
                    busy = false
                    warning = "仍有未落盘事件，暂不能导出或备份。"
                    return
                }
            }
        }
        let flush = needsDrain
        needsDrain = false
        let previous = automatic && scan && !audit && !flush && report?.day == key ? report : nil
        var options = ["--day",key,"--offset",String(offset)]
        if allDays {options.append("--all-days")}
        if conflictsOnly {options.append("--conflicts")}
        if !q.isEmpty {options.append("--query")}
        let args = options
        if audit {lastAudit = Date()}
        if scan {lastScan = Date()}
        Worker.queue.async {
            var saved = false, msg = "", failure = "", blocked: Int?
            var result: Report?, output: URL?
            do {
                do {
                    if let operation = recovery {
                        try Worker.call(operation)
                        msg = operation == "hold-batches" ? "已隔离异常记录" : "已重试，未恢复的批次仍保留"
                    }
                    let count = flush || recovery != nil ? try Worker.drain() : 0
                    if flush || recovery != nil {blocked=0}
                    saved = true
                    if count > 0 {msg = "本机新增 \(count) 条"}
                } catch {
                    // Keep independent phone collection, repair and restore available.
                    // Never present an incomplete export as a successful one.
                    if let issue=error as? Worker.Blocked {blocked=issue.count}
                    if export != nil {throw error}
                    failure = error.localizedDescription
                }
                if scan && !folder.isEmpty {
                    var params = safeOptions
                    if protect {params.append("--review-media")}
                    if verify {params += ["--verify","--limit","0"]}
                    else if automatic {params.append("--auto")}
                    let s = try JSONDecoder().decode(Scan.self,from:Worker.call("scan",params))
                    if !s.changed {result = previous}
                    let stamp = String(ISO8601DateFormatter.beijingTime().string(from:Date()).dropFirst(11).prefix(8))
                    msg = "\(stamp) 已扫描 · 新增 \(s.added) 条" + (s.remaining>0 ? " · 余 \(s.remaining) 条待收" : "")
                }
                if let row = decision {
                    let action = approve ? "approve" : "skip"
                    try Worker.call("decide",safeOptions + ["--token",row.token,"--decision",action])
                    msg = approve ? "已批准该版本" : "已跳过该版本，来源文件保留"
                }
                if audit {
                    let a = try JSONDecoder().decode(Audit.self,from:Worker.call("audit",["--limit","32"]))
                    msg = "巡检 \(a.done)/\(a.total) · 异常 \(a.faults) 件"
                }
                if let src = snapshot {
                    let dest = Worker.base.appendingPathComponent("Restored-" + UUID().uuidString)
                    let data = try Worker.call(passphrase.isEmpty ? "restore" : "unseal",["--snapshot",src.path],input:passphrase,home:dest)
                    let ex = try JSONDecoder().decode(Export.self,from:data)
                    output = URL(fileURLWithPath:ex.output)
                    msg = "恢复校验通过，已打开独立副本。当前库未切换"
                }
                if let pause = ocrPause {
                    try Worker.call("ocr-control",["--ocr-control",pause ? "pause" : "resume"])
                    msg = pause ? "图片识别已暂停" : "已启用按需识别，不会自动处理归档"
                }
                if let row = image {msg = try Worker.ocr(row).message}
                if let action = export {
                    let ex = try JSONDecoder().decode(Export.self,from:Worker.call(action,["--day",key],input:passphrase))
                    output = URL(fileURLWithPath:ex.output)
                    msg = action == "seal" ? "备份已校验，请另存到安全介质" : action == "backup" ? "备份校验通过" : "已导出 \(key) 全日记录 · 缺失原件 \(ex.missing ?? 0) 件"
                }
            } catch {failure += " " + error.localizedDescription}
            do {
                if result == nil {
                    result = try JSONDecoder().decode(Report.self,from:Worker.call("list",args,input:Data(q.utf8)))
                }
            } catch {failure += " " + error.localizedDescription}
            let delivery = (saved,msg,failure,result,output,blocked)
            DispatchQueue.main.async {
                if let n=delivery.5 {self.blockedBatches=n}
                if !delivery.0 {
                    self.needsDrain = true
                    self.retryDrain = Date().addingTimeInterval(60)
                }
                else if self.pending.isEmpty && self.draft.isEmpty {self.queueWarning = ""}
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
        if !draft.trimmingCharacters(in:.whitespacesAndNewlines).isEmpty {
            let choice=NSAlert()
            choice.messageText="还有未保存的随记"
            choice.addButton(withTitle:"返回编辑")
            choice.addButton(withTitle:"放弃草稿并退出")
            if choice.runModal() != .alertSecondButtonReturn {return false}
        }
        DiaWatch.shared.stop()
        let tail = current.isEmpty ? [] : [Event("close",current)]
        do {
            try Worker.stage(pending + tail)
            needsDrain = true
            pending = []
            current = ""
            try Worker.queue.sync { _ = try Worker.drain() }
            return true
        }
        catch {
            let a = NSAlert(); a.messageText = "有未写入的记录"; a.informativeText = error.localizedDescription
            a.addButton(withTitle:"返回重试");a.addButton(withTitle:"退出，保留已落盘的队列")
            return a.runModal() == .alertSecondButtonReturn
        }
    }
}

