"""LifeLog's normalized, offline deal import. Never contacts a terminal or broker."""
import csv
import datetime as dt
import hashlib
import io
import os
import re
import stat

COLUMNS = "deal_id,order_id,position_id,source_time,symbol,side,entry,volume,price".split(",")
MAX_BYTES = 8 << 20
MAX_ROWS = 25000
ISO = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]{1,3})?(?:Z|[+-][0-9]{2}:[0-9]{2})")
SCHEMA = [
    """CREATE TABLE IF NOT EXISTS mt5_deals(source TEXT NOT NULL,deal_id TEXT NOT NULL,
        order_id TEXT NOT NULL,position_id TEXT NOT NULL,source_time TEXT NOT NULL,
        at INTEGER NOT NULL,offset_minutes INTEGER NOT NULL,symbol TEXT NOT NULL,
        side TEXT NOT NULL,entry TEXT NOT NULL,volume TEXT NOT NULL,price TEXT NOT NULL,
        PRIMARY KEY(source,deal_id))""",
    """CREATE INDEX IF NOT EXISTS mt5_deals_day ON mt5_deals(source,at,deal_id)""",
    """CREATE TABLE IF NOT EXISTS mt5_imports(source TEXT NOT NULL,sha256 TEXT NOT NULL,
        start INTEGER NOT NULL,end INTEGER NOT NULL,start_source TEXT NOT NULL,end_source TEXT NOT NULL,
        basis TEXT NOT NULL,complete INTEGER NOT NULL,received INTEGER NOT NULL,rows INTEGER NOT NULL,
        PRIMARY KEY(source,sha256,start_source,end_source,basis,complete))""",
    """CREATE INDEX IF NOT EXISTS mt5_imports_day ON mt5_imports(source,complete,start,end)""",
]

def parse_time(value):
    if not ISO.fullmatch(value) or value.endswith("-00:00"):
        raise ValueError("时间必须带明确偏移，精度最多毫秒")
    if value[-1] != "Z" and (int(value[-5:-3]) > 14 or int(value[-2:]) >= 60
                               or (int(value[-5:-3]) == 14 and int(value[-2:]))):
        raise ValueError("UTC 偏移超出范围")
    timestamp=dt.datetime.fromisoformat(value.replace("Z","+00:00"))
    diff=timestamp-dt.datetime(1970,1,1,tzinfo=dt.timezone.utc)
    return diff.days*86400000+diff.seconds*1000+diff.microseconds//1000, int(timestamp.utcoffset().total_seconds()//60)

def ident(s, optional=False):
    if (optional and s == "") or re.fullmatch(r"[1-9][0-9]{0,19}",s):
        return s
    raise ValueError("编号必须是正整数字符串")

def quantity(s):
    if not re.fullmatch(r"(?:0|[1-9][0-9]{0,14})(?:\.[0-9]{1,10})?",s):
        raise ValueError("价格和数量须使用十进制定点格式")
    if "." in s:
        s=s.rstrip("0").rstrip(".")
    if s=="0":
        raise ValueError("价格和数量应大于零")
    return s

def records(data, start, end):
    reader=csv.reader(io.StringIO(data.decode("utf-8-sig"),newline=""),strict=True)
    unique={}
    try:
        if next(reader,None)!=COLUMNS:
            raise ValueError("不支持此 CSV 表头，请使用 LifeLog 标准化格式")
        for i,row in enumerate(reader,2):
            if i>MAX_ROWS+1:
                raise ValueError("成交行数超出限制")
            try:
                deal,order,position,raw,symbol,side,entry,volume,price=row
                when,offset=parse_time(raw)
                if not start<=when<end:
                    raise ValueError("成交不在声明的区间内")
                if not (re.fullmatch(r"[a-zA-Z0-9_.#-]{1,32}",symbol) and
                        side in ("buy","sell") and entry in ("in","out","inout","out_by")):
                    raise ValueError("品种、方向或成交类型无效")
                key=ident(deal)
                parsed=(key,ident(order,True),ident(position,True),raw,when,offset,symbol,side,entry,
                        quantity(volume),quantity(price))
                if key in unique and unique[key]!=parsed:
                    raise ValueError("同一文件内成交编号冲突")
                unique[key]=parsed
            except (ValueError, OverflowError) as exc:
                raise ValueError(f"CSV 第 {i} 条记录：{exc}" if len(row)==9 else
                                 f"CSV 第 {i} 条记录：列数不符") from exc
    except csv.Error as exc:
        raise ValueError("CSV 结构不合法") from exc
    return unique

