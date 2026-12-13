import AppKit
import SwiftUI

private func duration(_ ms: Int) -> String {
    let seconds = ms/1000
    return String(format:"%02d:%02d:%02d",seconds/3600,seconds/60%60,seconds%60)
}
private struct EventView: View {
    let row: Entry
    let ocrPaused: Bool
    let recognize: () -> Void
    @State private var expanded = false
    var body: some View {
        HStack(alignment:.top,spacing:14) {
            VStack(alignment:.trailing,spacing:5) {
                Text(String(row.when.dropFirst(11).prefix(12))).font(.system(.caption,design:.monospaced))
                Text(String(row.when.prefix(10))).font(.caption2).foregroundStyle(.secondary)
            }.frame(width:92,alignment:.trailing)
            Image(systemName:row.device == "Mac" ? "desktopcomputer" : "iphone")
                .foregroundColor(row.device == "Mac" ? .indigo : .teal).frame(width:18)
            VStack(alignment:.leading,spacing:6) {
                HStack {
                    Text(verbatim:row.app.isEmpty ? row.label : row.app).fontWeight(.medium)
                    if !row.app.isEmpty {Text(row.label).foregroundStyle(.secondary)}
                    Spacer()
                    if row.kind == "image" && row.ocr_state != "done" && row.method == nil {
                        Button(row.ocr_state == "failed" ? "重试识别" :
                               (ocrPaused ? (row.ocr_state == nil ? "加入识别队列" : "等待恢复") : "识别文字"),
                               action:recognize)
                            .disabled(ocrPaused && row.ocr_state != nil)
                    }
                    if !row.path.isEmpty {
                        Button("打开原件") {if !NSWorkspace.shared.open(URL(fileURLWithPath:row.path)) {
                                NSWorkspace.shared.activateFileViewerSelecting([URL(fileURLWithPath:row.path)])
                            }}
                    }
                }
                if !row.detail.isEmpty {
                    Text(verbatim:row.detail).lineLimit(expanded ? nil : 3).textSelection(.enabled)
                    if row.detail.count>60 || row.detail.contains("\n") {
                        Button(expanded ? "收起" : "展开预览"){expanded.toggle()}.buttonStyle(.link)
                    }
                }
                if let result = row.recognized, !result.isEmpty {
                    Text("图片识别 · " + (row.method ?? "本机")).font(.caption).foregroundStyle(.secondary)
                    Text(verbatim:result).lineLimit(expanded ? nil : 3).textSelection(.enabled)
                    if row.detail.isEmpty || (row.detail.count<=60 && !row.detail.contains("\n")) {
                        Button(expanded ? "收起" : "展开预览"){expanded.toggle()}.buttonStyle(.link)
                    }
                } else if row.ocr_state == "done" {
                    Text("识别完成，未发现文字").font(.caption).foregroundStyle(.secondary)
                }
                if let text = row.transcript, !text.isEmpty {
                    Text("语音转写 · 本机").font(.caption).foregroundStyle(.secondary)
                    Text(verbatim:text).lineLimit(expanded ? nil : 3).textSelection(.enabled)
                    Button(expanded ? "收起" : "展开预览"){expanded.toggle()}.buttonStyle(.link)
                }
                if let problem = row.ocr_problem {Text(ocrIssue(problem)).font(.caption).foregroundColor(.orange)}
                if !row.flags.isEmpty {Text(row.flags).font(.caption).foregroundColor(.orange)}
                if row.flags.contains("同名文件内容变更") {
                    Text(verbatim:"\(row.source) · \(row.received) 收件 · SHA-256 \((row.digest ?? "").prefix(12))")
                        .font(.caption).textSelection(.enabled)
                }
                if row.kind == "image" || row.kind == "voice" {
                    Text("\(row.source)  ·  \(row.origin)").font(.caption).foregroundStyle(.secondary)
                }
            }
        }.padding(.vertical,9).controlSize(.small)
    }
}

