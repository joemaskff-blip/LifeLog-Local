import AppKit
import Darwin

extension Worker {
    static var testVaultRoot: URL?
    static var vaultRoot: URL {
        testVaultRoot ?? FileManager.default.homeDirectoryForCurrentUser.appendingPathComponent("Library/Application Support/LifeLogVault")
    }
    static var liveStore: URL {vaultRoot.appendingPathComponent("Unlocked/Records")}
    private static var generation:[String]?
    static var vaultID: String? {
        didSet { generation=vaultID.flatMap {try? storeGeneration($0)} }
    }
    static var lockFD: Int32 = -1
    struct Opened: Decodable { let identity: String }

    // Lifetime lock, shared with earlier releases using this vault. Never unlink
    // or replace it in normal operation: an older copy may still hold its inode.
    static func claimSession() throws {
        let fd=Darwin.open(vaultRoot.appendingPathComponent("Session.lock").path,
                           O_RDWR | O_CREAT | O_NOFOLLOW | O_CLOEXEC | O_NONBLOCK,0o600)
        guard fd >= 0 else { throw Failure(message:"无法取得资料库会话锁，请检查目录权限。") }
        guard flock(fd, LOCK_EX | LOCK_NB)==0 else {
            _=Darwin.close(fd)
            throw Failure(message:"已有 LifeLog 占用资料库。请在菜单栏退出并锁定旧版，等待后台任务结束后重试。")
        }
        do { _ = try sessionInode(fd) }
        catch { _=Darwin.close(fd); throw error }
        lockFD=fd
    }

    static func sessionInode(_ fd:Int32) throws -> String {
        var held=stat(), current=stat()
        guard fd >= 0, fstat(fd,&held)==0,
              lstat(vaultRoot.appendingPathComponent("Session.lock").path,&current)==0,
              held.st_dev==current.st_dev, held.st_ino==current.st_ino,
              (held.st_mode & S_IFMT)==S_IFREG, held.st_nlink==1,
              held.st_uid==getuid(), (held.st_mode & 0o077)==0 else {
            throw Failure(message:"资料库会话锁已改变或权限异常。已停止写入，请检查后再打开。")
        }
        return String(held.st_ino)
    }

