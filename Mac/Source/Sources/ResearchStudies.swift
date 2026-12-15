import SwiftUI

private struct LLStudy:Decodable,Identifiable {
    let study_id,title,metric,design,start_day,end_day,direction,prereg_sha256:String
    struct Pair:Decodable,Identifiable {
        let baseline_day,comparison_day:String
        var id:String{baseline_day+"-"+comparison_day}
    }
    let min_effect:Double
    let previous_id,protocol_note:String?
    let schedule:[Pair]?
    var id:String {study_id}
}
private struct LLStudyReadout:Decodable {
    struct Scope:Decodable,Identifiable {
        let baseline_day,comparison_day:String
        var id:String{baseline_day+"-"+comparison_day}
    }
    let status:String
    let evidence_sha256:String?
    let refs:[Scope]?
    let effect:Double?
    let observed_pairs,missing_pairs:Int?
    let caveats:[String]?
}
private struct LLAdherence:Decodable {
    struct Entry:Decodable,Identifiable {
        let day,state:String
        var id:String {day}
    }
    let method:String
    let recorded:Int
    let unreported:Int?
    let latest:[Entry]
}
private struct LLStudyReply:Decodable {
    let adherence:LLAdherence?
    let studies:[LLStudy]?
    let study:LLStudy?
    let analysis:LLStudyReadout?
}

