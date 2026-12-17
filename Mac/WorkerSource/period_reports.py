"""Encrypted-vault periodic reports: append-only revisions and resumable jobs."""
import contextlib
import datetime as dt
import hashlib
import json
import re
import sqlite3
import uuid

PERIODS=("day","week","month","quarter","year")
NOW8=dt.timezone(dt.timedelta(hours=8))
EPOCH=dt.date(1970,1,1)
DAY=86_400_000
TZ_SHIFT=28_800_000
FORMAT=1
PROOF_VERSION=1
MAX_BODY=2<<20
MAX_REFS=90_000
MAX_SEED=8
MAX_DIRTY=8
MAX_RETRY=5
OLDEST_CLAIM_INTERVAL=4
LEASE_MS=180_000
HEX=re.compile(r"[a-f0-9]{64}\Z")
DAY_RX=re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}\Z")


class ProofLimit(ValueError):
    pass


@contextlib.contextmanager
def transaction(con,write=False):
    owned=not con.in_transaction
    if owned:con.execute("BEGIN IMMEDIATE" if write else "BEGIN")
    try:
        yield
        if owned:
            if write:con.commit()
            else:con.rollback()
    except BaseException:
        if owned:con.rollback()
        raise


def check(value,msg="周期报告请求无效"):
    if not value:raise ValueError(msg)


def encoded(obj):
    return json.dumps(obj,sort_keys=True,separators=(",",":"),ensure_ascii=False,allow_nan=False)


