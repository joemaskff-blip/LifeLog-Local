"""Read-only-to-source MT5 spool receiver. No terminal/broker/network APIs."""
import argparse
import csv
import datetime as dt
import decimal
import hashlib
import importlib.util
import io
import json
import os
import re
import sqlite3
import stat
from collections import Counter, defaultdict
from pathlib import Path

try:
    from . import mt5_history, trade_lifecycle
except ImportError:
    def bundled(name):
        spec = importlib.util.spec_from_file_location(name, Path(__file__).resolve().with_name(name+".py"))
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module
    mt5_history, trade_lifecycle = map(bundled, ("mt5_history", "trade_lifecycle"))

CHUNK_LIMIT = 65536
FOLDER_LIMIT = 4096
SCOPE_ID = re.compile(r"[a-f0-9]{32}\Z")
FRAMES = trade_lifecycle.trade_replay.INTERVALS
TIME_LIMIT = 253402300799999  # last representable datetime millisecond
GAPS = frozenset(("deal_unreadable", "deal_fields_unreadable", "deal_reference_missing",
    "broker_removed_history", "host_clock_regressed", "local_queue_overflow",
    "collector_started_history_unverified", "terminal_disconnected",
    "terminal_reconnected_history_unverified", "collector_stopped", "snapshot_fields_unreadable",
    "market_series_unready", "market_fields_unreadable", "market_window_gap_or_closed_session",
    "account_binding_changed", "history_reconnect_backfill_read", "history_backfill_truncated",
    "history_backfill_unavailable", "realtime_quote_unavailable"))
USER_REASONS = frozenset(("manual", "stop_loss", "take_profit", ""))
EPOCH = re.compile(r"[a-f0-9]{9,24}\Z")
CURRENCY = re.compile(r"[A-Z][A-Z0-9]{1,7}\Z")
SIGNED = re.compile(r"-?[0-9]{1,15}(?:\.[0-9]{1,10})?\Z")


def number(value, minimum=0, maximum=TIME_LIMIT):
    if not isinstance(value, str) or not re.fullmatch(r"[0-9]{1,16}", value):
        raise ValueError("invalid protocol number")
    result = int(value)
    if not minimum <= result <= maximum:
        raise ValueError("protocol number out of range")
    return result


def scope(source, symbol):
    if not trade_lifecycle.SOURCE.fullmatch(source) or not trade_lifecycle.SYMBOL.fullmatch(symbol):
        raise ValueError("expected source alias and exact symbol")


