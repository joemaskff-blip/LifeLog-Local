"""Local read-only trade lifecycle and an as-of replay card. No broker APIs."""
import csv
import decimal
import io
import importlib.util
import json
import re
import sys
from collections import defaultdict
from pathlib import Path

# Resolve the bundled modules when used as a script or imported by tests.
try:
    from . import mt5_history, trade_replay
except ImportError:
    def bundled(name):
        spec = importlib.util.spec_from_file_location(name, Path(__file__).resolve().with_name(name+".py"))
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module
    mt5_history, trade_replay = map(bundled, ("mt5_history", "trade_replay"))

COLUMNS = "event_id,order_id,position_id,symbol,effective_time,observed_time,kind,deal_id,sl,tp,reason,side,entry,volume,price".split(",")
SOURCE = re.compile(r"[A-Za-z][A-Za-z0-9_-]{0,31}\Z")
SYMBOL = re.compile(r"[A-Za-z0-9_.#-]{1,32}\Z")
EVENT = re.compile(r"[A-Za-z0-9_.:-]{1,80}\Z")
KINDS = {"submitted", "protection", "fill"}
REASONS = {"manual", "stop_loss", "take_profit", "other"}
LIMIT = 8 << 20


def clock(text):
    t, _ = mt5_history.parse_time(text)
    if not trade_replay.stamp(t):
        raise ValueError("时间超出范围")
    return t


def protect(text):
    # Empty is unknown, not 'none', and not confirmed unchanged.
    return (text or None) if text in ("", "none", "unchanged") else mt5_history.quantity(text)


def rows(text):
    if not isinstance(text, str) or len(text.encode("utf-8")) > LIMIT:
        raise ValueError("生命期 CSV 大小超出范围")
    reader = csv.reader(io.StringIO(text.removeprefix("\ufeff"), newline=""), strict=True)
    if next(reader, None) != COLUMNS:
        raise ValueError("生命期 CSV 表头不支持")
    out = []
    for i, values in enumerate(reader, 1):
        if i > mt5_history.MAX_ROWS or len(values) != len(COLUMNS):
            raise ValueError("生命期 CSV 行数或列数无效")
        eid, order, position, symbol, effective, observed, kind, deal, sl, tp, reason, side, entry, volume, price = values
        if not EVENT.fullmatch(eid) or not SYMBOL.fullmatch(symbol) or kind not in KINDS:
            raise ValueError("生命期 CSV 编号、品种或事件无效")
        when, seen = clock(effective), clock(observed)
        if when > seen:
            raise ValueError("不能在事件发生前观察到该事件版本")
        terms = None
        if kind == "fill":
            if (not deal or sl or tp or (reason and reason not in REASONS)
                    or side not in ("buy", "sell") or entry not in ("in", "out", "inout", "out_by")):
                raise ValueError("成交关联的字段无效")
            terms = dict(side=side, entry=entry, volume=mt5_history.quantity(volume), price=mt5_history.quantity(price))
        elif any((deal, reason, side, entry, volume, price)) or (kind == "submitted" and ("unchanged" in (sl, tp))):
            raise ValueError("订单保护字段无效")
        out.append(dict(event_id=eid, order_id=mt5_history.ident(order), position_id=mt5_history.ident(position),
                        symbol=symbol, effective_ms=when, observed_ms=seen, effective_source=effective, observed_source=observed, kind=kind,
                        deal_id=mt5_history.ident(deal, True), sl=protect(sl), tp=protect(tp), reason=reason or None, observed_terms=terms))
    return out


def observed(events, cutoff, symbol, position):
    """Select exact versions before cut. No selection using a later correction."""
    latest = {}
    for row in events:
        if row["observed_ms"] >= cutoff:
            continue
        key = row["event_id"]
        stamp = row["observed_ms"]
        prev = latest.get(key)
        touches_position = (row["symbol"], row["position_id"]) == (symbol, position)
        if prev is None or stamp > prev[0]:
            latest[key] = stamp, row, touches_position
        elif stamp == prev[0] and prev[1] != row:
            latest[key] = stamp, None, touches_position or prev[2]
    conflicts = sorted(k for k, (_, row, relevant) in latest.items() if row is None and relevant)
    scoped = [row for _, row, relevant in latest.values() if relevant and row is not None]
    return sorted(scoped, key=lambda x: (x["effective_ms"], x["event_id"])), conflicts


