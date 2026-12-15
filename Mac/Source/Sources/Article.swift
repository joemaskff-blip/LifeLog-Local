import AppKit
import ApplicationServices
import CryptoKit

enum Article {
 static func sensitive(_ value:String)->Bool {
    let decoded=(value.removingPercentEncoding ?? value).lowercased()
    return decoded.range(of:#"(bank|broker|trading|exchange|binance|coinbase|icloud.com|webmail|paypal|alipay|stripe|wallet|checkout|payment|billing|credit.card|cashier|signin|sign-in|login|auth|account|mail\.|inbox|messages|password|secret|private.key|session|token|api.key|银行卡|支付|密码|验证码|密钥|身份证|收款码|安全码|cvv|cvc|bearer|otp|pin.code|passcode|口令|私钥|助记词|(?:[0-9][ -]?){12,})"#,options:.regularExpression) != nil
 }
 static func link(_ url:URL)->String? {
    guard url.scheme=="https",url.user==nil,url.password==nil,url.port==nil,
          let host=url.host,!sensitive(url.absoluteString),
          let path=URLComponents(url:url,resolvingAgainstBaseURL:false)?.percentEncodedPath,
          path.range(of:#"^/[A-Za-z0-9_./-]{0,180}$"#,options:.regularExpression) != nil,
          path.range(of:#"([a-zA-Z0-9_-]{28,}|[0-9]{9,}|\.\.)"#,options:.regularExpression)==nil else{return nil}
    return "https://"+host.lowercased()+path
 }
 static func permitted(_ url:URL,hosts:String)->Bool {
    guard !sensitive(url.absoluteString),url.scheme=="https",let host=url.host?.lowercased(),url.user==nil,url.password==nil,
          hosts.lowercased().split(whereSeparator:{$0.isWhitespace || $0=="," || $0=="，"}).contains(Substring(host))
    else{return false}
    let address=(url.absoluteString.removingPercentEncoding ?? url.absoluteString).lowercased()
    return address.range(of:#"(/(login|signin|account|settings|checkout|payment|inbox|messages|chat|admin|auth|oauth|wallet|billing)(/|[?#]|$)|token=|password=|session=|code=|secret=)"#,options:.regularExpression)==nil
 }
 static func clean(_ values:[String])->String? {
    var seen=Set<String>(),lines=[String]()
    for value in values {
        let line=value.split(whereSeparator:{$0.isWhitespace}).joined(separator:" ")
        guard !sensitive(line),line.count>=24,seen.insert(line).inserted,
            line.range(of:#"(?i)(验证码|密码|口令|私钥|助记词|password|verification code|bearer |@|https?://|[0-9]{9,})"#,options:.regularExpression)==nil else {continue}
        lines.append(line)
    }
    let body=String(lines.joined(separator:"\n").prefix(6000))
    return body.count>=120 ? body:nil
 }
 static func read(pid:pid_t,url:URL)->String? {
    guard AXIsProcessTrusted() else{return nil}
    let app=AXUIElementCreateApplication(pid)
    AXUIElementSetMessagingTimeout(app,0.2)
    func attr(_ node:AXUIElement,_ key:String)->CFTypeRef? {
        var value:CFTypeRef?
        guard AXUIElementCopyAttributeValue(node,key as CFString,&value) == .success else{return nil}
        return value
    }
    guard let window=attr(app,"AXFocusedWindow"),CFGetTypeID(window)==AXUIElementGetTypeID() else{return nil}
    let start=ProcessInfo.processInfo.systemUptime
    var stack=[(window as! AXUIElement,false)],texts=[String](),count=0,chars=0
    while let (node,inside)=stack.popLast(),count<750,chars<11000,ProcessInfo.processInfo.systemUptime-start<1.6 {
        count+=1
        guard let role=attr(node,"AXRole") as? String else{continue}
        if attr(node,"AXEditable") as? Bool == true {continue}
        if ["AXForm","AXSecureTextField","AXTextField","AXTextArea","AXComboBox","AXToolbar","AXButton","AXMenu","AXLink","AXDialog","AXSheet"].contains(role){continue}
        var matched=inside
        if role=="AXWebArea" {
            guard !inside,let actual=attr(node,"AXURL") as? URL,actual==url else{continue}
            matched=true
        }
        if matched && ["AXGroup","AXWebArea"].contains(role) {
            if attr(node,"AXEditable") as? Bool == true {continue}
            if let sub=attr(node,"AXSubrole") as? String,["AXLandmarkNavigation","AXLandmarkBanner","AXLandmarkContentInfo","AXLandmarkSearch","AXLandmarkForm"].contains(sub){continue}
        }
        if matched && role=="AXStaticText" {
            if let text=attr(node,"AXValue") as? String,text.count>=24 {texts.append(text);chars+=text.count}
            continue
        }
        if let children=attr(node,"AXChildren") as? [AXUIElement] {
            for child in children.prefix(300).reversed(){stack.append((child,matched))}
        }
    }
    return clean(texts)
 }
}