def parse_chunk(blob, filename, source, symbol, binding=None):
    scope(source,symbol)
    if not isinstance(blob, bytes) or len(blob)>CHUNK_LIMIT or not blob.endswith(b"\n"):
        raise ValueError("incomplete or oversized chunk")
    lines = [row.split("\t") for row in blob.decode("ascii").splitlines()]
    if len(lines)<3 or len(lines[0]) not in (6,7):
        raise ValueError("invalid header")
    magic, alias, instrument, epoch, seq, count = lines[0][:6]
    expected="LIFELOG-MT5-1" if binding is None else "LIFELOG-MT5-2"
    if (magic!=expected or (binding is None and len(lines[0])!=6)
            or (binding is not None and (not SCOPE_ID.fullmatch(binding)
                                         or len(lines[0])!=7 or lines[0][6]!=binding))):
        raise ValueError("collector binding or packet version mismatch")
    seq, count = number(seq,1,2147483647), number(count,1,65)
    if ((alias,instrument)!=(source,symbol) or not EPOCH.fullmatch(epoch)
            or filename != f"{source}-{epoch}-{seq:010d}.llmt5" or len(lines)!=count+2
            or lines[-1]!=["END",str(count)]):
        raise ValueError("chunk identity, sequence or footer mismatch")
    records = []
    for row in lines[1:-1]:
        if row[0]=="D" and len(row)==12:
            _, deal, order, position, sym, raw, seen, side, entry, volume, price, reason = row
            if (sym!=symbol or side not in ("buy","sell") or entry not in ("in","out","inout","out_by")
                    or reason not in USER_REASONS or number(seen,999)%1000!=999):
                raise ValueError("invalid deal packet")
            records.append(dict(kind="deal",deal_id=mt5_history.ident(deal),order_id=mt5_history.ident(order),
                position_id=mt5_history.ident(position),symbol=sym,raw_server_ms=number(raw,1),terminal_seen_upper_ms=int(seen),
                side=side,entry=entry,volume=mt5_history.quantity(volume),price=mt5_history.quantity(price),reason=reason))
        elif row[0]=="F" and len(row)==11 and binding is not None:
            _,deal,sym,raw,deal_seen,seen,currency,*values=row
            first_observation,financial_observation=number(deal_seen,999),number(seen,999)
            if (sym!=symbol or first_observation%1000!=999 or financial_observation%1000!=999
                    or financial_observation<first_observation or not CURRENCY.fullmatch(currency)):
                raise ValueError("invalid observed deal economics")
            if not all(SIGNED.fullmatch(v) and abs(decimal.Decimal(v))<decimal.Decimal("1e12") for v in values):
                raise ValueError("invalid bounded money amount")
            records.append(dict(kind="finance",deal_id=mt5_history.ident(deal),symbol=sym,raw_server_ms=number(raw,1),
                                terminal_seen_upper_ms=financial_observation,deal_seen_upper_ms=first_observation,
                                currency=currency,gross=values[0],
                                commission=values[1],swap=values[2],fee=values[3]))
        elif row[0] in ("B","U") and len(row)==9 and (row[0]=="B" or binding is not None):
            _,frame,sym,raw,seen,*prices=row
            if sym!=symbol or frame not in FRAMES or number(seen,999)%1000!=999:
                raise ValueError("invalid bar identity or observation")
            sequence=tuple(mt5_history.quantity(price) for price in prices)
            o,h,l,c=map(decimal.Decimal,sequence)
            native_open=number(raw,1)
            if not l<=min(o,c)<=max(o,c)<=h or native_open%1000:
                raise ValueError("invalid OHLC or broker bar time")
            records.append(dict(kind="bar" if row[0]=="B" else "developing",frame=frame,symbol=sym,raw_open_ms=native_open,
                                terminal_seen_upper_ms=int(seen),ohlc=sequence))
        elif row[0]=="Q" and len(row)==7 and binding is not None:
            _,sym,raw,seen,bid,ask,last=row
            if sym!=symbol or number(seen,999)%1000!=999 or not (bid or ask or last):
                raise ValueError("invalid realtime quote")
            bid,ask,last=(mt5_history.quantity(v) if v else None for v in (bid,ask,last))
            if bid and ask and decimal.Decimal(bid)>decimal.Decimal(ask):
                raise ValueError("crossed quote")
            records.append(dict(kind="quote",symbol=sym,raw_tick_ms=number(raw,1),
                                terminal_seen_upper_ms=int(seen),bid=bid,ask=ask,last=last))
        elif row[0]=="S" and len(row)==8:
            _, kind, sym, order, ticket, seen, sl, tp = row
            if (sym!=symbol or kind not in ("order_add","order_update","order_delete","position")
                    or not SIGNED.fullmatch(sl) or not SIGNED.fullmatch(tp)):
                raise ValueError("invalid snapshot packet")
            records.append(dict(kind="snapshot",snapshot_kind=kind,symbol=sym,order_id=mt5_history.ident(order) if order!="0" else None,
                position_ticket=mt5_history.ident(ticket) if ticket!="0" else None,
                terminal_seen_upper_ms=number(seen),raw_sl=sl,raw_tp=tp))
        elif row[0]=="G" and len(row)==3 and row[1] in GAPS:
            records.append(dict(kind="gap",reason=row[1],terminal_seen_upper_ms=number(row[2])))
        else:
            raise ValueError("unsupported record")
    return epoch,seq,records


