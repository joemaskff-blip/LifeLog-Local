import AppKit
import SwiftUI

extension Worker {
    // Explicit CI/developer tool. Reads no installed library and uses no model.
    @MainActor static func researchSamples(at output:String) throws {
        let fm=FileManager.default
        let lab=fm.temporaryDirectory.appendingPathComponent("LifeLogResearchSynthetic-"+UUID().uuidString)
        let dest=URL(fileURLWithPath:output,isDirectory:true)
        try fm.createDirectory(at:lab,withIntermediateDirectories:false,attributes:[.posixPermissions:0o700])
        try fm.createDirectory(at:dest,withIntermediateDirectories:true,attributes:[.posixPermissions:0o700])
        testBase=lab.appendingPathComponent("Records")
        defer{testBase=nil;try? fm.removeItem(at:lab)}
        // Decode fixture data using the same read-only IPC. The live dashboard
        // separately checks its privacy receipt before displaying a snapshot.
        func dashboard(_ payload:[String:Any])throws->LLStatistics {
            try JSONDecoder().decode(LLStatistics.self,
                from:call("statistics",input:JSONSerialization.data(withJSONObject:payload)))
        }
        let cal=LLStatCalendar.fixed
        guard let first=cal.date(from:DateComponents(year:2026,month:12,day:1)) else{
            throw Failure(message:"无法创建合成数据日期")
        }
        let last=LLStatCalendar.days(first,6)
        var events=[Event]()
        for (n,m) in [32,74,48,96,0,67,41].enumerated() {
            if m==0 {continue}
            let t=Int(LLStatCalendar.days(first,n).timeIntervalSince1970*1000)+10*3_600_000
            events.append(Event("open",n%2==0 ? "Xcode" : "Books",time:t))
            events.append(Event("close",n%2==0 ? "Xcode" : "Books",time:t+m*60_000))
            events.append(Event("note","合成随记","星河项目合成记录，仅用于界面验收。",time:t+m*60_000+1))
        }
        // A comparable prior week with the same missing weekday and less
        // observed activity. This is fixture data, not inferred real change.
        for (n,m) in [27,69,43,91,0,62,36].enumerated() where m>0 {
            let t=Int(LLStatCalendar.days(first,n-7).timeIntervalSince1970*1000)+10*3_600_000
            events.append(Event("open","Books",time:t))
            events.append(Event("close","Books",time:t+m*60_000))
        }
        let web=Int(first.timeIntervalSince1970*1000)+10*3_600_000+5*60_000
        events.append(Event("web","www.example.invalid","合成采样\n前台采样 15000 ms",time:web))
        try save(events)
        let fixture=try dashboard(ResearchDashboardStore.values(from:first,through:last,category:nil,device:nil))
        guard fixture.days.count==7,fixture.totals.observed_ms==21_480_000,fixture.coverage.days_unknown>=1,
              let ref=fixture.evidence.first(where:{$0.kind=="note"})?.refs.first,fixture.totals.events>0 else {
            throw Failure(message:"合成统计与独立标准答案不一致")
        }
        let cmpRequest=ResearchDashboardStore.values(from:first,through:last,category:nil,device:nil)
            .merging(["mode":"comparison"]){_,next in next}
        let paired=try JSONDecoder().decode(LLComparison.self,from:call("statistics",input:JSONSerialization.data(withJSONObject:cmpRequest)))
        guard let compare=paired.comparison,compare.matched_days==6,compare.observed_delta_ms==1_800_000 else {
            throw Failure(message:"合成覆盖匹配比较与预期不符")
        }
        guard let descriptive=compare.description,
              descriptive.current.observed_ms==21_480_000,
              descriptive.current.missing_days==1,
              descriptive.prior.observed_ms==19_680_000,
              descriptive.comparable.matched_days==6 else {
            throw Failure(message:"合成描述性比较的观测数值或覆盖不符")
        }
        let dailyCompareRequest=ResearchDashboardStore.values(from:first,through:first,category:nil,device:nil)
            .merging(["mode":"comparison"]){_,next in next}
        let dailyCompare=try JSONDecoder().decode(LLComparison.self,from:call("statistics",input:JSONSerialization.data(withJSONObject:dailyCompareRequest)))
        guard dailyCompare.comparison?.description?.period=="day",
              dailyCompare.comparison?.description?.current.observed_ms==1_920_000,
              dailyCompare.comparison?.observed_delta_ms==nil else {
            throw Failure(message:"只应显示单日描述性比较，不应产生单日严格差值")
        }
        let p=["mode":"source","ref":ref]
        _=try JSONDecoder().decode(MemoryRow.self,from:call("statistics",input:JSONSerialization.data(withJSONObject:p)))
        let day=try dashboard(ResearchDashboardStore.values(from:first,through:first,category:nil,device:nil))
        guard day.days.count==1,day.totals.observed_ms==32*60_000 else{throw Failure(message:"合成日期下钻错误")}
        let gap=LLStatCalendar.days(first,4)
        let empty=try dashboard(ResearchDashboardStore.values(from:gap,through:gap,category:nil,device:nil))
        guard empty.coverage.status=="unknown" else{throw Failure(message:"未覆盖时段误报")}
        let app=NSApplication.shared
        app.setActivationPolicy(.prohibited)
        for (filename,dark,data) in [("Research-Light.png",false,fixture),("Research-Dark.png",true,fixture),("Research-Unknown.png",true,empty)] {
            try sampleImage(ResearchMetricPanel(value:data,prior:filename=="Research-Dark.png" ? paired.prior:nil,
                                                 fixture:true,comparison:filename=="Research-Dark.png" ? paired.comparison:nil),
                            title:"活动与研究",at:dest.appendingPathComponent(filename),dark:dark)
        }
        let reportQuery=ResearchDashboardStore.values(from:first,through:last,category:nil,device:nil)
            .merging(["mode":"report","period":"custom","compare":true,"include_content":true]){_,next in next}
        let report=try JSONDecoder().decode(LLPeriodicReport.self,from:call("statistics",input:JSONSerialization.data(withJSONObject:reportQuery)))
        guard report.totals?.observed_ms==fixture.totals.observed_ms,report.report.markdown.contains("星河项目合成记录") else{
            throw Failure(message:"合成周期报告和本机统计或来源不一致")
        }
        try sampleImage(ScrollView{ReportReader(markdown:report.report.markdown,period:report.period,
                         totals:report.totals,coverage:report.coverage,evidence:report.content_samples ?? [])},
                        title:"周期报告",at:dest.appendingPathComponent("Report-Light.png"),dark:false)
        try sampleImage(RuntimeStatusPanel(report:nil),title:"运行状态",at:dest.appendingPathComponent("Runtime-Dark.png"),dark:true,width:820,height:600)
        let chatRequest=["atlas":"1","mode":"ask","key":"","state":"","q":"2026-12-01 我做了什么？请提供原始证据。"]
        let chatBytes=try call("memory",input:JSONSerialization.data(withJSONObject:chatRequest))
        let chat=try JSONDecoder().decode(AtlasData.self,from:chatBytes)
        struct MeasuredChat:Decodable {
            struct Reply:Decodable {
                struct Claim:Decodable {struct Raw:Decodable {let observed_ms:Int64?}
                    let metric:Raw?;let refs:[String]
                }
                let sources:[Claim]
            }
            let turns:[Reply]
        }
        let measured=try JSONDecoder().decode(MeasuredChat.self,from:chatBytes)
        guard let turn=chat.turns.last,
              turn.answer.contains(ActivityDurationText.format(1_920_000)),
              measured.turns.last?.sources.contains(where:{$0.metric?.observed_ms==1_920_000 && !$0.refs.isEmpty})==true
            else{throw Failure(message:"原生问答未同时产生自然格式、精确毫秒与原始证据")}
        struct PageFixture:Decodable {let status:String;let refs:[Ref];let has_more:Bool;struct Ref:Decodable {let id:String}}
        if let tid=turn.turn_id,let claim=turn.sources.firstIndex(where:{$0.proof?.status=="complete"}) {
            let request:[String:Any]=["atlas":"1","mode":"chat_proof","key":chat.key,"turn":tid,
                                      "claim":claim,"offset":0,"limit":1]
            let page=try JSONDecoder().decode(PageFixture.self,from:call("memory",input:JSONSerialization.data(withJSONObject:request)))
            guard page.status=="available",page.has_more,page.refs.count==1 else {
                throw Failure(message:"统计依据的原生分页返回不正确")
            }
        } else {throw Failure(message:"统计回答应同时保留可分页的完整依据")}
        try sampleImage(ScrollView{ConversationTurnCard(t:turn)},title:"本机 AI 对话",
                        at:dest.appendingPathComponent("Conversation-Light.png"),dark:false)
        let textReq=["mode":"understand_source","ref":ref]
        let detail=try JSONDecoder().decode(KnowledgeExtraction.self,from:call("statistics",input:JSONSerialization.data(withJSONObject:textReq)))
        guard detail.extraction.text.contains("星河项目合成记录") else{throw Failure(message:"原生阅读器没有收到合成提取依据")}
        try sampleImage(KnowledgeExtractionCard(text:detail.extraction.text,hasMore:detail.extraction.next_offset != nil),
                        title:"长期记忆 · 依据阅读",at:dest.appendingPathComponent("Knowledge-Light.png"),dark:false)
        struct ResearchReply:Decodable {let theme_timeline:LLTheme}
        let themeReq=["mode":"theme_timeline","topic":"星河项目","from":dayKey(first),"through":dayKey(last)]
        let study=try JSONDecoder().decode(ResearchReply.self,from:call("research-study",input:JSONSerialization.data(withJSONObject:themeReq)))
        guard study.theme_timeline.records.count==6 else{throw Failure(message:"原生主题回查缺少 6 条合成依据")}
        try sampleImage(ScrollView{ResearchThemeCards(theme:study.theme_timeline)},title:"个人行为研究",
                        at:dest.appendingPathComponent("Study-Dark.png"),dark:true)
        let profileQuery=ResearchDashboardStore.values(from:first,through:last,category:nil,device:nil)
            .merging(["distribution":true]){_,next in next}
        let profile=try dashboard(profileQuery)
        guard let distribution=profile.distribution,distribution.websites.first?.observed_ms==15_000,
              distribution.hours.first(where:{$0.hour==0})?.observed_ms==nil,
              profile.totals.observed_ms==fixture.totals.observed_ms
           else{throw Failure(message:"原生分布未保留网站采样证据或重复累计前台时长")}
        try sampleImage(ResearchDistributionPanel(value:distribution,expanded:true),title:"活动时段与数据来源",
                        at:dest.appendingPathComponent("Distribution-Light.png"),dark:false)
        try sampleImage(ScrollView{ReportReader(markdown:report.report.markdown,period:report.period,
                           totals:report.totals,coverage:report.coverage)},title:"紧凑周期报告",
                        at:dest.appendingPathComponent("Report-Compact-Dark.png"),dark:true,width:640,height:640)
        let root=lab.appendingPathComponent("SyntheticApplications")
        let other=root.appendingPathComponent("LifeLog-legacy/LifeLog.app/Contents")
        try fm.createDirectory(at:other,withIntermediateDirectories:true)
        let fake=["CFBundleIdentifier":"local.personal.LifeLog","CFBundleShortVersionString":"0.12.0","CFBundleVersion":"20"]
        try PropertyListSerialization.data(fromPropertyList:fake,format:.binary,options:0)
            .write(to:other.appendingPathComponent("Info.plist"))
        guard InstallProbe.scan([root],current:RuntimeIdentity.location).first?.version=="0.12.0" else{
            throw Failure(message:"已知旧安装目录未能给出安全提示")
        }
        print("PASS · SwiftUI 合成截图、日期下钻、原件回查与未覆盖状态")
    }