private struct HealthView: View {
    @ObservedObject var log: Journal
    let report: Report
    var body: some View {
        let a = report.audit
        VStack(alignment:.leading,spacing:8) {
            Text("原件核对 · 全部日期").fontWeight(.semibold)
            if log.blockedBatches>0 {
                Button("隔离异常批次并保留"){log.holdBlocked()}
            }
            if report.heldBatches>0 {
                Text("隔离中 \(report.heldBatches) 批 · 未计入时间线").foregroundColor(.orange).font(.caption)
                Button("重试隔离批次"){log.refresh(recovery:"retry-held")}
            }
            if let stamp = report.lastReceipt {
                Text("最近收件 " + String(stamp.prefix(19)).replacingOccurrences(of:"T",with:" "))
                    .font(.caption).foregroundStyle(.secondary)
            }
            if a.active || a.finished != nil {
                ProgressView(value:Double(a.done), total:Double(max(a.total,1)))
                Text("巡检 \(a.done)/\(a.total) 件 · 异常 \(a.faults) 件").font(.caption)
            }
            HStack {
                Button(a.active ? (log.auditHeld ? "继续巡检" : "暂停巡检") : "巡检原件") {
                    log.toggleAudit()
                }.disabled(log.paused)
                if report.conflicts > 0 || log.conflictsOnly {
                    Button(log.conflictsOnly ? "退出核对" : "同名 \(report.conflicts) 组") {log.showConflicts()}
                }
            }
            if a.faults>0 {
                Text("请先让访达下载手机原件，再点「重查原件」。源文件已丢失时请从备份核对。")
                    .font(.caption).foregroundColor(.orange)
            }
        }
    }
}

private struct ReviewView: View {
    @ObservedObject var log: Journal
    let report: Report
    var body: some View {
        VStack(alignment:.leading,spacing:6) {
            Text("已归档原件 " + ByteCountFormatter.string(fromByteCount:Int64(report.usedBytes),countStyle:.binary)).font(.caption)
            if report.reviewCount > 0 {
                DisclosureGroup("待本人核对 \(report.reviewCount) 件") {
                    Text("仅列出前 30 件。先在访达检查，再允许归档。跳过会记住本目录下的该文件版本。")
                        .font(.caption).foregroundStyle(.secondary)
                    ForEach(report.reviews) { row in
                        VStack(alignment:.leading,spacing:4) {
                            Text(verbatim:row.path).font(.caption).lineLimit(2)
                            HStack {
                                Button("定位") {
                                    let file = URL(fileURLWithPath:log.inbox).appendingPathComponent(row.path)
                                    NSWorkspace.shared.activateFileViewerSelecting([file])
                                }
                                Button("允许"){log.review(row,approve:true)}
                                Button("跳过"){log.review(row,approve:false)}
                            }.controlSize(.small)
                        }.padding(.vertical,4)
                    }
                }.disabled(log.inbox.isEmpty || log.paused)
            }
        }
    }
}

