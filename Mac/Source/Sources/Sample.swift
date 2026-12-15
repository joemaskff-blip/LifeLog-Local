import AppKit
import SwiftUI

extension Worker {
 @MainActor static func samples() throws {
   let fm=FileManager.default
   let root=fm.temporaryDirectory.appendingPathComponent("LLDemo-"+UUID().uuidString)
   try fm.createDirectory(at:root,withIntermediateDirectories:true)
   testBase=root.appendingPathComponent("Sample")
   defer {testBase=nil;try? fm.removeItem(at:root)}
   let dest=URL(fileURLWithPath:fm.currentDirectoryPath).appendingPathComponent("Screens")
   try fm.createDirectory(at:dest,withIntermediateDirectories:true)
   let now=Int(Date().timeIntervalSince1970*1000)
   try save([Event("note","随记","我想周五完成星河项目的语义搜索测试。",time:now-3600000),
             Event("article","docs.example.org","星河项目支持离线检索与多来源归档。",time:now-90000000),
             Event("note","随记","我觉得离线检索应该保留每条原始引用。",time:now-360000),
             Event("note","随记","和小林讨论周末的摄影计划，记得提前确认天气。",time:now-800000),
             Event("open","Xcode",time:now-3800000),Event("close","Xcode",time:now-500000)])
   let request=["atlas":"1","mode":"ask","q":"星河项目"]
   let data=try JSONDecoder().decode(AtlasData.self,from:call("memory",input:JSONEncoder().encode(request)))
   guard let id=data.turns.last?.sources.first?.refs.first else{throw Failure(message:"引用为空")}
   _=try JSONDecoder().decode(MemoryRow.self,from:call("memory",["--item",id]))
   print("PASS · 对话、来源与本机资料通信")
   let app=NSApplication.shared
   app.setActivationPolicy(.prohibited)
   let log=Journal()
   let rect=NSRect(x:0,y:0,width:1100,height:800)
   for (page,name,dark) in [(SectionID.assistant,"Assistant",false),(.knowledge,"Knowledge",true)] {
     let window=NSWindow(contentRect:rect,styleMask:[.borderless],backing:.buffered,defer:false)
     window.appearance=NSAppearance(named:dark ? .darkAqua:.aqua)
     let host=NSHostingView(rootView:Dashboard(log:log,initial:page).environment(\.colorScheme,dark ? .dark:.light))
     host.frame=rect;window.contentView=host
     RunLoop.main.run(until:Date().addingTimeInterval(1.5))
     host.layoutSubtreeIfNeeded()
     guard let rep=host.bitmapImageRepForCachingDisplay(in:host.bounds) else {throw Failure(message:"无法渲染")}
     host.cacheDisplay(in:host.bounds,to:rep)
     try rep.representation(using:.png,properties:[:])!.write(to:dest.appendingPathComponent(name+".png"))
     window.contentView=nil
   }
 }
}