    // Pin physical identities at unlock, never lexical spellings (/var and
    // /private/var can refer to the same directory). No redirects below the
    // vault root, and a copied marker with the same text is not a new grant.
    private static func storeGeneration(_ identity:String) throws -> [String] {
        _ = try sessionInode(lockFD)
        let failure=Failure(message:"加密卷未就绪或已变化。已停止读写，请重新打开 LifeLog。")
        let mount=vaultRoot.appendingPathComponent("Unlocked")
        let marker=liveStore.appendingPathComponent(".lifelog-id")
        var container=stat(),volume=stat(),store=stat(),named=stat(),held=stat()
        guard identity.utf8.count==32,
              lstat(vaultRoot.path,&container)==0,(container.st_mode & S_IFMT)==S_IFDIR,
              lstat(mount.path,&volume)==0,(volume.st_mode & S_IFMT)==S_IFDIR,
              lstat(liveStore.path,&store)==0,(store.st_mode & S_IFMT)==S_IFDIR,
              container.st_dev != volume.st_dev,volume.st_dev==store.st_dev,
              lstat(marker.path,&named)==0,(named.st_mode & S_IFMT)==S_IFREG,
              named.st_nlink==1,named.st_size==32,named.st_dev==store.st_dev,
              named.st_uid==getuid() else {throw failure}
        let fd=Darwin.open(marker.path,O_RDONLY | O_CLOEXEC | O_NOFOLLOW | O_NONBLOCK)
        guard fd>=0 else {throw failure}
        defer { _=Darwin.close(fd) }
        var bytes=[UInt8](repeating:0,count:33)
        guard fstat(fd,&held)==0,held.st_dev==named.st_dev,held.st_ino==named.st_ino,
              Darwin.read(fd,&bytes,33)==32,bytes.prefix(32).elementsEqual(identity.utf8)
        else {throw failure}
        return [container,volume,store,held].map {String($0.st_dev)+":"+String($0.st_ino)}
    }
    static func checkStore() throws {
        if testBase != nil {return}
        guard let identity=vaultID,let generation,try storeGeneration(identity)==generation
        else {throw Failure(message:"加密卷未就绪或已切换。已停止读写，请重新打开 LifeLog。")}
    }
    static func closeVault() throws {
        guard vaultID != nil else {return}
        try call("vault-lock",home:vaultRoot)
        vaultID = nil
        NotificationCenter.default.post(name:.lifeLogVaultDidClose,object:nil)
    }
    static func askForStore() -> Bool {
        let fm = FileManager.default
        do {
            _ = try BundledPython.executableURL()
            try fm.createDirectory(at:vaultRoot,withIntermediateDirectories:true,attributes:[.posixPermissions:0o700])
            guard (try? fm.destinationOfSymbolicLink(atPath:vaultRoot.path)) == nil else {
                throw Failure(message:"拒绝使用链接目录")
            }
            let peer = ["local.personal.LifeLog","org.lifeloglocal.desktop"].contains { identifier in
                NSRunningApplication.runningApplications(withBundleIdentifier:identifier)
                    .contains { !$0.isTerminated && $0.processIdentifier != getpid() }
            }
            guard !peer else {
                throw Failure(message:"检测到另一个 LifeLog 进程。请先从菜单栏退出并锁定其他版本，等处理结束后再打开 /Applications/LifeLog.app。")
            }
            try claimSession()
        } catch {
            let a=NSAlert();a.messageText="无法打开本机资料库";a.informativeText=error.localizedDescription
            a.runModal();return false
        }
        let image=vaultRoot.appendingPathComponent("LifeLog.sparsebundle")
        let old=vaultRoot.deletingLastPathComponent().appendingPathComponent("LifeLog")
        var reason=""
        while true {
            let create = !fm.fileExists(atPath:image.path)
            let alert=NSAlert()
            alert.messageText = create ? "创建本机加密资料库" : "解锁 LifeLog"
            let setup = "请设置至少 12 个字符的口令。每次打开时输入一次。请妥善保管，遗失无法找回。"
            let legacy = create && fm.fileExists(atPath:old.path) ? "\n检测到旧版目录。旧资料保留原样，新库不自动导入。" : ""
            let intro = create ? setup : "解锁后开始运行。退出应用会尝试推出加密卷。"
            alert.informativeText = intro + legacy + (reason.isEmpty ? "" : "\n\n"+reason)
            let first=NSSecureTextField(frame:NSRect(x:0,y:0,width:320,height:26))
            let again=NSSecureTextField(frame:first.frame)
            first.placeholderString = "资料库口令"
            again.placeholderString = "再次输入口令"
            let box=NSStackView()
            box.orientation = .vertical
            box.frame=NSRect(x:0,y:0,width:320,height:create ? 68 : 32)
            box.addArrangedSubview(first)
            first.widthAnchor.constraint(equalToConstant:320).isActive=true
            if create {
                box.addArrangedSubview(again)
                again.widthAnchor.constraint(equalToConstant:320).isActive=true
            }
            let diagnostic=NSTextField(labelWithString:"正在检查本机识别能力…")
            diagnostic.font = .systemFont(ofSize:11)
            diagnostic.textColor = .secondaryLabelColor
            box.addArrangedSubview(diagnostic)
            box.frame.size.height += 25
            Task.detached(priority:.utility) {
                let result=await ArchiveCheck.probe()
                DispatchQueue.main.async { diagnostic.stringValue=result }
            }
            alert.accessoryView=box
            alert.window.initialFirstResponder=first
            alert.addButton(withTitle:create ? "创建并打开" : "解锁")
            alert.addButton(withTitle:"退出")
            guard alert.runModal() == .alertFirstButtonReturn else {return false}
            let secret=first.stringValue
            let equal=secret.utf8.elementsEqual(again.stringValue.utf8)
            first.stringValue="";again.stringValue=""
            guard !secret.isEmpty, secret.utf8.count<=1024, !create || (equal && secret.count>=12) else {
                reason="请核对口令和长度，两次输入须完全相同。";continue
            }
            do {
                let data=try call(create ? "vault-create" : "vault-open",input:Data(secret.utf8),home:vaultRoot)
                vaultID=try JSONDecoder().decode(Opened.self,from:data).identity
                try checkStore()
                return true
            } catch {
                reason=error.localizedDescription
                if vaultID != nil {try? closeVault()}
            }
        }
    }
}

