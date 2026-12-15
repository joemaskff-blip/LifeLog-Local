import SwiftUI
import Foundation
import Combine
struct Evidence:Codable {
 struct Proof:Codable {let status:String;let total:Int?}
 let title,text,label:String
 let refs:[String]
 var proof:Proof?=nil
}
struct Turn:Codable {
 let question,answer:String
 let sources:[Evidence]
 let status:String?
 let turn_id:Int?
 let can_revalidate:Bool?
 let freshness_reason:String?
 let answered_ms:Int64?
 let answer_basis:String?
}
struct AtlasData:Decodable {
 let blocks:[Evidence],options:[String],key:String,count:Int,turns:[Turn],model:Bool,free:Int
 let _privacy:String?
 let _content:Int64?
 let chat_titles:[String:String]?
}
private final class AtlasRequestGate: @unchecked Sendable {
 private let lock=NSLock()
 private var stopped=false
 func cancel(){lock.lock();defer{lock.unlock()};stopped=true}
 func mayStart()->Bool{lock.lock();defer{lock.unlock()};return !stopped}
}
@MainActor final class AtlasStore:ObservableObject {
 @Published var data:AtlasData?
 @Published var busy=false; @Published var error=""
 @Published var text=""
 @Published private(set) var activity=""
 private var revision=0
 private var gate:AtlasRequestGate?
 func stopWaiting(){
    gate?.cancel();gate=nil;revision+=1;busy=false;activity=""
    error="已停止等待；已开始的本机查询可能仍会保存到对话历史。"
 }
 func invalidate(){
    gate?.cancel();gate=nil;revision+=1;data=nil;busy=false;activity="";text="";error="来源可见性变了，请重新打开或查询。"
 }
 func load(_ reserve:Int,_ mode:String,_ key:String="",_ state:String="",_ q:String="",turn:Int?=nil){
    guard !busy else{return}
    guard !Archive.shared.busy else{error="后台正在整理，完成后请重试";return}
    if mode=="review" {NotificationCenter.default.post(name:.lifeLogResearchVisibilityChanging,object:nil)}
    let identity=Worker.vaultID
    revision+=1
    let ticket=revision,verify=["ask","chat","archive","new","revalidate"].contains(mode)
    busy=true;MemoryStore.active+=1;error=""
    activity=(mode=="revalidate" ? "重新核对原查询…" : mode=="ask" ? "正在本机核对记录与统计…" : "正在读取本机记录…")
    var options=["atlas":"1","mode":mode,"key":key,"state":state,"q":q]
    if let turn{options["turn_id"]=String(turn)}
    let payload=options, request=AtlasRequestGate()
    gate=request
    MemoryStore.queue.async {
      guard request.mayStart() else {
        DispatchQueue.main.async {MemoryStore.active-=1}
        return
      }
      do {
        let result=try JSONDecoder().decode(AtlasData.self,from:Worker.call("memory",["--reserve-mib",String(reserve)],input:JSONEncoder().encode(payload)))
        DispatchQueue.main.async {
          MemoryStore.active-=1
          guard self.revision==ticket else{return}
          guard Worker.vaultID==identity,(try? Worker.checkStore()) != nil else{self.invalidate();return}
          if verify {
              guard let stamp=result._privacy,ResearchPrivacy.matches(stamp) else{self.invalidate();return}
          }
          self.data=result;self.busy=false;self.activity=""
          if mode=="ask" {self.text=""}
        }
      } catch {
        DispatchQueue.main.async {
            MemoryStore.active-=1
            guard self.revision==ticket else{return}
            self.error=error.localizedDescription;self.busy=false;self.activity=""
        }
      }
    }
 }
}
struct References:View {
 let ids:[String]
 @ObservedObject var original:MemoryStore
 @AtlasState private var limit=8
 var body:some View {
   if ids.count==1,let id=ids.first {
     Button("查看原文"){original.load(256,id:id)}.buttonStyle(.link)
   } else if !ids.isEmpty {
     DisclosureGroup("查看 \(ids.count) 条依据"){
       LazyVGrid(columns:[GridItem(.adaptive(minimum:84))],alignment:.leading){
          ForEach(0..<min(limit,ids.count),id:\.self){i in
             Button("来源 \(i+1)"){original.load(256,id:ids[i])}.buttonStyle(.link)
          }
       }
       if limit<ids.count {Button("显示更多"){limit+=24}}
     }
   }
 }
}
struct Knowledge:View {
 @ObservedObject var log:Journal
 @StateObject var store=AtlasStore()
 @StateObject private var original=MemoryStore()
 @ObservedObject private var archive=Archive.shared
 @AtlasState private var mode="topics"; @AtlasState private var filter=""; @AtlasState private var edit=""; @AtlasState private var draft=""
 @AtlasState private var limit=30
 @AtlasState private var managing=false
 @AtlasState private var pathDate=Date()
 private func refresh(){store.load(log.reserve,mode,mode=="paths" ? dayKey(pathDate):"",managing ? "管理":"")}
 private var tools:some View {
   VStack(alignment:.leading,spacing:12){
     HStack {
       Text("长期记忆").font(.title3.bold())
       Spacer()
       if store.busy || original.busy {ProgressView().controlSize(.small)}
       Button("刷新"){refresh();if mode != "paths" {original.load(log.reserve,mode:"status")}}
     }
     if mode != "paths",let d=store.data {
       Text("\(d.count) 条有效记忆   ·   可用 \(d.free) MiB   ·   Qwen "+(d.model ? "已就绪":"待安装")).foregroundStyle(.secondary)
     }
     if let r=original.result {
       ProgressView(value:Double(r.ready),total:Double(max(1,r.total)))
       Text("BGE 中文索引  \(r.ready) / \(r.total) 段   "+r.warning)
     }
     HStack {
       Toggle("空闲时更新",isOn:$original.automatic).toggleStyle(.switch)
       Spacer()
       Button("继续索引"){original.load(log.reserve,mode:"update")}
       Button("重建向量"){original.load(log.reserve,mode:"rebuild")}
     }
     Toggle("本机自动整理",isOn:$archive.enabled).toggleStyle(.switch)
     ResourceLine()
     Text(archive.busy ? "正在整理":archive.enabled ? archive.status:"已暂停自动整理")
     if archive.failures>0 {Button("重试识别"){archive.step(log,retry:true)}}
   }.font(.callout).padding(18).glass(18,raised:true)
 }
 @ViewBuilder private func card(_ b:Evidence)->some View {
   VStack(alignment:.leading,spacing:9){
     HStack {Text(verbatim:b.title).font(.headline);Spacer();Text(b.label).foregroundStyle(.secondary).font(.caption)}
     Text(verbatim:b.text).textSelection(.enabled).lineSpacing(3)
     HStack(alignment:.top) {
       References(ids:b.refs,original:original)
       if mode=="cards",let id=b.refs.first {
         Spacer()
         Menu("管理"){
           Button("纠正"){edit=id;draft=b.text}
           ForEach(["隐藏","排除","恢复"],id:\.self){action in
             Button(action){store.load(log.reserve,"review",id,action=="恢复" ? "":action)}
           }
         }.fixedSize()
       }
     }
     if mode=="cards",edit==b.refs.first {
       TextField("只修改派生记忆",text:$draft,axis:.vertical).lineLimit(1...5)
       HStack {
         Button("取消"){edit=""}
         Button("保存纠正"){store.load(log.reserve,"review",edit,"纠正",draft);edit=""}.disabled(draft.trimmingCharacters(in:.whitespacesAndNewlines).isEmpty)
       }
     }
   }.padding(16).glass(15)
 }
 var body:some View {
   VStack(alignment:.leading,spacing:14){
     DisclosureGroup("索引与后台任务"){tools}
     Picker("视图",selection:$mode){
       Text("主题关联").tag("topics");Text("记忆管理").tag("cards");Text("每日 · 周报 · 月报").tag("period");Text("信息路径").tag("paths")
     }.pickerStyle(.segmented).labelsHidden().onChange(of:mode){_,_ in limit=30;filter="";edit="";store.data=nil;refresh()}
     if mode=="cards" {Text("隐藏和排除会同时停止后续检索与洞察。恢复后使用原始内容。若来源可见性变化，旧对话中的内容与证据会隐藏。").font(.caption).foregroundStyle(.secondary);Toggle("显示已隐藏和已排除的记忆",isOn:$managing).onChange(of:managing){_,_ in refresh()}}
     if mode=="paths" {
       DatePicker("信息路径（北京时间）",selection:$pathDate,displayedComponents:.date)
         .environment(\.timeZone,china)
         .onChange(of:pathDate){_,_ in store.data=nil;refresh()}
       Text("回查当天及前一天的证据，关联不等于因果。").font(.caption).foregroundStyle(.secondary)
     }
     if mode=="period",let d=store.data,!d.options.isEmpty {
       Picker("档案",selection:Binding(get:{d.key},set:{store.load(log.reserve,mode,$0)})){
         ForEach(d.options,id:\.self){Text($0)}
       }
       Text("周一开始 · 与上一自然周期比较 · 前台时长不代表专注时长").font(.caption).foregroundStyle(.secondary)
     } else {TextField("筛选主题或摘录",text:$filter).textFieldStyle(.roundedBorder)}
     if store.busy {ProgressView("正在读取本机资料…")}
     if !store.error.isEmpty || !original.error.isEmpty {Text(store.error+original.error).foregroundColor(.orange);Button("重试"){refresh()}}
     if let d=store.data {
       let items=d.blocks.filter{filter.isEmpty || ($0.title+$0.text).localizedCaseInsensitiveContains(filter)}
       Text(mode=="paths" ? "\(d.count) 条可回查关联":"\(d.count) 条记忆  ·  \(items.count) 项   自动归类仅供参考").font(.callout).foregroundStyle(.secondary)
       LazyVStack(spacing:12){
         ForEach(0..<min(items.count,limit),id:\.self){i in card(items[i])}
         if items.count>limit {Button("显示更多"){limit+=30}}
       }
     }
   }.disabled(store.busy || original.busy).sheet(item:$original.selected){OriginalView(row:$0)}
    .onAppear{if store.data==nil {refresh();original.load(log.reserve,mode:"status")}}
 }
}
typealias AtlasState<Value> = SwiftUI.State<Value>
