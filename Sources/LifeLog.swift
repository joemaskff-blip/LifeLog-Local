import AppKit
import SwiftUI
import Combine

private func duration(_ ms: Int) -> String {
    let seconds = ms/1000
    return String(format:"%02d:%02d:%02d",seconds/3600,seconds/60%60,seconds%60)
}
// Two static washes behind a small number of native material surfaces.
// Keep scrolling rows solid, and honour the system transparency preference.
private struct Surface: ViewModifier {
    var radius: CGFloat
    var raised: Bool
    @Environment(\.colorScheme) var scheme
    @Environment(\.accessibilityReduceTransparency) var solid
    func body(content: Content) -> some View {
        let dark = scheme == .dark
        let shape = RoundedRectangle(cornerRadius:radius,style:.circular)
        return content.background {
            if solid {
                shape.fill(dark ? Color(red:0.18,green:0.19,blue:0.21) : Color(white:0.998))
            } else {
                shape.fill(.ultraThinMaterial)
                shape.fill(LinearGradient(colors:[
                    (dark ? Color(white:0.24) : Color.white).opacity(0.76),
                    (dark ? Color(white:0.14) : Color.white).opacity(0.43)
                ],startPoint:.topLeading,endPoint:.bottomTrailing))
            }
        }
        .overlay(shape.strokeBorder(LinearGradient(colors:[
            dark ? .white.opacity(0.25) : .black.opacity(0.10),
            dark ? .white.opacity(0.07) : .black.opacity(0.05)
        ],startPoint:.topLeading,endPoint:.bottomTrailing),lineWidth:1).allowsHitTesting(false))
        .shadow(color:.black.opacity(raised ? (dark ? 0.2 : 0.07) : 0),radius:12,y:4)
    }
}
private extension View {
    func glass(_ radius:CGFloat=16,raised:Bool=false) -> some View {
        modifier(Surface(radius:radius,raised:raised))
    }
}

private struct ToolIcon: View {
    let icon:String
    let title:String
    let action:()->Void
    @State private var hovering=false
    init(_ icon:String,_ title:String, action:@escaping ()->Void) {
        self.icon=icon; self.title=title; self.action=action
    }
    var body:some View {
        Button(action:action) {
            Image(systemName:icon).font(.system(size:15,weight:.medium))
                .frame(width:30,height:30).contentShape(Circle())
                .background(Circle().fill(Color.primary.opacity(hovering ? 0.085 : 0)))
        }.buttonStyle(.plain).help(title).accessibilityLabel(Text(title))
            .onHover {hovering=$0}
    }
}

private enum SectionID:String,CaseIterable {
    case timeline="时间线", search="搜索记录", inbox="收件箱", vault="资料库", settings="采集设置"
    var icon:String {
        switch self {
        case .timeline:return "clock"
        case .search:return "magnifyingglass"
        case .inbox:return "tray"
        case .vault:return "externaldrive"
        case .settings:return "slider.horizontal.3"
        }
    }
    var isFeed:Bool {self == .timeline || self == .search}
}

private struct NavRow: View {
    let section:SectionID
    var selected:Bool
    var hint:String
    var action:()->Void
    @State private var hover=false
    var body:some View {
        Button(action:action) {
            HStack(spacing:11) {
                Image(systemName:section.icon).frame(width:20).font(.system(size:15,weight:.medium))
                Text(section.rawValue).font(.system(size:14,weight:selected ? .semibold : .regular))
                Spacer()
                if !hint.isEmpty {Text(hint).font(.system(size:12)).foregroundStyle(.secondary)}
            }.padding(.horizontal,12).frame(height:39).contentShape(Rectangle())
                .background(RoundedRectangle(cornerRadius:12,style:.continuous)
                    .fill(Color.primary.opacity(selected ? 0.092 : (hover ? 0.05 : 0))))
        }.buttonStyle(.plain).onHover {hover=$0}
            .accessibilityAddTraits(selected ? .isSelected : [])
    }
}