def digest(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def day(text):
    check(isinstance(text,str) and DAY_RX.fullmatch(text))
    out=dt.date.fromisoformat(text)
    check(1970<=out.year<=2100)
    return out


def index(value):
    return (value-EPOCH).days


def date_at(number):
    return EPOCH+dt.timedelta(days=number)


def local_date(ms):
    return dt.datetime.fromtimestamp(ms/1000,NOW8).date()


def exists(con,t):
    return con.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",(t,)).fetchone() is not None


def visible_range(period,first,last,category,device,compare):
    return dict(period=period,first=first.isoformat(),last=last.isoformat(),
                category=category,device=device,compare=compare)


def schema(con):
    # Individual DDL statements, not executescript: no implicit import commit.
    statements=[
        """CREATE TABLE IF NOT EXISTS ll_report_meta_v2(
           id INTEGER PRIMARY KEY CHECK(id=1),epoch INTEGER NOT NULL,cursor INTEGER NOT NULL,
           seeded INTEGER NOT NULL,review_armed INTEGER NOT NULL)""",
        """CREATE TABLE IF NOT EXISTS ll_report_integrity_v2(id INTEGER PRIMARY KEY CHECK(id=1),floor INTEGER NOT NULL)""",
        "INSERT OR IGNORE INTO ll_report_integrity_v2 VALUES(1,0)",
        """CREATE TABLE IF NOT EXISTS ll_report_days_v2(
           d INTEGER PRIMARY KEY,epoch INTEGER NOT NULL,pending INTEGER NOT NULL)""",
        """CREATE TABLE IF NOT EXISTS ll_period_reports_v2(
           report_id TEXT PRIMARY KEY,scope TEXT NOT NULL,period TEXT NOT NULL,first TEXT NOT NULL,last TEXT NOT NULL,
           revision INTEGER NOT NULL,statistics_version INTEGER,generated_ms INTEGER,evidence_sha256 TEXT,
           snapshot_sha256 TEXT NOT NULL,legacy INTEGER NOT NULL,source_epoch INTEGER NOT NULL,
           dep_first INTEGER NOT NULL,dep_last INTEGER NOT NULL,settings TEXT NOT NULL,
           payload TEXT NOT NULL, UNIQUE(scope,revision))""",
        """CREATE INDEX IF NOT EXISTS ll_period_reports_lookup_v2 ON ll_period_reports_v2(period,first,last,revision)""",
        """CREATE INDEX IF NOT EXISTS ll_period_dependencies_v2 ON ll_period_reports_v2(dep_first,dep_last,scope)""",
        """CREATE TABLE IF NOT EXISTS ll_period_report_refs_v2(
           report_id TEXT NOT NULL,day TEXT NOT NULL,role TEXT NOT NULL,id TEXT NOT NULL,occurrence TEXT NOT NULL,details TEXT NOT NULL,
           PRIMARY KEY(report_id,day,role,id,occurrence))""",
        """CREATE TABLE IF NOT EXISTS ll_report_attest_r2(
           report_id TEXT PRIMARY KEY,input_sha256 TEXT NOT NULL,checked_epoch INTEGER NOT NULL)""",
        """CREATE TABLE IF NOT EXISTS ll_period_report_jobs_v2(
           job_id TEXT PRIMARY KEY,settings TEXT NOT NULL,due INTEGER NOT NULL,requested_epoch INTEGER NOT NULL,
           attempts INTEGER NOT NULL,state TEXT NOT NULL,lease INTEGER NOT NULL,token TEXT,last_code TEXT)""",
        """CREATE INDEX IF NOT EXISTS ll_period_jobs_pick_v2 ON ll_period_report_jobs_v2(state,due)""",
        """CREATE TABLE IF NOT EXISTS ll_report_scheduler_r1(
          id INTEGER PRIMARY KEY CHECK(id=1),claims INTEGER NOT NULL)""",
        "INSERT OR IGNORE INTO ll_report_meta_v2 VALUES(1,0,0,0,0)",
    ]
    for sql in statements:con.execute(sql)


def trigger_stamp(select):
    # Store the privacy/clock invalidation independently of job requeue; the
    # durable freshness epoch is never cleared when a report is regenerated.
    return ("INSERT OR REPLACE INTO ll_report_days_v2 "
            "SELECT d+offs, (SELECT epoch FROM ll_report_meta_v2 WHERE id=1),1 "
            f"FROM ({select}), (SELECT -1 AS offs UNION ALL SELECT 0 UNION ALL SELECT 1) WHERE d+offs>=0;")


def initial_capture(con):
    return con.execute("SELECT 1 FROM ll_period_reports_v2 WHERE legacy=0 LIMIT 1").fetchone() is None


def invalidate(con,review_armed):
    # A lost trigger/fence leaves an unobservable interval. Recreating the
    # trigger is not proof nothing changed while it was absent.
    con.execute("""UPDATE ll_report_meta_v2 SET epoch=epoch+1,cursor=0,seeded=0,review_armed=? WHERE id=1""",
                (int(review_armed),))
    epoch=con.execute("SELECT epoch FROM ll_report_meta_v2 WHERE id=1").fetchone()[0]
    con.execute("UPDATE ll_report_integrity_v2 SET floor=? WHERE id=1",(epoch,))
    con.execute("UPDATE ll_report_days_v2 SET epoch=?,pending=1",(epoch,))


def arm(con,missing_fence=False):
    subscribed=bool(con.execute("SELECT review_armed FROM ll_report_meta_v2 WHERE id=1").fetchone()[0])
    previous={f"ll_period_items_{e}_v2" for e in ("insert","update","delete")}
    if subscribed:previous|={f"ll_period_review_{e}_v2" for e in ("insert","update","delete")}
    has_review=exists(con,"ll_review")
    active={r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='trigger' AND name LIKE 'll_period_%_v2'")}
    if not initial_capture(con) and (missing_fence or not previous<=active or subscribed and not has_review):
        invalidate(con,subscribed and has_review)
    calc=lambda expression:f"SELECT CAST(({expression}+{TZ_SHIFT})/{DAY} AS INTEGER) AS d"
    for event,versions in (("INSERT",["NEW"]),("UPDATE",["OLD","NEW"]),("DELETE",["OLD"])):
        body="UPDATE ll_report_meta_v2 SET epoch=epoch+1 WHERE id=1;"
        body+= "".join(trigger_stamp(calc(v+".at")) for v in versions)
        con.execute(f"CREATE TRIGGER IF NOT EXISTS ll_period_items_{event.lower()}_v2 AFTER {event} ON items BEGIN {body} END")
    if not exists(con,"ll_review"):
        return
    if not con.execute("SELECT review_armed FROM ll_report_meta_v2 WHERE id=1").fetchone()[0]:
        # A review table may be created after the first report. Mark existing
        # reviewed days on arming, so earlier snapshots are not revived.
        con.execute("UPDATE ll_report_meta_v2 SET epoch=epoch+1,review_armed=1 WHERE id=1")
        con.execute(trigger_stamp(f"SELECT DISTINCT CAST((items.at+{TZ_SHIFT})/{DAY} AS INTEGER) AS d FROM items JOIN ll_review r ON r.id=items.id"))
    for event,versions in (("INSERT",["NEW"]),("UPDATE",["OLD","NEW"]),("DELETE",["OLD"])):
        body="UPDATE ll_report_meta_v2 SET epoch=epoch+1 WHERE id=1;"
        for v in versions:
            body+=trigger_stamp(f"SELECT CAST((at+{TZ_SHIFT})/{DAY} AS INTEGER) AS d FROM items WHERE id={v}.id")
        con.execute(f"CREATE TRIGGER IF NOT EXISTS ll_period_review_{event.lower()}_v2 AFTER {event} ON ll_review BEGIN {body} END")


def verify_armed(con):
    needed={f"ll_period_items_{e}_v2" for e in ("insert","delete","update")}
    if exists(con,"ll_review"):
        if not con.execute("SELECT review_armed FROM ll_report_meta_v2 WHERE id=1").fetchone()[0]:
            return False
        needed|={f"ll_period_review_{e}_v2" for e in ("insert","delete","update")}
    actual={r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='trigger' AND name LIKE 'll_period_%_v2'")}
    return needed<=actual


def legacy_rows(con):
    if not exists(con,"ll_period_reports_v1"):
        return ()
    return con.execute("""SELECT period,first,last,sha,payload FROM ll_period_reports_v1
                          WHERE typeof(payload)='text' AND length(payload)<=? LIMIT 16""",(MAX_BODY,)).fetchall()


def legacy_info(row):
    period,a,b,stamp,raw=row
    if period not in PERIODS or not isinstance(raw,str) or len(raw.encode())>MAX_BODY:return None
    try:
        first,last=day(a),day(b)
        if last<first or (last-first).days>366:return None
        proof=digest(raw)
        return dict(report_id=digest(encoded(["legacy-v1",period,a,b,proof])),period=period,first=a,last=b,
                    revision=1,statistics_version=None,generated_ms=None,evidence_sha256=None,
                    snapshot_sha256=proof,latest=True,legacy=True),visible_range(period,first,last,"","",False),raw
    except (ValueError,UnicodeError):return None


def migrate(con):
    # Preserve original v1 byte-for-byte, including objects that do not
    # validate. A v1 entry never becomes a publicly readable v2 report.
    for row in legacy_rows(con):
        result=legacy_info(row)
        if result is None:continue
        m,cfg,raw=result
        scope=digest(encoded(cfg))
        con.execute("""INSERT OR IGNORE INTO ll_period_reports_v2 VALUES(?,?,?,?,?,?,NULL,NULL,NULL,?,1,0,?,?,?,?)""",
                    (m["report_id"],scope,m["period"],m["first"],m["last"],1,m["snapshot_sha256"],
                     index(day(m["first"])),index(day(m["last"])),encoded(cfg),raw))


def prepare(con):
    missing_fence=exists(con,"ll_period_reports_v2") and not exists(con,"ll_report_integrity_v2")
    schema(con);arm(con,missing_fence);migrate(con)
    # Old resource-bound jobs can now publish labeled partial snapshots.
    installed=con.execute("INSERT OR IGNORE INTO ll_report_scheduler_r1 VALUES(1,0)").rowcount
    if installed:
        con.execute("""UPDATE ll_period_report_jobs_v2 SET state='queued',attempts=0,lease=0,token=NULL,last_code=NULL
                       WHERE state='failed' AND last_code='source_bound'""")


def lookup_config(stats,payload):
    period=payload.get("period")
    check(period in PERIODS)
    if "first" in payload or "last" in payload:
        a,b=day(payload.get("first")),day(payload.get("last"))
        check((a,b)==stats.selected_period(period,a),"报告日期不匹配其固定周期")
    else:
        a,b=stats.selected_period(period,day(payload.get("anchor")))
    category,device=stats.filters(payload)
    compare=payload.get("compare",False)
    check(type(compare) is bool and 1970<=a.year<=b.year<=2100)
    return visible_range(period,a,b,category,device,compare)


class Evidence:
    def __init__(self):
        self.rows=[]
        self.seen=set()
        self.indexed_days=[]
        self.limited=False

    def record(self,key,role,ids,detail):
        for i,ident in enumerate(ids):
            check(isinstance(ident,str) and 1<=len(ident)<=100,"周期报告证据编号异常")
            occurrence=digest(encoded([ids,detail,i]))[:32]
            item=(key,role,ident,occurrence)
            if item in self.seen:continue
            if len(self.rows)>=MAX_REFS:raise ProofLimit("reference_budget")
            self.seen.add(item)
            self.rows.append((*item,encoded(detail)))

    def receive(self,key,sessions,points,signals):
        if self.limited:return
        start=len(self.rows)
        try:
            self._day(key,sessions,points,signals)
        except ProofLimit:
            # Either index a whole scanned day or none of that day. Never
            # count a truncated day's retained prefix as complete evidence.
            for row in self.rows[start:]:self.seen.remove(row[:4])
            del self.rows[start:]
            self.limited=True
        else:
            self.indexed_days.append(key)

    def _day(self,key,sessions,points,signals):
        for row in sessions:
            a,b=row["refs"]
            info=dict(start_ms=row["start_ms"],end_ms=row["end_ms"],device=row["device"],
                      categories=row["categories"],basis=row["classification_basis"])
            self.record(key,"interval_open",[a],dict(info,paired_id=b))
            self.record(key,"interval_close",[b],dict(info,paired_id=a))
        for row in points:
            self.record(key,"event",row["refs"],dict(record_kind=row["kind"],at=row["start_ms"],
                        device=row["device"],categories=row["categories"],basis=row["classification_basis"]))
        for row in signals:
            self.record(key,"quality_"+row["kind"],row.get("refs",()),
                        dict(device=row["device"],categories=row["categories"]))

    def complete(self):
        self.rows.sort()
        # Stream the same canonical JSON array instead of allocating a second
        # potentially large serialized copy of the full proof in memory.
        sha=hashlib.sha256(f"[{PROOF_VERSION},[".encode())
        for i,row in enumerate(self.rows):
            if i:sha.update(b",")
            sha.update(encoded(row).encode())
        sha.update(b"]]")
        return sha.hexdigest()


def day_segments(days):
    ranges=[]
    for cur in sorted(day(x) for x in set(days)):
        key=cur.isoformat()
        if ranges and cur==day(ranges[-1]["through"])+dt.timedelta(days=1):
            ranges[-1]["through"]=key
        else:
            ranges.append(dict(**{"from":key,"through":key}))
    return ranges


def source_digest(con,refs):
    """Bind the full cited sources, including text outside the rendered samples.
    A neighbouring-day epoch is an invalidation hint, not a revision number.
    Do not persist another copy of source text in the receipt.
    """
    keys=sorted({r[2] for r in refs})
    sha=hashlib.sha256(b'cp40-report-source-v1')
    review=exists(con,"ll_review")
    extra=",coalesce(r.state,''),coalesce(r.correction,'')" if review else ",'',''"
    join=" LEFT JOIN ll_review r ON r.id=i.id " if review else ""
    for start in range(0,len(keys),256):
        batch=keys[start:start+256]
        sql=("SELECT i.id,i.at,i.app,i.kind,i.device,i.origin,i.precision,i.flags,"
             "i.source,i.digest,i.ext,i.body"+extra+" FROM items i"+join+
             " WHERE i.id IN ("+",".join("?" for _ in batch)+") ORDER BY i.id")
        rows=con.execute(sql,batch)
        for key in batch:
            row=rows.fetchone()
            check(row and row[0]==key,"report_input_changed")
            sha.update(encoded(tuple(row)).encode());sha.update(b"\n")
    return sha.hexdigest()


def compute(con,stats,api,cfg):
    first,last=day(cfg["first"]),day(cfg["last"])
    proof=Evidence()
    with transaction(con):
        source_epoch=con.execute("SELECT epoch FROM ll_report_meta_v2 WHERE id=1").fetchone()[0]
        out=stats.span(con,api,first,last,cfg["category"],cfg["device"],0,provenance=proof.receive)
        out['mode']='report';out['period']=cfg["period"]
        p=first
        prev=None
        if cfg["compare"]:
            a,b=stats.previous_period(cfg["period"],first,last)
            if a.year>=1970:
                prev=stats.span(con,api,a,b,cfg["category"],cfg["device"],0,provenance=proof.receive)
                p=min(a,first)
        out['report']=stats.report(con,api,out,cfg["period"],first,last,cfg["category"],cfg["device"],cfg["compare"],previous=prev)
        limits=[]
        if out["truncated"]:limits.append("current_statistics_bound")
        if prev and prev["truncated"]:limits.append("prior_statistics_bound")
        if proof.limited:limits.append("reference_bound")
        evidence=proof.complete()
        for fact in out["report"]["facts"]:
            roles={"interval_open","interval_close"} if fact["label"]=="已观测前台区间并集" else {"event"}
            # Inline links are sample links; the bounded index is separately paged.
            fact["refs"]=list(dict.fromkeys(row[2] for row in proof.rows if row[1] in roles and cfg["first"]<=row[0]<=cfg["last"]))[:32]
            if not limits:
                fact["full_reference_role"]="duration" if "interval_open" in roles else "events"
        info=out["report"]
        info["evidence_index"]=dict(version=PROOF_VERSION,sha256=evidence,items=len(proof.rows),
             status="partial" if limits else "complete",reasons=limits.copy(),indexed_days=len(set(proof.indexed_days)),
             indexed_ranges=day_segments(proof.indexed_days),
             basis="indexed_days_only" if limits else "complete_for_report_inputs_within_engine_bounds")
        info["coverage_limits"]=limits
        info["model_observations"]=dict(status="not_generated",observations=[])
        info["markdown"]+="\n证据索引："+evidence+("（部分；仅列出已完整索引的日期）。\n" if limits else "（详细来源保存在本机资料库）。\n")
        if limits:
            info["markdown"]+="部分结果：达到本地扫描或证据上限。前台时长仅为已观测，未完整索引的日期不可逐条核对；原始记录保留。\n"
        out["quality"]={k:v for k,v in out["quality"].items() if k not in ("cache_hits","rows_examined")}
        def content():
            info.pop("digest",None)
            info["digest"]=digest(encoded(info))
            return encoded(out)
        raw=content()
        if len(raw.encode())>MAX_BODY:
            # Keep aggregate facts, coverage counters, and indexed provenance.
            # Daily comparison pair lists can be recovered using local stats;
            # do not silently return a clipped list as coverage-complete.
            limits.append("report_detail_bound")
            out["days"]=[]
            info["evidence_index"]["indexed_ranges"]=[]
            if info["comparison"]:
                info["comparison"]["matched"]["paired_days"]=[]
            info["markdown"]+="正文大小受限：省略逐日行与成对日期列表；可按日期查询本地统计和已索引来源。\n"
            raw=content()
            if len(raw.encode())>MAX_BODY:raise ProofLimit("report_size")
        inputs=source_digest(con,proof.rows)
    return raw,proof.rows,evidence,source_epoch,index(p),index(last),inputs


def changed(con,low,high,epoch):
    if not exists(con,"ll_report_integrity_v2"):return True
    floor=con.execute("SELECT floor FROM ll_report_integrity_v2 WHERE id=1").fetchone()
    if floor is None or floor[0]>epoch:return True
    return con.execute("SELECT 1 FROM ll_report_days_v2 WHERE d BETWEEN ? AND ? AND epoch>? LIMIT 1",(low,high,epoch)).fetchone() is not None


def store(con,cfg,stats,built,now):
    raw,refs,evidence,epoch,low,high,inputs=built
    if not verify_armed(con) or changed(con,low,high,epoch):
        raise ValueError("report_input_changed")
    settings=encoded(cfg);scope=digest(settings);checksum=digest(raw)
    prev=con.execute("""SELECT report_id,revision,statistics_version,snapshot_sha256,legacy,source_epoch,evidence_sha256,payload
                        FROM ll_period_reports_v2 WHERE scope=? ORDER BY revision DESC LIMIT 1""",(scope,)).fetchone()
    if (prev and not prev[4] and prev[2]==stats.VERSION and prev[3]==checksum
            and prev[6]==evidence and prev[7]==raw):
        prior=con.execute("SELECT input_sha256,checked_epoch FROM ll_report_attest_r2 WHERE report_id=?",
                          (prev[0],)).fetchone()
        floor=con.execute("SELECT floor FROM ll_report_integrity_v2 WHERE id=1").fetchone()[0]
        # A broken trigger or a pre-upgrade snapshot with unobserved edits
        # cannot be certified retroactively. Keep it historical instead.
        valid=(prior[0]==inputs and prior[1]>=floor if prior else not changed(con,low,high,prev[5]))
        if valid and (not prior or prior[1]!=epoch):
            saved=con.execute("""SELECT day,role,id,occurrence,details FROM ll_period_report_refs_v2
                                 WHERE report_id=? ORDER BY day,role,id,occurrence""",(prev[0],))
            valid=all(tuple(saved.fetchone() or ())==row for row in refs) and saved.fetchone() is None
        if valid:
            if not prior or prior[1]!=epoch:
                con.execute("INSERT OR REPLACE INTO ll_report_attest_r2 VALUES(?,?,?)",(prev[0],inputs,epoch))
            return prev[0],False,checksum
    rev=prev[1]+1 if prev else 1
    ident=digest(encoded([FORMAT,scope,rev,checksum,evidence]))
    con.execute("INSERT INTO ll_period_reports_v2 VALUES(?,?,?,?,?,?,?,?,?,?,0,?,?,?,?,?)",
                (ident,scope,cfg["period"],cfg["first"],cfg["last"],rev,stats.VERSION,now,evidence,
                 checksum,epoch,low,high,settings,raw))
    con.executemany("INSERT INTO ll_period_report_refs_v2 VALUES(?,?,?,?,?,?)",((ident,*row) for row in refs))
    con.execute("INSERT INTO ll_report_attest_r2 VALUES(?,?,?)",(ident,inputs,epoch))
    return ident,True,checksum


def publish(con,stats,api,payload):
    check(set(payload)<=set(("mode","period","anchor","first","last","category","device","compare","limit")))
    cfg=lookup_config(stats,payload)
    with transaction(con,True):prepare(con)
    built=compute(con,stats,api,cfg)
    with transaction(con,True):ident,rebuilt,checksum=store(con,cfg,stats,built,api.now())
    return dict(rebuilt=rebuilt,sha256=checksum,period=cfg["period"],report_id=ident)


META=("report_id","period","first","last","revision","statistics_version","generated_ms",
      "evidence_sha256","snapshot_sha256","legacy","latest")
META_SQL="r.report_id,r.period,r.first,r.last,r.revision,r.statistics_version,r.generated_ms,r.evidence_sha256,r.snapshot_sha256,r.legacy,NOT EXISTS(SELECT 1 FROM ll_period_reports_v2 s WHERE s.scope=r.scope AND s.revision>r.revision)"


def item(row):
    out=dict(zip(META,row))
    out["latest"]=bool(out["latest"]);out["legacy"]=bool(out["legacy"])
    return out


def page(payload,default,maximum):
    n,x=payload.get("limit",default),payload.get("offset",0)
    check(type(n) is int and 1<=n<=maximum and type(x) is int and 0<=x<=1_000_000)
    return n,x


def history(con,payload):
    check(set(payload)<=set(("mode","period","from","through","limit","offset")))
    n,x=page(payload,20,100)
    p=payload.get("period")
    check(p is None or p in PERIODS)
    a=day(payload["from"]).isoformat() if "from" in payload else "1970-01-01"
    b=day(payload["through"]).isoformat() if "through" in payload else "2100-12-31"
    check(a<=b)
    if exists(con,"ll_period_reports_v2"):
        rows=con.execute(f"""SELECT {META_SQL} FROM ll_period_reports_v2 r
            WHERE (? IS NULL OR r.period=?) AND r.first<=? AND r.last>=?
            ORDER BY r.last DESC,r.first DESC,r.revision DESC,r.report_id LIMIT ? OFFSET ?""",(p,p,b,a,n+1,x)).fetchall()
        return dict(items=list(map(item,rows[:n])),has_more=len(rows)>n)
    legacy=[result[0] for row in legacy_rows(con) if (result:=legacy_info(row)) is not None
            and (p is None or result[0]["period"]==p) and result[0]["first"]<=b and result[0]["last"]>=a]
    legacy.sort(key=lambda e:(e["last"],e["first"],e["period"]),reverse=True)
    return dict(items=legacy[x:x+n],has_more=len(legacy)>x+n)


def fetch(con,stats,ident):
    check(isinstance(ident,str) and HEX.fullmatch(ident))
    if not exists(con,"ll_period_reports_v2"):
        for row in legacy_rows(con):
            result=legacy_info(row)
            if result and result[0]["report_id"]==ident:return result[0],"legacy_unverified",None
        raise ValueError("未找到报告版本")
    row=con.execute(f"""SELECT {META_SQL},r.payload,r.source_epoch,r.dep_first,r.dep_last
                        FROM ll_period_reports_v2 r WHERE r.report_id=?""",(ident,)).fetchone()
    check(row is not None,"未找到报告版本")
    m=item(row[:len(META)])
    if m["legacy"]:return m,"legacy_unverified",None
    raw,epoch,low,high=row[len(META):]
    if exists(con,"ll_report_attest_r2"):
        receipt=con.execute("SELECT checked_epoch FROM ll_report_attest_r2 WHERE report_id=?",(ident,)).fetchone()
        if receipt:epoch=receipt[0]
    if (m["statistics_version"]!=stats.VERSION or not verify_armed(con) or changed(con,low,high,epoch)
            or digest(raw)!=m["snapshot_sha256"]):
        return m,"stale",None
    return m,"available",json.loads(raw)


def read_report(con,stats,payload):
    check(set(payload)=={"mode","report_id"})
    m,status,body=fetch(con,stats,payload["report_id"])
    result=dict(item=m,status=status)
    if body is not None:
        proof=body["report"]["evidence_index"]
        result.update(report=body,proof=dict(snapshot_sha256=m["snapshot_sha256"],evidence_sha256=m["evidence_sha256"],
                    items=proof["items"],status=proof.get("status","complete"),reasons=proof.get("reasons",[]),
                    indexed_days=proof.get("indexed_days")))
    return result


def proof_page(con,stats,payload):
    check(set(payload)<=set(("mode","report_id","day","limit","offset")))
    n,x=page(payload,50,200)
    m,status,body=fetch(con,stats,payload.get("report_id"))
    if status!="available":return dict(status=status,refs=[],has_more=False)
    key=day(payload["day"]).isoformat() if "day" in payload else None
    rows=con.execute("""SELECT day,id,role,occurrence,details FROM ll_period_report_refs_v2 WHERE report_id=? AND (? IS NULL OR day=?)
          ORDER BY day,role,id,occurrence LIMIT ? OFFSET ?""",(m["report_id"],key,key,n+1,x)).fetchall()
    return dict(status=status,refs=[dict(day=d,id=i,role=r,occurrence=occ,details=json.loads(extra))
                                  for d,i,r,occ,extra in rows[:n]],
                evidence_sha256=m["evidence_sha256"],has_more=len(rows)>n,
                index_status=body["report"]["evidence_index"].get("status","complete"))


def seed(con,clock,stats):
    row=con.execute("SELECT epoch,cursor,seeded FROM ll_report_meta_v2 WHERE id=1").fetchone()
    epoch,cursor,done=row
    if done:return
    for _ in range(MAX_SEED):
        event=con.execute("SELECT at FROM items WHERE at>=? AND at<? ORDER BY at LIMIT 1",
                          (cursor,clock+1)).fetchone()
        if not event:
            con.execute("UPDATE ll_report_meta_v2 SET seeded=1 WHERE id=1")
            break
        key=index(local_date(event[0]))
        check(key>=0,"报告起始日超出历史范围")
        con.execute("INSERT OR IGNORE INTO ll_report_days_v2 VALUES(?,?,1)",(key,epoch))
        cursor=(key+1)*DAY-TZ_SHIFT
        con.execute("UPDATE ll_report_meta_v2 SET cursor=? WHERE id=1",(cursor,))


def queue_one(con,stats,key,epoch):
    d=date_at(key)
    if not 1970<=d.year<=2100:
        con.execute("UPDATE ll_report_days_v2 SET pending=0 WHERE d=?",(key,))
        return
    for period in PERIODS:
        a,b=stats.selected_period(period,d)
        if not 1970<=a.year<=b.year<=2100:continue
        cfg=visible_range(period,a,b,"","",False)
        settings=encoded(cfg);job=digest(settings)
        # Periods end at local midnight. No daily preview job overwrites
        # the last historical version of an incomplete live period.
        due=(index(b)+1)*DAY-TZ_SHIFT
        con.execute("""INSERT INTO ll_period_report_jobs_v2 VALUES(?,?,?, ?,0,'queued',0,NULL,NULL)
            ON CONFLICT(job_id) DO UPDATE SET due=excluded.due,requested_epoch=excluded.requested_epoch,
                attempts=0,state='queued',lease=0,token=NULL,last_code=NULL
            WHERE ll_period_report_jobs_v2.requested_epoch<excluded.requested_epoch""",(job,settings,due,epoch))
    # Preserve scope, comparison windows and filters for already-published
    # reports. A prior-period correction can change a later report even when
    # the changed day is outside that report's displayed range.
    con.execute("""INSERT INTO ll_period_report_jobs_v2
        SELECT scope,settings,(max(dep_last)+1)*?-?, ?,0,'queued',0,NULL,NULL FROM ll_period_reports_v2
        WHERE legacy=0 AND dep_first<=? AND dep_last>=? AND source_epoch<?
        GROUP BY scope,settings
        ON CONFLICT(job_id) DO UPDATE SET due=excluded.due,requested_epoch=excluded.requested_epoch,
             attempts=0,state='queued',lease=0,token=NULL,last_code=NULL
        WHERE ll_period_report_jobs_v2.requested_epoch<excluded.requested_epoch""",
        (DAY,TZ_SHIFT,epoch,key,key,epoch))
    con.execute("UPDATE ll_report_days_v2 SET pending=0 WHERE d=? AND epoch=?",(key,epoch))


def queue_dirty(con,stats,clock):
    rows=con.execute("SELECT d,epoch FROM ll_report_days_v2 WHERE pending=1 ORDER BY d LIMIT ?",(MAX_DIRTY,)).fetchall()
    for key,epoch in rows:queue_one(con,stats,key,epoch)


def counts(con):
    pending=con.execute("SELECT count(*) FROM ll_period_report_jobs_v2 WHERE state IN ('queued','running','retry')").fetchone()[0]
    failed=con.execute("SELECT count(*) FROM ll_period_report_jobs_v2 WHERE state='failed'").fetchone()[0]
    return dict(pending=pending,failed=failed)


def retry(con,clock):
    with transaction(con,True):
        prepare(con)
        con.execute("UPDATE ll_period_report_jobs_v2 SET state='queued',attempts=0,due=?,lease=0,token=NULL,last_code=NULL WHERE state IN ('retry','failed')",(clock,))
        return dict(counts(con),state="queued",processed=0)


def tick(con,stats,api):
    clock=api.now()
    with transaction(con,True):
        prepare(con);seed(con,clock,stats)
        # Prioritize the most recent completed-day window so a long first
        # historical backfill cannot hide yesterday's daily report.
        prev=index(local_date(clock))-1
        con.execute("INSERT OR IGNORE INTO ll_report_days_v2 VALUES(?,0,1)",(prev,))
        queue_dirty(con,stats,clock)
        latest=con.execute("SELECT d,epoch FROM ll_report_days_v2 WHERE d=? AND pending=1",(prev,)).fetchone()
        if latest:queue_one(con,stats,latest[0],latest[1])
        con.execute("""UPDATE ll_period_report_jobs_v2 SET state='failed',lease=0,token=NULL,last_code='worker_interrupted'
                    WHERE state='running' AND lease<=? AND attempts>=?""",(clock,MAX_RETRY))
        claims=con.execute("SELECT claims FROM ll_report_scheduler_r1 WHERE id=1").fetchone()[0]
        oldest=(claims+1)%OLDEST_CLAIM_INTERVAL==0
        priority="due ASC" if oldest else "due DESC"
        # Persist the quota across restart and between workers. Failed,
        # not-yet-due and unexpired jobs are never eligible for either lane.
        job=con.execute(f"""SELECT job_id,settings,attempts FROM ll_period_report_jobs_v2
          WHERE (state IN ('queued','retry') AND due<=?) OR (state='running' AND lease<=?)
          ORDER BY {priority},
                   CASE json_extract(settings,'$.period') WHEN 'day' THEN 0 WHEN 'week' THEN 1
                     WHEN 'month' THEN 2 WHEN 'quarter' THEN 3 ELSE 4 END,job_id LIMIT 1""",(clock,clock)).fetchone()
        if not job:return dict(counts(con),state="idle",processed=0)
        con.execute("UPDATE ll_report_scheduler_r1 SET claims=? WHERE id=1",((claims+1)%OLDEST_CLAIM_INTERVAL,))
        key,settings,attempts=job;token=uuid.uuid4().hex
        con.execute("UPDATE ll_period_report_jobs_v2 SET state='running',lease=?,token=?,attempts=attempts+1 WHERE job_id=?",
                    (clock+LEASE_MS,token,key))
    cfg=json.loads(settings)
    try:
        built=compute(con,stats,api,cfg)
        with transaction(con,True):
            active=con.execute("SELECT 1 FROM ll_period_report_jobs_v2 WHERE job_id=? AND token=? AND lease>?",(key,token,api.now())).fetchone()
            if not active:return dict(counts(con),state="retry",processed=0)
            ident,_,_=store(con,cfg,stats,built,api.now())
            con.execute("UPDATE ll_period_report_jobs_v2 SET state='done',lease=0,token=NULL,last_code=NULL WHERE job_id=? AND token=?",
                        (key,token))
            return dict(counts(con),state="published",report_id=ident,processed=1)
    except (ProofLimit,sqlite3.Error,ValueError,OSError) as exc:
        code="source_bound" if isinstance(exc,ProofLimit) else "retryable_source_or_store"
        stop=isinstance(exc,ProofLimit) or attempts+1>=MAX_RETRY
        with transaction(con,True):
            after=api.now()+min(30_000*(2**attempts),900_000)
            con.execute("""UPDATE ll_period_report_jobs_v2 SET state=?,due=?,lease=0,token=NULL,last_code=?
                          WHERE job_id=? AND token=?""",("failed" if stop else "retry",after,code,key,token))
            return dict(counts(con),state="blocked" if stop else "retry",processed=1,reason=code)


def run(con,stats,api,payload):
    mode=payload["mode"]
    if mode=="publish":return publish(con,stats,api,payload)
    if mode=="report_history":return history(con,payload)
    if mode=="report_read":return read_report(con,stats,payload)
    if mode=="report_proof":return proof_page(con,stats,payload)
    check(set(payload)=={"mode"})
    if mode=="report_tick":return tick(con,stats,api)
    if mode=="report_retry":return retry(con,api.now())
    raise ValueError("周期报告模式无效")
