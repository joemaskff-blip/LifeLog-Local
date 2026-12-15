import AppKit
import SwiftUI

struct LLReportRecord:Decodable,Identifiable {
    let report_id,period,first,last:String
    let revision:Int
    let legacy,latest:Bool
    var id:String{report_id}
}
private struct LLReportHistory:Decodable {let items:[LLReportRecord];let has_more:Bool}
private struct LLHistoryContent:Decodable {let status:String;let report:LLPeriodicReport?}
private struct LLReportProof:Decodable {
    struct Reference:Decodable,Identifiable {
        let day,id,role:String
    }
    let status:String
    let refs:[Reference]
    let has_more:Bool
}

@MainActor struct ReportHistoryView:View {
    @Environment(\.dismiss) private var dismiss
    @State private var records:[LLReportRecord]=[]
    @State private var more=false
    @State private var pageCursor=0
    @State private var current:LLReportRecord?
    @State private var markdown=""
    @State private var state=""
    @State private var rows:[LLReportProof.Reference]=[]
    @State private var moreProof=false
    @State private var error=""
    @State private var busy=false
    @State private var ticket=UUID()
    @State private var privacy:String?
    @State private var evidence:MemoryRow?
    @State private var askRetry=false

    var body:some View {
        VStack(alignment:.leading,spacing:12){
            HStack {
                Text("加密库内的报告历史").font(.title2.bold())
                Spacer()
                Button("重试失败报告…"){askRetry=true}.disabled(busy)
                Button("关闭"){dismiss()}.keyboardShortcut(.cancelAction)
            }
            Text("保留旧修订；若来源已改动、隐藏或无法重新校验，不显示该修订的原文。").font(.caption).foregroundStyle(.secondary)
            HSplitView {
                ScrollView {
                    VStack(alignment:.leading,spacing:7){
                        if records.isEmpty && !busy {Text("还没有可列出的报告").foregroundStyle(.secondary)}
                        ForEach(records){ r in
                            Button{read(r)} label: {
                                VStack(alignment:.leading,spacing:3){
                                    Text(verbatim:r.first+" 至 "+r.last).font(.callout.weight(.medium))
                                    Text(verbatim:r.period+" · 修订 "+String(r.revision)+(r.legacy ? " · 旧版本" : r.latest ? " · 最新":""))
                                        .foregroundStyle(.secondary).font(.caption)
                                }.frame(maxWidth:.infinity,alignment:.leading).padding(6)
                            }.buttonStyle(.plain).background(current?.id==r.id ? Color.accentColor.opacity(0.17):.clear,in:RoundedRectangle(cornerRadius:6))
                        }
                        if more {Button("载入更多"){list(from:pageCursor)}}
                    }.padding(6)
                }.frame(minWidth:225,idealWidth:245)
                ScrollView {
                    VStack(alignment:.leading,spacing:9){
                        if busy {ProgressView().controlSize(.small)}
                        if !error.isEmpty {Text(error).foregroundStyle(.orange)}
                        if let current {
                            switch state {
                            case "available":
                                Text("来源有可见性变更时，这份报告会隐藏，请重新打开核验。").font(.caption).foregroundStyle(.secondary)
                                Button("重新核验版本"){read(current)}.buttonStyle(.link)
                                Text(verbatim:markdown).textSelection(.enabled).frame(maxWidth:.infinity,alignment:.leading)
                                Divider()
                                Text("经核验的聚合依据").font(.headline)
                                if rows.isEmpty {Button("加载依据"){proof(current,from:0)}}
                                ForEach(Array(rows.enumerated()),id:\.offset){ item in
                                    let e=item.element
                                    HStack {
                                        Text(verbatim:e.day+" · "+e.role).font(.caption)
                                        Spacer()
                                        Button("回查原记录"){open(e.id)}.buttonStyle(.link)
                                    }
                                }
                                if moreProof {Button("下一批依据"){proof(current,from:rows.count)}}
                            case "stale":
                                Text("有记录被修订、隐藏或补入。旧版本仍保留，但不显示旧内容。")
                            case "legacy_unverified":
                                Text("这是旧格式报告，缺少可复验的证据绑定；只显示修订资料。")
                            default:
                                Text("正在核对这份报告。").foregroundStyle(.secondary)
                            }
                        } else {Text("从左侧选择一份报告。").foregroundStyle(.secondary)}
                    }.frame(maxWidth:.infinity,alignment:.leading).padding(12)
                }.frame(minWidth:345)
            }.disabled(busy)
        }.padding(20).frame(width:745,height:540)
        .onAppear {list(from:0)}
        .onDisappear {clear()}
        .researchPrivacy(privacy,report:state=="available" ? current?.id:nil){invalidate()}
        .sheet(item:$evidence){OriginalView(row:$0)}
        .confirmationDialog("在本机后台重试失败的报告？",isPresented:$askRetry,titleVisibility:.visible){
            Button("排队重试"){ask(["mode":"report_retry"]){(_:RetryResult) in
                error="已在本机排队，系统空闲时继续。"
            }}
            Button("取消",role:.cancel){}
        }
    }
    private func invalidate(){clear();error="来源可见性或记录已变化。已隐藏旧内容，请关闭后重新打开核验。"}
    private struct RetryResult:Decodable {let state:String}
    private func clear() {
        ticket=UUID();records=[];pageCursor=0;current=nil;markdown="";state="";rows=[];busy=false;evidence=nil;privacy=nil;askRetry=false;more=false;moreProof=false;error=""
    }
    private func ask<T:Decodable>(_ q:[String:Any], _ done:@escaping(T)->Void) {
        guard !busy,let raw=try? JSONSerialization.data(withJSONObject:q) else{return}
        let identity=Worker.vaultID, token=UUID(), prior=privacy
        let operation=q["mode"] as? String
        let reportID=q["report_id"] as? String
        let needsReceipt=operation != "report_retry"
        ticket=token;busy=true;error=""
        Worker.queue.async {
            do{
                let response=try Worker.call("statistics",input:raw)
                let value=try JSONDecoder().decode(T.self,from:response)
                let revision:String?
                if needsReceipt{revision=try ResearchPrivacy.stamp(response)}else{revision=nil}
                DispatchQueue.main.async {
                    guard ticket==token else{return}
                    guard Worker.vaultID==identity,(try? Worker.checkStore()) != nil else{clear();return}
                    if let revision {
                        guard (prior==nil || prior==revision),ResearchPrivacy.matches(revision) else{invalidate();return}
                        privacy=revision
                    }
                    let containsEvidence=operation=="source" ||
                        (value as? LLHistoryContent)?.status=="available" ||
                        (value as? LLReportProof)?.status=="available"
                    if containsEvidence,let reportID,!ResearchPrivacy.historyMatches(reportID){invalidate();return}
                    busy=false;done(value)
                }
            } catch {
                DispatchQueue.main.async {
                    guard ticket==token else{return}
                    if let prior,!ResearchPrivacy.matches(prior){invalidate();return}
                    busy=false;self.error="没有读到已核验的报告或证据。"
                }
            }
        }
    }
    private func list(from:Int){
        ask(["mode":"report_history","offset":from,"limit":20]){(r:LLReportHistory) in
            pageCursor=from+r.items.count
            if from==0 {records=r.items}
            else {
                let known=Set(records.map(\.id))
                records.append(contentsOf:r.items.filter{!known.contains($0.id)})
            }
            more=r.has_more
        }
    }
    private func read(_ x:LLReportRecord){
        current=x;markdown="";rows=[];state="";moreProof=false
        ask(["mode":"report_read","report_id":x.id]){(r:LLHistoryContent) in
            state=r.status
            if r.status=="available"{markdown=r.report?.report.markdown ?? ""}
        }
    }
    private func proof(_ x:LLReportRecord,from:Int){
        ask(["mode":"report_proof","report_id":x.id,"offset":from,"limit":40]){(r:LLReportProof) in
            guard r.status=="available" else{state=r.status;markdown="";rows=[];moreProof=false;return}
            if from==0{rows=r.refs}else{rows.append(contentsOf:r.refs)}
            moreProof=r.has_more
        }
    }
    private func open(_ id:String){
        guard let report=current else{return}
        ask(["mode":"source","ref":id,"report_id":report.id]){(r:MemoryRow) in evidence=r}
    }
}
