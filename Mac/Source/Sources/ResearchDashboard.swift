import AppKit
import SwiftUI

struct LLObservedPair:Decodable {
    let status,reason:String
    let calendar_days,matched_days:Int
    let observed_delta_ms:Int64?
    let description:LLComparisonDescription?
}
struct LLComparison:Decodable {
    let current:LLStatistics
    let prior:LLStatistics?
    let comparison:LLObservedPair?
}

struct LLStatistics: Decodable {
    struct Domain: Decodable { let from,through,timezone: String }
    struct Coverage: Decodable { let status: String; let days_with_evidence,days_unknown: Int }
    struct Totals: Decodable { let observed_ms: Int64?; let observed_intervals,events: Int }
    struct Day: Decodable, Identifiable {
        let day,status: String; let observed_ms: Int64?; let events: Int
        var id: String { day }
    }
    struct Category: Decodable, Identifiable {
        let category: String; let observed_ms: Int64?
        var id: String { category }
    }
    struct Device: Decodable, Identifiable {
        let device: String; let observed_ms: Int64?
        var id: String { device }
    }
    struct Evidence: Decodable, Identifiable {
        let id,day,kind: String
        let device,category,app: String?
        let refs: [String]
        let start_ms,end_ms: Int64?
        let time_observed:Bool?
    }
    let version: Int
    let range: Domain
    let coverage: Coverage
    let totals: Totals
    let days: [Day]
    let categories: [Category]
    let devices: [Device]
    let evidence: [Evidence]
    let truncated: Bool
    let evidence_truncated: Bool?
    let distribution:ResearchDistribution?
}

enum LLStatCalendar {
    static var fixed: Calendar {
        var cal=Calendar(identifier:.gregorian); cal.timeZone=china; cal.firstWeekday=2; return cal
    }
    static func days(_ date:Date,_ offset:Int) -> Date {
        fixed.date(byAdding:.day,value:offset,to:date) ?? date
    }
    static func range(_ preset:String, now:Date=Date()) -> (Date,Date) {
        let c=fixed, today=c.startOfDay(for:now)
        switch preset {
        case "昨天": let date=days(today,-1); return (date,date)
        case "近 7 天": return (days(today,-6),today)
        case "近 30 天": return (days(today,-29),today)
        case "本周": return (c.dateInterval(of:.weekOfYear,for:today)?.start ?? today,today)
        case "本月": return (c.dateInterval(of:.month,for:today)?.start ?? today,today)
        case "上周": return previousCalendarPeriod(.weekOfYear, today: today)
        case "上月": return previousCalendarPeriod(.month, today: today)
        case "上年": return previousCalendarPeriod(.year, today: today)
        case "上季度":
            let components=c.dateComponents([.year,.month],from:today)
            guard let year=components.year,let month=components.month,
                  let current=c.date(from:DateComponents(year:year,month:((month-1)/3)*3+1,day:1)),
                  let previous=c.date(byAdding:.month,value:-3,to:current) else{return(today,today)}
            return (previous,days(current,-1))
        case "本年": return (c.dateInterval(of:.year,for:today)?.start ?? today,today)
        default:return (today,today)
        }
    }
    private static func previousCalendarPeriod(_ unit:Calendar.Component,today:Date) -> (Date,Date) {
        let c=fixed
        guard let start=c.dateInterval(of:unit,for:today)?.start,
              let prev=c.dateInterval(of:unit,for:days(start,-1))?.start else{return(today,today)}
        return(prev,days(start,-1))
    }
    static func previous(_ first:Date,_ last:Date) -> (Date,Date) {
        let c=fixed, n=(c.dateComponents([.day],from:c.startOfDay(for:first),to:c.startOfDay(for:last)).day ?? 0)+1
        return (days(first,-max(1,n)),days(first,-1))
    }
}
func statDuration(_ ms:Int64?) -> String {
    guard let ms else{return "未知"}
    let m=ms/60_000
    if ms>0 && m==0 {return "< 1 分钟"}
    return m<60 ? "\(m) 分钟" : "\(m/60) 小时 \(m%60) 分"
}