struct Dashboard: View {
    @ObservedObject var log: Journal
    func move(_ n: Int) {
        log.date = log.date.addingTimeInterval(Double(n*86400)); log.offset = 0; log.refresh()
    }
    var sidebar: some View {
        ScrollView {
            VStack(alignment:.leading,spacing:14) {
                Label("LifeLog Local",systemImage:"square.stack.3d.up.fill").font(.title.bold()).foregroundColor(.teal)
                Text(log.paused ? "已暂停自动采集" : "加密资料库  ·  已解锁").foregroundStyle(.secondary)
                Divider()
                Button("运行隔离自检"){log.selfCheck()}.help("用临时样本验证收件、识别与恢复，不写入当前资料库")
                Text("iPhone 收件目录").fontWeight(.semibold)
                if log.inbox.isEmpty {
                    Text("选择「文件」里保存截图和开关记录的 LifeLog 文件夹。").foregroundStyle(.secondary)
                } else {Text(verbatim:log.inbox).font(.caption).lineLimit(3).truncationMode(.middle).textSelection(.enabled)}
                HStack {
                    Button(log.inbox.isEmpty ? "选择文件夹…" : "更换…"){log.choose()}
                    if !log.inbox.isEmpty {Button("断开"){log.disconnect()}}
                }
                if !log.inbox.isEmpty {
                    HStack {
                        Button("立即导入"){log.refresh(scan:true)}
                        Button("重查原件"){log.refresh(scan:true,verify:true)}
                    }.disabled(log.paused)
                }
                Toggle("记录 Mac 前台应用",isOn:Binding(get:{log.tracking},set:{log.setTracking($0)})).toggleStyle(.switch)
                if log.idle {Text("闲置中，已停止累计前台时长").font(.caption)}
                DisclosureGroup("采集保护") {
                    VStack(alignment:.leading,spacing:6) {
                        Toggle("登录时启动",isOn:Binding(get:{log.atLogin},set:{log.setLogin($0)}))
                        if !log.loginMessage.isEmpty {Text(log.loginMessage).font(.caption).foregroundColor(.orange)}
                        Picker("闲置后切段",selection:$log.idleMinutes) {
                            Text("关闭").tag(0)
                            Text("5 分钟").tag(5)
                            Text("10 分钟").tag(10)
                            Text("30 分钟").tag(30)
                        }
                        Text("阅读时也可能没有操作。仅检查距上次输入的时间。").font(.caption)
                        Text("跳过这些 Mac 应用，按名称匹配，逗号分隔。手机原件不受影响。").font(.caption)
                        TextField("排除的应用",text:$log.excluded,axis:.vertical)
                            .textFieldStyle(.roundedBorder).lineLimit(2...5)
                        Toggle("先审查图片、语音、分享和通知",isOn:$log.reviewMedia)
                        Text("疑似密码或验证码的文字会自动待审。此开关只影响新收件。").font(.caption)
                        Picker("原件上限",selection:$log.cap) {
                            Text("不限").tag(0)
                            Text("1 GiB").tag(1024)
                            Text("5 GiB").tag(5120)
                            Text("20 GiB").tag(20480)
                        }
                        Picker("收件预留",selection:$log.reserve) {
                            Text("不预留").tag(0)
                            Text("512 MiB").tag(512)
                            Text("1 GiB").tag(1024)
                            Text("2 GiB").tag(2048)
                        }
                        Text("不足时等待重试，不删除旧记录。").font(.caption)
                    }
                }
                Button(log.paused ? "恢复自动采集" : "暂停自动采集"){log.pause()}
                Divider()
                if let r = log.report {
                    Button(r.ocrPaused ? "启用按需图片识别" : "暂停图片识别") {
                        log.refresh(ocrPause:!r.ocrPaused)
                    }.help("不自动扫描图片。仅运行所选图片的本机识别。")
                    Text("\(r.day)  ·  北京时间").font(.subheadline.weight(.medium))
                    Text(duration(r.coverage)).font(.system(size:29,weight:.semibold,design:.rounded)).monospacedDigit()
                    Text("已配对前台时长 · 跨设备去重").font(.caption).foregroundStyle(.secondary)
                    DisclosureGroup("交易历史 · 只读导入") {
                        Text(r.trading.observed_app ? "有 MT5 应用开关记录" : "未观测到 MT5 应用开关").font(.caption)
                        if r.trading.sources.isEmpty {
                            Text("未导入交易历史，成交未知").font(.caption)
                        }
                        ForEach(r.trading.sources) { account in
                            if let total = account.total_deals {
                                Text(verbatim:"\(account.source)：按声明完整的导入历史，共 \(total) 笔").font(.caption)
                            } else {
                                Text(verbatim:"\(account.source)：已导入 \(account.imported_deals) 笔，全日总数未知").font(.caption)
                            }
                        }
                    }
                    Text("\(r.total) 条记录  ·  \(r.counts["image",default:0]) 张图片")
                    ForEach(Array(r.stats.prefix(6).indices), id:\.self) { i in
                        HStack {
                            Text("\(r.stats[i].device) · \(r.stats[i].app)").lineLimit(1)
                            Spacer(); Text(duration(r.stats[i].elapsed)).monospacedDigit()
                        }.font(.caption)
                    }
                    ReviewView(log:log,report:r)
                    HealthView(log:log,report:r)
                    DisclosureGroup("配对待核 \(r.unpaired) 条") {
                        ForEach(r.issues.indices,id:\.self) { i in
                            let x = r.issues[i]
                            Text("\(x.device) · \(x.app) \(x.why)").font(.caption).frame(maxWidth:.infinity,alignment:.leading)
                        }
                    }
                    DisclosureGroup("待下载或异常 \(r.problemCount) 件") {
                        ForEach(r.problems.indices,id:\.self) { i in
                            Text("\(r.problems[i].path) · \(r.problems[i].detail)").font(.caption).textSelection(.enabled)
                        }
                    }
                    Text("待核和异常列表各显示前 50 条。").font(.caption2).foregroundStyle(.secondary)
                }
                Divider()
                Button("导出所选日全部原件及日报"){log.refresh(export:"daily")}
                Button("创建加密备份…"){log.encrypted(restore:false)}
                Button("从加密备份恢复…"){log.encrypted(restore:true)}
                Text("请将加密备份另存到其他安全介质。").font(.caption).foregroundStyle(.secondary)
                Button("从明文备份恢复…"){log.recover()}
                Button("打开已解锁的资料库"){NSWorkspace.shared.open(Worker.base)}.buttonStyle(.link)
            }.frame(maxWidth:.infinity,alignment:.leading).padding(20)
        }.frame(width:276).background(Color(nsColor:.windowBackgroundColor))
    }
    var top: some View {
        VStack(alignment:.leading,spacing:14) {
            HStack {
                Text(log.conflictsOnly ? "同名版本核对" : "时间线").font(.title2.weight(.semibold))
                Spacer()
                Button("‹"){move(-1)}.help("前一天")
                DatePicker("日期",selection:Binding(get:{log.date},set:{log.date = $0;log.offset = 0;log.refresh()}),displayedComponents:.date)
                    .labelsHidden().environment(\.timeZone,china).environment(\.locale,Locale(identifier:"zh_CN"))
                Button("›"){move(1)}.help("后一天")
                Button("今天"){log.date = Date(); move(0)}
            }
            HStack {
                TextField("搜索应用、随记或原文，多词用空格分隔",text:$log.query).onSubmit {log.offset = 0;log.refresh()}
                Toggle("所有日期",isOn:Binding(get:{log.allDays},set:{log.allDays = $0;log.offset = 0;log.refresh()}))
                Button("查找"){log.offset = 0;log.refresh()}
            }
            HStack {
                TextField("此刻的想法，按回车保存到今天",text:$log.draft).onSubmit {log.submit()}
                Button("记下"){log.submit()}.buttonStyle(.borderedProminent).tint(.teal)
            }
        }.textFieldStyle(.roundedBorder)
    }
    var body: some View {
        HStack(spacing:0) {
            sidebar
            Divider()
            VStack(alignment:.leading,spacing:14) {
                top
                Divider()
                if let r = log.report, !r.rows.isEmpty {
                    ScrollView {
                        LazyVStack(alignment:.leading,spacing:0) {
                            ForEach(r.rows) { row in
                                EventView(row:row,ocrPaused:r.ocrPaused) {log.refresh(image:row)}
                                Divider()
                            }
                        }.padding(.trailing,6)
                    }.id("\(r.day)-\(log.offset)-\(log.allDays)")
                    HStack {
                        Button("上一页"){log.offset = max(0,log.offset-100);log.refresh()}.disabled(log.offset==0)
                        Text("第 \(log.offset/100+1) 页 · 最新在前").font(.caption).foregroundStyle(.secondary)
                        Button("下一页"){log.offset += 100;log.refresh()}.disabled(!r.more)
                    }
                } else {
                    Spacer()
                    VStack(spacing:12) {
                        Image(systemName:"tray").font(.largeTitle).foregroundColor(.teal)
                        if log.inbox.isEmpty && log.query.isEmpty && !log.conflictsOnly {
                            Text("先用一条随记试试").font(.title3.bold())
                            Text("在上方写一句话，按回车保存。").foregroundStyle(.secondary)
                            Text("准备好后再接入手机，新图片和语音默认先待审。").font(.callout)
                            Button("选择 iPhone 收件目录…"){log.choose()}.buttonStyle(.borderedProminent).tint(.teal)
                        } else {
                            Text("当前范围还没有记录").font(.headline)
                            Text("试试「所有日期」，或查看左侧待审项目。").foregroundStyle(.secondary)
                        }
                        if log.offset>0 {Button("回到首页"){log.offset = 0;log.refresh()}}
                    }.frame(maxWidth:.infinity)
                    Spacer()
                }
                Divider()
                HStack {
                    if log.busy { ProgressView().controlSize(.small);Text("正在本机处理…") }
                    else {Text(log.status)}
                    Spacer()
                    Text("正文预览最多 800 字").foregroundStyle(.secondary)
                }.font(.caption)
                if log.blockedBatches>0 {
                    Button("有 \(log.blockedBatches) 批记录被阻塞，隔离并保留…"){log.holdBlocked()}.foregroundColor(.orange)
                }
                if !log.queueWarning.isEmpty {Text(log.queueWarning).foregroundColor(.red)}
                if !log.warning.isEmpty {Text(log.warning).foregroundColor(.red).textSelection(.enabled)}
            }.padding(22)
        }.disabled(log.busy).frame(minWidth:890,minHeight:620)
    }
}

