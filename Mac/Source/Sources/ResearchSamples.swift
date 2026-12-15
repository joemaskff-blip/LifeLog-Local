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
        let rect=NSRect(x:0,y:0,width:1040,height:850)
        for (filename,dark,data) in [("Research-Light.png",false,fixture),("Research-Dark.png",true,fixture),("Research-Unknown.png",true,empty)] {
            let window=NSWindow(contentRect:rect,styleMask:[.borderless],backing:.buffered,defer:false)
            window.appearance=NSAppearance(named:dark ? .darkAqua:.aqua)
            let view=VStack(alignment:.leading,spacing:14) {
                Text("LifeLog · 活动与研究").font(.largeTitle.bold())
                Text("候选版本 "+(Bundle.main.object(forInfoDictionaryKey:"CFBundleShortVersionString") as? String ?? "未知")+" · 合成记录，不是个人资料。")
                    .font(.callout).foregroundStyle(.secondary)
                ResearchMetricPanel(value:data,prior:filename=="Research-Dark.png" ? paired.prior:nil,fixture:true,
                                    comparison:filename=="Research-Dark.png" ? paired.comparison:nil)
                Spacer(minLength:0)
            }.padding(26).frame(width:rect.width,height:rect.height,alignment:.topLeading)
             .background(Color(white:dark ? 0.10:0.98))
             .environment(\.colorScheme,dark ? .dark:.light)
            let host=NSHostingView(rootView:view)
            host.frame=rect
            window.contentView=host
            RunLoop.main.run(until:Date().addingTimeInterval(0.4))
            host.layoutSubtreeIfNeeded()
            guard let rep=host.bitmapImageRepForCachingDisplay(in:host.bounds) else{throw Failure(message:"原生图表未渲染")}
            host.cacheDisplay(in:host.bounds,to:rep)
            guard let png=rep.representation(using:NSBitmapImageRep.FileType.png,properties:[:]),png.count>8000 else{
                throw Failure(message:"原生 PNG 缺失或空白")
            }
            try png.write(to:dest.appendingPathComponent(filename),options:Data.WritingOptions.atomic)
            window.contentView=nil
        }
        print("PASS · SwiftUI 合成截图、日期下钻、原件回查与未覆盖状态")
    }
}
