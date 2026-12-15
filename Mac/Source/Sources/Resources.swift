import SwiftUI
import Foundation
struct ResourceLine:View {
 @ResourceState private var report="正在读取资源占用…"
 nonisolated static func sample()->String {
    let p=Process(),pipe=Pipe()
    p.executableURL=URL(fileURLWithPath:"/bin/ps")
    p.arguments=["-axo","pid=,ppid=,rss=,%cpu=,comm="]
    p.standardOutput=pipe;p.standardError=FileHandle.nullDevice
    do {try p.run()} catch{return "暂时无法取得资源统计"}
    let rows=String(decoding:pipe.fileHandleForReading.readDataToEndOfFile(),as:UTF8.self).split(separator:"\n")
    p.waitUntilExit()
    var running=[Int:String]()
    var children=[Int:[Int]](),stats=[Int:(Int,Double)]()
    for row in rows {
        let fields=row.split(maxSplits:4,whereSeparator:{$0.isWhitespace})
        guard fields.count==5,let id=Int(fields[0]),id != Int(p.processIdentifier),let parent=Int(fields[1]),let rss=Int(fields[2]),let cpu=Double(fields[3]) else{continue}
        children[parent,default:[]].append(id)
        stats[id]=(rss,cpu)
        if fields[4].hasSuffix("llama-completion"){running[id]="Qwen3"}
        if fields[4].hasSuffix("/Embed"){running[id]="BGE"}
        if fields[4].hasSuffix("/LifeLog") && id != Int(ProcessInfo.processInfo.processIdentifier){running[id]="本机辅助进程"}
    }
    let id=Int(ProcessInfo.processInfo.processIdentifier)
    guard stats[id] != nil else{return "系统未提供资源统计"}
    var models=[String]()
    var ids=[id],mem=0,cpu=0.0
    while let next=ids.popLast(),let entry=stats.removeValue(forKey:next) {
        if let name=running[next]{models.append(name)}
        mem+=entry.0;cpu+=entry.1;ids.append(contentsOf:children[next] ?? [])
    }
    return String(format:"LifeLog 与子进程   CPU %.1f%%   ·   内存 %.0f MiB",cpu,Double(mem)/1024)+"  ·  "+(models.isEmpty ? "模型空闲":models.joined(separator:"、")+" 运行中")
 }
 var body:some View {
    Text(report).monospacedDigit().task {
        while !Task.isCancelled {
            if NSApp.windows.contains(where:{$0.occlusionState.contains(.visible)}) {
                report=await Task.detached(priority:.utility){Self.sample()}.value
            }
            do {try await Task.sleep(nanoseconds:5_000_000_000)}catch{break}
        }
    }
 }
}
private typealias ResourceState<Value> = SwiftUI.State<Value>
