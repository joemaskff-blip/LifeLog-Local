import SwiftUI
import AppKit

private struct PassiveTradeProfile: Decodable {
    let source,symbol: String
    let enabled: Int
}
private struct PassiveTradeEntry: Decodable {
    let deal_id,price,side: String
    let at: Int64
    let refs: [String]
}
private struct PassiveTradeSummary: Decodable {
    struct ReportedAmount:Decodable,Identifiable {
        let currency,gross,commission,swap,fee,reported_components_subtotal:String
        let count:Int
        var id:String{currency}
    }
    let observed_money:[ReportedAmount]?
    let known_money_deals,unknown_money_deals:Int?
    let source,symbol: String
    let observed_deals,observed_entries,observed_exits,observed_reversals: Int
    let clock_current,truncated: Bool
    let entry_events: [PassiveTradeEntry]
    let gaps: [String:Int]
}
private struct PassiveQuote: Decodable {
    let bid,ask,last: String?
    let observed_ms,tick_ms: Int64
    let refs: [String]
}
private struct PassiveBar: Decodable {
    let close: Double
    let observed_ms: Int64
}
private struct PassiveTradeFrame: Decodable {
    let closed_status: String
    let closed_ema20,developing_ema20: Double?
    let developing: PassiveBar?
    let refs: [String]
}
private struct PassiveTradeContext: Decodable {
    let source,symbol: String
    let cut_ms: Int64
    let quote: PassiveQuote?
    let frames: [String:PassiveTradeFrame]
    let truncated: Bool
}
private struct PassiveTradeResult: Decodable {
    let profiles: [PassiveTradeProfile]
    let summaries: [PassiveTradeSummary]
    let context: PassiveTradeContext?
    let ingested: [String:Int]?
}

@MainActor final class TradingReviewStore: ObservableObject {
    static let shared=TradingReviewStore()
    @Published fileprivate var data: PassiveTradeResult?
    @Published fileprivate var details: PassiveTradeContext?
    @Published fileprivate var busy=false
    @Published fileprivate var warning=""
    @Published fileprivate var received=""
    private var next=Date.distantPast
    private var session: String?
    private var autoOn=false
    private var generation=0

    private func reset(_ identity:String?) {
        generation+=1; session=identity; busy=false
        data=nil; details=nil; warning=""; received=""
        autoOn=false;next = .distantPast
    }
    func step(paused:Bool) {
        let current=Worker.vaultID
        if session != current {reset(current)}
        guard current != nil, !paused, !busy, Date()>=next else{return}
        next=Date().addingTimeInterval(120)
        call(["mode":autoOn ? "poll":"status"],quiet:true)
    }
    fileprivate func call(_ payload:[String:Any],quiet:Bool=false) {
        let current=Worker.vaultID
        if session != current {reset(current)}
        guard let current, !busy else {return}
        if let mode=payload["mode"] as? String, mode=="context" {details=nil}
        guard let input=try? JSONSerialization.data(withJSONObject:payload) else{return}
        let mode=payload["mode"] as? String ?? ""
        let generation=self.generation
        busy=true
        if !quiet {warning=""}
        Worker.queue.async {
            do {
                let bytes=try Worker.call("trade-intake", input:input)
                let result=try JSONDecoder().decode(PassiveTradeResult.self,from:bytes)
                DispatchQueue.main.async {
                    guard self.generation==generation else{return}
                    guard Worker.vaultID==current else{self.reset(Worker.vaultID);return}
                    self.busy=false
                    if let context=result.context {self.details=context}
                    else if let result=result.ingested {
                        self.received="本轮新收 \(result["accepted"] ?? 0) 包，异常 \(result["rejected"] ?? 0) 包，待处理 \(result["waiting"] ?? 0) 批。"
                    } else {
                        self.autoOn=result.profiles.contains{$0.enabled==1}
                        if !quiet || self.data==nil {self.data=result}
                        if mode=="configure" && self.autoOn {self.next = .distantPast}
                    }
                }
            } catch {
                DispatchQueue.main.async {
                    guard self.generation==generation else{return}
                    guard Worker.vaultID==current else{self.reset(Worker.vaultID);return}
                    self.busy=false
                    self.warning=error.localizedDescription
                }
            }
        }
    }
}

struct TradingReview: View {
    @ObservedObject private var store=TradingReviewStore.shared
    @State private var source=""
    @State private var symbol=""
    @State private var binding=""
    @State private var folder=""
    @State private var offsetText=""
    @State private var clockFrom=Date().addingTimeInterval(-86400)
    @State private var clockUntil=Date().addingTimeInterval(86400*14)
    @State private var checked=false