@MainActor final class ResearchDashboardStore:ObservableObject {
    @Published private(set) var data:LLStatistics?
    @Published private(set) var prior:LLStatistics?
    @Published private(set) var comparable:LLObservedPair?
    @Published private(set) var busy=false
    @Published private(set) var notice=""
    @Published private(set) var privacy:String?
    @Published var evidence:MemoryRow?
    private var generation=0
    private var task: DispatchWorkItem?
    static func values(from:Date,through:Date,category:String?,device:String?,limit:Int=36) -> [String:Any] {
        var p:[String:Any]=["mode":"dashboard","from":dayKey(from),"through":dayKey(through),"limit":limit]
        if let category {p["category"]=category}
        if let device {p["device"]=device}
        return p
    }
    func forget() {
        generation+=1; task?.cancel();data=nil;prior=nil;comparable=nil;evidence=nil;notice="";busy=false;privacy=nil
    }
    func load(_ first:Date,_ last:Date,category:String?,device:String?,compare:Bool) {
        guard dayKey(first)<=dayKey(last) else{forget(); notice="结束日期不能早于开始日期。";return}
        forget()
        let ticket=generation, identity=Worker.vaultID
        let p=Self.values(from:first,through:last,category:category,device:device).merging(["distribution":true]){_,next in next}
        let diff=p
            .merging(["mode":"comparison"]){_,next in next}
        busy=true
        let item=DispatchWorkItem{[weak self] in
            do {
                let pairedRaw:Data? = compare ? (try? Worker.call("statistics",input:JSONSerialization.data(withJSONObject:diff))) : nil
                let paired=pairedRaw.flatMap{try? JSONDecoder().decode(LLComparison.self,from:$0)}
                let now:LLStatistics
                let revision:String
                if let paired,let pairedRaw {
                    now=paired.current;revision=try ResearchPrivacy.stamp(pairedRaw)
                } else {
                    let raw=try Worker.call("statistics",input:JSONSerialization.data(withJSONObject:p))
                    now=try JSONDecoder().decode(LLStatistics.self,from:raw)
                    revision=try ResearchPrivacy.stamp(raw)
                }
                DispatchQueue.main.async {
                    guard let self,self.generation==ticket else{return}
                    guard Worker.vaultID==identity,ResearchPrivacy.matches(revision) else{self.forget();return}
                    self.privacy=revision;self.data=now;self.prior=paired?.prior;self.comparable=paired?.comparison;self.busy=false
                    if compare && paired?.prior==nil {self.notice="上期比较不可用；本期统计仍然保留。"}
                }
            } catch {
                DispatchQueue.main.async {
                    guard let self,self.generation==ticket else{return}
                    self.busy=false;self.notice="本机统计目前不可用，未把缺失资料当作零。"
                }
            }
        }
        task=item;Worker.queue.asyncAfter(deadline:.now()+0.15,execute:item)
    }
    func open(_ id:String) {
        let ticket=generation, identity=Worker.vaultID
        Worker.queue.async {[weak self] in
            do {
                let p=["mode":"source","ref":id]
                let raw=try Worker.call("statistics",input:JSONSerialization.data(withJSONObject:p))
                let item=try JSONDecoder().decode(MemoryRow.self,from:raw), revision=try ResearchPrivacy.stamp(raw)
                DispatchQueue.main.async {
                    guard let self,self.generation==ticket else{return}
                    guard Worker.vaultID==identity,self.privacy==revision,ResearchPrivacy.matches(revision) else{self.forget();return}
                    self.evidence=item
                }
            } catch {
                DispatchQueue.main.async {
                    guard let self,self.generation==ticket else{return}
                    self.notice="该证据已隐藏、待审或不可用。"
                }
            }
        }
    }
}

