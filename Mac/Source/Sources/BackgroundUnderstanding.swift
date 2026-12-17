import AppKit
import Darwin
import SwiftUI

/// Low-priority one-page lease. Turning off consent removes the marker
/// immediately; loss of the host/heartbeat also revokes it in the worker.
@MainActor final class BackgroundUnderstanding: ObservableObject {
    static let shared = BackgroundUnderstanding()
    private static let queue = DispatchQueue(label:"LifeLog.Understanding.Background",qos:.background)
    private static let pressureQueue = DispatchQueue(label:"LifeLog.Understanding.Pressure",qos:.utility)
    @Published var enabled = UserDefaults.standard.bool(forKey:"backgroundUnderstandingOptIn") {
        didSet {
            UserDefaults.standard.set(enabled,forKey:"backgroundUnderstandingOptIn")
            invalidate()
            if !enabled {Archive.shared.suspend();LocalReportSchedule.shared.suspend()}
            counts=[:];next = .distantPast
        }
    }
    @Published var includeWeb = UserDefaults.standard.bool(forKey:"backgroundUnderstandingWebOptIn") {
        didSet {
            UserDefaults.standard.set(includeWeb,forKey:"backgroundUnderstandingWebOptIn")
            invalidate()
            counts=[:];next = .distantPast
        }
    }
    @Published private(set) var busy=false
    @Published private(set) var counts:[String:Int]=[:]
    @Published private(set) var status="等待启用"
    private var pressureOK=true
    private var pressure:DispatchSourceMemoryPressure?
    private weak var monitoredJournal:Journal?
    private var monitor:Timer?
    private var lease:URL?
    private var leaseFD:Int32 = -1
    private var consentRevision=0
    private var session:String?
    private var next=Date.distantPast
    private var retry=false

    private struct Reply:Decodable {
        let state:String
        let reason:String?
        let seeded:Bool
        let counts:[String:Int]
    }

    nonisolated static func outcome(_ state:String?,reason:String?) -> (String,TimeInterval) {
        switch state {
        case "ready":return ("本段理解已保存，可回查原文",24)
        case "partial":return ("部分段落已保存，空闲时继续处理",24)
        case "extraction":return ("等待文字识别，尚未理解",24)
        case "retired","empty":return ("本段没有可处理的原文",24)
        case "source_window_too_long":return ("本段超出处理长度，保留原文待复核",60)
        case "no_supported_spans":return ("未找到可靠的原文依据，未生成理解结果",60)
        case "model_unavailable":return ("本机模型不可用；原文及规则档案继续保留",600)
        case "failed","model_rejected","cancelled","paused","working":
            switch reason {
            case "model_timeout","background_batch_timeout":return ("本轮处理超时，保留已完成的段落",60)
            case "vault_replaced","privacy_revoked":return ("资料库或授权发生变化，本轮已停止",120)
            case "source_read_failed":return ("原文读取失败，等待重新核验",120)
            case "model_busy":return ("模型正在使用，稍后继续",60)
            case "model_missing","model_integrity_failed":return ("本机模型缺失或校验失败，原文已保留",600)
            case "process_failed":return ("本机模型运行失败，等待重试",120)
            case "output_truncated","duplicate_model_id","model_id_out_of_range","protocol_error","no_valid_evidence":
                return ("模型结果未通过原文核验，保留原文",120)
            case "no_content_candidates":return ("没有适合处理的原文片段",60)
            default:
                if state=="failed" || state=="model_rejected" {return ("本轮理解未通过，原文已保留",120)}
                return ("后台理解已暂缓；从已保存的段落继续",60)
            }
        default:return ("后台理解暂不可用；原文未改动",120)
        }
    }
    private func startPressureMonitor() {
        guard pressure == nil else{return}
        let source=DispatchSource.makeMemoryPressureSource(eventMask:[.normal,.warning,.critical],queue:Self.pressureQueue)
        source.setEventHandler { [weak self] in
            DispatchQueue.main.async {
                guard let self,let value=self.pressure?.data else{return}
                let ok=value.contains(.normal) && !value.contains(.warning) && !value.contains(.critical)
                self.pressureOK=ok
                if !ok {self.stop()}
            }
        }
        pressure=source
        source.resume()
    }

    private func invalidate() {consentRevision += 1;stop()}

    private func stillOwns(_ file:URL) -> Bool {
        var held=stat(),named=stat()
        return leaseFD>=0 && fstat(leaseFD,&held)==0 && lstat(file.path,&named)==0 &&
               held.st_dev==named.st_dev && held.st_ino==named.st_ino && held.st_nlink==1 &&
               (held.st_mode & S_IFMT)==S_IFREG && held.st_uid==getuid() && held.st_size==0
    }

    private func stop() {
        monitor?.invalidate();monitor=nil;monitoredJournal=nil
        if let lease {
            // Remove only our unique marker from the verified encrypted volume.
            if (try? Worker.checkStore()) != nil && stillOwns(lease) { _ = Darwin.unlink(lease.path) }
        }
        lease=nil
        if leaseFD >= 0 {_ = Darwin.close(leaseFD);leaseFD = -1}
    }