    private func millis(_ date:Date) -> Int64 {Int64(date.timeIntervalSince1970*1000)}
    private func clock(_ ms:Int64) -> String {
        ISO8601DateFormatter().string(from:Date(timeIntervalSince1970:Double(ms)/1000))
    }
    private func metric(_ x:Double?) -> String {
        guard let x else{return "未知"}
        return String(format:"%.6f",x)
    }
    private func chooseFolder() {
        let panel=NSOpenPanel()
        panel.allowsMultipleSelection=false;panel.canChooseDirectories=true;panel.canChooseFiles=false
        panel.message="选择自己管理、权限为 0700 的本地 MT5 收件根目录。"
        if panel.runModal() == .OK {folder=panel.url?.path ?? ""}
    }
    var body: some View {
        VStack(alignment:.leading,spacing:10) {
            Text("被动采集 · 只读复盘").font(.headline)
            Text("自动收件须先绑定来源。成交确认时刻仅是回查切点，不等于用户实际做决定的时刻。未见到的盘口、保护变更和收益保持未知。")
                .font(.caption).foregroundStyle(.secondary)
            HStack {
                Button("读取 30 天观察统计"){store.call(["mode":"summary"])}
                Button("收件一次"){store.call(["mode":"poll"])}
                if store.busy {ProgressView().controlSize(.small)}
            }
            if !store.received.isEmpty {Text(verbatim:store.received).font(.caption)}
            if !store.warning.isEmpty {Text(verbatim:store.warning).foregroundStyle(.orange)}
            ForEach(store.data?.profiles ?? [],id:\.source) { p in
                HStack {
                    Text(verbatim:p.source+" · "+p.symbol)
                    if p.enabled==1 {
                        Button("停止此来源自动收件"){store.call(["mode":"disable","source":p.source])}.buttonStyle(.link)
                    } else {Text("已停止").foregroundStyle(.secondary)}
                }.font(.caption)
            }
            ForEach(store.data?.summaries ?? [],id:\.source) { s in
                VStack(alignment:.leading,spacing:4) {
                    Text(verbatim:"\(s.source) · \(s.symbol)：观察到 \(s.observed_deals) 笔，开仓 \(s.observed_entries) · 平仓 \(s.observed_exits) · 反手 \(s.observed_reversals)")
                    Text("总笔数、净收益、胜率未知").font(.caption).foregroundStyle(.secondary)
                    if let amounts=s.observed_money,!amounts.isEmpty {
                        DisclosureGroup("已记录费用与盈亏构成（不代表完整净收益）") {
                            ForEach(amounts){a in
                                Text(verbatim:"\(a.currency) · \(a.count) 笔 · 盈亏 \(a.gross) · 佣金 \(a.commission) · 掉期 \(a.swap) · 费用 \(a.fee) · 已见小计 \(a.reported_components_subtotal)")
                                    .font(.caption.monospacedDigit())
                            }
                            Text("有金额记录 \(s.known_money_deals ?? 0) 笔 · 未知 \(s.unknown_money_deals ?? 0) 笔").font(.caption)
                        }
                    }
                    if !s.clock_current || s.truncated {Text("时钟证明已过期或结果达到上限。").font(.caption)}
                    if !s.gaps.isEmpty {Text("资料缺口：\(s.gaps.values.reduce(0,+)) 项").font(.caption)}
                    ForEach(s.entry_events.prefix(10),id:\.deal_id) { e in
                        HStack {
                            Text(verbatim:clock(e.at)+" · "+e.side+" · "+e.price).monospacedDigit()
                            Button("回查开仓前环境"){store.call(["mode":"context","source":s.source,"cut_ms":e.at])}.buttonStyle(.link)
                        }.font(.caption)
                    }
                }
            }
            if let d=store.details {
                VStack(alignment:.leading,spacing:6) {
                    Text(verbatim:d.source+" · "+d.symbol+" · 开仓事件 "+clock(d.cut_ms)).font(.headline)
                    if let q=d.quote {
                        Text(verbatim:"盘口 Bid \(q.bid ?? "未知") / Ask \(q.ask ?? "未知") · 实测 \(clock(q.observed_ms))")
                    } else {Text("开仓前新鲜盘口：未知")}
                    ForEach(["H1","M15","M5"],id:\.self) { frame in
                        if let f=d.frames[frame] {
                            VStack(alignment:.leading,spacing:3) {
                                Text(verbatim:"\(frame) 已收盘 EMA20 \(metric(f.closed_ema20)) · 发展中 EMA20 \(metric(f.developing_ema20))")
                                if let live=f.developing {
                                    Text(verbatim:"发展中价格 \(metric(live.close)) · 实测 \(clock(live.observed_ms))").font(.caption)
                                }
                                if !f.refs.isEmpty {
                                    DisclosureGroup("末根已收盘和发展中快照引用（不是完整 EMA 输入）"){
                                        Text(verbatim:f.refs.joined(separator:"\n")).font(.caption).textSelection(.enabled)
                                    }
                                }
                            }
                        }
                    }
                    if d.truncated {Text("读取上限已达，未知不代表没有发生。").font(.caption)}
                }.padding(10).glass(12)
            }
            DisclosureGroup("绑定本机收件箱（一次配置）") {
                VStack(alignment:.leading,spacing:7) {
                    TextField("来源别名，例如 demo-1",text:$source)
                    TextField("准确品种，例如 EURUSD",text:$symbol)
                    TextField("非账号绑定码：32 位小写十六进制",text:$binding)
                    Button(folder.isEmpty ? "选择本地目录":"已选目录，点此更换",action:chooseFolder)
                    TextField("经纪商 UTC 偏移（分钟）",text:$offsetText)
                    DatePicker("时钟证明起点 (UTC)",selection:$clockFrom).environment(\.timeZone,TimeZone(secondsFromGMT:0)!)
                    DatePicker("时钟证明截止 (UTC)",selection:$clockUntil).environment(\.timeZone,TimeZone(secondsFromGMT:0)!)
                    Toggle("我已核对主机时钟与上述期间的经纪商偏移",isOn:$checked)
                    Button("保存绑定并启动自动收件") {
                        guard let offset=Int(offsetText) else{return}
                        store.call(["mode":"configure","source":source,"symbol":symbol,"binding":binding,"folder":folder,
                                    "offset":offset,"clock_from":millis(clockFrom),"clock_until":millis(clockUntil),"clock_verified":checked])
                    }.disabled(!checked || source.isEmpty || symbol.isEmpty || folder.isEmpty || Int(offsetText)==nil)
                }
            }
        }.font(.callout).disabled(store.busy || Worker.vaultID==nil)
         .onAppear{store.call(["mode":"status"])}
    }
}
