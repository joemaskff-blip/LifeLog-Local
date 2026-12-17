import Foundation
import Synchronization

/// Only automatic analyze/memory use no input. Keep their stdin writer in
/// the GUI. EOF is a permanent cancellation even if the host exits or
/// resumes an instant later. Never terminate a worker during a transaction.
final class IdleWorkLease: Sendable {
    private struct State {
        var allowed=true
        var writer:FileHandle?
    }
    private let state=Mutex(State())
    var valid: Bool { state.withLock { $0.allowed } }
    func attach(_ handle:FileHandle) throws {
        try state.withLock { value in
            guard value.allowed,value.writer == nil else {throw Failure(message:"空闲任务已取消或仍在运行")}
            value.writer=handle
        }
    }
    func detach(_ handle:FileHandle) {
        state.withLock { value in
            if value.writer === handle {try? handle.close();value.writer=nil}
        }
    }
    func revoke() {
        state.withLock { value in
            value.allowed=false
            try? value.writer?.close()
            value.writer=nil
        }
    }
}
