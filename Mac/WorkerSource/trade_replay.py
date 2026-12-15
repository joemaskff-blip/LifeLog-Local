"""Read-only as-of trade evidence for normalized, synthetic or authorized exports.

This module does not connect to a broker or send orders. A provider must furnish
both the bar close and when that exact revision was first observable. A file's
import time alone is not proof of what was known at the decision.
"""
import math

INTERVALS = {"H1": 3_600_000, "M15": 900_000, "M5": 300_000}
MAX_STAMP = 2**53 - 1
LOOKBACK = 240


def stamp(value):
    """Integer milliseconds since epoch; reject unknown and ambiguous clocks."""
    return type(value) is int and 0 < value <= MAX_STAMP


def prices(row):
    values = tuple(row.get(k) for k in ("open", "high", "low", "close"))
    if any(type(x) not in (int, float) or abs(x) > 1e15 or not math.isfinite(x) for x in values):
        return None
    o, h, l, c = values
    if not l <= min(o, c) <= max(o, c) <= h:
        return None
    evidence = row.get("evidence_id")
    if not isinstance(evidence, str) or not evidence.strip() or len(evidence) > 160:
        return None
    return values, evidence


def market_at(symbol, decision_ms, normalized_bars, *, source_id, display=120):
    """Return only closed, observable bars strictly before the decision cut.

    The conservative strict boundary leaves equal timestamps unknown (arrival
    order is not proven). Invalid/missing or later records cannot extend the
    visible axis; an unresolved conflict breaks continuity, not silently fills it.
    """
    if not stamp(decision_ms) or not isinstance(symbol, str) or not symbol.strip() or len(symbol) > 40:
        raise ValueError("需要品种及毫秒级 UTC 决策时间")
    if not isinstance(source_id,str) or not source_id.strip() or len(source_id)>80:
        raise ValueError("需要显式选择单一行情来源")
    if type(display) is not int or not 1 <= display <= LOOKBACK:
        raise ValueError("无效的显示长度")
    buckets = {frame: {} for frame in INTERVALS}
    for row in normalized_bars:
        if not isinstance(row, dict) or row.get("symbol") != symbol or row.get("source_id") != source_id:
            continue
        frame, close_ms, observed = (row.get(k) for k in ("frame", "close_ms", "observed_ms"))
        if not isinstance(frame, str) or frame not in buckets or not stamp(close_ms) or not stamp(observed):
            continue
        if not decision_ms - INTERVALS[frame]*(LOOKBACK+1) <= close_ms <= observed < decision_ms:
            continue
        value = prices(row)
        if value is None:
            continue
        values, ref = value
        old = buckets[frame].get(close_ms)
        if not old or old[0] < observed:
            buckets[frame][close_ms] = (observed, values, {ref})
        elif old[0] == observed:
            if old[1] == values:
                old[2].add(ref)
            else:
                buckets[frame][close_ms] = (observed, None, set())
    frames = {}
    for frame, series in buckets.items():
        last = None
        continuous = []
        visible = []
        for close_ms, (observed, values, refs) in sorted(series.items()):
            if last is None or close_ms-last != INTERVALS[frame] or values is None:
                continuous = []
            last = close_ms
            if values is None:
                continue
            continuous.append(values[3])
            visible.append(dict(close_ms=close_ms, observed_ms=observed,
                                open=values[0], high=values[1], low=values[2], close=values[3],
                                refs=sorted(refs)))
        # Do not imply a current EMA if the last observed timestamp is a conflict,
        # or if one or more newer bars are entirely missing at the cut.
        fresh = last is not None and decision_ms-last <= INTERVALS[frame]
        ema20 = None
        if fresh and len(continuous) >= 20:
            ema20 = sum(continuous[:20])/20
            for close in continuous[20:]:
                ema20 += (close-ema20)*(2/21)
        frames[frame] = dict(
            bars=visible[-display:],
            ema20=ema20, contiguous_closes=len(continuous),
            status=("unknown" if not visible else "gap_or_stale" if not fresh or not continuous
                    else "warmup" if ema20 is None else "as_of"))
    return dict(schema="lifelog.trade_context.v1", symbol=symbol, source_id=source_id,
                decision_ms=decision_ms, boundary="observed_ms_strictly_before_decision",
                frames=frames, motive="unknown")


def main():
    import json
    import sys
    limit = 8 << 20
    try:
        raw = sys.stdin.buffer.read(limit+1)
        if len(raw)>limit:
            raise ValueError
        request = json.loads(raw)
        if not isinstance(request,dict) or not isinstance(request.get("bars"),list):
            raise ValueError
        result = market_at(request.get("symbol"),request.get("decision_ms"),request["bars"],
                           source_id=request.get("source_id"),display=request.get("display",120))
        print(json.dumps(result,ensure_ascii=False,allow_nan=False))
    except (ValueError, TypeError, UnicodeError):
        print('无法生成复盘：请检查品种、记录时钟及标准化行情格式。',file=sys.stderr)
        return 2
    return 0


if __name__=="__main__":
    raise SystemExit(main())
