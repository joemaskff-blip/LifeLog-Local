import AppKit
import Speech
import AVFoundation
import CryptoKit

let fm = FileManager.default
let root = fm.homeDirectoryForCurrentUser
let source = root.appendingPathComponent("Library/Group Containers/group.com.apple.VoiceMemos.shared/Recordings")
private let inbox = root.appendingPathComponent("Library/Mobile Documents/com~apple~CloudDocs/LifeLog")
private let prefs = UserDefaults(suiteName:"local.personal.LifeLogVoice")!
enum VoiceFailure: Error { case missing, audio, language, conflict }
func stamp(_ date: Date) -> String {
 let f=DateFormatter(); f.locale=Locale(identifier:"en_US_POSIX"); f.timeZone=TimeZone(secondsFromGMT:28800); f.dateFormat="yyyyMMdd_HHmmss_SSS"; return f.string(from:date)
}
func transcript(_ url:URL) async throws -> String {
 guard let locale=await SpeechTranscriber.supportedLocale(equivalentTo:Locale(identifier:"zh-CN")) else { throw VoiceFailure.language }
 let module=SpeechTranscriber(locale:locale,preset:.transcription)
 if let assets=try await AssetInventory.assetInstallationRequest(supporting:[module]) {try await assets.downloadAndInstall()}
 let analyzer=SpeechAnalyzer(modules:[module])
 let file=try AVAudioFile(forReading:url)
 async let results: String = collect(module)
 try await analyzer.start(inputAudioFile:file,finishAfterFile:true)
 return try await results.trimmingCharacters(in:.whitespacesAndNewlines)
}
func collect(_ module: SpeechTranscriber) async throws -> String {
 var result=""
 for try await chunk in module.results where chunk.isFinal { result += String(chunk.text.characters) }
 return result
}
func signature(_ url:URL) throws -> String {
 let v=try url.resourceValues(forKeys:[.fileSizeKey,.contentModificationDateKey,.isRegularFileKey,.isSymbolicLinkKey])
 guard v.isRegularFile==true,v.isSymbolicLink != true,let size=v.fileSize,let date=v.contentModificationDate else{throw VoiceFailure.audio}
 return "\(size)-\(date.timeIntervalSince1970)"
}
func store(_ data:Data,_ file:URL) throws {
 if fm.fileExists(atPath:file.path) {
  let attrs=try file.resourceValues(forKeys:[.isRegularFileKey,.isSymbolicLinkKey,.fileSizeKey])
  guard attrs.isRegularFile==true,attrs.isSymbolicLink != true,attrs.fileSize==data.count,
        try Data(contentsOf:file,options:.mappedIfSafe)==data else{throw VoiceFailure.conflict}
 } else { let temp=file.deletingLastPathComponent().appendingPathComponent("."+UUID().uuidString+".tmp")
  try data.write(to:temp,options:.withoutOverwriting)
  defer{try? fm.removeItem(at:temp)}
  try fm.moveItem(at:temp,to:file) }
}
// Keep one receipt per recording even if two devices supply the same timestamp.
func storeRecording(_ bytes:Data,_ dest:URL,_ name:String) throws {
 for suffix in 0..<64 {
  let tag = suffix == 0 ? "" : "-"+String(suffix)
  do {
   try store(bytes,dest.appendingPathComponent("voice_"+name+tag+".m4a"))
   return
  } catch VoiceFailure.conflict {continue}
 }
 throw VoiceFailure.conflict
}
func deliver(_ file:URL,_ dest:URL,_ date:Date,_ sig:String) throws -> (String,String) {
 let attrs=try file.resourceValues(forKeys:[.fileSizeKey])
 guard let n=attrs.fileSize,n>0,n<=512*1024*1024 else{throw VoiceFailure.audio}
 let av=try AVAudioFile(forReading:file)
 guard av.length>0 else{throw VoiceFailure.audio}
 let bytes=try Data(contentsOf:file,options:.mappedIfSafe)
 guard try signature(file)==sig,bytes.count==n else{throw VoiceFailure.audio}
 let hash=SHA256.hash(data:bytes).map{String(format:"%02x",$0)}.joined()
 let name=stamp(date)
 try storeRecording(bytes,dest,name)
 return (name,hash)
}
@MainActor final class VoiceSync: ObservableObject {
 static let shared=VoiceSync()
 @Published var message="未连接语音备忘录"
 @Published var paused=false
 @Published var dir:URL?
 @Published var busy=false
 var last=[String:String]()
 var nextScan:Double=0
 var start=Date()
 weak var journal:Journal?
 var stopped:Bool {paused || journal?.paused != false || journal?.blockers.isEmpty != true}
 func status(_ s:String){if message != s {message=s}}
 func connect(_ log:Journal) {
  journal=log
  if let data=prefs.data(forKey:"folder"),let since=prefs.object(forKey:"since") as? Date {
   var stale=false
   start=since;paused=prefs.bool(forKey:"paused")
   if let u=try? URL(resolvingBookmarkData:data,options:[.withoutUI],relativeTo:nil,bookmarkDataIsStale:&stale),u.lastPathComponent=="Recordings" {
    dir=u
    if stale,let mark=try? u.bookmarkData(options:[],includingResourceValuesForKeys:nil,relativeTo:nil){prefs.set(mark,forKey:"folder")}
    status("等待新录音")
   } else {status("请重新授权 Recordings 文件夹")}
  }
  Task {await scan()}
 }
 func pause(){
  paused.toggle()
  prefs.set(paused,forKey:"paused")
  if !paused { Task {await scan()} }
 }
 func retry(){guard !busy,!stopped else{return};prefs.removeObject(forKey:"failed");status("正在检查新录音");Task{await scan()}}
 @objc func setup(){
  if busy{status("正在处理录音，请稍后再选");return}
  NSApp.activate(ignoringOtherApps:true)
  let p=NSOpenPanel(); p.canChooseDirectories=true;p.canChooseFiles=false;p.showsHiddenFiles=true
  p.directoryURL=source;p.prompt="启用同步"
  p.message="请选 Recordings 文件夹。开启后，该目录所有新增 M4A（含其他设备录音）都会复制到 iCloud 云盘 LifeLog，转写仅在已入库后保存到本机加密库。首次可能下载语音模型。不会修改原录音。"
  guard p.runModal() == .OK,let u=p.url else {return}
  do{
   guard u.lastPathComponent=="Recordings",u.standardizedFileURL != inbox.standardizedFileURL,!inbox.path.hasPrefix(u.path+"/"),!u.path.hasPrefix(inbox.path+"/") else{throw VoiceFailure.conflict}
   let existing=try list(u)
   let mark=try u.bookmarkData(options:[],includingResourceValuesForKeys:nil,relativeTo:nil)
   let same = dir?.standardizedFileURL==u.standardizedFileURL || (dir==nil && prefs.data(forKey:"folder") != nil && u.standardizedFileURL==source.standardizedFileURL)
   if !same { start=Date(); prefs.set(existing.map{key($0)},forKey:"baseline"); prefs.removeObject(forKey:"failed") }
   dir=u;last.removeAll()
   prefs.set(mark,forKey:"folder");prefs.set(start,forKey:"since")
   paused=false;prefs.set(false,forKey:"paused");status("已启用，只接收新录音")
  }catch{let a=NSAlert();a.messageText="无法读取目录，请选择可访问的录音文件夹";a.runModal()}
 }
 func key(_ f:URL)->String{ SHA256.hash(data:Data(f.path.utf8)).map{String(format:"%02x",$0)}.joined() }
 func list(_ u:URL)throws->[URL]{try fm.contentsOfDirectory(at:u,includingPropertiesForKeys:nil,options:.skipsHiddenFiles).filter{$0.pathExtension.lowercased()=="m4a"}}
 func scanIfDue() async {
  guard !busy,!stopped,dir != nil,ProcessInfo.processInfo.systemUptime>=nextScan else{return}
  await scan()
 }
 func scan() async {
  guard !busy,!stopped,let dir,let journal else{return}
  if !NSRunningApplication.runningApplications(withBundleIdentifier:"local.personal.LifeLogVoice").isEmpty {
   status("请退出旧版菜单栏「随记」，以免重复处理");return
  }
  guard URL(fileURLWithPath:journal.inbox).standardizedFileURL.path==inbox.path else{status("请先连接 iCloud 云盘中的 LifeLog 文件夹");return}
  busy=true
  defer{
   busy=false
   nextScan=ProcessInfo.processInfo.systemUptime+(last.isEmpty ? 60 : 16)
  }
  do{
   guard fm.fileExists(atPath:inbox.path) else{throw VoiceFailure.missing}
   let base=Set(prefs.stringArray(forKey:"baseline") ?? [])
   let failed=Set(prefs.stringArray(forKey:"failed") ?? [])
   var errors=0
   let files=try list(dir)
   var pending=Set<String>()
   defer{last=last.filter{pending.contains($0.key)}}
   for file in files {
    if stopped{return}
    let k=key(file)
    if base.contains(k) || prefs.bool(forKey:"done"+k) || failed.contains(k){continue}
    do{
     let v=try file.resourceValues(forKeys:[.creationDateKey,.contentModificationDateKey])
     guard let date=v.creationDate ?? v.contentModificationDate,date>=start,let modified=v.contentModificationDate else{continue}
     var taken=date
     let sig=try signature(file)
     pending.insert(k)
     guard last[k]==sig,Date().timeIntervalSince(modified)>15 else{last[k]=sig;continue}
     let asset=AVURLAsset(url:file)
     if let original=try? await asset.load(.creationDate)?.load(.dateValue){if original<start.addingTimeInterval(-1){prefs.set(true,forKey:"done"+k);continue};taken=original}
     guard !stopped else{return}
     let destination=inbox
     let recorded=taken
     let (_,digest)=try await Task.detached(priority:.utility){try deliver(file,destination,recorded,sig)}.value
     pending.remove(k)
     prefs.set(true,forKey:"done"+k);prefs.set(digest,forKey:"hash"+k)
     status("录音已同步，入库后由每日档案处理")
    }catch{errors+=1}
   }
   if errors==0 && failed.isEmpty && !message.hasPrefix("录音已同步") {status("等待新录音")}
   if errors>0{status("有录音未能复制，将自动重试")}
   else if !failed.isEmpty{status("录音已存，\(failed.count) 条旧任务需重试")}
  }catch{status("请检查录音目录权限和 iCloud 云盘")}
 }
}

import SwiftUI
struct VoicePanel: View {
 @ObservedObject var sync=VoiceSync.shared
 @ObservedObject var log:Journal
 var body:some View {
  VStack(alignment:.leading,spacing:10){
   HStack{
    Text(log.paused ? "自动采集已暂停" : (sync.paused ? "语音同步已暂停" : sync.message)).foregroundStyle(.secondary)
    Spacer()
    if sync.busy {ProgressView().controlSize(.small)}
    if sync.dir != nil {
     Toggle("语音同步",isOn:Binding(get:{!sync.paused},set:{if $0==sync.paused{sync.pause()}})).toggleStyle(.switch)
    }
   }
   Text("同步由 LifeLog 管理，无需安装或登录启动 LifeLogVoice。").font(.caption)
   Text("从语音备忘录接收新录音，在本机转写中文。录音会保存到 iCloud 云盘 LifeLog，转写仅保存在本机加密库。").font(.caption).foregroundStyle(.secondary)
   HStack {
    Button(sync.dir==nil ? "连接录音文件夹…" : "重新授权…"){sync.setup()}.disabled(sync.busy)
    if sync.dir != nil {Button("检查并重试"){sync.retry()}.disabled(sync.busy || sync.paused || log.paused)}
   }
  }
 }
}
