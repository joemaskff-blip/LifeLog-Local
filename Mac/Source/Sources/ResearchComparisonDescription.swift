import SwiftUI

struct LLComparisonDescription: Decodable {
    struct Observation: Decodable {
        let observed_ms: Int64?
        let valid_days, partial_days, missing_days, calendar_days: Int
        let truncated: Bool
    }
    struct Comparable: Decodable {
        let matched_days, calendar_days: Int
        let available: Bool
        let observed_delta_ms: Int64?
    }
    struct OrdinalCoverage: Decodable { let observed_on_both, positions: Int }
    let ordinal_coverage: OrdinalCoverage?
    let period: String
    let current, prior: Observation
    let comparable: Comparable
    let limitations: [String]
}

struct ResearchComparisonDescription: View {
    let value: LLComparisonDescription
    private var periodName: String {
        ["day":"日","week":"周","month":"自然月","quarter":"季度","year":"年度","custom":"自定义区间"][value.period] ?? "区间"
    }
    var body: some View {
        VStack(alignment: .leading, spacing: 4) {
            Text(verbatim: "描述性比较 · " + periodName).fontWeight(.semibold)
            Text(verbatim: describe("本期", value.current))
            Text(verbatim: describe("上一期", value.prior))
            Text(verbatim: "严格可配对：\(value.comparable.matched_days)/\(value.comparable.calendar_days) 天"
                 + (value.comparable.available ? "，配对差见下方。" : "，不报告严格差值。"))
            if let covered=value.ordinal_coverage {
                Text(verbatim: "两段对应第 N 天均有有效观测：\(covered.observed_on_both)/\(covered.positions) 个位置，仅表示覆盖。")
            }
            Text("总量只覆盖有证据的时段。有效天仍可能只采集了部分时段；缺失不等于零。差异不代表实际行为变化，也不说明因果。")
        }.accessibilityElement(children: .combine)
    }
    private func describe(_ label: String, _ row: LLComparisonDescription.Observation) -> String {
        "\(label)：观测总量 \(statDuration(row.observed_ms)) · 有效 \(row.valid_days)/\(row.calendar_days) 天 · 部分 \(row.partial_days) 天 · 缺失 \(row.missing_days) 天"
            + (row.truncated ? " · 已达统计上限（部分结果）" : "")
    }
}