@MainActor struct ResearchDashboard:View {
    @StateObject private var store=ResearchDashboardStore()
    @State private var preset="近 7 天"
    @State private var first=LLStatCalendar.range("近 7 天").0
    @State private var last=LLStatCalendar.range("近 7 天").1
    @State private var category:String?
    @State private var device:String?
    @State private var compare=false
    @State private var viewingReports=false
    @State private var viewingStudy=false
    private let choices=["今天","昨天","近 7 天","近 30 天","本周","本月","本年","上周","上月","上季度","上年","自定义"]

    private var key:String {[dayKey(first),dayKey(last),category ?? "",device ?? "",String(compare)].joined(separator:"|")}
    var body: some View {
        VStack(alignment:.leading,spacing:15) {
            HStack {
                VStack(alignment:.leading,spacing:4) {
                    Text("生活活动 · 研究台").font(.title.bold())
                    Text("只显示已观测记录，不将应用打开等同于注意力。")
                        .font(.callout).foregroundStyle(.secondary)
                }
                Spacer()
                Button("研究实验") {viewingStudy=true}
                Button("周期报告") {viewingReports=true}
            }
            HStack {
                Picker("周期",selection:$preset) {ForEach(choices,id:\.self){Text($0).tag($0)}}
                    .onChange(of:preset){_,value in
                        if value != "自定义" {(first,last)=LLStatCalendar.range(value)}
                    }
                Toggle("周期比较",isOn:$compare)
                Spacer()
                Button("刷新"){reload()}
            }
            if preset == "自定义" {
                HStack {
                    DatePicker("开始",selection:$first,displayedComponents:.date)
                    DatePicker("结束",selection:$last,displayedComponents:.date)
                }.environment(\.timeZone,china)
            }
            if category != nil || device != nil {
                HStack {
                    if let category {Button("类别：\(category) ×"){self.category=nil}}
                    if let device {Button("设备：\(device) ×"){self.device=nil}}
                    Button("清除筛选"){category=nil;device=nil}
                }.buttonStyle(.borderless).foregroundStyle(.tint)
            }
            if let value=store.data {
                ResearchMetricPanel(value:value,prior:store.prior,fixture:false,comparison:store.comparable,choosePeriod:{ start,end in
                    let f=DateFormatter();f.locale=Locale(identifier:"en_US_POSIX");f.timeZone=china;f.dateFormat="yyyy-MM-dd"
                    if let a=f.date(from:start),let b=f.date(from:end){preset="自定义";first=a;last=b}
                },chooseCategory:{category=$0},chooseDevice:{device=$0},open:{store.open($0)})
            } else if store.busy {
                ProgressView("读取本机统计…").frame(maxWidth:.infinity,minHeight:160)
            } else {
                ContentUnavailableView("没有可显示的统计",systemImage:"chart.bar",description:Text("请确认已解锁本机资料库，或选另一个日期。"))
                    .frame(maxWidth:.infinity,minHeight:160)
            }
            if !store.notice.isEmpty {Text(store.notice).font(.caption).foregroundStyle(.orange)}
        }
        .task(id:key){reload()}
        .onDisappear{store.forget()}
        .researchPrivacy(store.privacy){store.forget();viewingReports=false;viewingStudy=false}
        .sheet(item:$store.evidence){OriginalView(row:$0)}
        .sheet(isPresented:$viewingReports){ResearchReportView(first:first,last:last,category:category,device:device)}
        .sheet(isPresented:$viewingStudy){ResearchStudyView()}
    }
    private func reload(){store.load(first,last,category:category,device:device,compare:compare)}
}