def schema(db):
    db.execute("""CREATE TABLE IF NOT EXISTS collector_chunks(
      source TEXT NOT NULL,symbol TEXT NOT NULL,epoch TEXT NOT NULL,seq INTEGER NOT NULL,sha256 TEXT NOT NULL,body TEXT NOT NULL,
      PRIMARY KEY(source,symbol,epoch,seq))""")
    db.execute("""CREATE TABLE IF NOT EXISTS collector_file_cache(
      source TEXT NOT NULL,symbol TEXT NOT NULL,name TEXT NOT NULL,stamp TEXT NOT NULL,
      PRIMARY KEY(source,symbol,name))""")
    db.execute("""CREATE TABLE IF NOT EXISTS collector_chunk_clock(
      source TEXT NOT NULL,symbol TEXT NOT NULL,epoch TEXT NOT NULL,seq INTEGER NOT NULL,lo INTEGER,hi INTEGER,
      PRIMARY KEY(source,symbol,epoch,seq))""")
    db.execute("""CREATE INDEX IF NOT EXISTS collector_scope_clock
      ON collector_chunk_clock(source,symbol,lo,hi)""")
    db.execute("""CREATE TABLE IF NOT EXISTS collector_row_refs(
      source TEXT NOT NULL,symbol TEXT NOT NULL,epoch TEXT NOT NULL,seq INTEGER NOT NULL,idx INTEGER NOT NULL,kind TEXT NOT NULL,seen INTEGER NOT NULL,
      PRIMARY KEY(source,symbol,epoch,seq,idx))""")
    db.execute("CREATE INDEX IF NOT EXISTS collector_read_refs ON collector_row_refs(source,symbol,kind,seen)")
    db.execute("""CREATE TABLE IF NOT EXISTS collector_bindings(
      source TEXT PRIMARY KEY,symbol TEXT NOT NULL,binding TEXT NOT NULL)""")
    db.commit()


