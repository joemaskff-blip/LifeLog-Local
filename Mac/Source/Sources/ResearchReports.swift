import AppKit
import SwiftUI
import Darwin

struct LLPeriodicReport:Decodable {
    struct Result:Decodable {let markdown,digest:String}
    let report:Result
    let period:String?
    let totals:LLStatistics.Totals?
    let coverage:LLStatistics.Coverage?
    let evidence:[LLStatistics.Evidence]?
    let content_samples:[LLStatistics.Evidence]?
}

@MainActor struct ResearchReportView:View {
    let first,last:Date
    let category,device:String?
    @Environment(\.dismiss) private var dismiss
    @State private var period="custom"
    @State private var displayed:LLPeriodicReport?
    @State private var evidence:MemoryRow?
    @State private var encoded:Data?
    @State private var busy=false
    @State private var error=""
    @State private var generation=UUID()
    @State private var history=false
    @State private var query:Data?
    @State private var digest:String?
    @State private var privacy:String?
    private let periods=[("day","日"),("week","周"),("month","月"),("quarter","季度"),("year","年"),("custom","选定区间")]
    var body:some View {
        VStack(alignment:.leading,spacing:12) {
            HStack {
                Text("本机周期报告").font(.title2.bold())
                Spacer()
                Button("报告历史"){history=true}
                Button("关闭"){dismiss()}.keyboardShortcut(.cancelAction)
            }
            Picker("报告周期",selection:$period){ForEach(periods,id:\.0){Text($0.1).tag($0.0)}}
            Text("使用统一统计生成。AI 或模型不可用时，事实、缺失和限制仍保留。默认不向外部传输。")
                .font(.caption).foregroundStyle(.secondary)
            if busy {ProgressView("生成本机报告…")}
            if !error.isEmpty {Text(error).foregroundStyle(.orange)}
            ScrollView {
                if let displayed {
                    ReportReader(markdown:displayed.report.markdown,period:displayed.period,
                                 totals:displayed.totals,coverage:displayed.coverage,
                                 evidence:displayed.content_samples ?? displayed.evidence ?? [],open:open)
                }
            }
            HStack {
                Button("重新读取"){load()}.disabled(busy)
                Button("保存 Markdown…"){save(json:false)}.disabled(encoded==nil || busy)
                Button("保存结构化 JSON…"){save(json:true)}.disabled(encoded==nil || busy)
            }
        }.padding(22).frame(width:680,height:530)
         .task(id:period){load()}
         .onDisappear{forget()}
         .researchPrivacy(privacy){invalidate()}
         .sheet(isPresented:$history){ReportHistoryView()}
         .sheet(item:$evidence){OriginalView(row:$0)}
    }
    private func invalidate(){forget();error="来源可见性已变化。旧报告已隐藏，请重新读取。"}
    private func forget(){
        generation=UUID();encoded=nil;displayed=nil;evidence=nil;query=nil;digest=nil;privacy=nil;history=false;busy=false
    }
    private func load(){
        var payload=ResearchDashboardStore.values(from:first,through:last,category:category,device:device)
        payload["mode"]="report";payload["period"]=period;payload["anchor"]=dayKey(last);payload["compare"]=true;payload["include_content"]=true
        // Noncustom report ranges are derived from anchor by the worker.
        if period != "custom" {payload.removeValue(forKey:"from");payload.removeValue(forKey:"through")}
        guard let request=try? JSONSerialization.data(withJSONObject:payload) else{return}
        forget();let ticket=UUID();generation=ticket;busy=true;error=""
        let identity=Worker.vaultID
        Worker.queue.async {
            do {
                let response=try Worker.call("statistics",input:request)
                let data=try JSONDecoder().decode(LLPeriodicReport.self,from:response)
                let revision=try ResearchPrivacy.stamp(response)
                DispatchQueue.main.async {
                    guard generation==ticket else{return}
                    guard Worker.vaultID==identity,ResearchPrivacy.matches(revision) else{invalidate();return}
                    busy=false;privacy=revision;displayed=data;encoded=response;query=request;digest=data.report.digest
                }
            } catch {
                DispatchQueue.main.async {
                    guard generation==ticket else{return}
                    busy=false;self.error="当前报告不可用，请核对区间、资料库状态后重试。"
                }
            }
        }
    }
    private func open(_ ref:String) {
        guard let privacy,ResearchPrivacy.matches(privacy),
              let payload=try? JSONSerialization.data(withJSONObject:["mode":"source","ref":ref]) else {invalidate();return}
        let ticket=generation,identity=Worker.vaultID
        Worker.queue.async {
            do{
                let raw=try Worker.call("statistics",input:payload)
                let revision=try ResearchPrivacy.stamp(raw)
                let row=try JSONDecoder().decode(MemoryRow.self,from:raw)
                DispatchQueue.main.async {
                    guard generation==ticket else{return}
                    guard revision==privacy,Worker.vaultID==identity,ResearchPrivacy.matches(revision) else{invalidate();return}
                    evidence=row
                }
            } catch {
                DispatchQueue.main.async {
                    guard generation==ticket else{return}
                    if ResearchPrivacy.matches(privacy){self.error="依据暂不可用，请重新核验。"}else{invalidate()}
                }
            }
        }
    }
    private func save(json:Bool) {
        guard !busy,let query,let digest,let privacy,ResearchPrivacy.matches(privacy) else{return}
        let opened=generation, identity=Worker.vaultID
        let panel=NSSavePanel()
        panel.nameFieldStringValue="LifeLog-Report-"+dayKey(last)+(json ? ".json" : ".md")
        panel.message="这份文件包含所选周期的本机统计、证据索引和可见的引文。请选择你愿意保存的位置。"
        guard panel.runModal() == .OK,let target=panel.url else{return}
        guard generation==opened,Worker.vaultID==identity,ResearchPrivacy.matches(privacy) else{
            forget();error="来源可见性已发生变化，未写文件。";return
        }
        let token=UUID();generation=token;busy=true
        Worker.queue.async {
            do {
                let fresh=try Worker.call("statistics",input:query)
                let result=try JSONDecoder().decode(LLPeriodicReport.self,from:fresh)
                let revision=try ResearchPrivacy.stamp(fresh)
                let content=try ResearchPrivacy.content(fresh)
                var publicObject=try JSONSerialization.jsonObject(with:fresh) as? [String:Any] ?? [:]
                publicObject.removeValue(forKey:"_privacy");publicObject.removeValue(forKey:"_content")
                let output:Data
                if json{output=try JSONSerialization.data(withJSONObject:publicObject,options:[.sortedKeys])}
                else{output=Data(result.report.markdown.utf8)}
                DispatchQueue.main.async {
                    guard generation==token else{return}
                    busy=false
                    guard Worker.vaultID==identity,revision==privacy,ResearchPrivacy.matches(revision) else{invalidate();return}
                    guard result.report.digest==digest else {
                        forget()
                        self.error="来源或可见性发生变化。为安全起见没有写文件，请重新选择报告周期后复核。"
                        return
                    }
                    do {try Self.writePrivate(output,to:target,revision:revision,content:content)}
                    catch {if !ResearchPrivacy.matches(revision){forget()};self.error="没有写入：请重新核验来源，或换一个未使用的文件名。原始资料没改动。"}
                }
            } catch {
                DispatchQueue.main.async {
                    guard generation==token else{return}
                    if !ResearchPrivacy.matches(privacy){forget()};busy=false;self.error="没能重新核对证据，未写文件。"
                }
            }
        }
    }
    private static func writePrivate(_ data:Data,to target:URL,revision:String,content:Int64)throws {
        let temp=target.deletingLastPathComponent().appendingPathComponent(".LifeLogReport-"+UUID().uuidString)
        let fd=Darwin.open(temp.path,O_WRONLY|O_CREAT|O_EXCL|O_NOFOLLOW,0o600)
        guard fd>=0 else{throw Failure(message:"无法创建私有文件")}
        let handle=FileHandle(fileDescriptor:fd,closeOnDealloc:true)
        defer {_=Darwin.unlink(temp.path)}
        // Only publish to the location explicitly approved with the save panel.
        try handle.write(contentsOf:data)
        try handle.synchronize()
        try handle.close()
        // Same-directory hard link atomically publishes only a new name.
        // Never replace an existing file/symlink or a competing writer.
        try ResearchPrivacy.whilePublishing(revision,content:content){
            guard Darwin.link(temp.path,target.path)==0 else{throw Failure(message:"目标已存在或目录不支持安全保存")}
        }
    }

}

