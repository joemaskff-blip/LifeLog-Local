import Foundation

/// Presentation only. Statistics, archives and exports still receive exact integer milliseconds.
enum ActivityDurationText {
    static func format(_ milliseconds: Int64?) -> String {
        guard let milliseconds else{return "未知"}
        if milliseconds == 0 {return "0 秒"}
        let prefix = milliseconds < 0 ? "−" : ""
        let seconds = milliseconds.magnitude / 1_000
        if seconds == 0 {return prefix+"不到 1 秒"}
        if seconds < 60 {return prefix+"\(seconds) 秒"}
        let minutes=seconds/60
        if minutes < 60 {
            let remainder=seconds%60
            return prefix+"\(minutes) 分钟"+(remainder == 0 ? "" : " \(remainder) 秒")
        }
        let hour=minutes/60, remainder=minutes%60
        return prefix+"\(hour) 小时"+(remainder == 0 ? "" : " \(remainder) 分")
    }
    static func smoke() throws {
        let cases:[(Int64?,String)] = [(nil,"未知"),(0,"0 秒"),(1,"不到 1 秒"),(1_050,"1 秒"),
            (61_123,"1 分钟 1 秒"),(90_000,"1 分钟 30 秒"),(3_600_000,"1 小时"),(70_754_756,"19 小时 39 分"),
            (10_502_007,"2 小时 55 分"),(-2_700_000,"−45 分钟"),(87_000_000,"24 小时 10 分")]
        for (value,label) in cases where format(value) != label {
            throw Failure(message:"活动时长显示的单位或精度回归")
        }
    }
}
