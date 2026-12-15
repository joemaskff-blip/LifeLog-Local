import SwiftUI
import AppKit
struct AssistantPage:View {
 @ObservedObject var log:Journal
 @StateObject private var store=AtlasStore()
 @AtlasState private var original:MemoryRow?
 @AtlasState private var refError=""
 @AtlasState private var refTicket=UUID()
 @AtlasState private var archived=false
 @AtlasState private var proofSelection:ChatProofSelection?
 private var name:String {store.data?.key ?? ""}
 private var state:String {archived ? "归档":""}
 private func send(){
    let text=store.text.trimmingCharacters(in:.whitespacesAndNewlines)
    guard !text.isEmpty,!archived,!store.busy else{return}
    store.load(log.reserve,"ask",name,"",text)
 }
 private func open(_ id:String){
    guard let stamp=store.data?._privacy,ResearchPrivacy.matches(stamp) else{invalidate();return}
    let ticket=UUID(),identity=Worker.vaultID
    refTicket=ticket;refError=""
    Worker.queue.async {
      do{
        let input=try JSONSerialization.data(withJSONObject:["mode":"source","ref":id])
        let raw=try Worker.call("statistics",input:input)
        let sourceStamp=try ResearchPrivacy.stamp(raw)
        let row=try JSONDecoder().decode(MemoryRow.self,from:raw)
        DispatchQueue.main.async {
          guard refTicket==ticket else{return}
          guard Worker.vaultID==identity,sourceStamp==stamp,
                store.data?._privacy==stamp,ResearchPrivacy.matches(stamp) else{invalidate();return}
          original=row
        }
      } catch {
        DispatchQueue.main.async {
          guard refTicket==ticket else{return}
          refError="该来源暂不可回查。"
        }
      }
    }
 }
 private func invalidate(){
    refTicket=UUID();original=nil;proofSelection=nil;refError="";store.invalidate()
 }
 private func title(_ key:String)->String {
    if let title=store.data?.chat_titles?[key],!title.isEmpty{return title}
    let suffix=key.split(separator:" ").last.map(String.init) ?? ""
    return suffix.utf8.count==8 && suffix.utf8.allSatisfy({(48...57).contains($0)||(97...102).contains($0)})
        ? "对话 "+suffix.uppercased() : "本机对话"
 }
 private func showProof(_ turn:Int,_ claim:Int){
    guard !name.isEmpty,let stamp=store.data?._privacy,ResearchPrivacy.matches(stamp) else{invalidate();return}
    proofSelection=ChatProofSelection(chat:name,turn:turn,claim:claim,privacy:stamp)
 }
 private func recheck(_ turn:Turn){
    guard !archived,!store.busy,turn.can_revalidate==true,let ident=turn.turn_id else{return}
    store.load(log.reserve,"revalidate",name,"","",turn:ident)
 }
 private var history:some View {
   HStack {
     Menu {
       ForEach(store.data?.options ?? [],id:\.self){item in
         Button(title(item)){store.load(log.reserve,"chat",item,state)}
       }
       Divider()
       Button(archived ? "返回最近对话":"查看已归档"){archived.toggle();store.load(log.reserve,"chat","",state)}
       if !name.isEmpty {Button(archived ? "恢复此对话":"归档此对话"){store.load(log.reserve,"archive",name,state)}}
     } label:{Label(name.isEmpty ? (archived ? "已归档":"对话记录"):title(name),systemImage:"clock.arrow.circlepath").lineLimit(1)}
     .fixedSize(horizontal:false,vertical:true).frame(maxWidth:310)
     Spacer()
     Button {archived=false;store.text="";store.load(log.reserve,"new")}label:{Label("新对话",systemImage:"square.and.pencil")}
   }.disabled(store.busy)
 }
 private var empty:some View {
   VStack(spacing:18){
     Image(systemName:"sparkle.magnifyingglass").font(.system(size:38)).foregroundStyle(.teal)
     Text(archived ? "还没有归档的对话":"想回顾什么？").font(.system(size:26,weight:.semibold))
     if !archived {
       Text("可直接查询活动时长、回顾和记录证据。没有语言模型也能查实测数字。").foregroundStyle(.secondary)
       ForEach(["今天我做了什么？","我今天用了多久抖音？","昨天主要浏览了哪些网站？"],id:\.self){item in
          Button{store.text=item}label:{
            HStack{Text(item);Spacer();Image(systemName:"arrow.up.left").foregroundStyle(.secondary)}
              .padding(14).glass(16).contentShape(Rectangle())
          }.buttonStyle(.plain)
       }
     }
   }.frame(maxWidth:430).padding(.vertical,40)
 }
 var body:some View {
   VStack(spacing:12){
     history
     ScrollViewReader {proxy in
       ScrollView {
         VStack(alignment:.leading,spacing:16){
           let turns=store.data?.turns ?? []
           if turns.isEmpty {empty.frame(maxWidth:.infinity)}
           ForEach(turns.indices,id:\.self){i in ConversationTurnCard(t:turns[i],open:open,proof:showProof,revalidate:recheck)}
           if store.busy {
              HStack {
                ProgressView().controlSize(.small)
                Text(store.activity).foregroundStyle(.secondary)
                Button("停止等待"){store.stopWaiting()}.buttonStyle(.link)
              }.font(.callout)
           }
           Color.clear.frame(height:1).id("end")
         }.padding(.horizontal,4)
       }.onChange(of:store.data?.turns.count){_,_ in proxy.scrollTo("end",anchor:.bottom)}
        .onChange(of:store.busy){_,_ in proxy.scrollTo("end",anchor:.bottom)}
     }
     if !store.error.isEmpty || !refError.isEmpty {
       HStack {Text(store.error+refError).foregroundColor(.orange);Button("刷新"){store.load(log.reserve,"chat",name,state);refError=""}}
     }
     if !archived {
       HStack(alignment:.bottom,spacing:15){
         TextField("询问你的历史记录…",text:$store.text,axis:.vertical).lineLimit(1...5).textFieldStyle(.plain).font(.system(size:16)).padding(.vertical,7)
           .onSubmit{send()}.onChange(of:store.text){_,v in if v.count>240 {store.text=String(v.prefix(240))}}
         Button(action:send){Image(systemName:"arrow.up.circle.fill").font(.system(size:32)).foregroundStyle(.teal)}.buttonStyle(.plain).keyboardShortcut(.return,modifiers:.command).disabled(store.text.isEmpty)
       }.padding(14).glass(24,raised:true).disabled(store.busy)
     }
     Text("仅在本机处理  ·  对话随资料库加密保存  ·  ⌘ ↩ 发送").font(.caption).foregroundStyle(.secondary)
   }.frame(maxWidth:720).padding(.horizontal,28).frame(maxWidth:.infinity)
   .sheet(item:$original){OriginalView(row:$0)}
   .sheet(item:$proofSelection){pick in ChatProofSheet(pick:pick)}
   .researchPrivacy(store.data?._privacy){invalidate()}
   .onDisappear{refTicket=UUID();original=nil;proofSelection=nil}
   .task{
       if store.data==nil {store.load(log.reserve,"chat")}
       while !Task.isCancelled {
           do{try await Task.sleep(for:.seconds(7))}catch{break}
           if !store.busy,!name.isEmpty,let snapshot=store.data,let stamp=snapshot._privacy,
              let previous=snapshot._content,let live=ResearchPrivacy.liveContent(matching:stamp),live != previous {
               store.load(log.reserve,"chat",name,state)
           }
       }
   }
 }
}