@MainActor final class LocalReportSchedule {
    static let shared=LocalReportSchedule()
    private var next=Date.distantPast
    private var session:String?
    private var nextCache=Date.distantPast
    private var nextKnowledge=Date.distantPast
    private var active=false
    private var lease:IdleWorkLease?
    func suspend(){lease?.revoke()}
    var isBusy:Bool {active}
    private struct KnowledgeTick:Decodable {let scanned:Int;let cycle_complete:Bool}
    private struct StatisticsTick:Decodable {let stat_pending:Bool}
    func step(_ log:Journal){
        let identity=Worker.vaultID
        if session != identity {session=identity;next = .distantPast;nextCache = .distantPast;nextKnowledge = .distantPast}
        guard identity != nil,!log.paused,!log.busy,!Archive.shared.busy,!BackgroundUnderstanding.shared.busy,
              log.canProcessStored,MemoryStore.active==0,
              !active,Date()>=next,LifeLogIdleSeconds()>=125,
              !ProcessInfo.processInfo.isLowPowerModeEnabled,
              ProcessInfo.processInfo.thermalState == .nominal else{return}
        let now=Date()
        var requests:[[String:Any]]=[["mode":"report_tick"]]
        if now>=nextCache {
            requests.append(["mode":"stats_tick"])
        }
        if Archive.shared.enabled && now>=nextKnowledge {
            requests.append(["mode":"knowledge_refresh","limit":8])
            nextKnowledge=now.addingTimeInterval(900)
        }
        let encoded=requests.compactMap{try? JSONSerialization.data(withJSONObject:$0)}
        guard encoded.count==requests.count else{return}
        let permit=IdleWorkLease();lease=permit
        active=true
        next=now.addingTimeInterval(120)
        Worker.queue.async {
            do {
                // Preserve the serial vault command order; stop if the Mac is busy again.
                var hurry=false
                var syncStatistics:Bool?
                for data in encoded {
                    guard permit.valid,Worker.vaultID==identity,LifeLogIdleSeconds()>=90,
                          !ProcessInfo.processInfo.isLowPowerModeEnabled,
                          ProcessInfo.processInfo.thermalState == .nominal else{break}
                    let raw=try Worker.call("statistics",input:data)
                    if let progress=try? JSONDecoder().decode(KnowledgeTick.self,from:raw) {
                        hurry=progress.scanned>=8 && !progress.cycle_complete
                    }
                    if let state=try? JSONDecoder().decode(StatisticsTick.self,from:raw) {syncStatistics=state.stat_pending}
                }
                let backlog=hurry, statisticsPending=syncStatistics
                DispatchQueue.main.async {
                    self.active=false
                    if self.session==identity {
                        if backlog {self.nextKnowledge=Date().addingTimeInterval(120)}
                        if let pending=statisticsPending {self.nextCache=Date().addingTimeInterval(pending ? 120 : 3600)}
                    }
                }
            } catch {
                DispatchQueue.main.async {
                    self.active=false
                    if self.session==identity {self.next=Date().addingTimeInterval(300);self.nextCache=self.next}
                }
            }
        }
    }
}
