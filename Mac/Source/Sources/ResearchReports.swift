import AppKit
import SwiftUI
import Darwin

struct LLPeriodicReport:Decodable {
    struct Result:Decodable {let markdown,digest:String}
    let report:Result
}

@MainActor struct ResearchReportView:View {
    let first,last:Date
    let category,device:String?
    @Environment(\.dismiss) private var dismiss
    @State private var period="custom"
    @State private var markdown=""
    @State private var encoded:Data?
    @State private var busy=false
    @State private var error=""
    @State private var generation=UUID()
    private let periods=[("day","日"),("week","周"),("month","月"),("quarter","季度"),("year","年"),("custom","选定区间")]
    var body:some View {
        VStack(alignment:.leading,spacing:12) {
            HStack {
                Text("本机周期报告").font(.title2.bold())
                Spacer()
                Button("关闭"){dismiss()}.keyboardShortcut(.cancelAction)
            }
            Picker("报告周期",selection:$period){ForEach(periods,id:\.0){Text($0.1).tag($0.0)}}
            Text("使用统一统计生成。AI 或模型不可用时，事实、缺失和限制仍保留。默认不向外部传输。")
                .font(.caption).foregroundStyle(.secondary)
            if busy {ProgressView("生成本机报告…")}
            if !error.isEmpty {Text(error).foregroundStyle(.orange)}
            ScrollView {Text(verbatim:markdown).textSelection(.enabled).frame(maxWidth:.infinity,alignment:.leading)}
            HStack {
                Button("保存 Markdown…"){save(json:false)}
                Button("保存结构化 JSON…"){save(json:true)}
            }.disabled(encoded==nil || busy)
        }.padding(22).frame(width:680,height:530)
         .task(id:period){load()}
         .onDisappear{generation=UUID(); encoded=nil;markdown=""}
    }
    private func load(){
        var payload=ResearchDashboardStore.values(from:first,through:last,category:category,device:device)
        payload["mode"]="report";payload["period"]=period;payload["anchor"]=dayKey(last);payload["compare"]=true
        // Noncustom report ranges are derived from anchor by the worker.
        if period != "custom" {payload.removeValue(forKey:"from");payload.removeValue(forKey:"through")}
        guard let request=try? JSONSerialization.data(withJSONObject:payload) else{return}
        let ticket=UUID(); generation=ticket;busy=true;error="";markdown="";encoded=nil
        let identity=Worker.vaultID
        Worker.queue.async {
            do {
                let response=try Worker.call("statistics",input:request)
                let data=try JSONDecoder().decode(LLPeriodicReport.self,from:response)
                DispatchQueue.main.async {
                    guard generation==ticket else{return}
                    guard Worker.vaultID==identity,(try? Worker.checkStore()) != nil else {
                        busy=false;encoded=nil;markdown="";return
                    }
                    busy=false;markdown=data.report.markdown;encoded=response
                }
            } catch {
                DispatchQueue.main.async {
                    guard generation==ticket else{return}
                    busy=false;self.error="当前报告不可用，请核对区间、资料库状态后重试。"
                }
            }
        }
    }
    private func save(json:Bool) {
        guard (try? Worker.checkStore()) != nil,let encoded else{return}
        let panel=NSSavePanel()
        panel.nameFieldStringValue="LifeLog-Report-"+dayKey(last)+(json ? ".json" : ".md")
        panel.message="这份文件包含所选周期的本机统计及证据索引。请选择你愿意保存的位置。"
        if panel.runModal() == .OK,let url=panel.url,(try? Worker.checkStore()) != nil {
            do {try Self.writePrivate(json ? encoded : Data(markdown.utf8),to:url)}
            catch {self.error="保存失败，原始资料没有改动。"}
        }
    }
    private static func writePrivate(_ data:Data,to target:URL)throws {
        let temp=target.deletingLastPathComponent().appendingPathComponent(".LifeLogReport-"+UUID().uuidString)
        let fd=Darwin.open(temp.path,O_WRONLY|O_CREAT|O_EXCL|O_NOFOLLOW,0o600)
        guard fd>=0 else{throw Failure(message:"无法创建私有文件")}
        let handle=FileHandle(fileDescriptor:fd,closeOnDealloc:true)
        defer {_=Darwin.unlink(temp.path)}
        // Only publish to the location explicitly approved with the save panel.
        try handle.write(contentsOf:data)
        try handle.synchronize()
        try handle.close()
        guard Darwin.rename(temp.path,target.path)==0 else{throw Failure(message:"无法保存选中的文件")}
    }

}

@MainActor final class LocalReportSchedule {
    static let shared=LocalReportSchedule()
    private var next=Date.distantPast
    private var session:String?
    private var active=false
    func step(_ log:Journal){
        let identity=Worker.vaultID
        if session != identity {session=identity;next = .distantPast}
        guard identity != nil,!log.paused,!log.busy,!Archive.shared.busy,
              log.blockers.isEmpty,MemoryStore.active==0,
              !active,Date()>=next,LifeLogIdleSeconds()>=125,
              !ProcessInfo.processInfo.isLowPowerModeEnabled,
              ProcessInfo.processInfo.thermalState == .nominal else{return}
        let now=Date(),first=LLStatCalendar.days(now,-13)
        let start=dayKey(first),end=dayKey(now)
        // Bounded catch-up; each versioned day refresh is transactional. No inference.
        let cal=LLStatCalendar.fixed
        let month=cal.component(.month,from:now)
        let startMonth=cal.dateInterval(of:.month,for:now)?.start ?? now
        let quarterStart=cal.date(byAdding:.month,value:-((month-1)%3),to:startMonth) ?? startMonth
        let starts:[(String,Date)]=[
            ("day",now),("week",cal.dateInterval(of:.weekOfYear,for:now)?.start ?? now),
            ("month",startMonth),("quarter",quarterStart),("year",cal.dateInterval(of:.year,for:now)?.start ?? now)
        ]
        let days:[String:Any]=["mode":"refresh","from":start,"through":end,"limit":0]
        let stamps:[[String:Any]]=starts.map { ["mode":"publish","period":$0.0,
            "anchor":dayKey(LLStatCalendar.days($0.1,-1)),"limit":0,"compare":false] }
        let requests=[days]+stamps
        let encoded=requests.compactMap{try? JSONSerialization.data(withJSONObject:$0)}
        guard encoded.count==requests.count else{return}
        active=true
        next=now.addingTimeInterval(3600)
        Worker.queue.async {
            do {
                // Preserve the serial vault command order; stop if the Mac is busy again.
                for data in encoded {
                    guard Worker.vaultID==identity,LifeLogIdleSeconds()>=90 else{break}
                    _=try Worker.call("statistics",input:data)
                }
                DispatchQueue.main.async {self.active=false}
            } catch {
                DispatchQueue.main.async {
                    self.active=false
                    if self.session==identity {self.next=Date().addingTimeInterval(300)}
                }
            }
        }
    }
}