private struct DaySummary: View {
    let report:Report
    let colors:[Color] = [Color(red:0.13,green:0.67,blue:0.54),.indigo,.orange,.blue]
    var body:some View {
        VStack(alignment:.leading,spacing:10) {
            HStack {
                Text("前台时长").fontWeight(.medium)
                Spacer()
                Image(systemName:"chart.bar.fill").foregroundStyle(.secondary)
            }.font(.system(size:12))
            Text(duration(report.coverage)).font(.system(size:28,weight:.semibold,design:.rounded)).monospacedDigit()
                .help("选定日期内已配对的前台区间，跨设备重叠只计一次")
            Text("\(report.total) 条记录  ·  \(report.counts["image",default:0]) 张图片")
                .foregroundStyle(.secondary).font(.system(size:12))
            if !report.stats.isEmpty {
                Divider().padding(.vertical,2)
                ForEach(Array(report.stats.prefix(4).indices),id:\.self) { i in
                    let stat=report.stats[i]
                    HStack(spacing:7) {
                        Circle().fill(colors[i]).frame(width:7,height:7)
                        Text(verbatim:stat.app).lineLimit(1)
                        Spacer(minLength:2)
                        Text(duration(stat.elapsed)).monospacedDigit().foregroundStyle(.secondary)
                    }.font(.system(size:12)).help(stat.device+" · "+stat.app)
                }
            }
        }.padding(16).glass(19)
    }
}

