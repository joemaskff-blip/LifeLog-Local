import AppKit
import Combine
import Darwin
import SQLite3
import SwiftUI

extension Notification.Name {
    static let lifeLogResearchVisibilityChanging=Notification.Name("LifeLogResearchVisibilityChanging")
}

/// Read only the metadata generation, never an event, on a visible view's timer.
/// The worker binds the same revision to each result and rechecks it in a
/// fresh SQLite snapshot before writing the response.
enum ResearchPrivacy {
    struct Receipt:Decodable {let _privacy:String?;let _content:Int64?}
    static func stamp(_ data:Data)throws -> String {
        guard let value=try JSONDecoder().decode(Receipt.self,from:data)._privacy else {
            throw Failure(message:"来源可见性尚未核实")
        }
        return value
    }
    static func matches(_ expected:String) -> Bool {
        (try? verify(expected)) == true
    }
    static func verify(_ expected:String)throws -> Bool {
        try withDB(write:false){try stamp($0)==expected}
    }
    static func content(_ data:Data)throws -> Int64 {
        guard let value=try JSONDecoder().decode(Receipt.self,from:data)._content else {
            throw Failure(message:"导出来源尚未核实")
        }
        return value
    }
    static func liveContent(matching expected:String)->Int64? {
        try? withDB(write:false){db in
            guard try stamp(db)==expected else{throw Failure(message:"来源可见性已变化")}
            return try epoch(db)
        }
    }
    static func whilePublishing(_ expected:String, content:Int64, _ publish:()throws->Void)throws {
        try withDB(write:true){ db in
            guard sqlite3_exec(db,"BEGIN IMMEDIATE",nil,nil,nil)==SQLITE_OK else {
                throw Failure(message:"资料库正在更新，未写文件")
            }
            defer {sqlite3_exec(db,"ROLLBACK",nil,nil,nil)}
            guard try stamp(db)==expected,try epoch(db)==content else{throw Failure(message:"来源可见性已变化，未写文件")}
            try Worker.checkStore()
            try publish()
        }
    }
    private static func withDB<T>(write:Bool,_ run:(OpaquePointer)throws->T)throws->T {
        try Worker.checkStore()
        let base=Worker.base.path
        let leaf="/LifeLog.sqlite3"
        // macOS temporary/system paths can have an ancestor alias (/var).
        // Resolve only the already-validated store directory; never the DB leaf.
        var dir=stat(), direct=stat(), before=stat(), after=stat(), db:OpaquePointer?
        guard lstat(base,&dir)==0,(dir.st_mode&S_IFMT)==S_IFDIR,
              let resolved=Darwin.realpath(base,nil) else {
            throw Failure(message:"无法核对资料库目录")
        }
        defer{Darwin.free(resolved)}
        let physical=String(cString:resolved), path=physical+leaf
        guard lstat(physical,&direct)==0,dir.st_dev==direct.st_dev,dir.st_ino==direct.st_ino,
              lstat(path,&before)==0,(before.st_mode&S_IFMT)==S_IFREG,before.st_dev==dir.st_dev else {
            throw Failure(message:"资料库不是受核验的普通文件")
        }
        let mode=(write ? SQLITE_OPEN_READWRITE:SQLITE_OPEN_READONLY)|SQLITE_OPEN_NOFOLLOW
        let result=sqlite3_open_v2(path,&db,mode,nil)
        defer{sqlite3_close(db)}
        guard result == SQLITE_OK,let db else{throw Failure(message:"无法检查资料库可见性（SQLite \(result)）")}
        guard lstat(base+leaf,&after)==0,(after.st_mode&S_IFMT)==S_IFREG,
              before.st_dev==after.st_dev,before.st_ino==after.st_ino else {
            throw Failure(message:"资料库文件已变化")
        }
        try Worker.checkStore()
        sqlite3_busy_timeout(db,0)
        guard sqlite3_exec(db,"PRAGMA trusted_schema=OFF",nil,nil,nil) == SQLITE_OK else {
            throw Failure(message:"资料库可见性校验失败")
        }
        return try run(db)
    }
    static func historyMatches(_ id:String)->Bool {
        guard id.utf8.count==64,id.utf8.allSatisfy({(48...57).contains($0)||(97...102).contains($0)}) else{return false}
        return (try? withDB(write:false){db in
            // Existing date-bounded report dependency fence. The ID is validated fixed hex above.
            let sql="""
                SELECT 1 FROM ll_period_reports_v2 r JOIN ll_report_integrity_v2 f ON f.id=1
                WHERE r.report_id='\(id)' AND r.legacy=0 AND r.source_epoch>=f.floor
                  AND 3=(SELECT count(*) FROM sqlite_schema WHERE type='trigger' AND name IN
                     ('ll_period_items_insert_v2','ll_period_items_update_v2','ll_period_items_delete_v2'))
                  AND (NOT EXISTS(SELECT 1 FROM sqlite_schema WHERE type='table' AND name='ll_review')
                       OR (EXISTS(SELECT 1 FROM ll_report_meta_v2 WHERE id=1 AND review_armed=1)
                           AND 3=(SELECT count(*) FROM sqlite_schema WHERE type='trigger' AND name IN
                     ('ll_period_review_insert_v2','ll_period_review_update_v2','ll_period_review_delete_v2'))))
                  AND NOT EXISTS(SELECT 1 FROM ll_report_days_v2 d
                     WHERE d.d BETWEEN r.dep_first AND r.dep_last AND d.epoch>r.source_epoch)
                """
            var stmt:OpaquePointer?
            defer{sqlite3_finalize(stmt)}
            return sqlite3_prepare_v2(db,sql,-1,&stmt,nil)==SQLITE_OK && sqlite3_step(stmt)==SQLITE_ROW
        })==true
    }
    private static func epoch(_ db:OpaquePointer)throws->Int64 {
        var stmt:OpaquePointer?
        defer{sqlite3_finalize(stmt)}
        guard sqlite3_prepare_v2(db,"SELECT content FROM ll_live_visibility_v1 WHERE id=1",-1,&stmt,nil)==SQLITE_OK,
              sqlite3_step(stmt)==SQLITE_ROW else{throw Failure(message:"导出来源尚未核实")}
        return sqlite3_column_int64(stmt,0)
    }
    private static func stamp(_ db:OpaquePointer)throws->String {
        let sql="""
        SELECT lineage || ':' || epoch FROM ll_live_visibility_v1
        WHERE id=1 AND reviews=EXISTS(SELECT 1 FROM sqlite_schema WHERE type='table' AND name='ll_review')
          AND 3=(SELECT count(*) FROM sqlite_schema WHERE type='trigger' AND name IN
              ('ll_live_visibility_item_update_v1','ll_live_visibility_item_delete_v1','ll_live_visibility_item_insert_v1'))
          AND (reviews=0 OR 3=(SELECT count(*) FROM sqlite_schema WHERE type='trigger' AND name IN
              ('ll_live_visibility_review_insert_v1','ll_live_visibility_review_update_v1','ll_live_visibility_review_delete_v1')))
          AND (NOT EXISTS(SELECT 1 FROM sqlite_schema WHERE type='table' AND name='texts') OR 3=(
               SELECT count(*) FROM sqlite_schema WHERE type='trigger' AND name IN
               ('ll_live_visibility_derived_text_insert_v1','ll_live_visibility_derived_text_update_v1','ll_live_visibility_derived_text_delete_v1')))
          AND (NOT EXISTS(SELECT 1 FROM sqlite_schema WHERE type='table' AND name='local_media') OR 3=(
               SELECT count(*) FROM sqlite_schema WHERE type='trigger' AND name IN
               ('ll_live_visibility_derived_media_insert_v1','ll_live_visibility_derived_media_update_v1','ll_live_visibility_derived_media_delete_v1')))
          AND (NOT EXISTS(SELECT 1 FROM sqlite_schema WHERE type='table' AND name='recognition_jobs') OR 3=(
               SELECT count(*) FROM sqlite_schema WHERE type='trigger' AND name IN
               ('ll_live_visibility_derived_recognition_insert_v1','ll_live_visibility_derived_recognition_update_v1','ll_live_visibility_derived_recognition_delete_v1')))
        """
        var stmt:OpaquePointer?
        defer{sqlite3_finalize(stmt)}
        guard sqlite3_prepare_v2(db,sql,-1,&stmt,nil)==SQLITE_OK,
              sqlite3_step(stmt)==SQLITE_ROW,let raw=sqlite3_column_text(stmt,0) else {
            throw Failure(message:"来源可见性尚未核实")
        }
        return String(cString:raw)
    }
}