    /// Revoke on system sleep, session change, pause or unlock.
    func suspend() {
        if busy { status="正在暂缓，本轮未写入的段落下次从检查点重试" }
        stop()
    }

    private func allowed(_ log:Journal,identity:String) -> Bool {
        enabled && Archive.shared.enabled && !Archive.shared.busy && !log.paused &&
        !LocalReportSchedule.shared.isBusy && !log.busy && log.canProcessStored && Worker.vaultID==identity &&
        LifeLogIdleSeconds()>=120 && pressureOK && MemoryStore.active==0 &&
        !ProcessInfo.processInfo.isLowPowerModeEnabled && ProcessInfo.processInfo.thermalState == .nominal
    }

    func requestRetry(_ log:Journal) {
        retry=true;next = .distantPast
        status="已安排重试，空闲时继续"
        step(log)
    }

    func step(_ log:Journal) {
        let current=Worker.vaultID
        if current != session {
            invalidate();session=current;counts=[:];next = .distantPast
        }
        guard let identity=current,enabled else{return}
        startPressureMonitor()
        guard allowed(log,identity:identity) else {
            if busy {suspend()}
            else if !log.canProcessStored || log.paused {status="已暂停，等待恢复"}
            else if LifeLogIdleSeconds()<120 {status="等待空闲两分钟"}
            else {status="等待其他整理任务完成或系统资源恢复"}
            return
        }
        guard !busy,Date()>=next else{return}
        let token=UUID().uuidString.replacingOccurrences(of:"-",with:"").lowercased()
        let file=Worker.liveStore.appendingPathComponent(".understanding-lease-"+token)
        let kinds=includeWeb ? ["note","image","voice","article","share"] : ["note","image","voice"]
        let request:[String:Any]=["mode":retry ? "understand_auto_retry":"understand_auto_tick","kinds":kinds,"lease":token]
        guard let input=try? JSONSerialization.data(withJSONObject:request),
              (try? Worker.checkStore()) != nil else{return}
        let fd=Darwin.open(file.path,O_WRONLY | O_CREAT | O_EXCL | O_NOFOLLOW | O_CLOEXEC,0o600)
        guard fd>=0 else {status="无法保存本机任务，暂缓";next=Date().addingTimeInterval(120);return}
        leaseFD=fd;lease=file
        busy=true;retry=false;status="正在检查或理解一段原文"
        let generation=consentRevision
        monitoredJournal=log
        let chosen=Timer(timeInterval:0.5,repeats:true) { [weak self] _ in
            Task {@MainActor in
                guard let self,self.lease==file else{return}
                guard let log=self.monitoredJournal else{self.stop();return}
                guard self.allowed(log,identity:identity),
                      (try? Worker.checkStore()) != nil,
                      self.stillOwns(file),futimes(self.leaseFD,nil)==0 else {
                    self.stop();return
                }
            }
        }
        chosen.tolerance=0.1
        monitor=chosen
        RunLoop.main.add(chosen,forMode:.common)
        Self.queue.async {
            let result=try? JSONDecoder().decode(Reply.self,from:Worker.call("statistics",input:input))
            DispatchQueue.main.async {
                self.stop();self.busy=false
                guard self.session==identity,Worker.vaultID==identity,self.consentRevision==generation else{return}
                if let result,!result.counts.isEmpty {self.counts=result.counts}
                if result?.state == "idle" {
                    self.status=result?.seeded == true ? "等待新资料或下次重试" : "正在分批补齐历史任务"
                    self.next=Date().addingTimeInterval(result?.seeded == true ? 180:20)
                } else {
                    let (message,delay)=Self.outcome(result?.state,reason:result?.reason)
                    self.status=message
                    self.next=Date().addingTimeInterval(delay)
                }
            }
        }
    }
}

struct BackgroundUnderstandingSettings: View {
    @ObservedObject var log:Journal
    @ObservedObject private var task=BackgroundUnderstanding.shared
    var body:some View {
        VStack(alignment:.leading,spacing:8) {
            Toggle("空闲时在本机自动理解已入库资料",isOn:$task.enabled)
            Text("空闲两分钟后分批理解已入库的随记、语音和截图。开启后，锁屏或息屏时仍可整理已解锁资料库。恢复操作时让出资源，系统睡眠时暂停。不会自动下载模型。")
                .font(.caption).foregroundStyle(.secondary)
            if task.enabled {
                Toggle("也理解已授权保存的网页与分享正文",isOn:$task.includeWeb)
                HStack {
                    if task.busy {ProgressView().controlSize(.small)}
                    Text(task.status).foregroundStyle(.secondary)
                    Spacer()
                    if task.busy {Button("暂缓本轮"){task.suspend()}}
                    else {Button("安排重试"){task.requestRetry(log)}}
                }
                if !task.counts.isEmpty {
                    let count=task.counts
                    Text("等待识别 \(count["extraction",default:0]) · 待理解 \(count["pending",default:0]+count["deferred",default:0]) · 已理解 \(count["ready",default:0]) · 部分 \(count["partial",default:0]) · 失败 \(count["failed",default:0])")
                        .font(.caption).foregroundStyle(.secondary)
                }
            }
        }
    }
}
