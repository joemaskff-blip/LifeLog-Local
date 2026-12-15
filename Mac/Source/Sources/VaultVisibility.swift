import AppKit
import Combine
import SwiftUI

extension Notification.Name {
    static let lifeLogVaultDidClose=Notification.Name("LifeLogVaultDidClose")
}

/// Presentation guard. This is not the authorization source—the encrypted
/// vault mount and every Worker call still enforce authorization independently.
@MainActor struct VaultVisibility<Content:View>:View {
    @State private var workspaceActive=true
    @State private var mounted=false
    @State private var awake=true
    @State private var refresh=Timer.publish(every:2,on:.main,in:.common).autoconnect()
    let content:()->Content
    init(@ViewBuilder content:@escaping()->Content) {self.content=content}
    var body: some View {
        Group {
            if workspaceActive && awake && mounted {content()}
            else {
                VStack(spacing:8) {
                    Image(systemName:"lock.shield").font(.system(size:28))
                    Text("资料库内容已隐藏").font(.title2.weight(.medium))
                    Text("回到当前会话后，只有加密资料库可用才恢复显示。")
                        .foregroundStyle(.secondary).font(.caption)
                }.frame(maxWidth:.infinity,maxHeight:.infinity).frame(minWidth:620,minHeight:420)
            }
        }
        .onAppear {check()}
        .onReceive(refresh){_ in if workspaceActive && awake {check()}}
        .onReceive(NotificationCenter.default.publisher(for:.lifeLogVaultDidClose)){_ in mounted=false}
        .onReceive(NSWorkspace.shared.notificationCenter.publisher(for:NSWorkspace.sessionDidResignActiveNotification)){_ in
            workspaceActive=false;mounted=false
        }
        .onReceive(NSWorkspace.shared.notificationCenter.publisher(for:NSWorkspace.willSleepNotification)){_ in
            awake=false;mounted=false
        }
        .onReceive(NSWorkspace.shared.notificationCenter.publisher(for:NSWorkspace.didWakeNotification)){_ in awake=true;check()}
        .onReceive(NSWorkspace.shared.notificationCenter.publisher(for:NSWorkspace.sessionDidBecomeActiveNotification)){_ in
            workspaceActive=true;check()
        }
    }
    private func check() {
        let accessible=workspaceActive && awake && (try? Worker.checkStore()) != nil
        if accessible != mounted {mounted=accessible}
    }
}