def read_csv(path):
    # Refuse pipes, links and nonregular files; read at most one bounded stream.
    with os.fdopen(os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK),"rb") as f:
        before=os.fstat(f.fileno())
        if not stat.S_ISREG(before.st_mode) or before.st_size>MAX_BYTES:
            raise ValueError("成交文件必须是 8 MiB 以内的普通 CSV")
        data=f.read(MAX_BYTES+1)
        after=os.fstat(f.fileno())
        if len(data)>MAX_BYTES or (before.st_size,before.st_mtime_ns,before.st_ctime_ns)!=(
            after.st_size,after.st_mtime_ns,after.st_ctime_ns) or len(data)!=after.st_size:
            raise ValueError("读取期间文件变化或过大")
        return data

def ingest(db,path,source,start_raw,end_raw,basis,complete,clock):
    if not re.fullmatch(r"[a-zA-Z][a-zA-Z0-9_-]{0,31}",source):
        raise ValueError("请给来源设一个字母开头、与账号无关的别名")
    if basis not in ("broker_statement","verified_manual"):
        raise ValueError("请选择时间偏移依据")
    start,_=parse_time(start_raw)
    end,_=parse_time(end_raw)
    if not 0<=start<end<=clock or end-start>366*86400000:
        raise ValueError("只能导入已结束的历史区间，每批最多 366 天")
    data=read_csv(path)
    rows=records(data,start,end)
    digest=hashlib.sha256(data).hexdigest()
    with db:
        db.execute("BEGIN IMMEDIATE")
        for sql in SCHEMA:
            db.execute(sql)
        # All-or-nothing: conflict never overwrites an existing fact or grants new coverage.
        if complete:
            prior=db.execute("SELECT deal_id FROM mt5_deals WHERE source=? AND at>=? AND at<?",(source,start,end))
            if any(r[0] not in rows for r in prior):
                raise ValueError("声明完整，但文件遗漏该区间已导入的成交；未写入本批")
        added=0
        for row in rows.values():
            old=db.execute("SELECT deal_id,order_id,position_id,source_time,at,offset_minutes,symbol,side,entry,volume,price"
                           " FROM mt5_deals WHERE source=? AND deal_id=?",(source,row[0])).fetchone()
            if old is None:
                if db.execute("""SELECT 1 FROM mt5_imports
                    WHERE source=? AND complete=1 AND start<=? AND end>? LIMIT 1""",
                    (source,row[4],row[4])).fetchone():
                    raise ValueError("补入成交与旧完整区间矛盾，未写入本批")
                added+=db.execute("INSERT INTO mt5_deals VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",(source,*row)).rowcount
            elif tuple(old)!=row:
                raise ValueError(f"成交编号 {row[0]} 已存在且内容不同，未写入本批")
        receipt=db.execute("INSERT OR IGNORE INTO mt5_imports VALUES(?,?,?,?,?,?,?,?,?,?)",
                 (source,digest,start,end,start_raw,end_raw,basis,int(complete),clock,len(rows))).rowcount
    return dict(source=source,sha256=digest,added=added,deduplicated=len(rows)-added,new_receipt=bool(receipt))

def exists(db):
    return bool(db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='mt5_imports'").fetchone())

def day(db,start,end,observed,include_deals=False,source=None,limit=200,offset=0):
    if not (1<=limit<=1000 and offset>=0):
        raise ValueError("分页范围无效")
    out={"source_mode":"offline_import","observed_app":bool(observed),"sources":[]}
    if not exists(db):
        return out
    for alias, in db.execute("SELECT DISTINCT source FROM mt5_imports ORDER BY source"):
        if source is not None and source!=alias:
            continue
        cursor=start
        for a,b in db.execute("""SELECT start,end FROM mt5_imports WHERE source=? AND complete=1
                                AND start<? AND end>? ORDER BY start,end""",(alias,end,start)):
            if a>cursor:
                break
            cursor=max(cursor,b)
            if cursor>=end:
                break
        # Partial rows are facts, but zero across an uncovered day remains unknown.
        total=db.execute("SELECT count(*) FROM mt5_deals WHERE source=? AND at>=? AND at<?",(alias,start,end)).fetchone()[0]
        covered=cursor>=end
        item=dict(source=alias,coverage="declared_complete" if covered else "not_complete",
                  imported_deals=total,total_deals=total if covered else None)
        if include_deals:
            item["deals"]=[dict(r) for r in db.execute("""SELECT * FROM mt5_deals WHERE source=? AND at>=? AND at<?
              ORDER BY at,deal_id LIMIT ? OFFSET ?""",(alias,start,end,limit,offset))]
            item["evidence"]=[dict(r) for r in db.execute("""SELECT sha256,start_source,end_source,basis,complete
              FROM mt5_imports WHERE source=? AND start<? AND end>? ORDER BY start,end,sha256,start_source,end_source,basis,complete
              LIMIT ? OFFSET ?""",(alias,end,start,limit,offset))]
        out["sources"].append(item)
    return out