@main
final class Launcher: NSObject, NSApplicationDelegate, NSMenuDelegate {
    var window: NSWindow!
    var item: NSStatusItem!
    let log = Journal()
    @MainActor static func main() {
        if CommandLine.arguments.count == 3 && CommandLine.arguments[1] == "--vision-ocr" {
            exit(Worker.visionOCR(CommandLine.arguments[2]))
        }
        if CommandLine.arguments.contains("--vault-smoke-test") {
            do {try Worker.vaultSmoke()}
            catch {fputs(error.localizedDescription + "\n",stderr);exit(1)}
            return
        }
        if CommandLine.arguments.contains("--smoke-test") {
            do { try Worker.smokeTest() }
            catch { fputs(error.localizedDescription + "\n",stderr); exit(1) }
            return
        }
        let app = NSApplication.shared
        let owner = Launcher()
        app.delegate = owner
        app.setActivationPolicy(.regular)
        withExtendedLifetime(owner) {app.run()}
    }
    func applicationDidFinishLaunching(_ notification: Notification) {
        NSApp.activate(ignoringOtherApps:true)
        guard Worker.askForStore() else {NSApp.terminate(nil);return}
        window = NSWindow(contentRect:NSRect(x:0,y:0,width:1040,height:720),
            styleMask:[.titled,.closable,.miniaturizable,.resizable],backing:.buffered,defer:false)
        window.isReleasedWhenClosed = false
        window.title = "LifeLog Local"
        window.contentView = NSHostingView(rootView:Dashboard(log:log))
        window.center()
        item = NSStatusBar.system.statusItem(withLength:NSStatusItem.variableLength)
        item.button?.title = "LifeLog Local"
        let menu = NSMenu(); menu.delegate = self; item.menu = menu
        log.start(); show()
    }
    func menuNeedsUpdate(_ menu: NSMenu) {
        menu.removeAllItems()
        let info = log.paused ? "已暂停" : (log.tracking ? "记录 Mac 前台应用中" : "Mac 应用记录已关")
        menu.addItem(withTitle:info,action:nil,keyEquivalent:"")
        menu.addItem(withTitle:"打开时间线",action:#selector(show),keyEquivalent:"").target = self
        menu.addItem(withTitle:log.paused ? "恢复自动采集" : "暂停自动采集",action:#selector(pause),keyEquivalent:"").target = self
        menu.addItem(.separator())
        menu.addItem(withTitle:"退出并锁定 LifeLog Local",action:#selector(NSApplication.terminate(_:)),keyEquivalent:"q").target = NSApp
    }
    @objc func show() {
        guard window != nil && Worker.vaultID != nil else {return}
        log.loginState()
        window.makeKeyAndOrderFront(nil)
        NSApp.activate(ignoringOtherApps:true)
    }
    @objc func pause() {log.pause()}
    func applicationShouldHandleReopen(_ sender:NSApplication,hasVisibleWindows flag:Bool) -> Bool {show();return true}
    func applicationShouldTerminate(_ sender:NSApplication) -> NSApplication.TerminateReply {
        guard Worker.vaultID != nil else {return .terminateNow}
        if log.busy {
            let alert=NSAlert()
            alert.messageText="正在处理本机数据"
            alert.informativeText="请等当前操作结束，再退出并锁定资料库。"
            alert.runModal()
            return .terminateCancel
        }
        guard log.finish() else {return .terminateCancel}
        do {
            try Worker.closeVault()
            return .terminateNow
        } catch {
            let alert=NSAlert()
            alert.messageText="加密卷还没有锁定"
            alert.informativeText=error.localizedDescription
            alert.addButton(withTitle:"返回并处理")
            alert.runModal()
            log.reconcile()
            return .terminateCancel
        }
    }
}