def linked_events(events, deals):
    links, unknown = [], []
    aliases = defaultdict(list)
    for row in events:
        if row["kind"] == "fill":
            aliases[row["deal_id"]].append(row)
    for row in events:
        if row["kind"] != "fill":
            continue
        linked = deals.get(row["deal_id"])
        if (len(aliases[row["deal_id"]]) != 1 or linked is None or
                (linked[1], linked[2], linked[3], linked[4], linked[6], *linked[7:]) !=
                (row["order_id"], row["position_id"], row["effective_source"], row["effective_ms"], row["symbol"],
                 *(row["observed_terms"][key] for key in ("side", "entry", "volume", "price")))):
            # Never surface unlinked raw fill fields or infer linkage from proximity.
            unknown.append(row["event_id"])
            continue
        links.append({**row, "deal": dict(deal_id=linked[0], order_id=linked[1], position_id=linked[2],
                      source_time=linked[3], at=linked[4], offset_minutes=linked[5], symbol=linked[6],
                      side=linked[7], entry=linked[8], volume=linked[9], price=linked[10])})
    return links, unknown


def protection(events):
    """Single-order state from supplied evidence; same-clock writes fail closed."""
    states = {}
    for row in events:
        if row["kind"] == "fill":
            continue
        for field in ("sl", "tp"):
            name = (row["order_id"], field)
            value, refs, last, ambiguous = states.get(name, (None, [], -1, False))
            incoming = row[field]
            now = row["effective_ms"]
            eid = row["event_id"]
            if incoming == "unchanged":
                continue
            if last == now and (ambiguous or value != incoming):
                states[name] = (None, refs + [eid], now, True)
            else:
                states[name] = (incoming, (refs + [eid]) if last == now else [eid], now, False)
    return states


def fields(states, order):
    result = {}
    for field in ("sl", "tp"):
        value, refs, _, _ = states.get((order, field), (None, [], -1, False))
        result[field] = {"state": "unknown" if value is None else "absent" if value == "none" else "set",
                         "price": None if value in (None, "none") else value, "refs": sorted(refs)}
    return result


def timeline(events, fills):
    index = {row["event_id"]: row for row in fills}
    return [index.get(row["event_id"], row) for row in events if row["kind"] != "fill" or row["event_id"] in index]


def covered(proof, cutoff, first, last):
    if not isinstance(proof, dict) or proof.get("complete_position") is not True:
        return False
    start, end, seen, ref = (proof.get(k) for k in ("start_ms", "end_ms", "observed_ms", "evidence_id"))
    return (all(trade_replay.stamp(t) for t in (start, end, seen)) and
            start < first <= last < end <= seen < cutoff and isinstance(ref, str) and bool(EVENT.fullmatch(ref)))


def policy_at(policy, decision):
    """An explicit policy is evidence only if its version was visible at cut."""
    if not isinstance(policy, dict):
        return None
    at, seen, ref = (policy.get(k) for k in ("effective_ms", "observed_ms", "evidence_id"))
    if (not trade_replay.stamp(at) or not trade_replay.stamp(seen) or not at <= seen < decision
            or not isinstance(ref, str) or not EVENT.fullmatch(ref)):
        return None
    minimum = policy.get("minimum_initial_target_R")
    try:
        minimum = mt5_history.quantity(minimum) if type(minimum) is str else None
    except ValueError:
        minimum = None
    fixed = policy.get("keep_initial_sl") is True
    return dict(evidence_id=ref,effective_ms=at,observed_ms=seen,
                minimum_initial_target_R=minimum,keep_initial_sl=fixed) if minimum or fixed else None


