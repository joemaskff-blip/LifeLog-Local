"""Internal MT5 intake using LifeLog's unlocked encrypted working store only."""
import datetime as dt
import importlib.util
import json
import os
import re
from pathlib import Path


def bundled(name):
    spec=importlib.util.spec_from_file_location(name,Path(__file__).resolve().with_name(name+".py"))
    module=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


try:
    from . import mt5_collector as collector, trade_observed as observed
except ImportError:
    collector,observed=map(bundled,("mt5_collector","trade_observed"))

MAX_PROFILES=8
STATS_DAYS=30
DIR=os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW


def setup(db):
    db.execute("""CREATE TABLE IF NOT EXISTS mt5_profiles(
      source TEXT PRIMARY KEY,symbol TEXT NOT NULL,binding TEXT NOT NULL,folder TEXT NOT NULL,
      offset INTEGER NOT NULL,clock_from INTEGER NOT NULL,clock_until INTEGER NOT NULL,enabled INTEGER NOT NULL)""")
    db.execute("""CREATE TABLE IF NOT EXISTS mt5_shard_checks(
      source TEXT NOT NULL,day TEXT NOT NULL,stamp TEXT NOT NULL,
      checked INTEGER NOT NULL,PRIMARY KEY(source,day))""")
    collector.schema(db)


def profiles(db):
    return [dict(r) for r in db.execute("""SELECT source,symbol,binding,offset,clock_from,clock_until,enabled
                                          FROM mt5_profiles ORDER BY source""")]


def register(db,home,payload,clock):
    source,symbol,binding,path=(payload.get(k) for k in ("source","symbol","binding","folder"))
    if not all(type(x) is str for x in (source,symbol,binding,path)):
        raise ValueError("需要来源、品种、收件箱与绑定码")
    collector.scope(source,symbol)
    if not collector.SCOPE_ID.fullmatch(binding):
        raise ValueError("需要 32 位不含账号的专用绑定码")
    folder=Path(path)
    if not folder.is_absolute() or folder.is_symlink() or not folder.is_dir():
        raise ValueError("必须选择明确的本机目录")
    folder=folder.resolve()
    if folder==home or home in folder.parents or folder in home.parents:
        raise ValueError("不能在资料库内外互相包含的目录收件")
    if (any(name in folder.parts for name in ("CloudStorage","Mobile Documents","iCloud Drive"))):
        raise ValueError("不使用云同步文件夹接收交易资料")
    anchor=os.open(folder,DIR)
    try:
        if os.fstat(anchor).st_uid!=os.getuid() or os.fstat(anchor).st_mode&0o077:
            raise ValueError("收件目录必须由当前用户持有且权限为 0700")
    finally:
        os.close(anchor)
    a,b,offset=(payload.get(k) for k in ("clock_from","clock_until","offset"))
    if (payload.get("clock_verified") is not True or not all(type(x) is int for x in (a,b,offset))
            or not 0<a<clock<b<=collector.TIME_LIMIT or b-a>31*86400000 or not -840<=offset<=840):
        raise ValueError("先核对主机时钟与经纪商偏移；时钟证明最长 31 天")
    with db:
        db.execute("BEGIN IMMEDIATE")
        prior=db.execute("SELECT symbol,binding,offset FROM mt5_profiles WHERE source=?",(source,)).fetchone()
        if prior and tuple(prior)!=(symbol,binding,offset):
            raise ValueError("同一来源不可改账户绑定、品种或偏移；请使用新别名")
        if not prior and db.execute("SELECT count(*) FROM mt5_profiles").fetchone()[0]>=MAX_PROFILES:
            raise ValueError("交易来源已达上限")
        db.execute("""INSERT OR REPLACE INTO mt5_profiles VALUES(?,?,?,?,?,?,?,1)""",
                   (source,symbol,binding,str(folder),offset,a,b))


def directory_stamp(meta):
    return ':'.join(str(n) for n in (meta.st_dev,meta.st_ino,meta.st_mtime_ns,meta.st_ctime_ns))


def receive_profile(db,profile,clock):
    source,symbol,binding=profile["source"],profile["symbol"],profile["binding"]
    root=outbox=None
    totals=dict(accepted=0,duplicates=0,rejected=0,waiting=0)
    try:
        root=os.open(profile["folder"],DIR)
        root_info=os.fstat(root)
        if root_info.st_uid!=os.getuid() or root_info.st_mode&0o077:
            raise ValueError("收件权限不再符合要求")
        outbox=os.open(source,DIR,dir_fd=root)
        candidate=[]
        for name in os.listdir(outbox):
            if re.fullmatch(r"[0-9]{8}",name):
                try:
                    day=dt.datetime.strptime(name,"%Y%m%d").date()
                except ValueError:
                    continue
                meta=os.stat(name,dir_fd=outbox,follow_symlinks=False)
                candidate.append((name,day,directory_stamp(meta)))
                if len(candidate)>366:
                    raise ValueError("收件目录待归档过多")
        today=dt.datetime.fromtimestamp(clock/1000,dt.timezone.utc).date()
        checks={name:(stamp,checked) for name,stamp,checked in db.execute(
            "SELECT day,stamp,checked FROM mt5_shard_checks WHERE source=?",(source,))}
        open_items=[(name,day) for name,day,stamp in sorted(candidate) if day<=today and
                    ((today-day).days<2 or checks.get(name,('',0))[0]!=stamp)]
        # Bound each wake. Prioritize the newest and rotate the backlog by
        # last attempt so an invalid shard cannot starve other days.
        chosen=[]
        if open_items:
            chosen.append(open_items[-1])
            if len(open_items)>1:
                chosen.append(min(open_items[:-1],key=lambda item:(checks.get(item[0],('',0))[1],item[0])))
        totals["waiting"]=len(open_items)-len(chosen)
        for name,day in chosen:
            seen=''
            shard=None
            try:
                shard=os.open(name,DIR,dir_fd=outbox)
                start=directory_stamp(os.fstat(shard))
                result=collector.receive(db,shard,source,symbol,binding)
                for key in ("accepted","duplicates","rejected"):
                    totals[key]+=result[key]
                end=directory_stamp(os.fstat(shard))
                # Never permanently seal a day by age. Late atomic publication
                # changes its directory stamp. An unstable or partially
                # rejected scan is left pending. Only use this for immutable,
                # atomically published spool packets.
                if not result['rejected'] and start==end and (today-day).days>=2:
                    seen=end
            except (ValueError,OSError):
                totals['rejected']+=1
            finally:
                if shard is not None:os.close(shard)
                with db:
                    db.execute("INSERT OR REPLACE INTO mt5_shard_checks VALUES(?,?,?,?)",
                               (source,name,seen,clock))
    except (ValueError,OSError):
        totals["rejected"]+=1
    finally:
        if outbox is not None:os.close(outbox)
        if root is not None:os.close(root)
    return totals


