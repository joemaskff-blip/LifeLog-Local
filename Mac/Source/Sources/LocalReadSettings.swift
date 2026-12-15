import SwiftUI
import AppKit
import Darwin

struct LocalReadSettings: View {
    @StateObject private var model = LocalReadOperator()
    @State private var showGrant = false
    @State private var confirmRevoke = false
    @State private var token = ""
    @State private var from = Date()
    @State private var through = Date()
    @State private var ttl = 120
    @State private var kinds: Set<String> = ["note"]
    @State private var accepted = false

    private let categories = [("note","随记"),("article","文章"),("image","截图"),("voice","语音"),("activity","应用开关")]
    private var canGrant: Bool {
        !model.busy && accepted && !kinds.isEmpty && dayKey(from) <= dayKey(through)
            && token.utf8.count == 43 && token.unicodeScalars.allSatisfy {
                "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789_-".unicodeScalars.contains($0)
            }
    }

    var body: some View {
        DisclosureGroup("管理本机只读授权") {
            VStack(alignment:.leading,spacing:8) {
                Text(model.state.label).font(.subheadline.weight(.medium))
                if let expires = model.state.expiresMs {
                    Text("到期时间：\(Date(timeIntervalSince1970:Double(expires)/1000).formatted(date:.abbreviated,time:.shortened))").font(.caption)
                }
                if let first=model.state.first, let last=model.state.last {
                    Text("授权日期：\(first) 至 \(last)").font(.caption)
                }
                if let scopes=model.state.kinds, !scopes.isEmpty {
                    Text("授权类别：" + categories.filter { scopes.contains($0.0) }.map { $0.1 }.joined(separator:"、")).font(.caption)
                }
                if model.state.typedViews?.isEmpty == false {
                    Text("检测到通过终端配置的指定视图。此面板的新授权只包含计数，并替换旧授权。").font(.caption)
                }
                HStack {
                    Button("查看状态和访问记录") { model.refresh() }
                    Button("限时允许计数…") {
                        token=""; accepted=false; from=Date(); through=Date(); ttl=120; kinds=["note"]; showGrant=true
                    }.disabled(Worker.vaultID == nil)
                    Button("撤销本机授权",role:.destructive) { confirmRevoke=true }
                    if model.busy {ProgressView().controlSize(.small)}
                }.disabled(model.busy)
                if !model.notice.isEmpty {Text(model.notice).font(.caption).foregroundStyle(.secondary)}
                ForEach(Array(model.history.suffix(8).reversed().enumerated()),id:\.offset) { pair in
                    let row=pair.element
                    Text("\(Date(timeIntervalSince1970:Double(row.at)).formatted(date:.abbreviated,time:.shortened)) · \(row.label)")
                        .font(.caption).foregroundStyle(.secondary)
                }
                Text("默认不开放，不启动监听器或分享服务。此面板只开放选定分类的统计；逐条审阅后的摘录仍由本机终端另行授权。").font(.caption).foregroundStyle(.secondary)
                if Worker.vaultID != nil {
                    Text(verbatim:"当前 LifeLog 进程 ID：\(ProcessInfo.processInfo.processIdentifier)")
                        .font(.caption).textSelection(.enabled)
                }
            }.padding(.top,6)
        }.sheet(isPresented:$showGrant,onDismiss:{token="";accepted=false}) {
            VStack(alignment:.leading,spacing:14) {
                Text("限时授权本机统计").font(.headline)
                Text("授权仅限选定日期和类别的记录数量，不启用网络。新授权会替换当前授权。")
                DatePicker("开始日期",selection:$from,displayedComponents:.date)
                DatePicker("结束日期",selection:$through,displayedComponents:.date)
                Picker("授权时长",selection:$ttl) {
                    Text("2 分钟").tag(120);Text("5 分钟").tag(300);Text("10 分钟").tag(600)
                }
                ForEach(categories.map { $0.0 },id:\.self) { key in
                    Toggle(categories.first { $0.0==key }?.1 ?? key,isOn:Binding(get:{kinds.contains(key)},set:{selected in
                        if selected {kinds.insert(key)} else {kinds.remove(key)}
                    }))
                }
                SecureField("本机生成的 43 字符随机令牌",text:$token)
                Text("令牌只通过本机子进程的标准输入送达，不存入设置、参数或访问记录。").font(.caption).foregroundStyle(.secondary)
                Toggle("仅允许上述范围，替换旧授权",isOn:$accepted)
                HStack {
                    Spacer()
                    Button("取消") { token=""; showGrant=false }
                    Button("授权") {
                        let supplied=token; token=""; showGrant=false
                        model.grant(token:supplied,first:dayKey(from),last:dayKey(through),kinds:kinds.sorted(),ttl:ttl)
                    }.disabled(!canGrant)
                }
            }.padding(24).frame(minWidth:420)
             .environment(\.timeZone,TimeZone(secondsFromGMT:28800)!)
        }.confirmationDialog("撤销本机只读访问？",isPresented:$confirmRevoke,titleVisibility:.visible) {
            Button("撤销授权",role:.destructive) { model.revoke() }
            Button("取消",role:.cancel) {}
        } message: {
            Text("新请求将被拒绝。已经传出的响应无法收回，资料库和原始记录不会改动。")
        }
    }
}

