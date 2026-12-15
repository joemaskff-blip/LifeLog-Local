import SwiftUI

struct ChatProofSelection:Identifiable {
    let chat:String,turn:Int,claim:Int,privacy:String
    let id=UUID()
}
private struct ChatProofPage:Decodable {
    struct Row:Decodable {
        let id:String
        let role:String?
        let start_ms,end_ms:Int64?
        let device:String?
    }
    let status:String
    let refs:[Row]
    let has_more:Bool?
    let offset,total:Int?
    let _privacy:String?
}

@MainActor struct ChatProofSheet:View {
    let pick:ChatProofSelection
    @Environment(\.dismiss) private var dismiss
    @State private var refs:[ChatProofPage.Row]=[]
    @State private var page=0
    @State private var more=false
    @State private var total:Int?
    @State private var notice=""
    @State private var busy=false
    @State private var ticket=UUID()
    @State private var selected:MemoryRow?
    var body:some View {
        VStack(alignment:.leading,spacing:11){
            HStack {
                Text("统计依据").font(.title2.bold())
                Spacer()
                Button("关闭"){dismiss()}.keyboardShortcut(.cancelAction)
            }
            if let total {Text("已显示 \(refs.count) / \(total) 条").font(.caption).foregroundStyle(.secondary)}
            if !notice.isEmpty {Text(notice).foregroundStyle(.orange).font(.caption)}
            ScrollView {
                LazyVStack(alignment:.leading,spacing:7){
                    ForEach(Array(refs.enumerated()),id:\.offset){item in
                        let row=item.element
                        HStack {
                            Text(rowLabel(row)).font(.callout)
                            Spacer()
                            Button("回查原文"){open(row.id)}.buttonStyle(.link)
                        }
                    }
                }
            }
            if busy {ProgressView().controlSize(.small)}
            if more {Button("下一页依据"){load(page)}.disabled(busy)}
        }.padding(21).frame(width:540,height:460)
         .onAppear{load(0)}.onDisappear{ticket=UUID()}
         .researchPrivacy(pick.privacy){clear("来源已变，请重新核验原问题。")}
         .sheet(item:$selected){OriginalView(row:$0)}
    }
    private func rowLabel(_ row:ChatProofPage.Row)->String {
        var fields=[String]()
        if let millis=row.start_ms {
            let format=DateFormatter()
            format.timeZone=china;format.dateFormat="MM-dd HH:mm:ss"
            fields.append(format.string(from:Date(timeIntervalSince1970:Double(millis)/1000)))
        }
        if let device=row.device,!device.isEmpty{fields.append(device)}
        return fields.isEmpty ? "原始依据 "+String(row.id.prefix(8)):fields.joined(separator:" · ")
    }
    private func clear(_ message:String){
        ticket=UUID();refs=[];page=0;more=false;total=nil;busy=false;selected=nil;notice=message
    }
    private func load(_ offset:Int){
        guard !busy,ResearchPrivacy.matches(pick.privacy) else{clear("来源已变，请重新核验。");return}
        let stamp=UUID(),identity=Worker.vaultID
        ticket=stamp;busy=true
        let request:[String:Any]=["atlas":"1","mode":"chat_proof","key":pick.chat,"turn":pick.turn,
                                  "claim":pick.claim,"offset":offset,"limit":40]
        Worker.queue.async {
            do {
                let raw=try Worker.call("memory",input:JSONSerialization.data(withJSONObject:request))
                let result=try JSONDecoder().decode(ChatProofPage.self,from:raw)
                DispatchQueue.main.async {
                    guard ticket==stamp else{return}
                    guard Worker.vaultID==identity,result._privacy==pick.privacy,
                          ResearchPrivacy.matches(pick.privacy) else{clear("来源已变，请重新核验。");return}
                    guard result.status=="available" || result.status=="limited" else{
                        clear("旧结果已过期，请重新核验原问题。");return
                    }
                    if offset==0 {refs=result.refs}else{refs+=result.refs}
                    page=(result.offset ?? offset)+result.refs.count
                    more=result.has_more==true && !result.refs.isEmpty
                    total=result.total;busy=false
                    notice=result.status=="limited" ? "证据已达核对边界，不将它标为完整。":""
                }
            } catch {DispatchQueue.main.async{if ticket==stamp {clear("统计依据暂不可用，请重新核验。")}}}
        }
    }
    private func open(_ id:String){
        let stamp=ticket,identity=Worker.vaultID
        Worker.queue.async {
            do{
                let input=try JSONSerialization.data(withJSONObject:["mode":"source","ref":id])
                let raw=try Worker.call("statistics",input:input)
                let revision=try ResearchPrivacy.stamp(raw)
                let item=try JSONDecoder().decode(MemoryRow.self,from:raw)
                DispatchQueue.main.async {
                    guard ticket==stamp else{return}
                    guard Worker.vaultID==identity,revision==pick.privacy,
                          ResearchPrivacy.matches(pick.privacy) else{clear("来源已变，请重新核验。");return}
                    selected=item
                }
            } catch {DispatchQueue.main.async{if ticket==stamp{notice="该原文暂不可用。"}}}
        }
    }
}
