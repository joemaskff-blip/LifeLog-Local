import SwiftUI

enum ReportPeriodLabel {
    static func name(_ key:String) -> String {
        switch key {
        case "day": return "日报"
        case "week": return "周报"
        case "month": return "月报"
        case "quarter": return "季度报告"
        case "year": return "年度报告"
        default: return "自选区间报告"
        }
    }
}

// The native reader renders our bounded deterministic report format.
// Export still uses the original Markdown/JSON, with no loss of evidence.
struct ReportReader: View {
    let markdown:String
    var period:String?
    var totals:LLStatistics.Totals?
    var coverage:LLStatistics.Coverage?
    var evidence:[LLStatistics.Evidence]=[]
    var open:(String)->Void={_ in}
    private struct Section:Identifiable {
        let id:Int
        var title:String
        var lines:[String]
    }
    private var sections:[Section] {
        var out=[Section(id:0,title:"",lines:[])]
        for text in markdown.split(separator:"\n",omittingEmptySubsequences:true).prefix(320) {
            if text.hasPrefix("# ") {continue}
            if text.hasPrefix("## ") {
                out.append(Section(id:out.count,title:String(text.dropFirst(3)),lines:[]))
            } else if !text.hasPrefix("证据索引：") {
                let clean=text.hasPrefix("- ") ? String(text.dropFirst(2)) : String(text)
                out[out.count-1].lines.append(clean)
            }
        }
        return out
    }
    var body:some View {
        VStack(alignment:.leading,spacing:15) {
            if !markdown.isEmpty {
                Text(ReportPeriodLabel.name(period ?? "")).font(.title2.bold())
                if let totals,let coverage {
                    ViewThatFits(in:.horizontal){
                        HStack(alignment:.top,spacing:9){
                            measure("前台时长",statDuration(totals.observed_ms)).frame(minWidth:125)
                            measure("实际覆盖","\(coverage.days_with_evidence) 天").frame(minWidth:105)
                            measure("未覆盖","\(coverage.days_unknown) 天").frame(minWidth:105)
                        }
                        VStack(spacing:6){
                            measure("前台时长",statDuration(totals.observed_ms))
                            measure("实际覆盖","\(coverage.days_with_evidence) 天")
                            measure("未覆盖","\(coverage.days_unknown) 天")
                        }
                    }
                    if coverage.status != "observed" {
                        Label("未覆盖不等于零",systemImage:"info.circle")
                            .font(.caption).foregroundStyle(.secondary)
                    }
                }
                ForEach(sections){section in
                    VStack(alignment:.leading,spacing:7) {
                        if !section.title.isEmpty {Text(verbatim:section.title).font(.headline)}
                        ForEach(Array(section.lines.enumerated()),id:\.offset){line in
                            Text(verbatim:line.element).textSelection(.enabled)
                                .frame(maxWidth:.infinity,alignment:.leading)
                        }
                    }
                }
                if markdown.split(separator:"\n").count>320 {
                    Text("阅读界面仅显示前 320 行；完整内容请用导出。").font(.caption).foregroundStyle(.secondary)
                }
                if !evidence.isEmpty {
                    DisclosureGroup("回查依据（报告所列样本）"){
                        ForEach(Array(evidence.prefix(24).enumerated()),id:\.offset){entry in
                            if let ref=entry.element.refs.first {
                                Button{
                                    open(ref)
                                } label:{
                                    Text(verbatim:[entry.element.day,entry.element.app ?? "本机记录"].joined(separator:" · "))
                                }.buttonStyle(.link)
                            }
                        }
                    }
                }
            }
        }.frame(maxWidth:.infinity,alignment:.leading)
    }
    private func measure(_ label:String,_ value:String)->some View {
        VStack(alignment:.leading,spacing:5){
            Text(label).font(.caption).foregroundStyle(.secondary)
            Text(value).font(.title3.bold()).monospacedDigit()
        }.padding(9).frame(maxWidth:.infinity,alignment:.leading)
            .background(.quaternary,in:RoundedRectangle(cornerRadius:10))
    }
}