struct ConversationTurnCard:View {
 let t:Turn
 var open:(String)->Void={_ in}
 var proof:(Int,Int)->Void={_,_ in}
 var revalidate:(Turn)->Void={_ in}
 var body:some View {
   VStack(alignment:.leading,spacing:13){
     HStack {Spacer(minLength:50);Text(verbatim:t.question).textSelection(.enabled).padding(.horizontal,17).padding(.vertical,11).background(.teal.opacity(0.13),in:RoundedRectangle(cornerRadius:20))}
     Label("LifeLog",systemImage:"sparkles").font(.headline).foregroundStyle(.teal)
     Text(verbatim:t.answer).font(.system(size:15)).lineSpacing(5).textSelection(.enabled).fixedSize(horizontal:false,vertical:true)
     if let elapsed=t.answered_ms,t.status != "stale" {
       let when=Date(timeIntervalSince1970:Double(elapsed)/1000)
       HStack {
         if let title=basisTitle {Text(title); Text("·")}
         Text(verbatim:"回答截至 "+String(ISO8601DateFormatter.beijingTime().string(from:when).prefix(16))
           .replacingOccurrences(of:"T",with:" ")+"（北京时间）")
       }.font(.caption2).foregroundStyle(.secondary)
     }
     if t.status=="needs_refresh" {
       Label("这是一份历史快照，已有新的相关资料或统计版本。",systemImage:"clock.arrow.circlepath")
         .font(.caption).foregroundStyle(.secondary)
     }
     if t.can_revalidate==true {
       Button("按原问题重新核验"){revalidate(t)}.buttonStyle(.link)
     }
     if !t.sources.isEmpty {
       DisclosureGroup("原始依据 · \(t.sources.count) 项") {
         VStack(alignment:.leading,spacing:10) {
           ForEach(t.sources.indices,id:\.self){i in
             let source=t.sources[i]
             VStack(alignment:.leading,spacing:7){
               if let id=source.refs.first {
                 Button{open(id)}label:{
                   HStack {
                     Text("[\(i+1)]").foregroundStyle(.teal).bold()
                     Text(verbatim:source.title).lineLimit(1)
                     Spacer();Image(systemName:"arrow.up.right")
                   }.contentShape(Rectangle())
                 }.buttonStyle(.plain)
               } else {
                 Text(verbatim:source.title).fontWeight(.medium)
               }
               Text(verbatim:source.label+" · "+source.text).lineLimit(2).foregroundStyle(.secondary)
               if let turn=t.turn_id,let metadata=source.proof {
                 if metadata.status=="complete",let total=metadata.total {
                   Button("分页查看全部 \(total) 条统计依据"){proof(turn,i)}.buttonStyle(.link)
                 } else {
                   Text("依据超出预算；这里只列可回查的样本。").font(.caption).foregroundStyle(.secondary)
                 }
               }
               if source.refs.count>1 {
                 DisclosureGroup("更多原始依据"){
                   ForEach(Array(source.refs.prefix(12).enumerated()),id:\.offset){row in
                     Button("原始来源 \(row.offset+1)"){open(row.element)}.buttonStyle(.link)
                   }
                 }
               }
             }.font(.callout).padding(12).glass(13)
           }
         }.padding(.top,8)
       }.font(.callout)
     }
   }.padding(.vertical,12)
 }
 private var basisTitle:String? {
   switch t.answer_basis {
   case "observed_statistics": return "本机统计"
   case "evidence_review": return "本机事实回顾"
   case "source_lookup": return "原始依据"
   case "source_quotes": return "本机检索"
   default: return nil
   }
 }

}
