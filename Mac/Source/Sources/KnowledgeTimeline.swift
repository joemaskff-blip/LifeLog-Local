import SwiftUI

struct KnowledgeTimelineResult:Decodable {
    struct Item:Decodable,Identifiable {
        let ref:String,observed_ms:Int64,revision:Int,memory_types:[String]
        let topics:[Topic]
        var id:String{ref}
        struct Topic:Decodable {let label:String}
    }
    let items:[Item]
    let coverage:String
}

struct KnowledgeTimelineCards:View {
    let items:[KnowledgeTimelineResult.Item]
    var open:(String)->Void={_ in}
    private func type(_ raw:String)->String {
        ["event_memory":"事件线索","opinion_memory":"观点线索","plans_decisions":"计划与决定",
         "unverified_inference":"待核线索","personal_knowledge_candidate":"知识候选"][raw] ?? "未归类"
    }
    var body:some View {
        VStack(alignment:.leading,spacing:9) {
            Text("长期证据时间线").font(.headline)
            Text("只展示当前可见的索引候选。时间先后不代表观点冲突或改变原因。").font(.caption).foregroundStyle(.secondary)
            ForEach(items){row in
                Button{open(row.ref)}label:{
                    HStack {
                        Text(verbatim:dayKey(Date(timeIntervalSince1970:Double(row.observed_ms)/1000)))
                        Text(verbatim:row.topics.map(\.label).prefix(3).joined(separator:" · "))
                        Spacer()
                        Text(verbatim:row.memory_types.map(type).joined(separator:" · ")).foregroundStyle(.secondary)
                        Image(systemName:"chevron.right").font(.caption2)
                    }.padding(8).contentShape(Rectangle())
                }.buttonStyle(.plain).background(.quaternary,in:RoundedRectangle(cornerRadius:8))
            }
        }.frame(maxWidth:.infinity,alignment:.leading)
    }
}

struct KnowledgeExtraction:Decodable {
    struct TextLayer:Decodable { let text:String;let next_offset:Int?;let offset:Int;let channel:String }
    let extraction:TextLayer
}
struct KnowledgeExtractionCard:View {
    let text:String
    let hasMore:Bool
    var body:some View {
        VStack(alignment:.leading,spacing:6){
            Label("有来源的文字提取",systemImage:"doc.text").font(.headline)
            Text("逐页保留来源文字。识别、转抄或引用不代表已经核实的个人观点。").font(.caption).foregroundStyle(.secondary)
            Text(verbatim:text).textSelection(.enabled)
            if hasMore {Text("原文还有后续页。").font(.caption).foregroundStyle(.secondary)}
        }.padding(10).frame(maxWidth:.infinity,alignment:.leading).background(.quaternary,in:RoundedRectangle(cornerRadius:10))
    }
}

@MainActor struct KnowledgeTimelinePanel:View {
    @State private var items:[KnowledgeTimelineResult.Item]=[]
    @State private var stamp:String?
    @State private var ticket=UUID()
    @State private var busy=false
    @State private var error=""
    @State private var bodyText=""
    @State private var nextOffset:Int?
    @State private var current:String?
    var body:some View {
        VStack(alignment:.leading,spacing:8) {
            HStack {
                Button("读取证据时间线"){load()}.disabled(busy)
                if busy {ProgressView().controlSize(.small)}
            }
            if !error.isEmpty {Text(error).foregroundStyle(.secondary).font(.caption)}
            if !items.isEmpty {KnowledgeTimelineCards(items:items){read($0,from:0)}}
            if !bodyText.isEmpty {KnowledgeExtractionCard(text:bodyText,hasMore:nextOffset != nil)}
            if let nextOffset,let current {Button("显示下一页原文"){read(current,from:nextOffset)}.disabled(busy)}
        }
        .researchPrivacy(stamp){reset();error="来源可见性已变，请重新读取。"}
        .onDisappear{reset()}
    }
    private func reset(){
        ticket=UUID();items=[];stamp=nil;busy=false;bodyText="";nextOffset=nil;current=nil;error=""
    }
    private func load(){
        reset()
        request(["mode":"knowledge_timeline","limit":12]){(r:KnowledgeTimelineResult) in
            items=r.items
            if r.items.isEmpty {error="还没有可见的派生条目。空闲整理后再查看。"}
        }
    }
    private func read(_ ident:String,from:Int){
        request(["mode":"understand_source","ref":ident,"offset":from,"limit":4000]){(r:KnowledgeExtraction) in
            bodyText=r.extraction.text;nextOffset=r.extraction.next_offset;current=ident
            if bodyText.isEmpty {error="这一段没有可读的文字提取。"}
        }
    }
    private func request<T:Decodable>(_ values:[String:Any],_ completion:@escaping(T)->Void){
        guard let input=try? JSONSerialization.data(withJSONObject:values) else{return}
        let q=UUID(),expected=stamp,identity=Worker.vaultID
        ticket=q;busy=true;error=""
        Worker.queue.async {
            do{
                let raw=try Worker.call("statistics",input:input)
                let data=try JSONDecoder().decode(T.self,from:raw)
                let seal=try ResearchPrivacy.stamp(raw)
                DispatchQueue.main.async {
                    guard ticket==q else{return}
                    guard Worker.vaultID==identity,(expected==nil || expected==seal),ResearchPrivacy.matches(seal) else{
                        reset();error="来源可见性已变，请重新读取。";return
                    }
                    stamp=seal;busy=false;completion(data)
                }
            } catch {
                DispatchQueue.main.async {
                    guard ticket==q else{return}
                    if let expected,!ResearchPrivacy.matches(expected){reset()}
                    busy=false;self.error="暂时没有可读的索引或原文。"
                }
            }
        }
    }
}