def conclusions(events, fills, unavailable, conflicts, proof, cutoff, decision, prospective_order, policy):

    """Interpret only unambiguous, complete single-entry position histories."""
    result = dict(status="unknown", opening=None, initial_protection=fields({}, prospective_order), closed=None,
                  close_method=None, close_slices=[], sl_changed=None, tp_changed=None,
                  gross_price_R=None, initial_target_R=None, motive="unknown", evidence=[],
                  plan_checks=dict(evidence_id=policy["evidence_id"] if policy else None,
                                   minimum_initial_target_R="unknown", keep_initial_sl="unknown"))
    if unavailable or conflicts or not events or not fills or not covered(proof, cutoff, events[0]["effective_ms"], events[-1]["effective_ms"]):
        return result
    entries = [f for f in fills if f["deal"]["entry"] == "in"]
    if (len(entries) != 1 or entries[0] != fills[0]
            or len({f["effective_ms"] for f in fills}) != len(fills)
            or any(f["deal"]["entry"] != "out" for f in fills[1:])):
        return result
    opening = entries[0]
    order = opening["order_id"]
    at = opening["effective_ms"]
    # The chosen decision must be tied to the intended opening order, not
    # another order on the same position, and cannot follow the opening fill.
    if at < decision or order != prospective_order:
        return result
    pre = [row for row in events if row["effective_ms"] < at and row["order_id"] == order]
    submitted = [row for row in pre if row["kind"] == "submitted"]
    if len(submitted) != 1:
        return result
    initial = fields(protection(pre), order)
    # If a protection event shares the fill's timestamp, no sequence is proven.
    if any(r["kind"] == "protection" and r["effective_ms"] == at for r in events):
        initial = fields({}, order)
    money = decimal.Decimal
    with decimal.localcontext() as ctx:
        ctx.prec = 64
        base = money(opening["deal"]["volume"])
        price = money(opening["deal"]["price"])
        direction = opening["deal"]["side"]
        opposite = "sell" if direction == "buy" else "buy"
        total = money(0)
        slices = []
        payout = money(0)
        for fill in fills[1:]:
            deal = fill["deal"]
            if deal["side"] != opposite or fill["effective_ms"] <= at:
                return result
            amount = money(deal["volume"])
            total += amount
            if total > base:
                return result
            sign = 1 if direction == "buy" else -1
            payout += sign * (money(deal["price"])-price) * amount
            slices.append(dict(event_id=fill["event_id"], deal_id=fill["deal_id"], volume=deal["volume"],
                               reason=fill["reason"], partial=(total < base)))
        result.update(status="verified_shape", opening=opening["deal_id"], initial_protection=initial,
                      closed=(total == base), close_slices=slices,
                      evidence=[proof["evidence_id"], opening["event_id"]]+[x["event_id"] for x in slices])
        if total == base and slices and all(x["reason"] in REASONS for x in slices):
            reasons = {x["reason"] for x in slices}
            result["close_method"] = sorted(reasons)[0] if len(reasons) == 1 else "mixed"
        # Protection changes refer to the opening order only. Close-order SL
        # fields and missing broker history do not document position changes.
        for field in ("sl", "tp"):
            if initial[field]["state"] == "unknown":
                continue
            value = initial[field]["price"] or "none"
            changed, uncertain = False, False
            by_time = defaultdict(list)
            for row in events:
                when = row["effective_ms"]
                if row["kind"] != "protection" or row[field] == "unchanged" or when <= at:
                    continue
                if slices and total == base and when > fills[-1]["effective_ms"]:
                    continue
                if row["order_id"] != order or (slices and total == base and when == fills[-1]["effective_ms"]):
                    uncertain = True
                    continue
                by_time[when].append(row)
            change_evidence = []
            for group in by_time.values():
                next_values = {row[field] for row in group}
                if len(next_values) != 1 or None in next_values:
                    uncertain = True
                    value = None
                    continue
                next_value = next(iter(next_values))
                if value is not None and value != next_value:
                    changed = True
                    change_evidence.extend(row["event_id"] for row in group)
                value = next_value
            result[field+"_changed"] = True if changed else None if uncertain else False
            result["evidence"].extend(change_evidence)
        if policy and policy["keep_initial_sl"] and result["sl_changed"] is not None:
            result["plan_checks"]["keep_initial_sl"] = "not_met" if result["sl_changed"] else "met"
        if initial["sl"]["state"] == "set":
            sign = 1 if direction == "buy" else -1
            risk = sign * (price - money(initial["sl"]["price"]))
            if risk > 0:
                if total == base:
                    result["gross_price_R"] = ratio(payout / (risk * base))
                if initial["tp"]["state"] == "set":
                    reward = sign * (money(initial["tp"]["price"]) - price)
                    if reward > 0:
                        result["initial_target_R"] = ratio(reward / risk)
                        if policy and policy["minimum_initial_target_R"]:
                            target = money(policy["minimum_initial_target_R"])
                            result["plan_checks"]["minimum_initial_target_R"] = "met" if reward >= target*risk else "not_met"
    return result


