import SwiftUI
import AppKit
import Combine

struct Related:Decodable,Identifiable {let id,title:String}
struct MemoryRow:Decodable,Identifiable {
 let id:String,when:String,label:String,device:String,title:String,text:String,reason:String,source:String,path:String,warning:String
 let nearby,copies:[Related]?,url:String?
 var heading:String {[device,label,title].filter{!$0.isEmpty}.joined(separator:"  ·  ")}
}
struct Matches:Decodable {
 let ready:Int,total:Int,blank:Int,count:Int,filters:String,term:String,warning:String,rows:[MemoryRow]
}
private struct Request:Encodable {
 let q:String,source:String,mode:String,offset:Int
}
@MainActor final class MemoryStore:ObservableObject {
 static var active=0
 static let queue=DispatchQueue(label:"LifeLog.Memory",qos:.utility)
 @Published var query=""; @Published var source="全部"; @Published var error=""
 @Published var busy=false
 @Published var result:Matches?
 @Published var selected:MemoryRow?
 @Published var offset=0
 @Published var automatic = !UserDefaults.standard.bool(forKey:"memoryOff"){
    didSet{UserDefaults.standard.set(!automatic,forKey:"memoryOff");if !automatic {Archive.shared.suspend()}}
 }
 func load(_ reserve:Int,id:String?=nil,skip:Int=0,mode:String="search"){
   guard !busy else{return}
   guard !Archive.shared.busy || id != nil else {error="本机正在整理，请稍后重试";return}
   busy=true;Self.active+=1;error=""
   let request=Request(q:String(query.prefix(240)),source:source,mode:mode,offset:skip)
   Self.queue.async {
     do {
       let args=["--reserve-mib",String(reserve)]+(id.map{["--item",$0]} ?? [])
       let data=try Worker.call("memory",args,input:id == nil ? try JSONEncoder().encode(request):Data())
       let row=id != nil ? try JSONDecoder().decode(MemoryRow.self,from:data):nil
       let list=id == nil ? try JSONDecoder().decode(Matches.self,from:data):nil
       DispatchQueue.main.async {
         self.selected=row
         if let list {self.result=list;self.offset=skip}
         self.busy=false;Self.active-=1
       }
     } catch {
       DispatchQueue.main.async {
         self.error=error.localizedDescription
         self.busy=false;Self.active-=1
       }
     }
   }
 }
}
struct OriginalView:View {
 @AtlasState var row:MemoryRow
 @StateObject private var context=MemoryStore()
 @Environment(\.dismiss) private var dismiss
 var body:some View {
   VStack(alignment:.leading,spacing:14) {
     HStack {
       Text("原始记录").font(.title2.bold())
       Spacer()
       Button("完成"){dismiss()}.keyboardShortcut(.cancelAction)
     }
     Text(verbatim:row.heading).font(.headline)
     Text(row.when+"  ·  北京时间").foregroundStyle(.secondary)
     Divider()
     ScrollView {
       Text(verbatim:row.text).textSelection(.enabled).frame(maxWidth:.infinity,alignment:.leading)
     }
     if let address=row.url,let url=URL(string:address),Article.link(url)==address {Link(address,destination:url)}
     if let near=row.nearby,!near.isEmpty {
       Menu("前后 15 分钟的记录"){ForEach(near){n in Button(n.title){context.load(256,id:n.id)}}}
        .disabled(context.busy).onChange(of:context.selected?.id){_,_ in if let new=context.selected {row=new}}
     }
     if !context.error.isEmpty {Text(context.error).foregroundColor(.orange)}
     if row.label=="Dia 网站" {Text("仅显示采集时保存的网站信息，不推测网页地址。").foregroundStyle(.secondary)}
     if !row.warning.isEmpty {Text(row.warning).foregroundColor(.orange)}
     if !row.path.isEmpty {
       Button("在访达中显示已校验的原件"){
         NSWorkspace.shared.activateFileViewerSelecting([URL(fileURLWithPath:row.path)])
       }
     }
     Divider()
     Text(verbatim:"来源  "+row.source+"\n记录编号  "+row.id).font(.caption).foregroundStyle(.secondary).textSelection(.enabled)
   }.padding(24).frame(width:570,height:470)
 }
}
struct MemoryView:View {
 @ObservedObject var log:Journal
 @StateObject private var store=MemoryStore()
 private var search:some View {
   VStack(alignment:.leading,spacing:14){
      HStack(spacing:12){
        Image(systemName:"magnifyingglass").foregroundStyle(.secondary)
        TextField("你还记得哪些细节？",text:$store.query).textFieldStyle(.plain).font(.title3)
          .onSubmit{store.load(log.reserve)}
        if !store.query.isEmpty {Button{store.query="";store.load(log.reserve)}label:{Image(systemName:"xmark.circle.fill")}.buttonStyle(.plain)}
        if store.busy {ProgressView().controlSize(.small)}
        Button("查找"){store.load(log.reserve)}.buttonStyle(.borderedProminent)
      }
      Picker("来源",selection:$store.source){
        ForEach(["全部","网页","截图","语音","随记"],id:\.self){Text($0)}
      }.labelsHidden().pickerStyle(.segmented).onChange(of:store.source){_,_ in store.load(log.reserve)}
      HStack {
        Text("试试").foregroundStyle(.secondary)
        ForEach(["昨天看过的网页","上周的截图","提到旅行的语音"],id:\.self){q in
          Button(q){store.query=q;if store.source=="全部"{store.load(log.reserve)}else{store.source="全部"}}.buttonStyle(.link)
        }
      }.font(.callout)
   }.padding(18).glass(18,raised:true).disabled(store.busy)
 }
 @ViewBuilder private func results(_ r:Matches)->some View {
    HStack{
      Text("本机索引  \(r.ready)/\(r.total) 段").foregroundStyle(.secondary)
      Spacer()
      Toggle("空闲时更新",isOn:$store.automatic).toggleStyle(.switch).controlSize(.small)
      Button("更新索引"){store.load(log.reserve,mode:"update")}.disabled(store.busy)
    }.font(.callout)
    if !r.warning.isEmpty {Text(r.warning).foregroundColor(.orange)}
    if r.ready<r.total {Text("尚未索引的片段仍支持原词查询。每次手动更新最多 48 段。").font(.caption)}
    if r.blank>0 {Text("有 \(r.blank) 条记录暂无可搜索文字，可按来源或时间回查。").font(.caption)}
    HStack{
      Text([r.filters,r.term].filter{!$0.isEmpty}.joined(separator:"  ·  ").isEmpty ? "最近记录":[r.filters,r.term].filter{!$0.isEmpty}.joined(separator:"  ·  ")).lineLimit(1).font(.headline)
      Spacer()
      Text("\(r.count) 条").foregroundStyle(.secondary)
    }
    if r.rows.isEmpty {Text("没有找到匹配记录。可以去掉时间或换个说法。").foregroundStyle(.secondary)}
    ForEach(r.rows){row in
      Button{store.load(log.reserve,id:row.id)}label:{
        VStack(alignment:.leading,spacing:7){
          HStack{
            Text(verbatim:row.heading).fontWeight(.medium).lineLimit(1)
            Spacer()
            Text(row.reason).font(.caption).foregroundStyle(Color.accentColor)
            Image(systemName:"chevron.right").foregroundStyle(.tertiary)
          }
          Text(verbatim:row.text).lineLimit(3).multilineTextAlignment(.leading).foregroundStyle(.secondary)
          Text(row.when).font(.caption).foregroundStyle(.secondary)
        }.frame(maxWidth:.infinity,alignment:.leading).padding(15).glass(14).contentShape(Rectangle())
      }.buttonStyle(.plain).disabled(store.busy).help("查看原始记录")
      if let copies=row.copies,!copies.isEmpty {
        Menu("另有 "+String(copies.count)+" 条相同内容"){ForEach(copies){i in Button(i.title){store.load(log.reserve,id:i.id)}}}
      }
    }
    if r.count>30 {
      HStack{
        Button("上一页"){store.load(log.reserve,skip:store.offset-30)}.disabled(store.offset==0)
        Text("第 \(store.offset/30+1) 页")
        Button("下一页"){store.load(log.reserve,skip:store.offset+30)}.disabled(store.offset+30>=r.count)
      }.disabled(store.busy)
    }
 }
 var body:some View {
   VStack(alignment:.leading,spacing:14){
     search
     if !store.error.isEmpty {Text(store.error).foregroundColor(.orange)}
     if let r=store.result {results(r)}
   }.sheet(item:$store.selected){OriginalView(row:$0)}
   .onAppear{if store.result==nil {store.load(log.reserve,mode:"recent")}}
 }
}
