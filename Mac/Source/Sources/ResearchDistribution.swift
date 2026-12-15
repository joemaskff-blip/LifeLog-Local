import SwiftUI

struct ResearchDistribution:Decodable {
    struct Row:Decodable,Identifiable {
        let name:String,observed_ms:Int64,refs:[String]
        var id:String{name}
    }
    struct Hour:Decodable,Identifiable {
        let hour:Int,observed_ms:Int64?,refs:[String]
        var id:Int{hour}
    }
    let applications,websites:[Row]
    let hours:[Hour]
}

struct ResearchDistributionPanel:View {
    let value:ResearchDistribution
    var open:(String)->Void
    @State private var expanded:Bool
    init(value:ResearchDistribution,expanded:Bool=false,open:@escaping(String)->Void={_ in}){
        self.value=value;self.open=open;_expanded=State(initialValue:expanded)
    }
    private var upper:Int64 {max(value.hours.compactMap(\.observed_ms).max() ?? 0,1)}
    var body:some View {
        DisclosureGroup("应用、网站与小时分布",isExpanded:$expanded){
            VStack(alignment:.leading,spacing:12){
                Text("各应用可以重叠；网站采样已包含在浏览器活动内，不和应用时间相加。灰格表示没有可靠观测。").font(.caption).foregroundStyle(.secondary)
                Text("按当地小时合并已观测时段").font(.headline)
                LazyVGrid(columns:Array(repeating:GridItem(.flexible()),count:8),spacing:6){
                    ForEach(value.hours){h in
                        Button{if let ref=h.refs.first{open(ref)}}label:{
                            VStack(spacing:4){
                                RoundedRectangle(cornerRadius:4)
                                    .fill(h.observed_ms.map{Color.accentColor.opacity(0.23+0.74*Double($0)/Double(upper))} ?? Color.secondary.opacity(0.20))
                                    .frame(minHeight:17)
                                Text(String(format:"%02d",h.hour)).font(.caption2.monospacedDigit())
                            }
                        }.buttonStyle(.plain).disabled(h.refs.isEmpty)
                         .help("\(h.hour) 点：\(statDuration(h.observed_ms))")
                    }
                }
                HStack(alignment:.top,spacing:12){
                    section("应用前台时间",value.applications)
                    section("网站采样时间",value.websites)
                }
            }.padding(.vertical,8)
        }.padding(12).glass(14)
    }
    private func section(_ title:String,_ rows:[ResearchDistribution.Row])->some View {
        VStack(alignment:.leading,spacing:6){
            Text(title).font(.headline)
            if rows.isEmpty {Text("缺少可核对记录").font(.caption).foregroundStyle(.secondary)}
            ForEach(rows.prefix(8)){r in
                Button {if let ref=r.refs.first{open(ref)}}label:{
                    HStack {
                        Text(verbatim:r.name).lineLimit(1)
                        Spacer()
                        Text(statDuration(r.observed_ms)).font(.caption.monospacedDigit())
                    }.contentShape(Rectangle())
                }.buttonStyle(.plain).help("打开一条支撑来源")
            }
        }.frame(maxWidth:.infinity,alignment:.topLeading)
    }
}