@MainActor private final class LocalReadOperator: ObservableObject {
    struct State: Decodable,Sendable {
        let status: String
        var first:String?=nil,last:String?=nil,expiresMs:Int?=nil,kinds:[String]?=nil,typedViews:[String]?=nil
        enum CodingKeys:String,CodingKey {
            case status, first, last, kinds
            case expiresMs="expires_ms", typedViews="typed_views"
        }
        var label:String {
            switch status {
            case "not_checked":return "尚未查看当前授权"
            case "not_configured":return "尚未配置本机授权"
            case "disabled":return "本机授权已撤销"
            case "expired":return "本机授权已到期"
            case "configured":return "本机授权有效"
            case "inactive_vault_or_session":return "当前资料库会话不可用"
            case "typed_projection_changed":return "已审阅的摘录已变化，不能读取其内容"
            default:return "暂时无法核对本机授权"
            }
        }
    }
    struct Audit: Decodable,Sendable {
        let at:Int,operation:String,result:String
        var label:String {result=="allowed" ? "已记录一次读取核验" : "已拒绝一次读取"}
    }
    struct History:Decodable,Sendable {let events:[Audit]}
    enum Op:String,Sendable {case status, history, grant, revoke}
    @Published var state=State(status:"not_checked")
    @Published var history=[Audit]()
    @Published var busy=false
    @Published var notice=""
    private static var control:URL {
        Worker.vaultRoot.deletingLastPathComponent().appendingPathComponent("LifeLogReadAccess",isDirectory:true)
    }

    func refresh(){perform(.status)}
    func revoke(){perform(.revoke)}
    func grant(token:String,first:String,last:String,kinds:[String],ttl:Int) {
        let args=["--from-day",first,"--through-day",last,"--ttl",String(ttl)]
            + kinds.flatMap { ["--kind",$0] }
        perform(.grant,extra:args,input:Data((token+"\n").utf8))
    }

    private func perform(_ operation:Op,extra:[String]=[],input:Data=Data()) {
        guard !busy else{return}
        if operation == .grant && (try? Worker.checkStore()) == nil {
            notice="资料库未解锁，未更改授权。";return
        }
        busy=true;notice=""
        let root=Worker.vaultRoot.path, dir=Self.control.path, pid=String(ProcessInfo.processInfo.processIdentifier)
        DispatchQueue.global(qos:.utility).async { [weak self] in
            var outcome=State(status:"unverified"), entries=[Audit](), message=""
            do {
                var info=stat()
                let statResult=lstat(dir,&info)
                if statResult != 0 && errno==ENOENT {
                    if operation == .grant {
                        guard mkdir(dir,0o700)==0 else {throw Failure(message:"无法准备本机授权目录。")}
                    } else {
                        outcome=State(status:"not_configured")
                    }
                }
                if outcome.status != "not_configured" {
                    guard lstat(dir,&info)==0, (info.st_mode & S_IFMT)==S_IFDIR,
                          info.st_uid==getuid(), (info.st_mode & 0o077)==0 else {
                        throw Failure(message:"本机授权目录权限异常，未改动。")
                    }
                    if operation == .grant || operation == .revoke {
                        _ = try Self.call(operation,root:root,dir:dir,pid:pid,extra:extra,input:input)
                        message=operation == .grant ? "限时计数授权已更新。" : "本机授权已撤销。"
                    }
                    if let data=try? Self.call(.status,root:root,dir:dir,pid:pid) {
                        outcome=(try? JSONDecoder().decode(State.self,from:data)) ?? outcome
                    }
                    if let data=try? Self.call(.history,root:root,dir:dir,pid:pid) {
                        entries=(try? JSONDecoder().decode(History.self,from:data).events) ?? []
                    }
                }
            } catch {
                message="操作未确认，请刷新状态。"
            }
            let checked=outcome, audit=entries, feedback=message
            DispatchQueue.main.async {
                guard let self else{return}
                self.state=checked;self.history=audit;self.notice=feedback;self.busy=false
            }
        }
    }

    private nonisolated static func call(_ operation:Op,root:String,dir:String,pid:String,
                                          extra:[String]=[],input:Data=Data()) throws -> Data {
        guard let script=Bundle.main.url(forResource:"local_vault_read",withExtension:"py"),
              let resources=Bundle.main.resourceURL,
              script.deletingLastPathComponent().resolvingSymlinksInPath()==resources.resolvingSymlinksInPath(),
              script.resolvingSymlinksInPath().deletingLastPathComponent()==resources.resolvingSymlinksInPath() else {
            throw Failure(message:"此应用包缺少本机授权组件。")
        }
        let p=Process(), stdin=Pipe(), stdout=Pipe()
        p.executableURL=URL(fileURLWithPath:"/usr/bin/python3")
        p.arguments=["-IB",script.path,operation.rawValue,"--control",dir,"--vault-root",root,"--live-app-pid",pid]+extra
        p.currentDirectoryURL=URL(fileURLWithPath:"/")
        p.environment=["PATH":"/usr/bin:/bin:/usr/sbin","LANG":"C"]
        p.standardInput=stdin;p.standardOutput=stdout;p.standardError=FileHandle.nullDevice
        try p.run()
        do {if !input.isEmpty {try stdin.fileHandleForWriting.write(contentsOf:input)}} catch {}
        stdin.fileHandleForWriting.closeFile()
        let raw=stdout.fileHandleForReading.readDataToEndOfFile()
        p.waitUntilExit()
        guard p.terminationStatus==0,raw.count<=32_768 else {
            throw Failure(message:"本机授权操作未确认。")
        }
        return raw
    }
}
