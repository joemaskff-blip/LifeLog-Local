import AppKit
import SwiftUI

private func duration(_ ms: Int) -> String {
    let seconds = ms/1000
    return String(format:"%02d:%02d:%02d",seconds/3600,seconds/60%60,seconds%60)
}
private struct EventView: View {
    let row: Entry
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
                    if row.kind == "image" { Button("识别文字",action:recognize) }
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

struct Dashboard: View {
    @ObservedObject var log: Journal
    func move(_ n: Int) {
        log.date = log.date.addingTimeInterval(Double(n*86400)); log.offset = 0; log.refresh()
    }
    var sidebar: some View {
        ScrollView {
            VStack(alignment:.leading,spacing:14) {
                Label("LifeLog",systemImage:"square.stack.3d.up.fill").font(.title.bold()).foregroundColor(.teal)
                Text(log.paused ? "已暂停自动采集" : "个人时间线  ·  本机存储").foregroundStyle(.secondary)
                Divider()
                Text("iPhone 收件目录").fontWeight(.semibold)
                if log.inbox.isEmpty {
                    Text("选择「文件」里保存专门用于测试或导入的文件夹。").foregroundStyle(.secondary)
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
                DisclosureGroup("采集保护") {
                    VStack(alignment:.leading,spacing:6) {
                        Text("跳过这些 Mac 应用，按名称匹配，逗号分隔。手机原件不受影响。").font(.caption)
                        TextField("排除的应用",text:$log.excluded,axis:.vertical)
                            .textFieldStyle(.roundedBorder).lineLimit(2...5)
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
                    Text("\(r.day)  ·  北京时间").font(.subheadline.weight(.medium))
                    Text(duration(r.coverage)).font(.system(size:29,weight:.semibold,design:.rounded)).monospacedDigit()
                    Text("已配对前台时长 · 跨设备去重").font(.caption).foregroundStyle(.secondary)
                    Text("\(r.total) 条记录  ·  \(r.counts["image",default:0]) 张图片")
                    ForEach(Array(r.stats.prefix(6).indices), id:\.self) { i in
                        HStack {
                            Text("\(r.stats[i].device) · \(r.stats[i].app)").lineLimit(1)
                            Spacer(); Text(duration(r.stats[i].elapsed)).monospacedDigit()
                        }.font(.caption)
                    }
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
                    Text("列表各显示前 50 条。").font(.caption2).foregroundStyle(.secondary)
                }
                Divider()
                Button("导出所选日全部原件及日报"){log.refresh(export:"daily")}
                Button("生成本机完整备份"){log.refresh(export:"backup")}
                Button("从备份恢复到新目录…"){log.recover()}
                Button("打开数据目录"){NSWorkspace.shared.open(Worker.base)}.buttonStyle(.link)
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
                                EventView(row:row) {log.refresh(image:row)}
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
                        Text("当前范围还没有记录").font(.headline)
                        Text("试试「所有日期」，或在上方记下一句话。").foregroundStyle(.secondary)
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
        menu.addItem(withTitle:"退出 LifeLog Local",action:#selector(NSApplication.terminate(_:)),keyEquivalent:"q").target = NSApp
    }
    @objc func show() {
        window.makeKeyAndOrderFront(nil)
        NSApp.activate(ignoringOtherApps:true)
    }
    @objc func pause() {log.pause()}
    func applicationShouldHandleReopen(_ sender:NSApplication,hasVisibleWindows flag:Bool) -> Bool {show();return true}
    func applicationShouldTerminate(_ sender:NSApplication) -> NSApplication.TerminateReply {
        log.finish() ? .terminateNow : .terminateCancel
    }
}
