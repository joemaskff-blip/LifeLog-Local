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

private struct ModelUnderstanding:Decodable {
    struct Evidence:Decodable {
        let quote:String
        let attribution:String?
        let cues:[String]?
    }
    let status:String
    let model_version:String?
    let next_offset:Int?
    let evidence:[Evidence]?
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
    @State private var pageOffset=0
    @State private var model:ModelUnderstanding?
    @State private var modelNotice=""
    private static let inferenceQueue=DispatchQueue(label:"LifeLog.Understanding",qos:.utility)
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
            if let current,!bodyText.isEmpty {
                HStack {
                    Button("用已安装模型理解这一页"){infer(current,offset:pageOffset)}.disabled(busy)
                    Button("读取已核验片段"){readUnderstanding(current,offset:pageOffset)}.disabled(busy)
                }
                Text("模型只选取可回到原文的片段，不改写原件；不会下载模型或上传资料。").font(.caption).foregroundStyle(.secondary)
            }
            if !modelNotice.isEmpty {Text(modelNotice).font(.caption).foregroundStyle(.secondary)}
            if let model {
                ForEach(Array((model.evidence ?? []).enumerated()),id:\.offset){item in
                    VStack(alignment:.leading,spacing:4){
                        Text(verbatim:attribution(item.element.attribution)).font(.caption.weight(.semibold))
                        let cueLabels=(item.element.cues ?? []).compactMap{cue($0)}
                        if !cueLabels.isEmpty {
                            Text(verbatim:cueLabels.joined(separator:" · ")).font(.caption2).foregroundStyle(.secondary)
                        }
                        Text(verbatim:item.element.quote).textSelection(.enabled)
                    }.padding(8).frame(maxWidth:.infinity,alignment:.leading).background(.quaternary,in:RoundedRectangle(cornerRadius:8))
                }
                if let offset=model.next_offset,let current {
                    Button("理解下一段"){infer(current,offset:offset)}.disabled(busy)
                }
            }
        }
        .researchPrivacy(stamp){reset();error="来源可见性已变，请重新读取。"}
        .onDisappear{reset()}
    }
    private func reset(){
        ticket=UUID();items=[];stamp=nil;busy=false;bodyText="";nextOffset=nil;current=nil;error="";model=nil;modelNotice="";pageOffset=0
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
            model=nil;modelNotice=""
            bodyText=r.extraction.text;nextOffset=r.extraction.next_offset;current=ident;pageOffset=r.extraction.offset
            if bodyText.isEmpty {error="这一段没有可读的文字提取。"}
        }
    }
    private func cue(_ value:String)->String? {
        ["event":"事件","opinion":"观点表达","plan":"计划线索","question":"疑问",
         "emotion_self_report":"情绪自述","reason":"理由","condition":"条件","negation":"否定",
         "exception":"例外","uncertain":"不确定","change_cue":"变化线索","status_text":"状态文字","action_text":"操作或要求","time_text":"时间安排线索","measure_text":"数量或金额","id_text":"编号或版本","reported_text":"转述线索","question_text":"疑问措辞","negative_text":"否定或撤销"][value]
    }
    private func attribution(_ value:String?)->String {
        switch value {
        case "source_document_not_user":return "外部资料原文，不代表我的观点"
        case "speaker_unknown":return "录音转写，说话人未核验"
        case "visible_text_author_unknown":return "截图底稿，作者未核验"
        case "first_person_in_saved_note_unverified":return "随记第一人称，原文保留"
        case "reviewer_text_not_verified_claim":return "已保存的更正，自述或事实仍待核对"
        default:return "原始片段，归属未确认"
        }
    }
    private func modelStatus(_ code:String)->String {
        switch code {
        case "ready":return "已核对原文中的片段。摘录不等同于事实核验。"
        case "partial":return "已保存可回查片段。有些候选段未能确认，完整原文仍可阅读。"
        case "model_unavailable":return "未检测到兼容的本地模型。仍可阅读完整原文。"
        case "not_processed":return "这段尚未有与当前来源一致的理解记录。"
        case "model_rejected","no_supported_spans","source_window_too_long":return "没有得到足够可靠的完整证据片段，保留原文。"
        case "source_changed":return "来源已有变化，已丢弃旧结果。请重新读取。"
        default:return "这段暂未完成模型理解，仍可阅读原文。"
        }
    }
    private func readUnderstanding(_ ref:String,offset:Int){
        model=nil
        request(["mode":"understand_model_read","ref":ref,"offset":offset]){(reply:ModelUnderstanding) in
            model=reply;modelNotice=modelStatus(reply.status)
        }
    }
    private func infer(_ ref:String,offset:Int){
        guard !busy,!Archive.shared.busy,MemoryStore.active==0,let stamp,ResearchPrivacy.matches(stamp) else {
            modelNotice="先等本机处理结束，再运行这段模型。";return
        }
        let payload:[String:Any]=["mode":"understand_model","ref":ref,"offset":offset,"confirmed":true]
        guard let input=try? JSONSerialization.data(withJSONObject:payload) else{return}
        let q=UUID(),identity=Worker.vaultID
        ticket=q;busy=true;model=nil;modelNotice="正在本机核对候选片段…";MemoryStore.active+=1
        Self.inferenceQueue.async {
            let result=try? JSONDecoder().decode(ModelUnderstanding.self,from:Worker.call("statistics",input:input))
            DispatchQueue.main.async {
                MemoryStore.active-=1
                guard ticket==q else{return}
                guard Worker.vaultID==identity,ResearchPrivacy.matches(stamp) else{reset();return}
                busy=false
                if let result,["ready","partial"].contains(result.status) {readUnderstanding(ref,offset:offset)}
                else {model=result;modelNotice=modelStatus(result?.status ?? "unavailable")}
            }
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