extension Worker {
    // Synthetic-only integration test. Never use the real user vault or log secrets.
    static func vaultSmoke() throws {
        let fm=FileManager.default
        let temp=fm.temporaryDirectory.appendingPathComponent("LifeLog-Vault-Test-"+UUID().uuidString)
        try fm.createDirectory(at:temp,withIntermediateDirectories:false,attributes:[.posixPermissions:0o700])
        testVaultRoot=temp.resolvingSymlinksInPath()
        let key=Data(UUID().uuidString.utf8)
        let backupKey=Data(UUID().uuidString.utf8)
        let decode=JSONDecoder()
        defer {
            try? closeVault()
            if lockFD >= 0 { _=Darwin.close(lockFD); lockFD = -1 }
            // Do not recursively delete a live mount if cleanup ever fails.
            if !fm.fileExists(atPath:liveStore.path) && vaultID == nil {
                try? fm.removeItem(at:vaultRoot.appendingPathComponent("LifeLog.sparsebundle"))
                try? fm.removeItem(at:vaultRoot.appendingPathComponent("Identity"))
                _ = rmdir(vaultRoot.appendingPathComponent("Unlocked").path)
                for name in ["Worker.lock","Session.lock"] {
                    _ = unlink(vaultRoot.appendingPathComponent(name).path)
                }
                _ = rmdir(vaultRoot.path)
            }
            testVaultRoot=nil
        }
        try claimSession()
        let setup=try call("vault-create",input:key,home:vaultRoot)
        vaultID=try decode.decode(Opened.self,from:setup).identity
        try checkStore()
        // Synthetic encrypted volume only: same bytes cannot authorize a
        // replaced file, nor may a symlink redirect to the original marker.
        let marker=liveStore.appendingPathComponent(".lifelog-id")
        let held=liveStore.appendingPathComponent(".held-test-identity")
        try fm.moveItem(at:marker,to:held)
        try fm.copyItem(at:held,to:marker)
        guard (try? checkStore())==nil else {throw Failure(message:"标记文件替换未被识别")}
        try fm.removeItem(at:marker)
        try fm.createSymbolicLink(at:marker,withDestinationURL:held)
        guard (try? checkStore())==nil else {throw Failure(message:"链接标记未被拒绝")}
        try fm.removeItem(at:marker)
        try fm.moveItem(at:held,to:marker)
        try checkStore()
        // A draining worker must block detach, even if a UI busy flag is stale.
        do {
            let taskFD=Darwin.open(vaultRoot.appendingPathComponent("Worker.lock").path,
                                   O_RDWR | O_NOFOLLOW | O_CLOEXEC)
            guard taskFD >= 0 else {throw Failure(message:"后台任务保护锁不存在")}
            defer { _=Darwin.close(taskFD) }
            guard flock(taskFD,LOCK_SH | LOCK_NB)==0 else {throw Failure(message:"后台任务保护锁不可用")}
            var blocked=false
            do {try closeVault()} catch {blocked=error.localizedDescription.contains("后台任务")}
            guard blocked && vaultID != nil else {throw Failure(message:"后台写入期间未拒绝锁定")}
            try checkStore()
        }
        try stage([Event("note","随记","测试加密库")])
        guard try drain()==1 else {throw Failure(message:"加密卷队列测试失败")}
        let sample=["atlas":"1","mode":"ask","q":"2001年1月1日的语音"]
        let answer=try decode.decode(AtlasData.self,from:call("memory",input:JSONEncoder().encode(sample)))
        guard answer.turns.first?.answer.contains("资料不足")==true else {throw Failure(message:"加密对话写入失败")}
        let snapshot=try decode.decode(Export.self,from:call("seal",input:backupKey))
        let restored=liveStore.appendingPathComponent("Restored-test")
        try call("unseal",["--snapshot",snapshot.output+"/LifeLog.dmg"],input:backupKey,home:restored)
        let report=try decode.decode(Report.self,from:call("list",["--all-days"],home:restored))
        guard report.rows.first?.body=="测试加密库" else {throw Failure(message:"加密卷内恢复失败")}
        try closeVault()
        var rejected=false
        do {try stage([Event("note","随记","不能落入明文目录")])} catch {rejected=true}
        guard rejected && !fm.fileExists(atPath:liveStore.path) else {throw Failure(message:"资料库未锁定")}
        let reopened=try call("vault-open",input:key,home:vaultRoot)
        vaultID=try decode.decode(Opened.self,from:reopened).identity
        let chat=try decode.decode(AtlasData.self,from:call("memory",input:JSONEncoder().encode(["atlas":"1","mode":"chat"])))
        guard chat.turns.count==1 else {throw Failure(message:"重开后找不到对话")}
        let readBack=try decode.decode(Report.self,from:call("list",["--all-days"]))
        guard readBack.rows.count==1 && readBack.rows.first?.body=="测试加密库" else {
            throw Failure(message:"加密卷重开核对失败")
        }
        try closeVault()
        print("PASS · 签名应用加密库、队列、镜像备份和独立恢复、锁定拒写与重开")
    }
}

