import SwiftUI
import AppKit
import Vision
import AVFoundation
import Speech

enum ArchiveEngine {
 static func send(_ data:[String:Any]) throws {
   FileHandle.standardOutput.write(try JSONSerialization.data(withJSONObject:data))
 }
 static func image(_ url:URL) throws {
   guard let src=CGImageSourceCreateWithURL(url as CFURL,nil),
         let cg=CGImageSourceCreateThumbnailAtIndex(src,0,[kCGImageSourceCreateThumbnailFromImageAlways:true,kCGImageSourceCreateThumbnailWithTransform:true,kCGImageSourceThumbnailMaxPixelSize:6000] as CFDictionary) else{throw VoiceFailure.audio}
   let req=VNRecognizeTextRequest()
   req.recognitionLevel = .accurate
   req.recognitionLanguages=["zh-Hans","en-US"]
   req.usesLanguageCorrection=false
   try VNImageRequestHandler(cgImage:cg).perform([req])
   var lines=[[String:Any]](),text=[String]()
   for block in req.results ?? [] {
     guard let t=block.topCandidates(1).first else{continue}
     let r=block.boundingBox
     text.append(t.string)
     lines.append(["text":t.string,"confidence":t.confidence,"xywh":[r.minX,r.minY,r.width,r.height]])
   }
   var out:[String:Any]=["engine":"Apple Vision","lines":lines,"coordinates":"normalized bottom left","text":text.joined(separator:"\n")]
   let classifier=VNClassifyImageRequest()
   if (try? VNImageRequestHandler(cgImage:cg).perform([classifier])) != nil {
     out["visual_hypotheses"]=(classifier.results ?? []).filter{$0.confidence>=0.6}.prefix(5).map{["label":$0.identifier,"confidence":$0.confidence] as [String:Any]}
   }
   try send(out)
 }
 static func speech(_ url:URL) async throws {
   let f=try AVAudioFile(forReading:url)
   let seconds=Double(f.length)/f.fileFormat.sampleRate
   let result=try await transcript(url)
   try send(["engine":"Apple SpeechTranscriber","locale":"zh-CN","duration_seconds":seconds,"text":result])
 }
}
struct ArchiveInfo:Decodable {
 let resume:Bool?
 let days:Int,remaining:Int,ready:Int,failed:Int,pending:Bool
}
@MainActor final class Archive:ObservableObject {
 static let shared=Archive()
 @Published var enabled = !UserDefaults.standard.bool(forKey:"localAnalysisDisabled"){
    didSet{
      UserDefaults.standard.set(!enabled,forKey:"localAnalysisDisabled")
      if !enabled {suspend();BackgroundUnderstanding.shared.suspend();LocalReportSchedule.shared.suspend()}
    }
 }
 @Published var status="等待首次整理"
 @Published var busy=false
 @Published var failures=0
 @Published var revision=0
 @Published var semantic = !UserDefaults.standard.bool(forKey:"semanticOff") {
    didSet { UserDefaults.standard.set(!semantic,forKey:"semanticOff");if !semantic {suspend()} }
 }
 @Published var lastRun:Date?
 @Published var autoBrief = !UserDefaults.standard.bool(forKey:"briefOff"){
    didSet {UserDefaults.standard.set(!autoBrief,forKey:"briefOff");if !autoBrief {suspend()}}
 }
 @Published var generating=false
 private var lease:IdleWorkLease?
 private var heartbeat:Timer?
 private weak var monitoredJournal:Journal?
 func suspend(){
   lease?.revoke()
   heartbeat?.invalidate()
   heartbeat=nil;monitoredJournal=nil
 }
 private func monitor(_ log:Journal)->IdleWorkLease{
   let permit=IdleWorkLease(),identity=Worker.vaultID
   lease=permit;monitoredJournal=log
   let timer=Timer(timeInterval:0.25,repeats:true){ [weak self] _ in
     Task { @MainActor in
       guard let self,self.lease === permit else {permit.revoke();return}
       guard let log=self.monitoredJournal,self.enabled,!log.paused,log.canProcessStored,Worker.vaultID==identity,
             (try? Worker.checkStore()) != nil,MemoryStore.active==0,LifeLogIdleSeconds()>=30,
             ProcessInfo.processInfo.thermalState == .nominal,!ProcessInfo.processInfo.isLowPowerModeEnabled
       else {self.suspend();return}
     }
   }
   heartbeat=timer
   RunLoop.main.add(timer,forMode:.common)
   return permit
 }
 var resumeDay:String?
 var previousBrief=Date.distantPast,todayBrief=Date.distantPast
 var lastIndex=Date.distantPast
 var next=Date.distantPast
 func step(_ log:Journal,day:String?=nil,retry:Bool=false,manual:Bool=false,summary:String?=nil){
   guard MemoryStore.active==0,enabled,!busy,!BackgroundUnderstanding.shared.busy,!log.paused,Worker.vaultID != nil,
         day != nil || retry || manual || Date()>=next else{return}
   let cool=ProcessInfo.processInfo.thermalState == .nominal && !ProcessInfo.processInfo.isLowPowerModeEnabled
   if !manual && !retry && day==nil && (!cool || !log.canProcessStored || LifeLogIdleSeconds()<90) {
      status="等待空闲与正常温度";next=Date().addingTimeInterval(10);return
   }
   // Check freshness on each permitted idle archive pass. The worker
   // reuses matching receipts and vector proposals; never read stale links.
   let idle=LifeLogIdleSeconds()>=90
   let match=semantic && cool && (manual || idle) && log.canProcessStored && day==nil
   var extra=[String]()
   if let summary {
      guard cool else {status="低电量模式或温度偏高，暂缓总结";return}
      extra=["--summary-day",summary]
   } else if autoBrief && cool && !manual && !retry && day==nil && log.canProcessStored && LifeLogIdleSeconds()>=120 {
      let now=Date()
      if let resumeDay {
         extra=["--summary-day",resumeDay,"--idle-summary"]
      } else if now.timeIntervalSince(previousBrief)>=7200 {
         previousBrief=now
         extra=["--summary-day",dayKey(now.addingTimeInterval(-86400)),"--idle-summary"]
      } else if now.timeIntervalSince(todayBrief)>=3600 && now.timeIntervalSince(previousBrief)>240 {
         todayBrief=now
         extra=["--summary-day",dayKey(now),"--idle-summary"]
      }
   }
   let index=cool && !manual && !retry && day==nil && extra.isEmpty && log.canProcessStored
       && !UserDefaults.standard.bool(forKey:"memoryOff") && Date().timeIntervalSince(lastIndex)>180
       && MemoryStore.active==0 && LifeLogIdleSeconds()>=120
   let reserve=String(log.reserve)
   if index {lastIndex=Date()}
   let requestedDay=extra.dropFirst().first
   generating = !extra.isEmpty
   let args=(manual || retry || day != nil ? [] : ["--auto"])+extra+["--reserve-mib",String(log.reserve)]+(day.map{["--day",$0]} ?? [])+(retry ? ["--restart"]:[])+(match ? ["--similar"]:[])
   let permit=args.contains("--auto") ? monitor(log) : nil
   busy=true
   DispatchQueue.global(qos:permit == nil ? .utility:.background).async {
     let info=try? JSONDecoder().decode(ArchiveInfo.self,from:Worker.call("analyze",args,idleLease:permit))
     if index && info != nil && permit?.valid == true && LifeLogIdleSeconds()>=120 {
       _=try? Worker.call("memory",["--auto","--reserve-mib",reserve],idleLease:permit)
     }
     DispatchQueue.main.async {
       self.busy=false
       self.generating=false
       let cancelled=permit?.valid == false
       self.suspend();self.lease=nil
       if cancelled {
         self.status="空闲整理已暂缓，等待恢复"
         self.next=Date().addingTimeInterval(10)
         if index {self.lastIndex = .distantPast}
         if let requestedDay {self.resumeDay=requestedDay}
         return
       }
       if let r=info {
         if let requestedDay {
             if r.resume == true {self.resumeDay=requestedDay}
             else if self.resumeDay==requestedDay {self.resumeDay=nil}
         }
         self.lastRun=Date()
         self.revision += 1
         self.failures=r.failed
         let more=r.pending || r.remaining>0
         self.status="已整理 \(r.days) 天 · 已识别 \(r.ready) 份原件"+(r.failed>0 ? " · \(r.failed) 份识别失败":"")+(more ? " · 继续整理中":"")
         self.next=Date().addingTimeInterval(more ? 8:60)
       }else{self.status="整理未完成，请检查剩余空间和资料库状态。稍后自动重试。";self.next=Date().addingTimeInterval(60)}
     }
   }
 }
}
struct ArchiveView:View {
 @ObservedObject var log:Journal
 @ObservedObject var archive=Archive.shared
 @StateObject private var reader=ArchiveReader()
 var body: some View {
   VStack(alignment:.leading,spacing:10){
    HStack {
      Text(log.paused || !archive.enabled ? "后台整理已暂停" : archive.status).foregroundStyle(.secondary)
      Spacer()
      if archive.busy {ProgressView().controlSize(.small)}
      Toggle("本机自动整理",isOn:$archive.enabled).toggleStyle(.switch)
    }
    Text("按北京时间生成每日摘要和 JSON 明细，仅处理已入库记录。自动识别截图与中文录音，结果保存在加密库。首次可能需下载语言包。").font(.caption).foregroundStyle(.secondary)
    HStack {
      DatePicker("日期",selection:$reader.date,displayedComponents:.date).labelsHidden().environment(\.timeZone,TimeZone(secondsFromGMT:28800)!)
      Button {reader.read()} label:{Label("阅读摘要",systemImage:"doc.text")} .buttonStyle(.glass)
      Button("管理原始档案文件夹"){reader.show()}.help("直接浏览加密库中保留的原始归档，可能包含不进入日常阅读的资料")
      Button("重新整理当天"){reader.requested=true;archive.step(log,day:dayKey(reader.date))}.disabled(archive.busy || !archive.enabled || log.paused)
      if archive.failures>0 {Button("重试识别"){archive.step(log,retry:true)}.disabled(archive.busy || !archive.enabled || log.paused)}
    }
    Divider()
    BackgroundUnderstandingSettings(log:log)
    if !reader.tip.isEmpty {Text(reader.tip).font(.caption)}
    if let report=reader.report {
      ScrollView {ReportReader(markdown:report.report.markdown,period:report.period,totals:report.totals,coverage:report.coverage)}
        .frame(height:290)
      Button("收起摘要"){reader.close()}
    }
   }.onAppear{reader.date=log.date}
    .researchPrivacy(reader.privacy){reader.close();reader.tip="来源有变化，请重新读取。"}
    .onChange(of:archive.revision){_,_ in
      if reader.requested || reader.report != nil {reader.read()}
    }
 }
}
@MainActor final class ArchiveReader:ObservableObject {
 @Published var report:LLPeriodicReport?
 @Published var privacy:String?
 @Published var tip=""
 var requested=false
 @Published var date=Date(){didSet{readSequence += 1;report=nil;privacy=nil;tip="";requested=false}}
 private var readSequence=0
 var folder:URL {Worker.liveStore.appendingPathComponent("Daily")}
 func show(){
   do {try Worker.checkStore();guard fm.fileExists(atPath:folder.path),NSWorkspace.shared.open(folder) else{throw VoiceFailure.missing};tip=""}
   catch {tip="暂时没有可打开的档案。"}
 }
 func close(){readSequence += 1;report=nil;privacy=nil;requested=false}
 func read(){
   requested=false
   let day=dayKey(date), vault=Worker.vaultID
   readSequence += 1
   let sequence=readSequence
   DispatchQueue.global(qos:.utility).async {
     let request:[String:Any]=["mode":"report","period":"day","anchor":day,"include_content":true,"compare":false]
     let result: (LLPeriodicReport,String)?
     do {
       let raw=try Worker.call("statistics",input:JSONSerialization.data(withJSONObject:request))
       result=(try JSONDecoder().decode(LLPeriodicReport.self,from:raw),try ResearchPrivacy.stamp(raw))
     } catch {result=nil}
     DispatchQueue.main.async {
       guard self.readSequence==sequence, Worker.vaultID==vault else{return}
       guard let result,ResearchPrivacy.matches(result.1) else {
         self.close();self.tip="目前无法核验这一日的可见记录，请重新读取。";return
       }
       self.report=result.0;self.privacy=result.1;self.tip=day+" · 只读当前允许显示的来源"
     }
   }
 }
}

// Runs a bundled synthetic label only. User files are never opened for diagnostics.
enum ArchiveCheck {
 static func probe() async -> String {
    var vision=false
    if let url=Bundle.main.url(forResource:"Check",withExtension:"png"),let executable=Bundle.main.executableURL {
        let p=Process(),out=Pipe()
        p.executableURL=executable
        p.arguments=["--extract-image",url.path]
        p.standardOutput=out;p.standardError=FileHandle.nullDevice
        do {
           try p.run()
           let bytes=out.fileHandleForReading.readDataToEndOfFile()
           p.waitUntilExit()
           if p.terminationStatus==0,let info=try JSONSerialization.jsonObject(with:bytes) as? [String:Any],let t=info["text"] as? String {
               vision=t.uppercased().contains("LIFELOG")
           }
        }catch{}
    }
    let supported=await SpeechTranscriber.supportedLocale(equivalentTo:Locale(identifier:"zh-CN"))
    let installed=await SpeechTranscriber.installedLocales
    let speech=supported.map{installed.contains($0) ? "中文语音模型已安装":"中文语音模型待下载"} ?? "中文语音模型不可用"
    return (vision ? "截图识别正常":"截图识别待检查")+" · "+speech
 }
}
