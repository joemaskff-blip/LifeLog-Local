"""Local trade evidence read models; no forecasts, bridge commands or accounts."""
from collections import Counter, defaultdict
from decimal import Decimal

try:
    from . import trade_replay
except ImportError:
    import importlib.util
    from pathlib import Path
    spec=importlib.util.spec_from_file_location("trade_replay",Path(__file__).resolve().with_name("trade_replay.py"))
    trade_replay=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(trade_replay)

LOOKBACK_MS=11*86400000
CHUNK_LIMIT=3600
QUOTE_FRESH_MS=30000


def observation(row, offset, floor, cut):
    seen=row["terminal_seen_upper_ms"]
    if not floor<=seen<cut:
        return None
    raw=row.get("raw_open_ms",row.get("raw_tick_ms",row.get("raw_server_ms")))
    if raw is None:
        return seen,None
    actual=raw-offset*60000
    return (seen,actual) if floor<=actual<=seen else None


def snapshots(records, source, symbol, cut, offset, floor):
    closed=[]
    pending=defaultdict(list)
    quotes=[]
    for ref,row in records:
        if row["kind"] not in ("bar","developing","quote") or row.get("symbol")!=symbol:
            continue
        timing=observation(row,offset,floor,cut)
        if timing is None:
            continue
        seen,at=timing
        if row["kind"]=="quote":
            quotes.append(dict(observed_ms=seen,tick_ms=at,bid=row["bid"],ask=row["ask"],last=row["last"],refs=[ref]))
            continue
        frame=row["frame"]
        end=at+trade_replay.INTERVALS[frame]
        item=dict(source_id=source,symbol=symbol,frame=frame,open_ms=at,close_ms=end,observed_ms=seen,evidence_id=ref,
                  **dict(zip(("open","high","low","close"),map(float,row["ohlc"]))))
        if row["kind"]=="bar" and end<=seen:
            closed.append(item)
        elif row["kind"]=="developing" and at<=seen<end and at<=cut<end:
            pending[frame].append(item)
    quote=_unique_latest([q for q in quotes if cut-q["tick_ms"]<=QUOTE_FRESH_MS],("tick_ms","bid","ask","last"))
    market=trade_replay.market_at(symbol,cut,closed,source_id=source,display=30)
    frames={}
    for frame,end in market["frames"].items():
        rows=pending[frame]
        active=_unique_latest(rows,("open_ms","close_ms","open","close","high","low"))
        projected=None
        if active:
            # A developing view cannot use a closed-bar revision first seen
            # after that developing observation, even if present at review.
            then=trade_replay.market_at(symbol,active["observed_ms"],closed,source_id=source,display=1)["frames"][frame]
            if then["ema20"] is not None and then["bars"][-1]["close_ms"]==active["open_ms"]:
                prev=then["ema20"]
                projected=prev+(active["close"]-prev)*(2/21)
        active_ref=active["refs"] if active else []
        refs=active_ref+list(end["bars"][-1]["refs"] if end["bars"] else [])
        frames[frame]=dict(closed_status=end["status"],closed_ema20=end["ema20"],
                           closed_latest=end["bars"][-1] if end["bars"] else None,
                           developing=active,developing_ema20=projected,refs=refs)
    return dict(source=source,symbol=symbol,cut_ms=cut,quote=quote,frames=frames,
                boundary="strictly_observed_before_cut",context_kind="entry_time_proxy_not_user_decision")


def _unique_latest(rows,fields):
    if not rows:
        return None
    t=max(r["observed_ms"] for r in rows)
    latest=[r for r in rows if r["observed_ms"]==t]
    head=latest[0]
    if any(tuple(r[key] for key in fields)!=tuple(head[key] for key in fields) for r in latest[1:]):
        return None
    result=dict(head)
    result["refs"]=sorted({r.get("evidence_id") or r["refs"][0] for r in latest})
    result.pop("evidence_id",None)
    return result


def activity(records,offset,floor,cut):
    """Counts only unique present deals with usable clocks; never assumes coverage."""
    observed=defaultdict(list)
    financial=defaultdict(list)
    gaps=Counter()
    for ref,row in records:
        timing=observation(row,offset,floor,cut)
        if timing is None:
            continue
        seen,actual=timing
        if row["kind"]=="gap":
            gaps[row["reason"]]+=1
        elif row["kind"]=="deal":
            observed[row["deal_id"]].append(dict(row,observed_ms=seen,at=actual,refs=[ref]))
        elif row["kind"]=="finance":
            financial[(row["deal_id"],actual,row["symbol"],row["deal_seen_upper_ms"])].append(dict(row,observed_ms=seen,at=actual,refs=[ref]))
    deals=[]
    for identity,versions in observed.items():
        chosen=_unique_latest(versions,("order_id","position_id","at","side","entry","volume","price","reason"))
        if chosen is None:
            gaps["ambiguous_deal_version"]+=1
        else:
            deals.append(chosen)
    deals.sort(key=lambda row:(-row["at"],row["deal_id"]))
    totals=defaultdict(lambda:dict(count=0,gross=Decimal(0),commission=Decimal(0),swap=Decimal(0),fee=Decimal(0)))
    verified=0
    for row in deals:
        evidence=financial.get((row["deal_id"],row["at"],row["symbol"],row["observed_ms"]),[])
        v=_unique_latest(evidence,("currency","gross","commission","swap","fee"))
        if v is None:
            if evidence:gaps["ambiguous_deal_economics"]+=1
            continue
        verified+=1
        dst=totals[v["currency"]]
        dst["count"]+=1
        for key in ("gross","commission","swap","fee"):dst[key]+=Decimal(v[key])
    observed_money=[]
    for currency,amount in sorted(totals.items()):
        parts=tuple(amount[k] for k in ("gross","commission","swap","fee"))
        observed_money.append(dict(currency=currency,count=amount["count"],gross=format(parts[0],"f"),
                                   commission=format(parts[1],"f"),swap=format(parts[2],"f"),fee=format(parts[3],"f"),
                                   reported_components_subtotal=format(sum(parts),"f")))
    return dict(total_deals=None, observed_deals=len(deals), observed_entries=sum(row["entry"]=="in" for row in deals),
                observed_exits=sum(row["entry"] in ("out","out_by") for row in deals),
                observed_reversals=sum(row["entry"]=="inout" for row in deals), gaps=dict(gaps),
                entry_events=[dict(deal_id=row["deal_id"], at=row["at"], observed_ms=row["observed_ms"],
                                   price=row["price"], side=row["side"],refs=row["refs"])
                              for row in deals if row["entry"]=="in"][:30],
                observed_money=observed_money,known_money_deals=verified,unknown_money_deals=len(deals)-verified,
                profit=None, win_rate=None, motive=None)