private struct EventView: View {
    let row: Entry
    let ocrPaused: Bool
    let recognize: () -> Void
    let showDay:Bool
    @State private var expanded=false
    @Environment(\.colorScheme) var scheme
    private var symbol:String {
        switch row.kind {
        case "share":return "bookmark"
        case "image":return "photo"
        case "voice":return "waveform"
        case "notify":return "bell"
        case "gap":return "ellipsis"
        default:return row.device=="Mac" ? "desktopcomputer" : "iphone"
        }
    }
    private var color:Color {
        if row.kind=="share" {return .orange}
        if row.kind=="image" || row.kind=="voice" {return .blue}
        if row.kind=="close" {return .secondary}
        return row.device=="Mac" ? .indigo : Color(red:0.10,green:0.63,blue:0.51)
    }
    private var stamp:some View {
        let time=String(row.when.dropFirst(11).prefix(8))
        return Text(verbatim:(showDay ? String(row.when.prefix(10))+"  " : "")+time)
            .monospacedDigit().help(row.when).accessibilityLabel(Text(row.when))
    }
    private var note:some View {
        VStack(alignment:.trailing,spacing:6) {
            Text(verbatim:row.detail).font(.system(size:15)).lineSpacing(5)
                .lineLimit(expanded ? nil : 4).textSelection(.enabled)
                .padding(.horizontal,17).padding(.vertical,12)
                .background(RoundedRectangle(cornerRadius:21,style:.continuous)
                    .fill(Color.primary.opacity(scheme == .dark ? 0.095 : 0.055)))
            HStack(spacing:7) {
                if row.detail.count>65 || row.detail.contains("\n") {
                    Button(expanded ? "收起" : "展开预览"){expanded.toggle()}.buttonStyle(.link)
                }
                Text("随记").fontWeight(.medium)
                Text("·")
                stamp
            }.font(.system(size:11)).foregroundStyle(.secondary).padding(.trailing,6)
        }.padding(.leading,50).frame(maxWidth:.infinity,alignment:.trailing).padding(.vertical,12)
    }
    private var actions:some View {
        HStack(spacing:5) {
            if row.kind == "image" && row.ocr_state != "done" && row.method == nil {
                Button(row.ocr_state == "failed" ? "重试识别" :
                       (ocrPaused ? (row.ocr_state == nil ? "加入识别队列" : "等待恢复") : "识别文字"),action:recognize)
                    .disabled(ocrPaused && row.ocr_state != nil).controlSize(.small)
            }
            if !row.path.isEmpty {
                ToolIcon("arrow.up.right","打开原件") {
                    if !NSWorkspace.shared.open(URL(fileURLWithPath:row.path)) {
                        NSWorkspace.shared.activateFileViewerSelecting([URL(fileURLWithPath:row.path)])
                    }
                }.foregroundStyle(.secondary)
            }
        }
    }
    @ViewBuilder private var details:some View {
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
    var body:some View {
        if row.kind=="note" && row.flags.isEmpty && row.path.isEmpty {
            note
        } else {
            HStack(alignment:.top,spacing:13) {
                Image(systemName:symbol).font(.system(size:16,weight:.medium)).foregroundStyle(color)
                    .frame(width:36,height:36).background(Circle().fill(color.opacity(0.105)))
                VStack(alignment:.leading,spacing:6) {
                    HStack(spacing:8) {
                        Text(verbatim:row.app.isEmpty ? row.label : row.app)
                            .font(.system(size:15,weight:.medium)).lineLimit(2)
                        if !row.app.isEmpty {
                            Text(row.label).font(.system(size:13)).foregroundStyle(.secondary)
                        }
                    }
                    HStack(spacing:7) {
                        Text(verbatim:row.device)
                        Text("·")
                        stamp
                    }.font(.system(size:12)).foregroundStyle(.secondary)
                    details
                }
                Spacer(minLength:0)
                actions
            }.padding(.vertical,12)
        }
    }
}

private struct HealthView: View {
    @ObservedObject var log: Journal
    let report: Report
    var returnToFeed:()->Void = {}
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
                    Button(log.conflictsOnly ? "退出核对" : "同名 \(report.conflicts) 组") {log.showConflicts();returnToFeed()}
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

private extension Notification.Name {
    static let journalSearch = Notification.Name("JournalSearch")
    static let journalCompose = Notification.Name("JournalCompose")
    static let journalSettings = Notification.Name("JournalSettings")
}

struct Dashboard: View {
    @ObservedObject var log:Journal
    @Environment(\.colorScheme) private var scheme
    @Environment(\.accessibilityReduceTransparency) private var solid
    @State private var page:SectionID = .timeline
    @State private var listRevision=0
    @State private var calendarOpen=false
    @State private var sideVisible=true
    @FocusState private var focus:Field?
    private enum Field {case note,query}
    private var dark:Bool {scheme == .dark}
    private var section:SectionID {
        if page == .timeline && (!log.query.isEmpty || log.allDays || log.conflictsOnly) {return .search}
        return page
    }
    private var dateTitle:String {
        let f=DateFormatter()
        f.locale=Locale(identifier:"zh_CN")
        f.timeZone=china
        f.dateFormat=dayKey(log.date).prefix(4) == dayKey(Date()).prefix(4) ? "M月d日  EEEE" : "yyyy年M月d日  EEEE"
        return f.string(from:log.date)
    }
    private func select(_ target:SectionID) {
        guard !log.busy else {return}
        focus=nil
        page=target
        if target == .timeline && (log.conflictsOnly || log.allDays || !log.query.isEmpty || log.offset>0) {
            log.conflictsOnly=false; log.allDays=false; log.query=""; log.offset=0; log.refresh()
        }
        if target == .search {DispatchQueue.main.async {focus = .query}}
    }
    private func selectDate(_ date:Date) {
        calendarOpen=false
        log.date=date; log.offset=0; log.allDays=false; log.refresh()
    }
    private func save() {
        guard !log.busy else {return}
        let hasNote = !log.draft.trimmingCharacters(in:.whitespacesAndNewlines).isEmpty
        log.submit()
        if hasNote && log.draft.isEmpty {page = .timeline; listRevision+=1}
    }
    private func nav(_ item:SectionID,_ hint:String="") -> some View {
        NavRow(section:item,selected:section==item,hint:hint){select(item)}
    }
    private var sidebar:some View {
        VStack(spacing:0) {
            HStack(spacing:10) {
                Image(systemName:"square.stack.3d.up.fill").font(.system(size:20,weight:.medium))
                Text("LifeLog").font(.system(size:19,weight:.semibold))
                Spacer()
                ToolIcon("sidebar.left","收起侧栏"){sideVisible=false}
            }.padding(.horizontal,20).frame(height:68)
            ScrollView(showsIndicators:false) {
                VStack(alignment:.leading,spacing:3) {
                    nav(.timeline)
                    nav(.search,"⌘ F")
                    let pending=log.report?.reviewCount ?? 0
                    nav(.inbox,pending>0 ? String(pending) : "")
                    nav(.vault)
                    if let r=log.report {
                        Text(verbatim:r.day+"  ·  北京时间").foregroundStyle(.secondary)
                            .font(.system(size:11,weight:.medium)).padding(.leading,11).padding(.top,22).padding(.bottom,6)
                        DaySummary(report:r).padding(.horizontal,3)
                        if r.problemCount+r.conflicts+r.heldBatches+r.unpaired>0 {
                            Button {select(.vault)} label:{
                                HStack {
                                    Image(systemName:"checklist")
                                    Text("待核对")
                                    Spacer()
                                    Text("\(r.problemCount+r.conflicts+r.heldBatches+r.unpaired)")
                                    Image(systemName:"chevron.right").font(.caption2)
                                }.padding(.horizontal,13).padding(.vertical,10).contentShape(Rectangle())
                            }.buttonStyle(.plain).foregroundStyle(.secondary).help("查看配对、批次与原件状态")
                        }
                    }
                }.padding(.horizontal,13)
            }
            VStack(spacing:10) {
                nav(.settings)
                Divider()
                HStack(spacing:10) {
                    Image(systemName:"lock.open").frame(width:31,height:31)
                        .background(Circle().fill(Color.primary.opacity(0.066)))
                    VStack(alignment:.leading,spacing:4) {
                        Text("本机加密库").font(.system(size:13,weight:.medium))
                        Text(log.paused ? "已解锁 · 采集暂停" : "已解锁").foregroundStyle(.secondary).font(.system(size:11))
                    }
                    Spacer()
                    ToolIcon(log.paused ? "play" : "pause",log.paused ? "恢复自动采集" : "暂停自动采集"){log.pause()}
                }.padding(.horizontal,8)
            }.padding(.horizontal,13).padding(.bottom,18)
        }
        .frame(width:240)
        .background {
            if !solid { Rectangle().fill(.ultraThinMaterial) }
            LinearGradient(colors:dark
                ? [Color(red:0.107,green:0.176,blue:0.173), Color(white:0.119), Color(red:0.142,green:0.146,blue:0.193)]
                : [Color(red:0.89,green:0.958,blue:0.95), Color(white:0.964), Color(red:0.924,green:0.93,blue:0.984)],
                startPoint:.topLeading,endPoint:.bottomTrailing).opacity(solid ? 1 : 0.82)
            Rectangle().fill(Color.primary.opacity(0.055)).frame(width:1).frame(maxWidth:.infinity,alignment:.trailing)

        }
    }
    private var dateControl:some View {
        HStack(spacing:3) {
            ToolIcon("chevron.left","前一天"){selectDate(log.date.addingTimeInterval(-86400))}
            Button {calendarOpen.toggle()} label:{
                HStack(spacing:8) {
                    Text(dateTitle).font(.system(size:14,weight:.medium))
                    Image(systemName:"chevron.down").font(.system(size:10,weight:.semibold)).foregroundStyle(.secondary)
                }.padding(.horizontal,6).frame(height:30).contentShape(Rectangle())
            }.buttonStyle(.plain).help("选取日期 · 北京时间")
                .popover(isPresented:$calendarOpen){
                    DatePicker("选取日期",selection:Binding(get:{log.date},set:selectDate),displayedComponents:.date)
                        .datePickerStyle(.graphical).labelsHidden()
                        .environment(\.timeZone,china).environment(\.locale,Locale(identifier:"zh_CN"))
                        .frame(width:280).padding()
                }
            ToolIcon("chevron.right","后一天"){selectDate(log.date.addingTimeInterval(86400))}
        }.padding(3).glass(22)
    }
    private var header:some View {
        HStack(spacing:14) {
            if !sideVisible {ToolIcon("sidebar.left","展开侧栏"){sideVisible=true}}
            Text(log.conflictsOnly && section.isFeed ? "版本核对" : section.rawValue)
                .font(.system(size:20,weight:.semibold))
            Spacer(minLength:6)
            if section.isFeed {
                dateControl
                Button("今天"){selectDate(Date())}.buttonStyle(.plain).font(.system(size:14))
                ToolIcon("square.and.arrow.up","导出所选日全部原件及日报"){
                    confirmExport=true
                }.disabled(log.report==nil)
            }
        }.padding(.horizontal,28).frame(height:71)
    }
    @State private var confirmExport=false
    private var findBar:some View {
        HStack(spacing:10) {
            Image(systemName:"magnifyingglass").foregroundStyle(.secondary)
            TextField("搜索应用、随记或原文",text:$log.query)
                .textFieldStyle(.plain).focused($focus,equals:.query)
                .onSubmit {listRevision+=1;log.offset=0;log.refresh()}
            if !log.query.isEmpty {
                ToolIcon("xmark.circle.fill","清空关键词"){log.query="";listRevision+=1;log.offset=0;log.refresh()}
            }
            Toggle("所有日期",isOn:Binding(get:{log.allDays},set:{log.allDays=$0;listRevision+=1;log.offset=0;log.refresh()}))
            Button("查找"){listRevision+=1;log.offset=0;log.refresh()}.buttonStyle(.borderless)
            if log.conflictsOnly {
                Button("退出核对"){log.showConflicts();page = .timeline}
            }
        }.font(.system(size:14)).padding(.horizontal,16).frame(height:46).glass(22)
            .padding(.bottom,8)
    }
    private func list(_ r:Report) -> some View {
        ScrollView {
            LazyVStack(alignment:.leading,spacing:1) {
                ForEach(r.rows) { row in
                    EventView(row:row,ocrPaused:r.ocrPaused,recognize:{log.refresh(image:row)},showDay:log.allDays)
                }
                if log.offset>0 || r.more {
                    HStack(spacing:14) {
                        Button("上一页"){log.offset=max(0,log.offset-100);log.refresh()}.disabled(log.offset==0)
                        Text("第 \(log.offset/100+1) 页").font(.caption).foregroundStyle(.secondary)
                        Button("下一页"){log.offset+=100;log.refresh()}.disabled(!r.more)
                    }.frame(maxWidth:.infinity).padding()
                }
            }.padding(.horizontal,10).padding(.vertical,4)
        }.scrollIndicators(.automatic)
        .id("\(r.day)-\(log.offset)-\(log.allDays)-\(log.conflictsOnly)-\(listRevision)")
    }
    private var empty:some View {
        VStack(spacing:14) {
            Image(systemName:section == .search ? "magnifyingglass" : "square.stack.3d.up")
                .font(.system(size:32,weight:.light))
            if log.busy {
                Text("正在读取记录…")
            } else if log.report == nil {
                Text("未能读取时间线")
                Button("重新读取"){log.refresh()}
            } else if section == .search || log.offset>0 {
                Text("没有匹配的记录").font(.title2.weight(.medium))
                Button("返回当天时间线"){select(.timeline)}
            } else {
                Text("此刻，想记下什么？").font(.system(size:25,weight:.medium))
                Text("在下方写一句话，按回车保存到今天。").foregroundStyle(.secondary)
                if log.inbox.isEmpty {Button("接入 iPhone 收件目录"){select(.inbox)}.buttonStyle(.link)}
            }
        }.frame(maxWidth:.infinity,maxHeight:.infinity)
    }
    private var composer:some View {
        HStack(spacing:12) {
            Image(systemName:"square.and.pencil").foregroundStyle(.secondary).font(.system(size:17))
            TextField("写下此刻的想法，保存到今天",text:$log.draft)
                .textFieldStyle(.plain).font(.system(size:15)).focused($focus,equals:.note)
                .onSubmit {save()}
            Button(action:save) {
                Image(systemName:"arrow.up").font(.system(size:17,weight:.semibold))
                    .foregroundColor(dark ? .black : .white)
                    .frame(width:36,height:36).background(Circle().fill(Color.primary))
            }.buttonStyle(.plain).help("保存随记到今天 · 回车").accessibilityLabel("保存随记")
                .disabled(log.draft.trimmingCharacters(in:.whitespacesAndNewlines).isEmpty)
        }.padding(.leading,21).padding(.trailing,11).frame(height:60).glass(30,raised:true)
            .padding(.top,12)
    }
    private var feed:some View {
        VStack(spacing:0) {
            if section == .search {findBar}
            if let r=log.report,!r.rows.isEmpty {list(r)}
            else {empty}
            composer
        }.frame(maxWidth:800).padding(.horizontal,38).frame(maxWidth:.infinity,maxHeight:.infinity)
    }
    private func group<Content:View>(_ title:String,_ icon:String,@ViewBuilder content:()->Content)->some View {
        VStack(alignment:.leading,spacing:14) {
            Label(title,systemImage:icon).font(.system(size:16,weight:.semibold))
            content()
        }.frame(maxWidth:.infinity,alignment:.leading).padding(20).glass(19)
    }
    @ViewBuilder private var inboxPage:some View {
        group("iPhone 收件目录","iphone") {
            if log.inbox.isEmpty {
                Text("只选择专门存放手机记录的文件夹。接入后会扫描其中的图片和事件，不要选择整个云盘。").foregroundStyle(.secondary)
            } else {
                Text(verbatim:log.inbox).textSelection(.enabled)
            }
            HStack {
                Button(log.inbox.isEmpty ? "选择文件夹…" : "更换文件夹…"){log.choose()}
                if !log.inbox.isEmpty {
                    Button("立即导入"){log.refresh(scan:true)}.disabled(log.paused)
                    Button("重查原件"){log.refresh(scan:true,verify:true)}.disabled(log.paused)
                    Button("断开"){log.disconnect()}
                }
            }
            if log.paused {Text("采集已暂停。恢复后再导入。").foregroundStyle(.secondary)}
        }
        if let r=log.report {
            group("收件审查","tray") {
                ReviewView(log:log,report:r)
                if r.reviewCount==0 {Text("暂无待审文件").foregroundStyle(.secondary)}
                if let stamp=r.lastReceipt {Text("最近收件  "+String(stamp.prefix(19)).replacingOccurrences(of:"T",with:" ")).font(.caption)}
            }
        }
    }
    @ViewBuilder private var vaultPage:some View {
        if let r=log.report {
            group("核对与修复","checklist") {
                HealthView(log:log,report:r,returnToFeed:{page = .search})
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
        }
        group("备份与恢复","externaldrive") {
            Text("请将加密备份复制到其他安全介质。恢复时新建独立目录，保留当前资料库。").foregroundStyle(.secondary)
            HStack {
                Button("创建加密备份…"){log.encrypted(restore:false)}
                Button("从加密备份恢复…"){log.encrypted(restore:true)}
                Button("从明文备份恢复…"){log.recover()}
            }
            Button("打开已解锁的资料库"){NSWorkspace.shared.open(Worker.base)}.buttonStyle(.link)
            Button("运行隔离自检"){log.selfCheck()}.help("用临时样本验证收件、识别与恢复，不写入当前资料库")
        }
        if let r=log.report {
            group("选定日期  ·  "+r.day,"calendar") {
                Text("前台时长合并跨设备重叠区间。未配对时段不计入总时长。").foregroundStyle(.secondary)
                ForEach(Array(r.stats.indices),id:\.self){ i in
                    HStack {
                        Text("\(r.stats[i].device) · \(r.stats[i].app)")
                        Spacer()
                        Text(duration(r.stats[i].elapsed)).monospacedDigit()
                    }
                }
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
            }
        }
    }
    @ViewBuilder private var settingsPage:some View {
        group("自动采集","slider.horizontal.3") {
            Toggle("记录 Mac 前台应用",isOn:Binding(get:{log.tracking},set:{log.setTracking($0)})).toggleStyle(.switch)
            if log.idle {Text("闲置中，已停止累计前台时长").font(.caption)}
            Button(log.paused ? "恢复自动采集" : "暂停自动采集"){log.pause()}
            if let r=log.report {
                Button(r.ocrPaused ? "启用按需图片识别" : "暂停图片识别"){log.refresh(ocrPause:!r.ocrPaused)}
                Text("图片识别只在你指定的图片上运行。").font(.caption).foregroundStyle(.secondary)
            }
        }
        group("采集保护","hand.raised") {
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
    private var management:some View {
        ScrollView {
            VStack(alignment:.leading,spacing:16) {
                switch section {
                case .inbox:inboxPage
                case .vault:vaultPage
                case .settings:settingsPage
                default:EmptyView()
                }
            }.padding(.bottom,12).frame(maxWidth:740).padding(.horizontal,30).frame(maxWidth:.infinity)
        }.id(section)
    }
    private var footer:some View {
        VStack(spacing:5) {
            if log.blockedBatches>0 {
                Button("有 \(log.blockedBatches) 批记录被阻塞，隔离并保留…"){log.holdBlocked()}.foregroundColor(.orange)
            }
            if !log.queueWarning.isEmpty {Text(log.queueWarning).foregroundColor(.red).textSelection(.enabled)}
            if !log.warning.isEmpty {Text(log.warning).foregroundColor(.red).textSelection(.enabled)}
            HStack(spacing:8) {
                if log.busy {ProgressView().controlSize(.small);Text("正在本机处理…")}
                else {Text(verbatim:log.status).lineLimit(2).help(log.status)}
                if log.paused {Text("·  采集暂停")}
                if section.isFeed && log.idle {Text("·  闲置中")}
            }.foregroundStyle(.secondary).font(.system(size:11))
        }.padding(.horizontal,25).padding(.vertical,12)
    }
    var body:some View {
        HStack(spacing:0) {
            if sideVisible {sidebar}
            VStack(spacing:0) {
                header
                if section.isFeed {feed}
                else {management}
                footer
            }.frame(maxWidth:.infinity,maxHeight:.infinity)
        }
        .background {
            Color(white:dark ? 0.108 : 0.998)
            RadialGradient(colors:[Color.mint.opacity(dark ? 0.10 : 0.12),.clear],center:UnitPoint(x:0.32,y:1.16),startRadius:0,endRadius:350)
            RadialGradient(colors:[Color.indigo.opacity(dark ? 0.13 : 0.09),.clear],center:.bottomTrailing,startRadius:0,endRadius:380)

        }
        .disabled(log.busy)
        .frame(minWidth:890,minHeight:620)
        .onReceive(NotificationCenter.default.publisher(for:.journalSearch,object:log)) { _ in
            select(.search)
        }
        .onReceive(NotificationCenter.default.publisher(for:.journalSettings,object:log)) { _ in
            select(.settings)
        }
        .onReceive(NotificationCenter.default.publisher(for:.journalCompose,object:log)) { _ in
            if !log.busy {
                if !section.isFeed {page = .timeline}
                DispatchQueue.main.async {focus = .note}
            }
        }
        .alert("导出所选日期的全部记录？",isPresented:$confirmExport) {
            Button("取消",role:.cancel){}
            Button("导出整日"){log.refresh(export:"daily")}
        } message: {
            Text(dayKey(log.date)+" 的日报包括原件和未显示的记录。搜索条件不会限制导出范围。")
        }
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
        installMenus()
        guard Worker.askForStore() else {NSApp.terminate(nil);return}
        window = NSWindow(contentRect:NSRect(x:0,y:0,width:1040,height:720),
            styleMask:[.titled,.closable,.miniaturizable,.resizable],backing:.buffered,defer:false)
        window.isReleasedWhenClosed = false
        window.title = "LifeLog Local"
        window.titlebarAppearsTransparent = true
        window.titleVisibility = .hidden
        window.contentView = NSHostingView(rootView:Dashboard(log:log))
        window.center()
        item = NSStatusBar.system.statusItem(withLength:NSStatusItem.variableLength)
        item.button?.title = "LifeLog Local"
        let menu = NSMenu(); menu.delegate = self; item.menu = menu
        log.start(); show()
    }
    // A programmatic AppKit app has no default Edit menu. Route standard
    // editing commands to the active native responder, including secure fields.
    func installMenus() {
        let bar = NSMenu()
        let app = NSMenu(title:"LifeLog")
        app.addItem(withTitle:"采集设置…",action:#selector(settings),keyEquivalent:",").target=self
        app.addItem(.separator())
        app.addItem(withTitle:"退出并锁定 LifeLog Local",action:#selector(NSApplication.terminate(_:)),keyEquivalent:"q").target=NSApp
        let edit = NSMenu(title:"编辑")
        edit.addItem(withTitle:"撤销",action:Selector(("undo:")),keyEquivalent:"z")
        edit.addItem(withTitle:"重做",action:Selector(("redo:")),keyEquivalent:"Z")
        edit.addItem(.separator())
        edit.addItem(withTitle:"剪切",action:#selector(NSText.cut(_:)),keyEquivalent:"x")
        edit.addItem(withTitle:"复制",action:#selector(NSText.copy(_:)),keyEquivalent:"c")
        edit.addItem(withTitle:"粘贴",action:#selector(NSText.paste(_:)),keyEquivalent:"v")
        edit.addItem(withTitle:"全选",action:#selector(NSText.selectAll(_:)),keyEquivalent:"a")
        let view = NSMenu(title:"记录")
        view.addItem(withTitle:"写随记",action:#selector(compose),keyEquivalent:"n").target=self
        view.addItem(withTitle:"搜索记录",action:#selector(find),keyEquivalent:"f").target=self
        view.addItem(withTitle:"关闭窗口",action:#selector(NSWindow.performClose(_:)),keyEquivalent:"w")
        for m in [app,edit,view] {
            let item=NSMenuItem()
            item.submenu=m
            bar.addItem(item)
        }
        NSApp.mainMenu=bar
    }
    private func openPage(_ name:Notification.Name) {
        guard window != nil, Worker.vaultID != nil, NSApp.modalWindow == nil else {return}
        show()
        NotificationCenter.default.post(name:name,object:log)
    }
    @objc func find(){openPage(.journalSearch)}
    @objc func compose(){openPage(.journalCompose)}
    @objc func settings(){openPage(.journalSettings)}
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
