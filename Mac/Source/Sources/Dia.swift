import AppKit
import SwiftUI
import CryptoKit

struct Page:Equatable {
 let host,title,key:String
 static func parse(_ raw:String, titles:Bool, excluded:String)->Page? {
    let fields=raw.split(separator:"\n",maxSplits:1,omittingEmptySubsequences:false)
    guard fields.count==2,let url=URLComponents(string:String(fields[0])),
          ["https","http"].contains(url.scheme?.lowercased() ?? ""),
          url.user==nil,url.password==nil,let host=url.host?.lowercased(),
          host.contains("."),host.count<250,!host.hasSuffix(".local"),!host.hasSuffix("."),
          host.range(of:#"^[a-z0-9.-]+$"#,options:.regularExpression) != nil,
          host.range(of:#"^[0-9.]+$"#,options:.regularExpression)==nil else{return nil}
    guard !Article.sensitive(host+url.path) else{return nil}
    for domain in excluded.lowercased().split(whereSeparator:{ $0.isWhitespace || $0=="," || $0=="，" }){
        if host==domain || host.hasSuffix("."+domain){return nil}
    }
    let title=fields[1].split(whereSeparator:{$0.isWhitespace}).joined(separator:" ")
    let hide=Article.sensitive(title) || Article.sensitive(String(fields[0])) || title.range(of:#"(?i)(://|www\.|[?&]\w+=|@|密码|验证码|登录|sign in|password|token|[0-9]{6,})"#,options:.regularExpression) != nil
    let key=SHA256.hash(data:Data(fields[0].utf8)).description
    return Page(host:host,title:titles && !hide ? String(title.prefix(140)):"",key:key)
 }
}
struct SiteSpan {
 var page:Page?
 var start=0,last=0
 mutating func sample(_ next:Page?, _ time:Int)->[Event] {
    var result=[Event]()
    let stale=time-last>12000 || time<last
    let midnight=(time+28800000)/86400000*86400000-28800000
    if let old=page,old != next || stale || time-start>=60000 || start<midnight {
        let end=stale ? last:time
        func emit(_ t:Int,_ until:Int){
            if until>t {
                result.append(Event("web",old.host,old.title+"\n前台采样 \(until-t) ms",time:t))
            }
        }
        if start<midnight && end>midnight {emit(start,midnight);emit(midnight,end)}
        else {emit(start,end)}
        page=nil
    }
    if page==nil {start=time;page=next}
    last=time
    return result
 }
}
final class DiaWatch:ObservableObject {
 static let shared=DiaWatch()
 @Published var enabled=UserDefaults.standard.bool(forKey:"diaOn") {didSet{reset();UserDefaults.standard.set(enabled,forKey:"diaOn")}}
 @Published var links=UserDefaults.standard.bool(forKey:"diaLinks"){didSet{reset();UserDefaults.standard.set(links,forKey:"diaLinks")}}
 @Published var articles=UserDefaults.standard.bool(forKey:"diaArticles"){didSet{reset();UserDefaults.standard.set(articles,forKey:"diaArticles")}}
 @Published var hosts=UserDefaults.standard.string(forKey:"diaHosts") ?? "" {didSet{reset();UserDefaults.standard.set(hosts,forKey:"diaHosts")}}
 @Published var articleStatus="等待允许的网站"
 private var seen=[String:Int]()
 private var attempted=""
 @Published var titles=UserDefaults.standard.bool(forKey:"diaTitles") {didSet{reset();UserDefaults.standard.set(titles,forKey:"diaTitles")}}
 @Published var excluded=UserDefaults.standard.string(forKey:"diaSkip") ?? "" {didSet{reset();UserDefaults.standard.set(excluded,forKey:"diaSkip")}}
 @Published var lastError=false
 @Published var status="等待 Dia 进入前台"
 private var span=SiteSpan(), generation=0, running=false, timer:Timer?
 private var retry=Date.distantPast
 private var now:Int {Int(Date().timeIntervalSince1970*1000)}
 private weak var log:Journal?
 func reset(){
    stop()
    attempted=""
    lastError=false
    retry = .distantPast
    status="等待 Dia 进入前台"
 }
 func stop(){
    timer?.invalidate();timer=nil
    attempted=""
    generation += 1
    log?.capture(span.sample(nil,now))
    if !lastError {status="等待 Dia 进入前台"}
 }
 private func valid(_ journal:Journal)->Bool {
    enabled && journal.tracking && !journal.paused && journal.blockers.isEmpty && !journal.idle &&
    journal.current=="Dia" && Worker.vaultID != nil &&
    NSWorkspace.shared.frontmostApplication?.bundleIdentifier=="company.thebrowser.dia"
 }
 func update(_ journal:Journal){
    log=journal
    guard valid(journal) else {if timer != nil {stop()};return}
    if timer==nil {
        timer=Timer.scheduledTimer(withTimeInterval:6,repeats:true){[weak self] _ in self?.poll()}
        timer?.tolerance=0.6
        poll()
    }
 }
 private func poll(){
    guard let journal=log,valid(journal) else {stop();return}
    guard !running,Date()>=retry,let file=Bundle.main.url(forResource:"Dia",withExtension:"applescript") else{return}
    let saveLink=links,token=generation,allow=titles,skip=excluded
    let permitted=articles ? hosts:"",previous=span.page?.key,attempt=attempted
    let pid=NSWorkspace.shared.frontmostApplication?.processIdentifier ?? 0
    running=true
    DispatchQueue.global(qos:.utility).async {
        let p=Process(),output=Pipe()
        p.executableURL=URL(fileURLWithPath:"/usr/bin/osascript")
        p.qualityOfService = .utility
        p.arguments=[file.path];p.standardOutput=output;p.standardError=FileHandle.nullDevice
        var dataForArticle=Data()
        var page:Page?,failed=true
        do {
            try p.run()
            let data=output.fileHandleForReading.readDataToEndOfFile()
            dataForArticle=data
            p.waitUntilExit()
            failed=p.terminationStatus != 0
            if !failed {page=Page.parse(String(decoding:data,as:UTF8.self),titles:allow,excluded:skip)}
        }catch{}
        let sample=page,error=failed
        var article:String?,readKey:String?
        if let page=sample,previous==page.key,attempt != page.key,!permitted.isEmpty,pid>0,
           let raw=String(decoding:dataForArticle,as:UTF8.self).split(separator:"\n").first,
           let url=URL(string:String(raw)),Article.permitted(url,hosts:permitted) {
            readKey=page.key
            if let body=Article.read(pid:pid,url:url) {
                article=[saveLink ? Article.link(url):nil,page.title.isEmpty ? nil:page.title,body].compactMap{$0}.joined(separator:"\n")
            }
        }
        if article != nil {
            // Recheck the foreground URL and private-window hints after the AX walk.
            let check=Process(),out=Pipe()
            check.executableURL=p.executableURL;check.arguments=p.arguments
            check.standardOutput=out;check.standardError=FileHandle.nullDevice
            do {
                try check.run()
                let current=out.fileHandleForReading.readDataToEndOfFile()
                check.waitUntilExit()
                if check.terminationStatus != 0 || Page.parse(String(decoding:current,as:UTF8.self),titles:allow,excluded:skip)?.key != sample?.key {article=nil;readKey=nil}
            } catch {article=nil;readKey=nil}
        }
        let text=article,read=readKey
        DispatchQueue.main.async {
            self.running=false
            guard token==self.generation,self.valid(journal) else{return}
            journal.capture(self.span.sample(sample,self.now))
            if sample?.key != previous {self.attempted=""}
            if let read=read,let site=sample {
                self.attempted=read
                if let text=text {
                    let digest=SHA256.hash(data:Data((site.host+text).utf8)).description
                    self.seen=self.seen.filter{self.now-$0.value<86400000}
                    if self.seen[digest]==nil {
                        journal.capture([Event("article",site.host,text)])
                        self.seen[digest]=self.now
                    }
                    self.articleStatus="已读取正文 · "+String(text.count)+" 字"
                } else {
                    self.articleStatus=AXIsProcessTrusted() ? "未找到可提取的长段落":"请在系统设置 → 隐私与安全性 → 辅助功能中允许 LifeLog"
                }
            }
            self.lastError=error
            if error {
                self.status="无法读取 Dia，请检查系统设置中的「隐私与安全性 → 自动化」"
                self.retry=Date().addingTimeInterval(300)
            } else {self.status=sample == nil ? "当前页面已跳过":"正在采样 Dia"}
        }
    }
 }
}