def refs(db,profile,kinds,floor,end,limit):
    keys=",".join("?" for _ in kinds)
    rows=db.execute(f"""SELECT r.epoch,r.seq,r.idx,c.body
      FROM collector_row_refs r JOIN collector_chunks c USING(source,symbol,epoch,seq)
      WHERE r.source=? AND r.symbol=? AND r.kind IN ({keys}) AND r.seen>=? AND r.seen<?
      ORDER BY r.seen DESC,r.epoch,r.seq,r.idx LIMIT ?""",
      (profile["source"],profile["symbol"],*kinds,floor,end,limit+1)).fetchall()
    out=[]
    cache={}
    for epoch,seq,i,body in rows[:limit]:
        if (epoch,seq) not in cache:cache[(epoch,seq)]=json.loads(body)
        out.append((f"{profile['source']}:{epoch}:{seq}:{i}",cache[(epoch,seq)][i]))
    return out,len(rows)>limit


def window(profile,floor,end):
    return max(floor,profile["clock_from"]),min(end,profile["clock_until"])


def summary(db,profile,clock):
    floor,end=window(profile,clock-STATS_DAYS*86400000,clock)
    if end<=floor:
        return dict(source=profile["source"],symbol=profile["symbol"],clock_current=False,
                    truncated=False,observed_deals=0,observed_entries=0,observed_exits=0,observed_reversals=0,
                    total_deals=None,profit=None,win_rate=None,motive=None,entry_events=[],gaps={})
    data,clipped=refs(db,profile,("deal","finance","gap"),floor,end,4000)
    return dict(observed.activity(data,profile["offset"],floor,end),source=profile["source"],symbol=profile["symbol"],
                truncated=clipped,clock_current=(end==clock),floor_ms=floor,until_ms=end)


def entry_context(db,profile,cut,clock):
    if type(cut) is not int or not profile["clock_from"]<cut<min(clock,profile["clock_until"]):
        raise ValueError("成交切点缺少已核对时钟")
    floor=max(profile["clock_from"],cut-observed.LOOKBACK_MS)
    end=min(clock,profile["clock_until"])
    trades,clip_trades=refs(db,profile,("deal",),floor,end,5000)
    # Only offer the actual recorded broker entry clock as a proxy, never infer
    # user's real decision time.
    confirmed=observed.activity(trades,profile["offset"],floor,end)
    at_anchor=any(r["at"]==cut for r in confirmed["entry_events"])
    if not at_anchor:
        raise ValueError("当前范围内没有对应的可回查开仓成交")
    bars,clipped=refs(db,profile,("bar",),floor,cut,2200)
    live,clip_live=refs(db,profile,("quote","developing"),max(floor,cut-3*3600000),cut,1800)
    return dict(observed.snapshots(bars+live,profile["source"],profile["symbol"],cut,profile["offset"],floor),
                truncated=clipped or clip_live or clip_trades)


def run(db,home,args,payload,api):
    if not isinstance(payload,dict):
        raise ValueError("交易收件命令无效")
    setup(db)
    mode=payload.get("mode")
    clock=api.now()
    result={"profiles":[],"summaries":[],"ingested":None,"context":None}
    if mode=="configure":
        register(db,home,payload,clock)
    elif mode=="disable":
        with db:
            db.execute("UPDATE mt5_profiles SET enabled=0 WHERE source=?",(payload.get("source"),))
    elif mode=="poll":
        if api.available(home)<max(256,args.reserve_mib)<<20:
            raise ValueError("资料库空间不足；交易收件未写入")
        results=[receive_profile(db,row,clock) for row in [
            dict(r) for r in db.execute("SELECT * FROM mt5_profiles WHERE enabled=1 ORDER BY source")
        ]]
        result["ingested"]={k:sum(o[k] for o in results) for k in ("accepted","duplicates","rejected","waiting")}
        return result
    elif mode=="context":
        row=db.execute("SELECT * FROM mt5_profiles WHERE source=?",(payload.get("source"),)).fetchone()
        if not row:
            raise ValueError("交易来源未知")
        result["context"]=entry_context(db,dict(row),payload.get("cut_ms"),clock)
        return result
    elif mode not in ("status","summary"):
        raise ValueError("交易收件命令无效")
    result["profiles"]=profiles(db)
    if mode=="summary":
        result["summaries"]=[summary(db,row,clock) for row in result["profiles"]]
    return result