struct ResearchMetricPanel: View {
    let value:LLStatistics
    let prior:LLStatistics?
    let fixture:Bool
    var comparison:LLObservedPair?=nil
    var choosePeriod:(String,String)->Void={_,_ in}
    var chooseCategory:(String)->Void={_ in}
    var chooseDevice:(String)->Void={_ in}
    var open:(String)->Void={_ in}
    private struct Bucket:Identifiable {
        var first,last:String
        var ms:Int64?
        var covered:Int
        var count:Int
        var id:String{first}
    }
    private var mode:String {value.days.count>93 ? "月" : value.days.count>32 ? "周" : "日"}
    private var series:[Bucket] {
        let rows=value.days.sorted{$0.day<$1.day}
        var groups=[[LLStatistics.Day]]()
        if mode=="月" {
            for row in rows {
                if let n=groups.indices.last,groups[n].first?.day.prefix(7)==row.day.prefix(7) {groups[n].append(row)}
                else {groups.append([row])}
            }
        } else if mode=="周" {
            let f=DateFormatter();f.locale=Locale(identifier:"en_US_POSIX");f.timeZone=china;f.dateFormat="yyyy-MM-dd"
            var lastWeek:Date?
            for row in rows {
                let week=f.date(from:row.day).flatMap{ LLStatCalendar.fixed.dateInterval(of:.weekOfYear,for:$0)?.start }
                if let n=groups.indices.last,week != nil,week==lastWeek{groups[n].append(row)}
                else{groups.append([row])}
                lastWeek=week
            }
        } else {groups=rows.map{[$0]}}
        return groups.compactMap {group in
            guard let a=group.first,let b=group.last else{return nil}
            let spans=group.filter{$0.status != "unknown"}
            let measurements=spans.compactMap(\.observed_ms)
            return Bucket(first:a.day,last:b.day,ms:measurements.isEmpty ? nil:measurements.reduce(0,+),
                          covered:spans.count,count:group.count)
        }
    }
    var body:some View {
        VStack(alignment:.leading,spacing:13) {
            HStack {
                if fixture {Text("合成数据 · 界面验收").bold().foregroundStyle(.orange)}
                Text(verbatim:value.range.from+" 至 "+value.range.through+"  ·  "+value.range.timezone).foregroundStyle(.secondary)
                Spacer()
                Text(value.coverage.status == "unknown" ? "无可靠覆盖" : value.coverage.status == "partial" ? "部分覆盖" : "有采集证据")
                    .font(.caption.weight(.semibold)).padding(6).background(.quaternary,in:Capsule())
            }.font(.callout)
            HStack(alignment:.top,spacing:12) {
                card("活动并集",value.coverage.status == "unknown" ? "未知" : statDuration(value.totals.observed_ms),"跨设备不重复计时")
                card("记录数",value.coverage.status == "unknown" ? "未知" : String(value.totals.events),"点事件不折算时长")
                card("有记录日",String(value.coverage.days_with_evidence),"未知 \(value.coverage.days_unknown) 天")
            }
            if let prior {
                VStack(alignment:.leading,spacing:4){
                    if let description=comparison?.description {
                        ResearchComparisonDescription(value:description)
                    } else {
                        Text("上期观测：\(prior.coverage.status == "unknown" ? "未知" : statDuration(prior.totals.observed_ms)) · 有证据 \(prior.coverage.days_with_evidence) 天。")
                    }
                    if let p=comparison {
                        if let delta=p.observed_delta_ms {
                            Text("在 \(p.matched_days)/\(p.calendar_days) 个同星期且双方有记录的日期，观测前台差：\(delta<0 ? "−" : "+")\(statDuration(abs(delta)))。不代表实际投入变了。")
                        } else {
                            Text("覆盖不足、日期不对齐或统计不完整；不显示变化差值（可配对 \(p.matched_days)/\(p.calendar_days) 天）。")
                        }
                    }
                }.font(.caption).foregroundStyle(.secondary)
            }
            VStack(alignment:.leading,spacing:10) {
                let buckets=series
                let shown=Array(buckets.suffix(48))
                let upper=max(1,shown.compactMap(\.ms).max() ?? 0)
                Text("按"+mode+"观察活动").font(.headline)
                if buckets.count>48 {Text("图表显示最后 48 个分组，统计仍使用整个选定区间。").font(.caption)}
                if shown.isEmpty || value.coverage.status=="unknown" {
                    Text("覆盖不足，不绘制活动趋势。").foregroundStyle(.secondary).padding(.vertical,16)
                } else {
                    HStack(alignment:.bottom,spacing:4){
                        ForEach(shown){bucket in
                            let label=bucket.first+" 至 "+bucket.last+" · "+statDuration(bucket.ms)+" · 覆盖 "+String(bucket.covered)+"/"+String(bucket.count)
                            Button {choosePeriod(bucket.first,bucket.last)} label:{
                                VStack(alignment:.center,spacing:3) {
                                    RoundedRectangle(cornerRadius:3)
                                        .fill(bucket.ms == nil ? Color.secondary.opacity(0.24) : Color.accentColor.opacity(bucket.covered<bucket.count ? 0.48 : 0.83))
                                        .frame(height:bucket.ms == nil ? 5 : max(4,CGFloat(bucket.ms ?? 0)/CGFloat(upper)*80))
                                    if shown.count<=14 {Text(String(bucket.first.suffix(5))).font(.system(size:9)).foregroundStyle(.secondary)}
                                }.frame(maxWidth:.infinity,minHeight:100,alignment:.bottom)
                            }.buttonStyle(.plain).help(label).accessibilityLabel(label)
                        }
                    }
                }
            }.padding(14).glass(14)
            HStack(alignment:.top,spacing:12) {
                breakdown("活动类别",value.categories.prefix(6).map{($0.category,$0.observed_ms)},chooseCategory)
                breakdown("设备（不能相加）",value.devices.prefix(6).map{($0.device,$0.observed_ms)},chooseDevice)
            }
            if let distribution=value.distribution {
                ResearchDistributionPanel(value:distribution,open:open)
            }
            if value.truncated {Text("统计范围未能完整纳入，以下只显示可验证部分。").font(.caption).foregroundStyle(.orange)}
            if !value.evidence.isEmpty {
                VStack(alignment:.leading,spacing:7) {
                    Text(value.evidence_truncated==true ? "记录与来源 · 已达展示上限" : "记录与来源").font(.headline)
                    ForEach(value.evidence.prefix(fixture ? 5 : 36)){item in
                        HStack(alignment:.firstTextBaseline,spacing:8) {
                            Text(verbatim:item.day).font(.caption.monospacedDigit())
                            Text(verbatim:[item.app,item.category,item.device].compactMap{$0}.filter{!$0.isEmpty}.joined(separator:" · ")).lineLimit(1)
                            Spacer()
                            if item.time_observed==false {Text("时间待核").foregroundStyle(.secondary)}
                            if item.refs.count==2 && item.kind=="session" {
                                Menu("回查区间"){Button("打开记录"){open(item.refs[0])};Button("关闭记录"){open(item.refs[1])}}
                            } else if let ref=item.refs.first {Button("回查证据"){open(ref)}.buttonStyle(.link)}
                        }.font(.callout)
                    }
                }.padding(14).glass(14)
            }
        }
    }
    private func card(_ title:String,_ number:String,_ note:String) -> some View {
        VStack(alignment:.leading,spacing:5){
            Text(title).font(.callout).foregroundStyle(.secondary)
            Text(number).font(.title2.weight(.semibold)).monospacedDigit().lineLimit(1).minimumScaleFactor(0.8)
            Text(note).font(.caption).foregroundStyle(.secondary)
        }.frame(maxWidth:.infinity,alignment:.leading).padding(13).glass(14)
    }
    private func breakdown(_ title:String,_ entries:[(String,Int64?)],_ select:@escaping(String)->Void) -> some View {
        VStack(alignment:.leading,spacing:7) {
            Text(title).font(.headline)
            if entries.isEmpty {Text("暂无可归类观察").font(.caption).foregroundStyle(.secondary)}
            ForEach(Array(entries.enumerated()),id:\.offset){item in
                Button {select(item.element.0)} label:{
                    HStack {
                        Text(verbatim:item.element.0).lineLimit(1)
                        Spacer()
                        Text(statDuration(item.element.1)).foregroundStyle(.secondary).monospacedDigit()
                        Image(systemName:"chevron.right").font(.caption2).foregroundStyle(.secondary)
                    }.font(.callout).contentShape(Rectangle())
                }.buttonStyle(.plain)
            }
        }.frame(maxWidth:.infinity,alignment:.topLeading).padding(13).glass(14)
    }
}
