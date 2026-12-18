import AppKit
import ServiceManagement
import SwiftUI
import Combine

private func duration(_ ms: Int) -> String {
    ActivityDurationText.format(Int64(ms))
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
extension View {
    func glass(_ radius:CGFloat=16,raised:Bool=false) -> some View {
        modifier(Surface(radius:radius,raised:raised))
    }
}

private struct ToolIcon: View {
    let icon:String
    let title:String
    let action:()->Void
    @LLState private var hovering=false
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

enum SectionID:String,CaseIterable {
    case timeline="时间线", search="搜索记录", memory="语义搜索", knowledge="记忆与洞察", assistant="AI 对话", inbox="收件箱", diary="每日档案", center="处理中心", vault="资料库", settings="采集设置"
    case research="活动与研究"
    var icon:String {
        switch self {
        case .research:return "chart.bar.xaxis"
        case .timeline:return "clock"
        case .search:return "magnifyingglass"
        case .assistant:return "bubble.left.and.text.bubble.right"
        case .knowledge:return "point.3.connected.trianglepath.dotted"
        case .memory:return "brain.head.profile"
        case .inbox:return "tray"
        case .diary:return "book.pages"
        case .center:return "waveform.path.ecg"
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
    @LLState private var hover=false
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
            Text(report.statScope == nil ? duration(report.coverage) : ActivityDurationText.format(report.statScope?.observed_ms)).font(.system(size:28,weight:.semibold,design:.rounded)).monospacedDigit()
                .help("选定日期内已配对的前台区间，跨设备重叠只计一次")
            Text("\(report.total) 条记录  ·  \(report.counts["image",default:0]) 张图片")
                .foregroundStyle(.secondary).font(.system(size:12))
            if !report.stats.isEmpty {
                Divider().padding(.vertical,2)
                Text("按设备分列 · 未覆盖时段不计").font(.caption2).foregroundStyle(.secondary)
                    .help("列表是单台设备上、同名应用的已观测时长；问答可能合并多台设备后去重。")
                ForEach(Array(report.stats.prefix(4).indices),id:\.self) { i in
                    let stat=report.stats[i]
                    HStack(spacing:7) {
                        Circle().fill(colors[i]).frame(width:7,height:7)
                        VStack(alignment:.leading,spacing:1) {
                            Text(verbatim:stat.app).lineLimit(1)
                            Text(verbatim:stat.device).font(.caption2).lineLimit(1).foregroundStyle(.secondary)
                        }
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
    @LLState private var expanded=false
    @Environment(\.colorScheme) var scheme
    private var symbol:String {
        switch row.kind {
        case "share":return "bookmark"
        case "image":return "photo"
        case "article":return "doc.richtext"
        case "web":return "globe"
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
        if row.kind=="web",let tail=row.body.components(separatedBy:"\n前台采样 ").last,
           let ms=Int(tail.replacingOccurrences(of:" ms",with:"")) {
            let title=row.body.components(separatedBy:"\n前台采样 ")[0]
            if !title.isEmpty {Text(verbatim:title).lineLimit(3).textSelection(.enabled)}
            Text("前台约 "+(ms<1000 ? "不到 1 秒":duration(ms))).font(.caption).foregroundStyle(.secondary)
        } else if !row.detail.isEmpty {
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
    init(log:Journal,initial:SectionID = .timeline){self.log=log;_page=LLState(initialValue:initial)}
    @ObservedObject var log:Journal
    @Environment(\.colorScheme) private var scheme
    @Environment(\.accessibilityReduceTransparency) private var solid
    @LLState private var page:SectionID = .timeline
    @LLState private var listRevision=0
    @LLState private var calendarOpen=false
    @LLState private var sideVisible=true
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
    private func navLabel(_ title:String)->some View {
        Text(title).font(.caption.weight(.semibold)).foregroundStyle(.secondary)
            .padding(.leading,12).padding(.top,10)
    }
    private var sidebar:some View {
        VStack(spacing:0) {
            HStack(spacing:10) {
                Image(nsImage:NSApp.applicationIconImage).resizable().frame(width:32,height:32)
                Text("LifeLog").font(.system(size:19,weight:.semibold))
                Spacer()
                ToolIcon("sidebar.left","收起侧栏"){sideVisible=false}
            }.padding(.horizontal,20).frame(height:68)
            ScrollView(showsIndicators:false) {
                VStack(alignment:.leading,spacing:3) {
                    nav(.assistant)
                    nav(.timeline)
                    nav(.search,"⌘ F")
                    nav(.memory)
                    navLabel("理解与回顾")
                    nav(.research)
                    nav(.diary)
                    nav(.knowledge)
                    navLabel("资料与运行")
                    let pending=log.report?.reviewCount ?? 0
                    nav(.inbox,pending>0 ? String(pending) : "")
                    nav(.center)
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
    @LLState private var confirmExport=false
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
        group("每日档案","doc.text.magnifyingglass"){ArchiveView(log:log)}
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
                Text("总前台时长跨设备合并。下方各行统计单台设备的同名应用；未知与未配对时段不计。").foregroundStyle(.secondary)
                if let end=r.statScope?.observed_through_ms {
                    Text("已观测至 "+Self.activityClock(end)+"（北京时间）").font(.caption).foregroundStyle(.secondary)
                }
                ForEach(Array(r.stats.indices),id:\.self){ i in
                    HStack {
                        Text("\(r.stats[i].device) · \(r.stats[i].app)")
                        Spacer()
                        Text(duration(r.stats[i].elapsed)).monospacedDigit()
                    }
                }
                DisclosureGroup("交易复盘 · 自动收件与证据") {TradingReview()}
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
    private static func activityClock(_ ms:Int64) -> String {
        let f=DateFormatter()
        f.locale=Locale(identifier:"zh_CN")
        f.timeZone=china
        f.dateFormat="MM-dd HH:mm"
        return f.string(from:Date(timeIntervalSince1970:Double(ms)/1_000))
    }
    @ViewBuilder private var settingsPage:some View {
        group("自动采集","slider.horizontal.3") {
            Toggle("记录 Mac 前台应用",isOn:Binding(get:{log.tracking},set:{log.setTracking($0)})).toggleStyle(.switch)
            if log.idle {Text("闲置中，已停止累计前台时长").font(.caption)}
            Button(log.paused ? "恢复自动采集" : "暂停自动采集"){log.pause()}
            if let r=log.report {
                Button(r.ocrPaused ? "启用按需图片识别" : "暂停图片识别"){log.refresh(ocrPause:!r.ocrPaused)}
                Text("此处控制手动识别队列。自动识别由「资料库 → 每日档案」独立控制。").font(.caption).foregroundStyle(.secondary)
            }
        }
        group("语音随记","waveform") {VoicePanel(log:log)}
        group("外部只读访问","lock.shield") { LocalReadSettings() }
        group("安装与版本","shippingbox") {
            CandidateVersionPanel()
            Toggle("登录时启动",isOn:Binding(get:{log.atLogin},set:{log.setLogin($0)}))
                .disabled(!InstallLifecycle.standardInstall)
            if !log.loginMessage.isEmpty {Text(log.loginMessage).font(.caption).foregroundStyle(.secondary)}
            Button("在系统设置中核对登录项…") { SMAppService.openSystemSettingsLoginItems() }
            Text("若旧 Dock 图标仍打开旧版，只需从 Dock 移除旧图标，再从「应用程序」打开并保留新版图标。不会更改系统或其他应用的登录项。")
                .font(.caption).foregroundStyle(.secondary)
        }
        group("采集保护","hand.raised") {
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
                case .memory:MemoryView(log:log)
                case .knowledge:
                    KnowledgeTimelinePanel()
                    Knowledge(log:log)
                case .inbox:inboxPage
                case .diary:ProcessingCenter(diary:true,log:log)
                case .research:ResearchDashboard()
                case .center:
                    RuntimeStatusPanel(report:log.report)
                    ProcessingCenter(diary:false,log:log)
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
                else if section == .assistant {AssistantPage(log:log)}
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
        if CommandLine.arguments.dropFirst().elementsEqual(["--activity-format-smoke-test"]) {
            do {try ActivityDurationText.smoke(); print("activity format passed"); exit(0)}
            catch {fputs(error.localizedDescription+"\n",stderr);exit(1)}
        }
        if CommandLine.arguments.count==2,CommandLine.arguments[1]=="--version" {
            let info=Bundle.main.infoDictionary ?? [:]
            let v=info["CFBundleShortVersionString"] as? String ?? "unknown"
            let build=info["CFBundleVersion"] as? String ?? "unknown"
            print("\(v) (\(build))");exit(0)
        }
        if CommandLine.arguments.count==3,CommandLine.arguments[1]=="--render-research-dashboard" {
            do {try Worker.researchSamples(at:CommandLine.arguments[2]);exit(0)}
            catch {fputs(error.localizedDescription+"\n",stderr);exit(1)}
        }
        if CommandLine.arguments.contains("--render-samples"){do{try Worker.samples();exit(0)}catch{print(error);exit(1)}}
        if CommandLine.arguments.dropFirst().first=="--similar" {do {try Similar.run();exit(0)} catch {exit(2)}}
        if CommandLine.arguments.count==3,["--extract-voice","--extract-image"].contains(CommandLine.arguments[1]){
            let url=URL(fileURLWithPath:CommandLine.arguments[2])
            if CommandLine.arguments[1]=="--extract-image" {
                do{try ArchiveEngine.image(url);exit(0)}catch{exit(2)}
            }
            Task.detached {
                do{try await ArchiveEngine.speech(url);exit(0)}catch VoiceFailure.language{exit(4)}catch{exit(2)}
            }
            dispatchMain()
        }
        if CommandLine.arguments.count == 3 && CommandLine.arguments[1] == "--vision-ocr" {
            exit(Worker.visionOCR(CommandLine.arguments[2]))
        }
        if CommandLine.arguments.dropFirst().elementsEqual(["--runtime-path"]) {
            do {print(try BundledPython.executableURL().path);exit(0)}
            catch {fputs(error.localizedDescription+"\n",stderr);exit(1)}
        }
        if CommandLine.arguments.dropFirst().elementsEqual(["--install-policy-smoke-test"]) {
            do {try InstallLifecycle.testPolicy(); print("install policy passed"); exit(0)}
            catch {fputs(error.localizedDescription+"\n",stderr);exit(1)}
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
        if Bundle.main.object(forInfoDictionaryKey:"LifeLogBundledPython") as? Bool == true,
           !InstallLifecycle.standardInstall {
            let alert=NSAlert()
            alert.messageText="请从「应用程序」打开 LifeLog"
            alert.informativeText="请把候选包中的 LifeLog.app 拖进「应用程序」。若已有同名应用，请先退出旧版，再选择「替换」。从下载目录或磁盘映像直接启动不会打开资料库。"
            alert.addButton(withTitle:"打开应用程序文件夹")
            alert.addButton(withTitle:"退出")
            if alert.runModal() == .alertFirstButtonReturn {
                NSWorkspace.shared.open(InstallLifecycle.preferred.deletingLastPathComponent())
            }
            NSApp.terminate(nil)
            return
        }
        installMenus()
        guard Worker.askForStore() else {NSApp.terminate(nil);return}
        window = NSWindow(contentRect:NSRect(x:0,y:0,width:1040,height:720),
            styleMask:[.titled,.closable,.miniaturizable,.resizable],backing:.buffered,defer:false)
        window.isReleasedWhenClosed = false
        window.title = "LifeLog"
        window.titlebarAppearsTransparent = true
        window.titleVisibility = .hidden
        window.contentView = NSHostingView(rootView:VaultVisibility { Dashboard(log:self.log) })
        window.center()
        item = NSStatusBar.system.statusItem(withLength:NSStatusItem.variableLength)
        item.button?.toolTip = "LifeLog"
        let mark=NSImage(size:NSSize(width:19,height:18),flipped:false){ _ in
            NSColor.black.setFill()
            NSBezierPath(ovalIn:NSRect(x:1,y:14,width:3.5,height:3.5)).fill()
            for (x,y,w,h) in [(1.0,2.0,3.5,10.5),(1,2,8,3.5),(10,2,2,6),(13.3,0.5,2,10),(16.6,2.5,2,5)] {
                NSBezierPath(roundedRect:NSRect(x:x,y:y,width:w,height:h),xRadius:w>4 ? 1.75:w/2,yRadius:1.75).fill()
            }
            return true
        }
        mark.isTemplate=true; item.button?.image=mark
        let menu = NSMenu(); menu.delegate = self; item.menu = menu
        log.start(); VoiceSync.shared.connect(log); show()
    }
    // A programmatic AppKit app has no default Edit menu. Route standard
    // editing commands to the active native responder, including secure fields.
    func installMenus() {
        let bar = NSMenu()
        let app = NSMenu(title:"LifeLog")
        app.addItem(withTitle:"关于 LifeLog…",action:#selector(about),keyEquivalent:"").target=self
        app.addItem(withTitle:"采集设置…",action:#selector(settings),keyEquivalent:",").target=self
        app.addItem(.separator())
        app.addItem(withTitle:"退出并锁定 LifeLog",action:#selector(NSApplication.terminate(_:)),keyEquivalent:"q").target=NSApp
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
    @objc func about() {
        let alert=NSAlert()
        alert.messageText="LifeLog \(RuntimeIdentity.version)（构建 \(RuntimeIdentity.build)）"
        alert.informativeText=[RuntimeIdentity.location,RuntimeIdentity.commit ?? "源码版本未随包提供",RuntimeIdentity.vault].joined(separator:"\n")
        alert.addButton(withTitle:"完成")
        alert.runModal()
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
        menu.addItem(withTitle:"采集设置与语音随记…",action:#selector(settings),keyEquivalent:"").target=self
        let voice=VoiceSync.shared
        if voice.dir != nil {
            menu.addItem(withTitle:log.paused || voice.paused ? "语音随记已暂停" : "语音随记 · "+voice.message,action:nil,keyEquivalent:"")
        }
        menu.addItem(.separator())
        menu.addItem(withTitle:"退出并锁定 LifeLog",action:#selector(NSApplication.terminate(_:)),keyEquivalent:"q").target = NSApp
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
        BackgroundUnderstanding.shared.suspend();Archive.shared.suspend();LocalReportSchedule.shared.suspend()
        if log.busy || Archive.shared.busy || MemoryStore.active>0 || BackgroundUnderstanding.shared.busy {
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

private typealias LLState<Value> = SwiftUI.State<Value>

private struct Pipeline:Decodable {
 struct Site:Decodable {let host:String;let ms:Int}
 struct Excerpt:Decodable {let id,day,label,excerpt:String;let at,occurrences:Int}
 struct Pair:Decodable {let first,second:Excerpt;let score:Int?;let reason:String}
 struct Related:Decodable {let count:Int;let at:String;let pairs:[Pair];let topics:[String]?}
 let day:String
 let records,days,dirty,done,empty,failed,pending:Int
 let web:[Site]
 let related:Related?
 struct Brief:Decodable {
    let text,at,status:String
    let observed:[String]?
    let stale,ready:Bool
    let links:[String]
    let articles:Int
    struct Group:Decodable {let time,source,tag,topic,excerpt:String;let ids:[String]}
    struct Topic:Decodable {let name:String;let count:Int}
    struct Band:Decodable {let title:String;let apps:[String];let entries:[Group]}
    struct Outline:Decodable {let bands:[Band];let total,usable,missing,merged,groups:Int;let topics:[Topic]}
    struct Part:Decodable {let title,text:String;let ids:[String]}
    let outline:Outline?
    let parts:[Part]
    let processed,batches,coverage,unpaired:Int
 }
 let brief:Brief
 struct Preview:Decodable {
    struct Exclusion:Decodable {let reason:String;let count:Int}
    let kind:String
    let days,count,size,eligible,bytes:Int
    let expired:Int?
    let exclusions:[Exclusion]?
 }
 struct Storage:Decodable {let preview:[Preview];let objects,free,waiting,invalid,phone,sites,articles:Int;let unsupported:Int?}
 let storage:Storage
 let modelError:Bool
 let _privacy:String?
}
private struct ProcessingCenter:View {
 let diary:Bool
 @LLState private var topic="全部"
 @ObservedObject var log:Journal
 @ObservedObject var archive=Archive.shared
 @ObservedObject var dia=DiaWatch.shared
 @LLState private var data:Pipeline?
 @LLState private var reading=false
 @LLState private var failed=false
 @LLState private var date=Date()
 @LLState private var receipt=UUID()
 private func clear(){
    receipt=UUID();reading=false;data=nil;failed=false
 }
 private func reload(){
    guard !reading else{return}
    reading=true
    let key=dayKey(date),ticket=UUID(),identity=Worker.vaultID
    receipt=ticket
    Worker.queue.async {
        let result=try? JSONDecoder().decode(Pipeline.self,from:Worker.call("center",["--day",key]))
        DispatchQueue.main.async {
            guard receipt==ticket else{return}
            reading=false
            if key != dayKey(date) {reload();return}
            guard let result,let stamp=result._privacy,Worker.vaultID==identity,ResearchPrivacy.matches(stamp) else {
                data=nil;failed=true;return
            }
            failed=false;data=result
        }
    }
 }
 private func panel<C:View>(_ title:String,_ icon:String,@ViewBuilder _ body:()->C)->some View {
    VStack(alignment:.leading,spacing:14){
        Label(title,systemImage:icon).font(.headline)
        body()
    }.padding(20).frame(maxWidth:.infinity,alignment:.leading).glass(20)
 }
 private func metric(_ title:String,_ n:Int)->some View {
    VStack(alignment:.leading,spacing:5){
        Text(String(n)).monospacedDigit().font(.system(size:24,weight:.medium))
        Text(title).font(.caption).foregroundStyle(.secondary)
    }.frame(maxWidth:.infinity,alignment:.leading)
 }
 private var overview:some View {
    panel("本机处理","waveform.path.ecg"){
        HStack {
            if archive.busy || reading {ProgressView().controlSize(.small)}
            Text(log.paused || !archive.enabled ? "自动整理已暂停" : archive.status).foregroundStyle(.secondary)
            Spacer()
            Button("立即整理"){archive.step(log,manual:true)}.buttonStyle(.bordered).foregroundStyle(.primary)
                .disabled(archive.busy || log.paused || !archive.enabled)
            Button {reload()} label:{Image(systemName:"arrow.clockwise")}.help("刷新统计").disabled(reading)
        }
        if let d=data {
            HStack {
                metric("全部记录",d.records)
                metric("归档天数",d.days)
                metric("待更新天数",d.dirty)
                metric("待审核",log.report?.reviewCount ?? 0)
            }
            Divider()
            HStack {
                metric("已识别原件",d.done)
                metric("未发现文字",d.empty)
                metric("待识别",d.pending)
                metric("失败",d.failed)
            }
            if d.failed>0 {Button("重试识别"){archive.step(log,retry:true)}.disabled(archive.busy || log.paused || !archive.enabled)}
        }
        if failed {Text("暂时无法读取统计，请检查资料库后刷新。").foregroundStyle(.orange)}
        if let r=log.report {
            Text("收件异常 \(r.problemCount) 件 · 暂存异常 \(r.heldBatches) 批 · 最近收件 \(r.lastReceipt ?? "暂无")").font(.caption).foregroundStyle(.secondary)
        }
        Toggle("本机自动整理",isOn:$archive.enabled)
        if let last=archive.lastRun {Text("上次整理完成 \(last.formatted(date:.abbreviated,time:.standard))").font(.caption).foregroundStyle(.secondary)}
    }
 }
 private var sites:some View {
    panel("Dia 网站","globe"){
        Toggle("记录前台网站与估算时长",isOn:$dia.enabled)
        Text("仅在 Dia 前台每约 6 秒采样。隐私窗口无法可靠识别，私密浏览前请关闭。默认只记域名与时长。正文和链接需单独开启。").font(.caption).foregroundStyle(.secondary)
        if dia.enabled {
            Toggle("仅从指定网站提取文章段落",isOn:$dia.articles)
            if dia.articles {
                Toggle("同时保存文章链接（去除参数与锚点）",isOn:$dia.links)
                TextField("完整域名，以逗号分隔，如 news.example.org",text:$dia.hosts).textFieldStyle(.roundedBorder)
                Text("仅允许 HTTPS 和完全匹配的域名。停留两次采样后尝试读取，最多保留 6000 字。请勿添加邮箱、聊天、金融或其他私密站点。").font(.caption).foregroundStyle(.secondary)
                Text(dia.articleStatus).font(.caption)
                if !AXIsProcessTrusted() {
                    Button("前往辅助功能设置授权") {
                        if let url=URL(string:"x-apple.systempreferences:com.apple.preference.security?Privacy_Accessibility"){NSWorkspace.shared.open(url)}
                    }
                }
            }
            Toggle("同时保存网页标题（可能含私人信息）",isOn:$dia.titles)
            TextField("排除域名，例如 example.com，多个以逗号分隔",text:$dia.excluded).textFieldStyle(.roundedBorder)
            if dia.lastError {Button("重试 Dia 授权"){dia.reset()}}
            Text(!log.tracking || log.paused || log.isExcluded("Dia") ? "应用采集已暂停或 Dia 被排除" : dia.status).font(.caption).foregroundStyle(.secondary)
        }
        Divider()
        Text("Dia 样本累计（未合并重叠） · "+dayKey(date)).font(.caption)
        if let d=data,d.day==dayKey(date) {
            if d.web.isEmpty {Text("当天暂无已入库的网站记录").foregroundStyle(.secondary)}
            ForEach(d.web,id:\.host){ site in
                HStack {
                    Text(verbatim:site.host).lineLimit(1).textSelection(.enabled).frame(maxWidth:.infinity,alignment:.leading)
                    ProgressView(value:Double(site.ms),total:Double(d.web.first?.ms ?? 1)).frame(width:120)
                    Text(duration(site.ms)).monospacedDigit()
                }
            }
        }
    }
 }
 private var dailyBrief:some View {
    panel("每日 AI 总结","sparkles"){
        HStack {
            DatePicker("北京时间",selection:$date,displayedComponents:.date).environment(\.timeZone,china)
            Spacer()
            Button(archive.generating ? "正在生成…" : "整理并生成总结"){
                let d=dayKey(date)
                archive.step(log,day:d,manual:true,summary:d)
            }.disabled(archive.busy || !archive.enabled || log.paused || data?.brief.ready != true)
        }
        Toggle("空闲时自动总结昨天和今天",isOn:$archive.autoBrief)
        Text("Qwen3 1.7B · 本机离线 · 先整理分时摘录，再生成全天回顾。模型可能误读，请对照原文。").font(.caption).foregroundStyle(.secondary)
        if let d=data,d.day==dayKey(date) {
            let b=d.brief
            if let lines=b.observed,!lines.isEmpty {
                Text("当天活动").fontWeight(.medium)
                Text(verbatim:lines.joined(separator:"\n")).textSelection(.enabled).lineSpacing(5)
                Text("按前台记录、采样标题和原文整理。前台出现不代表持续使用，记录空白不代表休息。").font(.caption).foregroundStyle(.secondary)
            }
            if let topics=d.related?.topics,!topics.isEmpty {
                Text("最近七个归档日的主题和待核对线索").fontWeight(.medium)
                Text(verbatim:topics.joined(separator:"\n")).textSelection(.enabled).lineSpacing(5)
                Text("根据标题、应用记录和原文归纳。不能确认实际阅读、操作目的或因果关系。").font(.caption).foregroundStyle(.secondary)
            }
            if let o=b.outline {
                HStack {
                    metric("可读内容",o.usable)
                    metric("归并后",o.groups)
                    metric("缺少文字",o.missing)
                    metric("未配对",b.unpaired)
                }
                if b.batches>0 {
                    ProgressView(value:Double(b.processed),total:Double(b.batches))
                    Text("时段批次 \(b.processed) / \(b.batches)   ·   前台覆盖 \(duration(b.coverage))   ·   合并重复 \(o.merged) 条").font(.caption).foregroundStyle(.secondary)
                }
            } else {Text("当天尚无可读档案。").foregroundStyle(.secondary)}
            if archive.generating {ProgressView().controlSize(.small)}
            if !b.ready {Text("未检测到可用的本地生成模型。统计和原文仍可阅读。").foregroundStyle(.orange)}
            if !b.status.isEmpty {Text(b.status).foregroundStyle(.secondary)}
            if !b.text.isEmpty {
                Text(verbatim:b.text).textSelection(.enabled).lineSpacing(5)
                Text(String(b.at.prefix(16)).replacingOccurrences(of:"T",with:" ")+(b.stale ? " · 资料已更新，可重新生成":" · 本机生成")).font(.caption).foregroundStyle(.secondary)
            } else if b.status.isEmpty {Text("当天还没有生成总结。").foregroundStyle(.secondary)}
            Divider()
            Text("网页正文 \(b.articles) 条   ·   跨来源线索 \(b.links.count) 组").fontWeight(.medium)
            Text("15 分钟内出现共同文字的记录，仅供核对。具体来源见每日档案。").font(.caption).foregroundStyle(.secondary)
            ForEach(Array(b.links.indices),id:\.self){i in
                let lines=b.links[i].components(separatedBy:"\n")
                DisclosureGroup {
                    ForEach(Array(lines.dropFirst().indices),id:\.self){j in
                        Text(verbatim:lines[j]).font(.callout).textSelection(.enabled).frame(maxWidth:.infinity,alignment:.leading)
                    }
                } label:{Text(verbatim:lines[0]).lineLimit(2)}
            }
        }
    }
 }
 @ViewBuilder private var chronology:some View {
    if let d=data,d.day==dayKey(date),let o=d.brief.outline {
        let b=d.brief
        panel("分时回顾","clock"){
            HStack {
                Picker("主题",selection:$topic){
                    Text("全部").tag("全部")
                    ForEach(o.topics,id:\.name){t in Text("\(t.name) · \(t.count)").tag(t.name)}
                }.frame(maxWidth:250)
                Spacer()
                Button("打开档案目录"){if (try? Worker.checkStore()) != nil {NSWorkspace.shared.open(Worker.liveStore.appendingPathComponent("Daily"))}}
            }
            Text("主题与随记标签按关键词归类。展开条目可核对摘录和来源编号，完整原文保留在时间线和当日明细。").font(.caption).foregroundStyle(.secondary)
            ForEach(o.bands,id:\.title){band in
                let entries=band.entries.filter{topic=="全部" || $0.topic==topic}
                if !entries.isEmpty || topic=="全部" {
                    Divider()
                    Label(band.title,systemImage:"clock").font(.headline).monospacedDigit()
                    if !band.apps.isEmpty {Text(band.apps.joined(separator:"  ·  ")).font(.caption).foregroundStyle(.secondary)}
                    if topic=="全部" {
                        ForEach(b.parts.filter{$0.title==band.title},id:\.ids){part in
                            VStack(alignment:.leading,spacing:5){
                                Text(verbatim:part.text).lineSpacing(4).textSelection(.enabled)
                                Text("AI 时段摘要 · \(part.ids.count) 条来源").font(.caption).foregroundStyle(.secondary)
                            }
                        }
                    }
                    ForEach(entries,id:\.ids){e in
                        DisclosureGroup {
                            VStack(alignment:.leading,spacing:6){
                                Text(verbatim:e.excerpt).lineSpacing(4)
                                ForEach(e.ids,id:\.self){key in OriginalExcerpt(key:key,day:d.day,privacy:d._privacy)}
                            }.textSelection(.enabled).frame(maxWidth:.infinity,alignment:.leading).padding(.vertical,6)
                        } label:{
                            HStack {
                                Text(e.time).monospacedDigit().foregroundStyle(.secondary)
                                Text(e.source+(e.tag==e.source ? "":" · "+e.tag)).fontWeight(.medium)
                                Text(verbatim:e.excerpt).foregroundStyle(.secondary).lineLimit(1)
                            }
                        }
                    }
                }
            }
        }
    } else if failed {Text("档案暂不可读，请确认资料库已解锁。")}
 }
 private func bytes(_ n:Int)->String {
    ByteCountFormatter.string(fromByteCount:Int64(n),countStyle:.file)
 }
 @ViewBuilder private var resources:some View {
    panel("后台资源","cpu"){
        ResourceLine()
        if let d=data {
            let v=d.storage
            Text("原件库 \(bytes(v.objects))   ·   当前可用 \(bytes(v.free))")
            Text("iPhone 已入库 \(v.phone) 条   ·   等待同步 \(v.waiting)   ·   格式异常 \(v.invalid)").foregroundStyle(.secondary)
            if let skipped=v.unsupported,skipped>0 {
                Text("有 \(skipped) 个不支持的文件，未读取内容，原件保留").font(.caption).foregroundStyle(.secondary)
            }
            Text("Dia 网站采样 \(v.sites) 段   ·   已收正文 \(v.articles) 条").foregroundStyle(.secondary)
            if !dia.articles || dia.hosts.trimmingCharacters(in:.whitespacesAndNewlines).isEmpty {
                Text("正文采集未配置。仅对下方允许的公开站点启用。").font(.caption).foregroundStyle(.secondary)
            }
        }
    }
    if let d=data {
        panel("清理预览 · 只读","externaldrive"){
            ForEach(d.storage.preview,id:\.kind){v in
                HStack{
                    VStack(alignment:.leading,spacing:4){
                        Text("\(v.kind) · \(v.count) 份 · \(bytes(v.size))")
                        Text("记录与入库均超过 \(v.days) 天：\(v.expired.map { String($0) } ?? "未统计") 份").font(.caption).foregroundStyle(.secondary)
                        if let list=v.exclusions,!list.isEmpty {
                            Text(list.map { "\($0.reason) \($0.count)" }.joined(separator:" · ")).font(.caption).foregroundStyle(.secondary)
                        }
                    }
                    Spacer()
                    Text("仅估算 \(v.eligible) 份 · \(bytes(v.bytes))").monospacedDigit()
                }
            }
            Text("只统计库内截图与录音，不含应用开关记录，也不是 iCloud 可释放空间。未核验归档和独立备份恢复，全部禁止删除。").font(.caption).foregroundStyle(.secondary)
        }
    }
 }

 private var related:some View {
    panel("相近内容","text.magnifyingglass"){
        Toggle("空闲时查找相似记录",isOn:$archive.semantic)
        Text("优先最近三个归档日，来源不足时向前补至七个归档日；去重后最多 32 条。空闲时核对共同词句及 Apple 中文句向量；分数不是事实可信度。").font(.caption).foregroundStyle(.secondary)
        if data?.modelError==true {Text("最近一次匹配未完成，仅显示仍可核验的结果。").foregroundStyle(.orange)}
        if let r=data?.related {
            Text("\(r.at) · \(r.count) 条摘录 · \(r.pairs.count) 组相近内容").font(.caption)
            ForEach(Array(r.pairs.indices),id:\.self){ i in
                let pair=r.pairs[i]
                Divider()
                if let score=pair.score {
                    Text("词句与向量匹配分 \(score) / 100").font(.caption).foregroundStyle(.secondary)
                }
                Text(verbatim:pair.reason).font(.caption).foregroundStyle(.secondary)
                excerpt(pair.first)
                excerpt(pair.second)
            }
        } else {Text("暂无结果。可点「立即整理」尝试分析。").foregroundStyle(.secondary)}
    }
 }
 private func excerpt(_ e:Pipeline.Excerpt)->some View {
    VStack(alignment:.leading,spacing:4){
        Text(Date(timeIntervalSince1970:Double(e.at)/1000),format:.dateTime.month().day().hour().minute()).font(.caption).foregroundStyle(.secondary)
        Text(verbatim:e.label+(e.occurrences > 1 ? " · 合并后出现 \(e.occurrences) 次":"")).font(.caption)
        Text(verbatim:e.excerpt).textSelection(.enabled)
        OriginalExcerpt(key:e.id,day:e.day,privacy:data?._privacy).id(e.id)
    }
 }
 var body:some View {
    VStack(spacing:16){
        if diary {
            dailyBrief
            Divider()
            chronology
        } else {
            overview
            resources
            sites
            DisclosureGroup("相近内容分析"){related}.padding(.horizontal,12)
        }
    }.toggleStyle(.switch)
        .onAppear{reload()}.onChange(of:date){_,_ in topic="全部";reload()}
        .onChange(of:archive.revision){_,_ in reload()}
        .onChange(of:log.report?.total){_,_ in reload()}
        .researchPrivacy(data?._privacy){clear()}
        .onDisappear{clear()}
 }
}
private struct OriginalExcerpt:View {
    struct Record:Decodable {let text:String;let truncated:Bool;let _privacy:String?}
    let key,day:String
    let privacy:String?
    @LLState private var result:String?
    @LLState private var busy=false
    @LLState private var receipt=UUID()
    var body:some View {
        VStack(alignment:.leading,spacing:5){
            Button((result==nil ? "查看来源  ":"收起来源  ")+String(key.prefix(12))){
                if result != nil {result=nil;return}
                guard let privacy,ResearchPrivacy.matches(privacy) else{return}
                let ticket=UUID(),identity=Worker.vaultID
                receipt=ticket;busy=true
                Worker.queue.async {
                    let r=try? JSONDecoder().decode(Record.self,from:Worker.call("center",["--day",day,"--item",key]))
                    DispatchQueue.main.async {
                        guard receipt==ticket else{return}
                        busy=false
                        if let r,r._privacy==privacy,Worker.vaultID==identity,ResearchPrivacy.matches(privacy) {
                            result=(r.text.isEmpty ? "暂无文字，请在时间线查看原件。":r.text)+(r.truncated ? "\n当前显示前四万字。":"")
                        } else {result="暂时无法读取来源。"}
                    }
                }
            }.buttonStyle(.link).disabled(busy)
            if let result {Text(verbatim:result).textSelection(.enabled).lineSpacing(4)}
        }.researchPrivacy(privacy){receipt=UUID();busy=false;result=nil}
    }
}