def ratio(value):
    return format(value.quantize(decimal.Decimal("0.000001")), "f")


def build(req):
    if not isinstance(req, dict):
        raise ValueError("请求必须为 JSON 对象")
    source, symbol = req.get("source_id"), req.get("symbol")
    if not isinstance(source, str) or not SOURCE.fullmatch(source) or not isinstance(symbol, str) or not SYMBOL.fullmatch(symbol):
        raise ValueError("需要明确的单一来源和品种")
    position = mt5_history.ident(req["position_id"])
    order = mt5_history.ident(req["entry_order_id"])
    decision = req.get("decision_ms")
    outcome = req.get("review_before_ms")
    start = clock(req["deals_from"])
    end = clock(req["deals_until"])
    if (start >= end or end-start > 366*86400000 or not trade_replay.stamp(decision) or not start <= decision < end
            or (outcome is not None and (not trade_replay.stamp(outcome) or not decision < outcome <= end))):
        raise ValueError("复盘区间无效")
    deals = req["deals_csv"].encode("utf-8")
    if len(deals) > LIMIT or not isinstance(req.get("bars"), list):
        raise ValueError("超出成交长度或缺少行情清单")
    deals = mt5_history.records(deals, start, end)
    tape = rows(req["lifecycle_csv"])
    policy = policy_at(req.get("policy"), decision)
    prior, conflicts = observed(tape, decision, symbol, position)
    protection_at_cut = fields(protection(prior), order) if not conflicts else fields({}, order)
    result = dict(schema="lifelog.trade_card.v1", source_id=source, symbol=symbol, position_id=position,
                  boundary="Inputs/versions observed strictly before each cut; future data excluded from decision.",
                  decision=dict(cut_ms=decision, order_id=order, facts=prior,
                                protection=protection_at_cut, conflicts=conflicts, policy=policy,
                                fill_terms_origin="as-of lifecycle observations, independently of later export",
                                market=trade_replay.market_at(symbol,decision,req["bars"],source_id=source),
                                intent="unknown"),
                  outcome=None,
                  display=dict(facts="Normalized source records; no broker connection.",
                               analysis="Only linked fills with explicit coverage. Price R excludes commissions, financing and account conversion."))
    if outcome is not None:
        prior, conflicts = observed(tape, outcome, symbol, position)
        verified, unknown = linked_events(prior, deals)
        # A statement with additional position deals does not certify complete
        # tape coverage. Fail closed without showing unobserved statement rows.
        ids = {fill["deal_id"] for fill in verified}
        extra = any((row[2], row[6]) == (position, symbol) and row[4] < outcome and row[0] not in ids
                    for row in deals.values())
        result["outcome"] = dict(cut_ms=outcome, facts=timeline(prior, verified), conflicts=conflicts,
                                 unlinked_fills=unknown, coverage_conflict=extra,
                                 analysis=conclusions(prior, verified, unknown or extra, conflicts, req.get("coverage"),
                                                      outcome, decision, order, policy))
    return result


def main():
    try:
        raw = sys.stdin.buffer.read(LIMIT+1)
        if len(raw) > LIMIT:
            raise ValueError
        print(json.dumps(build(json.loads(raw)), ensure_ascii=False, allow_nan=False))
    except (ValueError, TypeError, KeyError, AttributeError, UnicodeError, OverflowError, RecursionError, csv.Error, decimal.DecimalException):
        print("无法生成只读复盘：请检查标准化数据与证据时钟。", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