@MainActor private struct ResearchPrivacyMonitor:ViewModifier {
    @State private var clock=Timer.publish(every:1,on:.main,in:.common).autoconnect()
    let stamp:String?
    let report:String?
    let invalidate:()->Void
    func body(content:Content)->some View {
        content
            .onReceive(clock){_ in
                if let stamp,!ResearchPrivacy.matches(stamp){invalidate();return}
                if let report,!ResearchPrivacy.historyMatches(report){invalidate()}
            }
            .onReceive(NotificationCenter.default.publisher(for:.lifeLogResearchVisibilityChanging)){_ in invalidate()}
            .onReceive(NotificationCenter.default.publisher(for:.lifeLogVaultDidClose)){_ in invalidate()}
            .onReceive(NSWorkspace.shared.notificationCenter.publisher(for:NSWorkspace.sessionDidResignActiveNotification)){_ in invalidate()}
            .onReceive(NSWorkspace.shared.notificationCenter.publisher(for:NSWorkspace.willSleepNotification)){_ in invalidate()}
    }
}

extension View {
    @MainActor func researchPrivacy(_ stamp:String?,report:String?=nil,_ invalidate:@escaping()->Void)->some View {
        modifier(ResearchPrivacyMonitor(stamp:stamp,report:report,invalidate:invalidate))
    }
}