def receive(db, folder, source, symbol, binding=None):
    """Only opens explicitly selected local files, never follows symlinks."""
    scope(source,symbol)
    schema(db)
    if binding is not None and not SCOPE_ID.fullmatch(binding):
        raise ValueError("collector binding format invalid")
    configured=db.execute("SELECT symbol,binding FROM collector_bindings WHERE source=?",(source,)).fetchone()
    if configured and tuple(configured)!=(symbol,binding):
        raise ValueError("collector source already belongs to another scope")
    cache_source=source if binding is None else source+":"+binding
    accepted=duplicate=rejected=0
    cached=dict(db.execute("SELECT name,stamp FROM collector_file_cache WHERE source=? AND symbol=?",(cache_source,symbol)))
    token=re.compile(re.escape(source)+r"-[a-f0-9]{9,24}-[0-9]{10}\.llmt5\Z")
    directory=os.dup(folder) if type(folder) is int else os.open(folder,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
    try:
        names=[]
        with os.scandir(directory) as iterator:
            for entry in iterator:
                if token.fullmatch(entry.name):
                    names.append(entry.name)
                    if len(names)>FOLDER_LIMIT:
                        raise ValueError("collector spool exceeds scan bound")
        for name in sorted(names):
            try:
                with os.fdopen(os.open(name,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK,dir_fd=directory),"rb") as fd:
                    before=os.fstat(fd.fileno())
                    if not stat.S_ISREG(before.st_mode) or before.st_size>CHUNK_LIMIT:
                        raise ValueError("not a bounded regular packet")
                    stamp=":".join(str(v) for v in (before.st_dev,before.st_ino,before.st_size,
                                                    before.st_mtime_ns,before.st_ctime_ns))
                    if cached.get(name)==stamp:
                        duplicate+=1
                        continue
                    blob=fd.read(CHUNK_LIMIT+1)
                    after=os.fstat(fd.fileno())
                    if (len(blob),after.st_mtime_ns,after.st_ctime_ns)!=(before.st_size,before.st_mtime_ns,before.st_ctime_ns):
                        raise ValueError("unstable packet")
                epoch,seq,records=parse_chunk(blob,name,source,symbol,binding)
                digest=hashlib.sha256(blob).hexdigest()
                with db:
                    db.execute("BEGIN IMMEDIATE")
                    if binding is not None:
                        db.execute("INSERT OR IGNORE INTO collector_bindings VALUES(?,?,?)",(source,symbol,binding))
                        bound=db.execute("SELECT symbol,binding FROM collector_bindings WHERE source=?",(source,)).fetchone()
                        if tuple(bound)!=(symbol,binding):raise ValueError("collector scope collision")
                    prior=db.execute("SELECT sha256 FROM collector_chunks WHERE source=? AND symbol=? AND epoch=? AND seq=?",
                                    (source,symbol,epoch,seq)).fetchone()
                    if prior:
                        if prior[0]!=digest:
                            raise ValueError("chunk conflict")
                        duplicate+=1
                    else:
                        db.execute("INSERT INTO collector_chunks VALUES(?,?,?,?,?,?)",
                                   (source,symbol,epoch,seq,digest,json.dumps(records,sort_keys=True)))
                        accepted+=1
                    times=[row["terminal_seen_upper_ms"] for row in records]
                    db.execute("INSERT OR IGNORE INTO collector_chunk_clock VALUES(?,?,?,?,?,?)",
                               (source,symbol,epoch,seq,min(times),max(times)))
                    if binding is not None:
                        db.executemany("INSERT OR IGNORE INTO collector_row_refs VALUES(?,?,?,?,?,?,?)",
                            [(source,symbol,epoch,seq,i,row["kind"],row["terminal_seen_upper_ms"])
                             for i,row in enumerate(records)])
                    db.execute("INSERT OR REPLACE INTO collector_file_cache VALUES(?,?,?,?)",
                               (cache_source,symbol,name,stamp))
            except (ValueError,OSError):
                rejected+=1
    finally:
        os.close(directory)
    return dict(accepted=accepted,duplicates=duplicate,rejected=rejected,input_modified=False)


def source_time(utc, offset):
    zone=dt.timezone(dt.timedelta(minutes=offset))
    value=(dt.datetime(1970,1,1,tzinfo=dt.timezone.utc)+dt.timedelta(milliseconds=utc)).astimezone(zone)
    return value.isoformat(timespec="milliseconds")


def normalized(db, source, symbol, *, valid_from_ms, valid_until_ms, broker_offset_minutes, clock_proof, review_before_ms):
    """Clock proof is caller attestation, not inferred or verified by this module."""
    scope(source,symbol)
    dates=(valid_from_ms,valid_until_ms,review_before_ms)
    if (not all(type(v) is int and 0<v<=TIME_LIMIT for v in dates) or not valid_from_ms<review_before_ms<=valid_until_ms
            or type(broker_offset_minutes) is not int or not -840<=broker_offset_minutes<=840
            or not isinstance(clock_proof,str) or not trade_lifecycle.EVENT.fullmatch(clock_proof)):
        raise ValueError("explicit, scoped clock attestation required")
    last={}
    signals=Counter()
    versions=defaultdict(set)
    snapshots=0
    bars={}
    for epoch,seq,body in db.execute("SELECT epoch,seq,body FROM collector_chunks WHERE source=? AND symbol=? ORDER BY epoch,seq",(source,symbol)):
        seen_seq=last.get(epoch,0)
        if seq!=seen_seq+1:
            signals["missing_chunk_slots"]+=seq-seen_seq-1
        last[epoch]=seq
        for idx,row in enumerate(json.loads(body)):
            observed=row["terminal_seen_upper_ms"]
            if observed>=review_before_ms:
                continue
            if row["kind"]=="gap":
                signals[row["reason"]]+=1
                continue
            if row["kind"]=="snapshot":
                snapshots+=1  # Not normalized into invented historical protection events.
                continue
            if row["kind"] in ("finance","quote","developing"):
                continue  # not a normalized fill or closed candle
            if row["kind"]=="bar":
                frame=row["frame"]
                utc_open=row["raw_open_ms"]-broker_offset_minutes*60000
                utc_close=utc_open+FRAMES[frame]
                if not valid_from_ms<=utc_open<utc_close<=observed:
                    signals["unclosed_or_unattested_bar"]+=1
                    continue
                prices=tuple(row["ohlc"])
                key=(frame,utc_close,observed,prices)
                if key not in bars:
                    bars[key]=dict(frame=frame,symbol=symbol,source_id=source,close_ms=utc_close,observed_ms=observed,
                        evidence_id=f"bar:{epoch}:{seq}:{idx}",**dict(zip(("open","high","low","close"),map(float,prices))))
                if len(bars)>10000:
                    raise ValueError("narrow the bar observation interval")
                continue
            raw=row["raw_server_ms"]
            effective=raw-broker_offset_minutes*60000
            if not valid_from_ms<=effective<=observed<review_before_ms:
                signals["outside_attested_clock_window"]+=1
                continue
            version=(row["deal_id"],row["order_id"],row["position_id"],symbol,effective,
                     row["side"],row["entry"],row["volume"],row["price"],row["reason"])
            versions[(row["deal_id"],observed)].add(version)
            if len(versions)>mt5_history.MAX_ROWS:
                raise ValueError("narrow the normalization clock interval")
    detailed=[]
    latest={}
    for (deal,seen), values in sorted(versions.items(),key=lambda p:(p[0][1],p[0][0])):
        if len(values)>1:
            signals["conflicting_observation"]+=1
        old=latest.get(deal)
        if old==values:  # same payload observed again is not a newer revision
            continue
        latest[deal]=values
        for d,o,p,s,t,side,entry,v,pr,reason in sorted(values):
            detailed.append([f"deal:{d}",o,p,s,source_time(t,broker_offset_minutes),source_time(seen,0),
                             "fill",d,"","",reason,side,entry,v,pr])
            if len(detailed)>mt5_history.MAX_ROWS:
                raise ValueError("too many distinct revisions")
    deals=[]
    for items in latest.values():
        if len(items)==1:
            d,o,p,s,t,side,entry,v,pr,_=next(iter(items))
            deals.append([d,o,p,source_time(t,broker_offset_minutes),s,side,entry,v,pr])
    def table(columns,rows):
        out=io.StringIO()
        writer=csv.writer(out,lineterminator="\n")
        writer.writerow(columns)
        writer.writerows(rows)
        return out.getvalue()
    return dict(schema="lifelog.mt5_collector_export.v1",source_id=source,symbol=symbol,clock_attestation=clock_proof,
        covered=False,coverage=None,snapshots_only=snapshots,gaps=dict(signals),scope_epochs=len(last),
        deals_from=source_time(valid_from_ms,0),deals_until=source_time(review_before_ms,0),
        bars=[bars[key] for key in sorted(bars,key=lambda k:(k[0],k[1],k[2],k[3]))],
        lifecycle_csv=table(trade_lifecycle.COLUMNS,detailed),deals_csv=table(mt5_history.COLUMNS,deals))


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--state",type=Path,required=True,help="private local receiver ledger, not LifeLog's vault")
    p.add_argument("--inbox",type=Path,required=True)
    p.add_argument("--source",required=True)
    p.add_argument("--symbol",required=True)
    p.add_argument("--broker-offset-minutes",type=int)
    p.add_argument("--clock-proof")
    p.add_argument("--valid-from-ms",type=int)
    p.add_argument("--valid-until-ms",type=int)
    p.add_argument("--review-before-ms",type=int)
    args=p.parse_args()
    try:
        parent=args.state.parent
        real_inbox=args.inbox.resolve()
        real_state=args.state.resolve()
        if real_state==real_inbox or real_inbox in real_state.parents:
            raise ValueError("receiver ledger must be outside the source inbox")
        if args.state.is_symlink() or parent.is_symlink() or parent.stat().st_mode & 0o077:
            raise ValueError("private state directory required")
        if args.state.exists() and (not args.state.is_file() or args.state.stat().st_mode & 0o077):
            raise ValueError("private regular ledger required")
        os.umask(0o077)
        db=sqlite3.connect(args.state,timeout=2)
        try:
            result=receive(db,args.inbox,args.source,args.symbol)
            if args.clock_proof:
                result["export"]=normalized(db,args.source,args.symbol,valid_from_ms=args.valid_from_ms,
                    valid_until_ms=args.valid_until_ms,broker_offset_minutes=args.broker_offset_minutes,
                    clock_proof=args.clock_proof,review_before_ms=args.review_before_ms)
            print(json.dumps(result,ensure_ascii=False))
        finally:
            db.close()
    except (ValueError,OSError,sqlite3.Error,TypeError,OverflowError):
        p.error("无法读取收件箱、隐私状态目录或时间证明。")
    return 0


if __name__=="__main__":
    raise SystemExit(main())