@MainActor struct ResearchStudyView:View {
    @Environment(\.dismiss) private var dismiss
    @State private var plans:[LLStudy]=[]
    @State private var outcome:LLStudyReadout?
    @State private var title=""
    @State private var chosen="foreground_minutes"
    @State private var direction="increase"
    @State private var protocolNote=""
    @State private var predecessor:String?
    @State private var selectedAdherence:LLAdherence?
    @State private var pendingAttendance:String?
    @State private var openAttendance=false
    @State private var start=LLStatCalendar.days(Date(),1)
    @State private var length=14
    @State private var effectText="10"
    @State private var confirmed=false
    @State private var busy=false
    @State private var error=""
    @State private var generation=UUID()
    var body:some View {
        VStack(alignment:.leading,spacing:12) {
            HStack {
                Text("自我生成与干预 · 个人研究").font(.title2.bold());Spacer()
                Button("关闭"){dismiss()}.keyboardShortcut(.cancelAction)
            }
            Text("只登记你确认的实验。系统不会实施干预，也不会用应用记录猜情绪或断定因果。")
                .foregroundStyle(.secondary).font(.callout)
            ScrollView {
                VStack(alignment:.leading,spacing:12){
                    DisclosureGroup("登记自愿实验") {
                        VStack(alignment:.leading,spacing:9){
                            TextField("假设标题",text:$title)
                            TextField("自愿干预做法（可留空）",text:$protocolNote)
                            if let predecessor {
                                HStack {
                                    Text(verbatim:"基于旧方案 "+String(predecessor.prefix(10))+" 创建新方案；不改写旧记录。").font(.caption)
                                    Button("改为独立方案"){self.predecessor=nil}.buttonStyle(.link)
                                }
                            }
                            Picker("预先确定的指标",selection:$chosen){
                                Text("可观测活动分钟").tag("foreground_minutes");Text("记录事件数").tag("observed_events")
                            }
                            Picker("预期方向",selection:$direction){Text("增加").tag("increase");Text("减少").tag("decrease")}
                            HStack {
                                DatePicker("起始日",selection:$start,displayedComponents:.date)
                                Picker("观察天数",selection:$length){ForEach([14,28,42,56],id:\.self){Text("\($0) 天").tag($0)}}
                            }.environment(\.timeZone,china)
                            TextField("有意义的最小差值",text:$effectText)
                            Toggle("我确认固定方案与相邻天随机分组；系统不代我执行。",isOn:$confirmed)
                            Button("保存预登记并固定方案"){commit()}
                                .disabled(!confirmed || title.trimmingCharacters(in:.whitespacesAndNewlines).isEmpty ||
                                          dayKey(start)<=dayKey(Date()) || (Double(effectText) ?? 0)<=0)
                        }.padding(.vertical,9)
                    }
                    if plans.isEmpty {Text("尚无预登记研究。").foregroundStyle(.secondary)}
                    ForEach(plans){plan in
                        VStack(alignment:.leading,spacing:5){
                            Text(verbatim:plan.title).font(.headline)
                            Text(verbatim:plan.start_day+" 至 "+plan.end_day+"  ·  已固定："+String(plan.prereg_sha256.prefix(12)))
                                .font(.caption).foregroundStyle(.secondary)
                            if let schedule=plan.schedule,!schedule.isEmpty {
                                DisclosureGroup("查看固定分组（仅供自愿执行）") {
                                    ForEach(schedule){pair in
                                        Text(verbatim:"基线 "+pair.baseline_day+" · 自愿干预 "+pair.comparison_day).font(.caption.monospacedDigit())
                                    }
                                }
                            }
                            if let note=plan.protocol_note {Text(verbatim:note).font(.caption).textSelection(.enabled)}
                            if let prior=plan.previous_id {Text(verbatim:"上一方案 "+String(prior.prefix(10))).font(.caption).foregroundStyle(.secondary)}
                            HStack {
                                Button("查看证据与分析"){run(["mode":"analyze","study_id":plan.id])}.buttonStyle(.link)
                                Button("以此为基础修订"){predecessor=plan.id;title=plan.title;protocolNote=plan.protocol_note ?? "";confirmed=false}.buttonStyle(.link)
                                if plan.schedule?.contains(where:{$0.comparison_day==dayKey(Date())})==true {
                                    Button("记录今日自愿执行…"){pendingAttendance=plan.id;openAttendance=true}.buttonStyle(.link)
                                }
                            }
                        }.frame(maxWidth:.infinity,alignment:.leading).padding(10).glass(12)
                    }
                    if let selectedAdherence {
                        VStack(alignment:.leading,spacing:4){
                            Text("自述执行情况 · 未独立核实").font(.headline)
                            ForEach(selectedAdherence.latest){e in
                                Text(verbatim:e.day+" · "+(e.state=="followed" ? "自述已执行" : e.state=="not_followed" ? "自述未执行":"自述不确定")).font(.caption)
                            }
                        }
                    }
                    if let outcome {
                        Text(verbatim:label(outcome.status)).font(.headline)
                        if let effect=outcome.effect {Text("观测差值：\(effect.formatted(.number.precision(.fractionLength(0...2))))")}
                        if let pairs=outcome.observed_pairs {Text("有效配对 \(pairs) · 缺失 \(outcome.missing_pairs ?? 0)")}
                        if let digest=outcome.evidence_sha256,let refs=outcome.refs,!refs.isEmpty {
                            DisclosureGroup("复核配对日期与摘要校验") {
                                Text(verbatim:digest).font(.caption.monospaced()).textSelection(.enabled)
                                ForEach(refs){row in
                                    Text(verbatim:row.baseline_day+" ↔ "+row.comparison_day).font(.caption.monospacedDigit())
                                }
                            }
                        }
                        ForEach(Array((outcome.caveats ?? []).enumerated()),id:\.offset){row in
                            Text(verbatim:row.element).foregroundStyle(.secondary).font(.caption)
                        }
                    }
                }.padding(.trailing,4)
            }.disabled(busy)
            if busy {ProgressView("读取本机研究档案…")}
            if !error.isEmpty {Text(error).foregroundStyle(.orange)}
        }.padding(22).frame(width:690,height:560)
         .onAppear {run(["mode":"list"])}
         .onDisappear {generation=UUID();plans=[];outcome=nil;selectedAdherence=nil}
         .confirmationDialog("只记录你的自述，不改变分组或已有依据。",isPresented:$openAttendance,titleVisibility:.visible){
            Button("我自愿执行了"){attend("followed")}
            Button("我没有执行"){attend("not_followed")}
            Button("我不确定"){attend("unsure")}
            Button("取消",role:.cancel){pendingAttendance=nil}
         }
    }
    private func label(_ status:String)->String {
        switch status {
        case "pending":return "未到预定分析日"
        case "supports_direction":return "观测方向支持预期（不等同因果）"
        case "opposite_direction":return "观测方向与预期相反"
        case "inconclusive":return "未见明确方向"
        default:return "证据不足"
        }
    }
    private func commit(){
        guard let effect=Double(effectText),effect.isFinite,effect>0 else{return}
        var plan:[String:Any]=["title":title.trimmingCharacters(in:.whitespacesAndNewlines),"start_day":dayKey(start),
                               "end_day":dayKey(LLStatCalendar.days(start,length-1)),"metric":chosen,
                               "axis":"paired","direction":direction,"min_effect":effect,"design":"voluntary_randomized"]
        let note=protocolNote.trimmingCharacters(in:.whitespacesAndNewlines)
        if !note.isEmpty {plan["protocol_note"]=note}
        var request:[String:Any]=["mode":"commit","plan":plan,"confirmed":true,"randomize":true]
        if let predecessor {request["previous_id"]=predecessor}
        run(request)
    }
    private func attend(_ state:String){
        guard let id=pendingAttendance else{return}
        pendingAttendance=nil
        run(["mode":"attest","study_id":id,"day":dayKey(Date()),"state":state,"confirmed":true])
    }
    private func run(_ p:[String:Any]){
        guard !busy,let input=try? JSONSerialization.data(withJSONObject:p) else{return}
        let ticket=UUID();generation=ticket;busy=true;error=""
        let session=Worker.vaultID
        Worker.queue.async {
            do {
                let result=try JSONDecoder().decode(LLStudyReply.self,from:Worker.call("research-study",input:input))
                DispatchQueue.main.async {
                    guard generation==ticket else{return}
                    guard Worker.vaultID==session,(try? Worker.checkStore()) != nil else {
                        busy=false;plans=[];outcome=nil;selectedAdherence=nil;return
                    }
                    busy=false
                    if let rows=result.studies {plans=rows}
                    if let study=result.study,result.analysis==nil {plans.insert(study,at:0);confirmed=false;title="";protocolNote="";predecessor=nil}
                    if let analysis=result.analysis{outcome=analysis}
                    selectedAdherence=result.adherence
                }
            } catch {
                DispatchQueue.main.async {
                    guard generation==ticket else{return}
                    busy=false;self.error="研究请求未确认，请检查起止日期、指标和资料库状态。"
                }
            }
        }
    }
}
