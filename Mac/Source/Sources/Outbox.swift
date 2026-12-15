import Foundation
import SQLite3

// A transaction is one observed action. App switches store close/open together.
// Python is only started at flush time; SQLite serializes acknowledgements.
extension Worker {
    static func stage(_ batch: [Event]) throws {
        if batch.isEmpty {return}
        let fm = FileManager.default
        try checkStore()
        if testBase != nil {
            try fm.createDirectory(at:base,withIntermediateDirectories:true,attributes:[.posixPermissions:0o700])
        }
        let path = base.appendingPathComponent("Outbox.sqlite3").path
        if (try? fm.destinationOfSymbolicLink(atPath:path)) != nil {
            throw Failure(message:"待写队列路径异常")
        }
        let payload = try JSONEncoder().encode(batch)
        var db: OpaquePointer?
        let rc = sqlite3_open_v2(path,&db,SQLITE_OPEN_READWRITE | SQLITE_OPEN_CREATE,nil)
        defer { sqlite3_close(db) }
        guard rc == SQLITE_OK, let handle = db else {throw Failure(message:"本机队列无法打开")}
        sqlite3_busy_timeout(handle,200)
        let schema = """
        PRAGMA synchronous=FULL;
        PRAGMA secure_delete=ON;
        CREATE TABLE IF NOT EXISTS batches(seq INTEGER PRIMARY KEY AUTOINCREMENT, payload BLOB NOT NULL);
        """
        guard sqlite3_exec(handle,schema,nil,nil,nil) == SQLITE_OK else {throw Failure(message:"无法创建待写队列")}
        var stmt: OpaquePointer?
        guard sqlite3_prepare_v2(handle,"INSERT INTO batches(payload) VALUES(?)",-1,&stmt,nil) == SQLITE_OK else {
            throw Failure(message:"待写队列不可用")
        }
        defer {sqlite3_finalize(stmt)}
        let result = payload.withUnsafeBytes { bytes -> Int32 in
            let copy = unsafeBitCast(-1, to: sqlite3_destructor_type.self)
            guard sqlite3_bind_blob(stmt,1,bytes.baseAddress,Int32(bytes.count),copy) == SQLITE_OK else {return SQLITE_ERROR}
            return sqlite3_step(stmt)
        }
        guard result == SQLITE_DONE else {throw Failure(message:"本机队列写入失败，请检查磁盘空间")}
    }
    struct Blocked: LocalizedError {
        let count: Int
        var errorDescription: String? {"有 \(count) 批异常记录，保留在本机队列中。"}
    }
    struct Flush: Decodable { let saved, blocked: Int }
    static func drain() throws -> Int {
        let result = try JSONDecoder().decode(Flush.self,from:call("drain"))
        if result.blocked != 0 {
            throw Blocked(count:result.blocked)
        }
        return result.saved
    }
}