    @MainActor static func sampleImage<V:View>(_ content:V,title:String,at output:URL,dark:Bool,width:CGFloat=1040,height:CGFloat=850)throws {
        let rect=NSRect(x:0,y:0,width:width,height:height)
        let window=NSWindow(contentRect:rect,styleMask:[.borderless],backing:.buffered,defer:false)
        window.appearance=NSAppearance(named:dark ? .darkAqua:.aqua)
        let view=VStack(alignment:.leading,spacing:14) {
            Text("LifeLog · "+title).font(.largeTitle.bold())
            Text("候选版本 "+RuntimeIdentity.version+" · 合成记录，不是个人资料。")
                .font(.callout).foregroundStyle(.secondary)
            content
            Spacer(minLength:0)
        }.padding(26).frame(width:width,height:height,alignment:.topLeading)
         .background(Color(white:dark ? 0.10:0.98)).environment(\.colorScheme,dark ? .dark:.light)
        let host=NSHostingView(rootView:view)
        host.frame=rect;window.contentView=host
        RunLoop.main.run(until:Date().addingTimeInterval(0.4));host.layoutSubtreeIfNeeded()
        guard let rep=host.bitmapImageRepForCachingDisplay(in:host.bounds) else{throw Failure(message:"原生页面未渲染")}
        host.cacheDisplay(in:host.bounds,to:rep)
        guard let png=rep.representation(using:NSBitmapImageRep.FileType.png,properties:[:]),png.count>8000
            else{throw Failure(message:"原生 PNG 缺失或空白")}
        try png.write(to:output,options:Data.WritingOptions.atomic);window.contentView=nil
    }
}
