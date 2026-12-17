import SwiftUI

private struct LLStudy:Decodable,Identifiable {
    let study_id,title,metric,design,axis,start_day,end_day,direction,prereg_sha256:String
    struct Pair:Decodable,Identifiable {
        let baseline_day,comparison_day:String
        var id:String{baseline_day+"-"+comparison_day}
    }
    let min_effect:Double
    let previous_id,protocol_note,research_question,counterexample_condition,competing_explanation,exposure_metric:String?
    let exposure_threshold:Double?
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
    struct Contrast:Decodable,Identifiable {
        let baseline_day,comparison_day,verdict:String
        let exposure_days:[String]
        let difference:Double?
        var id:String{baseline_day+"-"+comparison_day}
    }
    let pair_audit:[Contrast]?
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
struct LLTheme:Decodable {
    struct Record:Decodable,Identifiable {
        let ref,day,source:String
        let excerpt:String?
        let can_anchor:Bool
        var id:String{ref}
        var description:String {
            switch source {
            case "captured_external_source":return "保存的外部资料 · 不代表我的观点"
            case "shared_source_author_unverified":return "分享来源 · 作者未验证"
            default:return "随记原文 · 可能包含引用"
            }
        }
    }
    let status:String
    let incomplete:Bool
    let records:[Record]
}
private struct LLWindows:Decodable {
    struct Edge:Decodable,Identifiable {
        let side,quality:String
        let observed_foreground_ms:Int?
        let refs:[String]
        let refs_limited:Bool
        var id:String{side}
    }
    let status,device:String
    let window_minutes:Int
    let windows:[Edge]
}
private struct LLSwitchbacks:Decodable {
    struct Device:Decodable,Identifiable {
        let device:String
        let matched,opportunity,with_web_sample,overlapping_intervals_excluded:Int
        var id:String{device}
    }
    struct Example:Decodable {
        let source_refs:[String]
        let web_sample_ref:String?
        let transition_start_ms,return_ms:Int64
    }
    let status,day:String
    let matched,opportunity,with_web_sample:Int?
    let gap_seconds,ai_seconds:Int
    let devices:[Device]
    let examples:[Example]
    let examples_truncated:Bool
}
private struct LLStudyReply:Decodable {
    let adherence:LLAdherence?
    let studies:[LLStudy]?
    let study:LLStudy?
    let analysis:LLStudyReadout?
    let theme_timeline:LLTheme?
    let event_windows:LLWindows?
    let switchbacks:LLSwitchbacks?
}

@MainActor struct ResearchStudyView:View {
    @Environment(\.dismiss) private var dismiss
    @State private var plans:[LLStudy]=[]
    @State private var outcome:LLStudyReadout?
    @State private var title=""
    @State private var chosen="foreground_minutes"
    @State private var direction="increase"
    @State private var protocolNote=""
    @State private var method="voluntary_randomized"
    @State private var exposure="foreground_minutes"
    @State private var exposureValue="30"
    @State private var question=""
    @State private var counter=""
    @State private var competitor=""
    @State private var topic=""
    @State private var themeFrom=LLStatCalendar.days(Date(),-29)
    @State private var themeThrough=Date()
    @State private var minutes=30
    @State private var theme:LLTheme?
    @State private var related:LLWindows?
    @State private var switchbacks:LLSwitchbacks?
    @State private var switchbackDay=Date()
    @State private var original:MemoryRow?
    @State private var privacy:String?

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
                    themeView
                    switchbackView
                    DisclosureGroup("登记观察或自愿实验") {
                        VStack(alignment:.leading,spacing:9){
                            TextField("假设标题",text:$title)
                            Picker("研究方式",selection:$method){
                                Text("比较前后两段").tag("time_series")
                                Text("比较前一天观测指标").tag("lagged")
                                Text("自愿随机分组").tag("voluntary_randomized")
                            }.onChange(of:method){_,_ in confirmed=false}
                            if method=="voluntary_randomized" {TextField("自愿干预做法（可留空）",text:$protocolNote)}
                            if method=="lagged" {
                                Picker("前一天观测指标",selection:$exposure){
                                    Text("可观测活动分钟").tag("foreground_minutes");Text("记录事件数").tag("observed_events")
                                }
                                TextField("前一天指标阈值",text:$exposureValue)
                            }
                            TextField("研究问题（选填）",text:$question)
                            TextField("什么记录会反驳假设（选填）",text:$counter)
                            TextField("可能的其他解释（选填）",text:$competitor)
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
                            Toggle(method=="voluntary_randomized" ? "我确认固定方案与随机分组；系统不代我执行。" :
                                   "我确认登记观察条件；不安排或执行任何干预。",isOn:$confirmed)
                            Button("保存预登记并固定方案"){commit()}
                                .disabled(!confirmed || title.trimmingCharacters(in:.whitespacesAndNewlines).isEmpty ||
                                          dayKey(start)<=dayKey(Date()) || (Double(effectText) ?? 0)<=0)
                        }.padding(.vertical,9)
                    }
                    if plans.isEmpty {
                        HStack{
                            Text("尚未列出已登记的研究。").foregroundStyle(.secondary)
                            Button("重新读取方案"){run(["mode":"list"])}.buttonStyle(.link)
                        }
                    }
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
                            if let value=plan.research_question {Text(verbatim:"问题："+value).font(.caption)}
                            if let value=plan.counterexample_condition {Text(verbatim:"预设反例："+value).font(.caption)}
                            if let value=plan.competing_explanation {Text(verbatim:"其他解释："+value).font(.caption)}
                            if let prior=plan.previous_id {Text(verbatim:"上一方案 "+String(prior.prefix(10))).font(.caption).foregroundStyle(.secondary)}
                            HStack {
                                Button("查看证据与分析"){run(["mode":"analyze","study_id":plan.id])}.buttonStyle(.link)
                                Button("以此为基础修订"){revise(plan)}.buttonStyle(.link)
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
                        if let pairs=outcome.pair_audit,!pairs.isEmpty {
                            DisclosureGroup("逐组核对，包括反例与缺失") {
                                ForEach(pairs){p in
                                    VStack(alignment:.leading,spacing:2){
                                        HStack{
                                            Text(verbatim:p.baseline_day+" ↔ "+p.comparison_day)
                                            Spacer()
                                            Text(verbatim:verdict(p.verdict))
                                            if let difference=p.difference {Text(difference,format:.number.precision(.fractionLength(0...2)))}
                                        }
                                        if !p.exposure_days.isEmpty {Text(verbatim:"前一天记录："+p.exposure_days.joined(separator:"、"))}
                                    }.font(.caption).padding(.vertical,2)
                                }
                            }
                        }
                        Text("只描述已观察到的差异。日期偏差、记录缺失、其他变化或选择方式都可能影响结果；没有证据时不当作零。")
                            .foregroundStyle(.secondary).font(.caption)
                    }
                }.padding(.trailing,4)
            }.disabled(busy)
            if busy {ProgressView("读取本机研究档案…")}
            if !error.isEmpty {Text(error).foregroundStyle(.orange)}
        }.padding(22).frame(width:690,height:560)
         .onAppear {run(["mode":"list"])}
         .onDisappear {invalidate()}
         .researchPrivacy(privacy){invalidate()}
         .sheet(item:$original){item in
             OriginalView(row:item).researchPrivacy(privacy){invalidate()}
         }
         .confirmationDialog("只记录你的自述，不改变分组或已有依据。",isPresented:$openAttendance,titleVisibility:.visible){
            Button("我自愿执行了"){attend("followed")}
            Button("我没有执行"){attend("not_followed")}
            Button("我不确定"){attend("unsure")}
            Button("取消",role:.cancel){pendingAttendance=nil}
         }
    }
    private var themeView:some View {
        DisclosureGroup("主题原文与事件前后观察") {
            VStack(alignment:.leading,spacing:8){
                TextField("输入主题原词，例如：学习安排",text:$topic)
                HStack{
                    DatePicker("从",selection:$themeFrom,displayedComponents:.date)
                    DatePicker("到",selection:$themeThrough,displayedComponents:.date)
                    Button("查本机证据"){
                        theme=nil;related=nil
                        run(["mode":"theme_timeline","topic":topic.trimmingCharacters(in:.whitespacesAndNewlines),
                             "from":dayKey(themeFrom),"through":dayKey(themeThrough)])
                    }.disabled(topic.trimmingCharacters(in:.whitespacesAndNewlines).count<2 ||
                               dayKey(themeThrough)<dayKey(themeFrom) || dayKey(themeThrough)>dayKey(Date()))
                }.environment(\.timeZone,china)
                Text("按原文中的词找记录；录入时间不是观点形成时间。原文不等于用户立场，系统不猜测情绪或意图。")
                    .font(.caption).foregroundStyle(.secondary)
                if let theme {
                    Picker("事件前后各",selection:$minutes){ForEach([15,30,60],id:\.self){Text("\($0) 分钟").tag($0)}}
                    if theme.records.isEmpty {
                        Text(theme.incomplete ? "当前范围内尚无可确认的匹配，部分资料未覆盖。" : "未找到包含这些词的已记录原文。")
                            .font(.caption)
                    }
                    if theme.incomplete {
                        Text("仅显示这一范围内的部分证据：结果、扫描量或长文匹配前缀有上限。").font(.caption).foregroundStyle(.secondary)
                    }
                    ResearchThemeCards(theme:theme,open:readOriginal) { ref in
                        related=nil;run(["mode":"event_windows","ref":ref,"minutes":minutes])
                    }
                }
                if let related {
                    Divider()
                    Text(verbatim:"同设备事件前后 · "+related.device+" · 各 "+String(related.window_minutes)+" 分钟")
                        .font(.headline)
                    if related.windows.isEmpty {Text("观察窗口还未结束。")}
                    ForEach(related.windows){window in
                        VStack(alignment:.leading,spacing:4){
                            HStack {
                                Text(window.side=="before" ? "事件之前" : "事件之后")
                                if let ms=window.observed_foreground_ms {
                                    Text((Double(ms)/60000).formatted(.number.precision(.fractionLength(0...2)))+" 分钟前台片段")
                                } else {Text("前台时长未知")}
                                if window.quality=="partial" || window.quality=="scan_limited" {Text("覆盖不完整").font(.caption)}
                            }
                            if !window.refs.isEmpty {
                                DisclosureGroup(window.refs_limited ? "部分原始依据" : "回查依据"){
                                    ForEach(Array(window.refs.enumerated()),id:\.offset){index in
                                        Button("打开记录 "+String(index.offset+1)){readOriginal(index.element)}.buttonStyle(.link)
                                    }
                                }
                            }
                        }
                    }
                    Text("只统计同设备已配对的前台片段，不代表完整覆盖或专注。先后关系不能说明因果。")
                        .font(.caption).foregroundStyle(.secondary)
                }
            }.padding(.vertical,8)
        }
    }
    private var switchbackView:some View {
        DisclosureGroup("浏览 → AI 工具 → 原浏览器") {
            VStack(alignment:.leading,spacing:8) {
                HStack {
                    DatePicker("观察日期",selection:$switchbackDay,in:...Date(),displayedComponents:.date)
                        .onChange(of:switchbackDay){_,_ in switchbacks=nil}
                    Button("查看本机记录"){
                        switchbacks=nil
                        run(["mode":"switchbacks","day":dayKey(switchbackDay),"gap_seconds":5,"ai_seconds":60])
                    }
                }.environment(\.timeZone,china)
                Text("仅观察同一设备已记录的前台切换。相邻片段间隔最多 5 秒，AI 工具片段最多 60 秒。")
                    .font(.caption).foregroundStyle(.secondary)
                if let result=switchbacks {
                    switch result.status {
                    case "descriptive_only":
                        if let count=result.matched,let eligible=result.opportunity,let web=result.with_web_sample {
                            Text("返回同一浏览器 \(count) 次 · 符合观察条件 \(eligible) 次 · 其中有网页采样 \(web) 次")
                                .font(.headline)
                            Text("分母仅含下一段有记录的合格切换。网页采样不等于回到同一网页。")
                                .font(.caption).foregroundStyle(.secondary)
                        }
                        ForEach(result.devices){row in
                            Text("\(row.device)：\(row.matched) / \(row.opportunity) 次 · 有网页采样 \(row.with_web_sample) 次 · 排除重叠片段 \(row.overlapping_intervals_excluded) 条")
                                .font(.caption)
                        }
                        if !result.examples.isEmpty {
                            DisclosureGroup(result.examples_truncated ? "回查部分观察样本" : "回查观察依据") {
                                ForEach(Array(result.examples.enumerated()),id:\.offset){entry in
                                    let example=entry.element
                                    VStack(alignment:.leading,spacing:4){
                                        Text("\(switchbackTime(example.transition_start_ms)) → \(switchbackTime(example.return_ms))").font(.caption.monospacedDigit())
                                        ForEach(Array(example.source_refs.enumerated()),id:\.offset){source in
                                            Button("打开记录 \(source.offset+1)"){readOriginal(source.element)}.buttonStyle(.link)
                                        }
                                        if let ref=example.web_sample_ref {
                                            Button("打开网页采样"){readOriginal(ref)}.buttonStyle(.link)
                                        }
                                    }.padding(.vertical,4)
                                }
                            }
                        }
                    case "scan_limited":Text("当天记录超出扫描范围，暂不显示不完整计数。")
                    default:Text("缺少可靠的已配对前台片段，无法判断。")
                    }
                }
                Text("切换记录不是专注度或中断原因，也不代表完整覆盖。")
                    .font(.caption).foregroundStyle(.secondary)
            }.padding(.vertical,8)
        }
    }
    private func switchbackTime(_ milliseconds:Int64)->String {
        let clock=(milliseconds/1000+28800)%86400
        return String(format:"%02lld:%02lld:%02lld",clock/3600,(clock%3600)/60,clock%60)
    }
    private func verdict(_ raw:String)->String {
        switch raw {
        case "supports":return "达到预期差值"
        case "counterexample":return "达到反向差值"
        case "below_threshold":return "未达预设差值"
        case "exposure_unresolved":return "前一天指标无法分组"
        default:return "观测缺失"
        }
    }
    private func invalidate(){
        generation=UUID();plans=[];outcome=nil;selectedAdherence=nil;theme=nil;related=nil;switchbacks=nil
        original=nil;privacy=nil;busy=false;pendingAttendance=nil;openAttendance=false
    }
    private func revise(_ plan:LLStudy){
        predecessor=plan.id;title=plan.title;protocolNote=plan.protocol_note ?? "";confirmed=false
        method=plan.design=="voluntary_randomized" ? "voluntary_randomized" : plan.axis=="paired" ? "lagged" : "time_series"
        chosen=plan.metric;direction=plan.direction;effectText=String(plan.min_effect)
        question=plan.research_question ?? "";counter=plan.counterexample_condition ?? "";competitor=plan.competing_explanation ?? ""
        exposure=plan.exposure_metric ?? "foreground_minutes";exposureValue=String(plan.exposure_threshold ?? 30)
    }
    private func readOriginal(_ ref:String){
        guard !busy,let prior=privacy,ResearchPrivacy.matches(prior),
              let raw=try? JSONSerialization.data(withJSONObject:["mode":"source","ref":ref]) else{return}
        let ticket=UUID(),identity=Worker.vaultID
        generation=ticket;busy=true;error=""
        Worker.queue.async {
            do {
                let data=try Worker.call("statistics",input:raw)
                let stamp=try ResearchPrivacy.stamp(data)
                let item=try JSONDecoder().decode(MemoryRow.self,from:data)
                DispatchQueue.main.async {
                    guard generation==ticket else{return}
                    guard Worker.vaultID==identity,prior==stamp,ResearchPrivacy.matches(stamp) else{invalidate();return}
                    busy=false;original=item
                }
            } catch {
                DispatchQueue.main.async {
                    guard generation==ticket else{return}
                    if !ResearchPrivacy.matches(prior){invalidate();return}
                    busy=false;self.error="该来源当前不可回查。"
                }
            }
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
        let randomized=method=="voluntary_randomized"
        var plan:[String:Any]=["title":title.trimmingCharacters(in:.whitespacesAndNewlines),"start_day":dayKey(start),
                               "end_day":dayKey(LLStatCalendar.days(start,length-1)),"metric":chosen,
                               "axis":method=="time_series" ? "time_series":"paired","direction":direction,
                               "min_effect":effect,"design":randomized ? "voluntary_randomized":"observational"]
        let note=protocolNote.trimmingCharacters(in:.whitespacesAndNewlines)
        if randomized && !note.isEmpty {plan["protocol_note"]=note}
        if method=="lagged" {
            guard let threshold=Double(exposureValue),threshold.isFinite,threshold>=0 else{
                error="需要有效的前一天指标阈值。";return
            }
            plan["exposure_metric"]=exposure;plan["exposure_threshold"]=threshold
        }
        for (key,value) in [("research_question",question),("counterexample_condition",counter),("competing_explanation",competitor)] {
            let trimmed=value.trimmingCharacters(in:.whitespacesAndNewlines)
            if !trimmed.isEmpty{plan[key]=trimmed}
        }
        var request:[String:Any]=["mode":"commit","plan":plan,"confirmed":true,"randomize":randomized]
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
        let session=Worker.vaultID, prior=privacy
        let mode=p["mode"] as? String ?? ""
        let read=mode != "commit" && mode != "attest"
        Worker.queue.async {
            do {
                let data=try Worker.call("research-study",input:input)
                let result=try JSONDecoder().decode(LLStudyReply.self,from:data)
                let revision:String?
                if read {revision=try ResearchPrivacy.stamp(data)}else{revision=nil}
                DispatchQueue.main.async {
                    guard generation==ticket else{return}
                    guard Worker.vaultID==session,(try? Worker.checkStore()) != nil else {
                        invalidate();return
                    }
                    if let revision {
                        guard (prior==nil || prior==revision),ResearchPrivacy.matches(revision) else{invalidate();return}
                        privacy=revision
                    } else if let prior,!ResearchPrivacy.matches(prior){invalidate();return}
                    busy=false
                    if let x=result.theme_timeline{theme=x;related=nil}
                    if let x=result.event_windows{related=x}
                    if let x=result.switchbacks,x.day==dayKey(switchbackDay){switchbacks=x}
                    if let rows=result.studies {plans=rows}
                    if let study=result.study,result.analysis==nil {plans.insert(study,at:0);confirmed=false;title="";protocolNote="";question="";counter="";competitor="";predecessor=nil}
                    if let analysis=result.analysis{outcome=analysis}
                    selectedAdherence=result.adherence
                }
            } catch {
                DispatchQueue.main.async {
                    guard generation==ticket else{return}
                    if let prior,!ResearchPrivacy.matches(prior){invalidate();return}
                    busy=false;self.error="研究请求未确认，请检查起止日期、指标和资料库状态。"
                }
            }
        }
    }
}


struct ResearchThemeCards:View {
    let theme:LLTheme
    var open:(String)->Void={_ in}
    var observe:(String)->Void={_ in}
    var body:some View {
        VStack(alignment:.leading,spacing:10){
            Text("主题原文与事件前后观察").font(.headline)
            Text("原文不等于用户立场；时间先后不说明因果。").font(.caption).foregroundStyle(.secondary)
            ForEach(theme.records){record in
                VStack(alignment:.leading,spacing:4){
                    Text(verbatim:record.day+" · "+record.description).font(.caption.weight(.semibold))
                    if let excerpt=record.excerpt {Text(verbatim:excerpt).textSelection(.enabled)}
                    else {Text("原文较长，可打开完整来源。").font(.caption)}
                    HStack {
                        Button("回查来源"){open(record.ref)}.buttonStyle(.link)
                        if record.can_anchor {Button("看事件前后"){observe(record.ref)}.buttonStyle(.link)}
                    }
                }
            }
        }.frame(maxWidth:.infinity,alignment:.leading)
    }
}
