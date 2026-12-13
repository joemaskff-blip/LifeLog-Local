#!/usr/bin/env python3
"""LifeLog: one-shot, offline worker. All writes stay outside the inbox."""
import argparse
import collections
import contextlib
import datetime as dt
import errno
import hashlib
import html
import json
import os
from pathlib import Path
import re
import shutil
import sqlite3
import stat
import sys
import tempfile
import time
import uuid

CN = dt.timezone(dt.timedelta(hours=8))
EPOCH = dt.datetime(1970,1,1,tzinfo=dt.timezone.utc)
FORMAT = "%Y%m%d_%H%M%S_%f"
STAMP = r"(\d{8}_\d{6}_\d{3})"
EVENT = re.compile(r"(open|close|notify|share|voice)_" + STAMP + r"(?: \d+| \(\d+\))?\.(txt|m4a)", re.I)
PICTURE = re.compile(r".+\.(png|webp|jpg|jpeg|heic|heif)", re.I)
TITLE = dict(open="打开",close="关闭",notify="通知触发",share="收藏",voice="语音",image="截屏/图片",note="随记",gap="记录中断")
MAX_BYTES = dict(voice=512<<20,image=64<<20,share=4<<20)
MAX_INTERVAL = 12*3600*1000
SCHEMA = """
CREATE TABLE IF NOT EXISTS items(
 id TEXT PRIMARY KEY, device TEXT NOT NULL, kind TEXT NOT NULL, app TEXT NOT NULL,
 at INTEGER NOT NULL, first_seen INTEGER NOT NULL, precision TEXT NOT NULL,
 origin TEXT NOT NULL, body TEXT NOT NULL, digest TEXT, ext TEXT, flags TEXT NOT NULL,
 source TEXT NOT NULL, filetime INTEGER, original_time TEXT NOT NULL,
 UNIQUE(source,digest));
CREATE INDEX IF NOT EXISTS events_time ON items(at,device);
CREATE INDEX IF NOT EXISTS source_path ON items(source);
CREATE INDEX IF NOT EXISTS replay ON items(kind,filetime,digest);
CREATE TABLE IF NOT EXISTS files(path TEXT PRIMARY KEY, stamp TEXT, state TEXT NOT NULL,
 detail TEXT NOT NULL, last_seen INTEGER, item TEXT);
CREATE TABLE IF NOT EXISTS texts(id TEXT PRIMARY KEY, content TEXT NOT NULL, method TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS item_object ON items(digest,ext);
CREATE INDEX IF NOT EXISTS file_states ON files(state);
CREATE TABLE IF NOT EXISTS receipts(
 path TEXT NOT NULL,item TEXT NOT NULL,received INTEGER NOT NULL,
 PRIMARY KEY(path,item));
CREATE INDEX IF NOT EXISTS receipt_item ON receipts(item);
CREATE TABLE IF NOT EXISTS objects(
 digest TEXT NOT NULL,ext TEXT NOT NULL,status TEXT NOT NULL,
 detail TEXT NOT NULL,checked INTEGER, UNIQUE(digest,ext));
CREATE INDEX IF NOT EXISTS health ON objects(status);
CREATE TABLE IF NOT EXISTS audit_job(
 id INTEGER PRIMARY KEY CHECK(id=1),cursor INTEGER,ceiling INTEGER,
 done INTEGER,total INTEGER,finished INTEGER);
CREATE TABLE IF NOT EXISTS scan_cache(
 id INTEGER PRIMARY KEY CHECK(id=1),folder TEXT,stamp TEXT,refreshed INTEGER,remaining INTEGER);
"""
CONFLICT = "同名文件内容变更，版本待核"
RECONCILE_MS = 15 * 60 * 1000

def logical_name(name):
    match=EVENT.fullmatch(name)
    if match:
        return (match[1]+"_"+match[2]+"."+match[3]).lower()
    return name

def migrate(con):
    # Existing v1 records only attest to intake. Do not infer present-day health.
    con.executescript("BEGIN IMMEDIATE;\n"+SCHEMA)
    if con.execute("PRAGMA user_version").fetchone()[0]==2:
        con.commit()
        return
    con.execute("""INSERT OR IGNORE INTO objects
        SELECT digest,ext,'unknown','尚未巡检',NULL FROM items WHERE digest IS NOT NULL""")
    con.execute("""INSERT OR IGNORE INTO receipts
        SELECT source,id,first_seen FROM items WHERE digest IS NOT NULL""")
    con.execute("""INSERT OR IGNORE INTO receipts
        SELECT path,item,last_seen FROM files WHERE state='ok' AND item IS NOT NULL""")
    con.execute("ALTER TABLE items ADD COLUMN family TEXT")
    for row in con.execute("SELECT rowid,source FROM items WHERE digest IS NOT NULL"):
        con.execute("UPDATE items SET family=? WHERE rowid=?",(logical_name(row[1]),row[0]))
    con.execute("CREATE INDEX families ON items(family,digest)")
    con.execute("""UPDATE items SET flags=trim(replace(flags,'同名文件内容变更','')||' '||?)
        WHERE family IN (SELECT family FROM items GROUP BY family HAVING count(DISTINCT digest)>1)""",(CONFLICT,))
    con.execute("CREATE INDEX received_order ON receipts(received)")
    con.execute("CREATE INDEX conflict_names ON items(family) WHERE instr(flags,'同名文件内容变更')>0")
    con.execute("PRAGMA user_version=2")
    con.commit()

def ms(value):
    return (value - EPOCH) // dt.timedelta(milliseconds=1)
def now():
    return time.time_ns()//1000000
def local(t):
    return (EPOCH + dt.timedelta(milliseconds=t)).astimezone(CN)
def string_at(t):
    return local(t).isoformat(timespec="milliseconds")
def parse_date(s):
    # Only trust explicit calendar fields, including the earlier Chinese formats.
    t=re.sub(r"星期[一二三四五六日天]", "", s.strip())
    t=re.sub(r"\s+"," ",t.replace("年","-").replace("月","-").replace("日","").replace("GMT",""))
    t=re.sub(r"\s+([+-]\d\d):?(\d\d)$",r"\1\2",t)
    for fmt,prec in [("%Y-%m-%d %H:%M:%S.%f","ms"),("%Y-%m-%d %H:%M:%S","sec"),("%Y-%m-%d %H:%M","min")]:
        try:
            d=dt.datetime.strptime(t,fmt+("%z" if re.search(r"[+-]\d{4}$",t) else ""))
            return ms(d if d.tzinfo else d.replace(tzinfo=CN)),prec
        except ValueError:
            pass
    raise ValueError("无法识别正文时间")
def classify(name):
    m=EVENT.fullmatch(name)
    if m: return m.group(1).lower(),m.group(2)
    if PICTURE.fullmatch(name): return "image",None
    if name.lower().startswith(tuple(k+"_" for k in ["open","close","voice","notify","share"])):
        return "invalid",None
    return None,None

def decode(name,kind,stamp,buf,mtime):
    app=""; body=""; flags=[]; original=""
    filetime=ms(dt.datetime.strptime(stamp,FORMAT).replace(tzinfo=CN)) if stamp else None
    at=filetime; precision="ms"; origin="文件名"
    ext=Path(name).suffix.lower()
    if kind=="invalid" or (kind=="voice")!=(ext==".m4a"):
        raise ValueError("文件名或后缀不合约定")
    if kind in ("open","close","notify","share"):
        body=buf.decode("utf-8-sig").strip()
        if not body or "\x00" in body: raise ValueError("空白或无效文本")
        if kind!="share":
            fields=body.rsplit("|",2)
            if len(fields)!=3: raise ValueError("缺少应用、动作或时间字段")
            app,action,original=[s.strip() for s in fields]
            if not app or len(app)>250 or "\n" in app or action!=TITLE[kind]:
                raise ValueError("名称缺失或动作与文件名不符")
            at,precision=parse_date(original)
            origin="正文"
            if precision!="ms":
                flags.append("旧格式正文")
                scale={"sec":1000,"min":60000}[precision]
                if at//scale==filetime//scale:
                    at=filetime; precision="ms"; origin="旧记录按文件名估时"
            if abs(at-filetime)>2000: flags.append("正文与文件名时间差异")
            if kind=="notify": flags.append("手填来源标签")
    elif kind=="image":
        if not (buf.startswith((b"\x89PNG\r\n\x1a\n",b"\xff\xd8\xff")) or buf[4:8]==b'ftyp' or buf[8:12]==b'WEBP'):
            raise ValueError("图片文件头无效")
        at=mtime; precision="unknown"; origin="文件修改时间"; flags.append("拍摄时间待核实")
    elif kind=="voice":
        if buf[4:8]!=b'ftyp': raise ValueError("M4A 文件头无效")
    return dict(device="iPhone",kind=kind,app=app,at=at,precision=precision,origin=origin,
                body=body,ext=ext,flags=" · ".join(flags),filetime=filetime,original_time=original)

def nested(p,parent):
    return p==parent or parent in p.parents

@contextlib.contextmanager
def database(home):
    home.mkdir(mode=0o700,parents=True,exist_ok=True)
    if os.path.lexists(home/"INCOMPLETE"):raise ValueError("恢复未完成，禁止打开")
    con=sqlite3.connect(str(home/"LifeLog.sqlite3"),timeout=8)
    con.row_factory=sqlite3.Row
    try:
        con.execute("PRAGMA synchronous=FULL")
        con.execute("PRAGMA trusted_schema=OFF")
        version=con.execute("PRAGMA user_version").fetchone()[0]
        if version>2:
            raise ValueError("数据库版本较新，请先更新应用")
        if version<2:migrate(con)
        yield con
        con.commit()
    finally:
        con.close()

def insert(con,fields):
    keys=list(fields)
    con.execute("INSERT INTO items ("+",".join(keys)+") VALUES ("+",".join("?" for _ in keys)+")",tuple(fields.values()))
def state(con,name,stamp,status,detail="",item=None):
    # Keep an unchanged placeholder from writing a new journal every minute.
    if status=="waiting" and con.execute("""SELECT 1 FROM files
            WHERE path=? AND stamp IS ? AND state='waiting' AND detail=?""",
            (name,stamp,detail)).fetchone():return
    con.execute("INSERT OR REPLACE INTO files VALUES(?,?,?,?,?,?)",(name,stamp,status,detail,now(),item))

def stable_stat(s):
    return str(s.st_size)+":"+str(s.st_mtime_ns)+":"+str(s.st_ino)+":"+str(s.st_ctime_ns)
def raw_path(home,digest,ext):
    if not re.fullmatch("[0-9a-f]{64}",digest) or not re.fullmatch(r"\.[a-z0-9]{1,6}",ext):
        raise ValueError("无效归档路径")
    return home/"Objects"/digest[:2]/(digest+ext)
def check_object(home,digest,ext,destination=None):
    """Stream only a regular object. Optionally create and verify a private copy."""
    src=raw_path(home,digest,ext)
    if src.parent.is_symlink() or src.parent.parent.is_symlink():
        raise ValueError("原件目录是符号链接")
    s=src.lstat()
    if not stat.S_ISREG(s.st_mode):
        raise ValueError("原件不是普通文件")
    h=hashlib.sha256()
    with contextlib.ExitStack() as stack:
        f=stack.enter_context(os.fdopen(os.open(src,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK),"rb"))
        if stable_stat(os.fstat(f.fileno()))!=stable_stat(s):raise BlockingIOError()
        out=stack.enter_context(destination.open("xb")) if destination else None
        for chunk in iter(lambda:f.read(1<<20),b""):
            h.update(chunk)
            if out:out.write(chunk)
        if out:
            out.flush()
            os.fsync(out.fileno())
    if h.hexdigest()!=digest:raise ValueError("原件 SHA-256 不符")
    if stable_stat(src.lstat())!=stable_stat(s):raise BlockingIOError()
    if destination and file_digest(destination)!=digest:raise ValueError("写入副本校验失败")
    return s.st_size

def file_digest(p):
    h=hashlib.sha256()
    with p.open("rb") as f:
        for block in iter(lambda:f.read(1<<20),b""):h.update(block)
    return h.hexdigest()

def audit(con,home,limit=32,restart=False,budget=32<<20):
    if limit<1: raise ValueError("每批至少一件")
    with con:
        con.execute("BEGIN IMMEDIATE")
        job=con.execute("SELECT * FROM audit_job").fetchone()
        if restart or not job or job['finished'] is not None:
            con.execute("""INSERT OR REPLACE INTO audit_job
                SELECT 1,0,coalesce(max(rowid),0),0,count(*),NULL FROM objects""")
    used=0
    for _ in range(limit):
        job=con.execute("SELECT * FROM audit_job").fetchone()
        if job['finished'] is not None:break
        row=con.execute("SELECT rowid,digest,ext FROM objects WHERE rowid>? AND rowid<=? ORDER BY rowid LIMIT 1",
                        (job['cursor'],job['ceiling'])).fetchone()
        status,detail='ok',''
        if row:
            try:used+=check_object(home,row['digest'],row['ext'])
            except FileNotFoundError:status,detail='missing','归档副本缺失'
            except ValueError as exc:status,detail='damaged',str(exc)
            except OSError as exc:status,detail='error','无法读取原件 '+str(exc.errno)
        with con:
            # Commit verdict and cursor together. An interruption rechecks at most this object.
            result=con.execute("""UPDATE audit_job SET cursor=?,done=done+?,
                finished=CASE WHEN done+?>=total THEN ? END
                WHERE cursor=? AND finished IS NULL""",
                (row[0] if row else job['ceiling'],int(bool(row)),int(bool(row)),now(),job['cursor']))
            if result.rowcount and row:
                con.execute("UPDATE objects SET status=?,detail=?,checked=? WHERE rowid=?",
                            (status,detail,now(),row[0]))
        if not row or (budget and used>=budget):break
    return audit_status(con)

def audit_status(con):
    r=con.execute("SELECT done,total,finished FROM audit_job").fetchone()
    result=dict(r) if r else dict(done=0,total=0,finished=None)
    result["active"]=bool(r and r["finished"] is None)
    result["faults"]=con.execute("SELECT count(*) FROM objects WHERE status IN ('missing','damaged','error')").fetchone()[0]
    return result

def receipts(con,limit=100,offset=0,conflicts=False):
    where="WHERE instr(i.flags,'同名文件内容变更')>0" if conflicts else ""
    sql="""SELECT r.path,r.item,r.received,i.digest,i.flags,i.family,o.status,o.detail,o.checked
           FROM receipts r JOIN items i ON i.id=r.item JOIN objects o USING(digest,ext) """
    return [dict(row) for row in con.execute(sql+where+" ORDER BY i.family,r.received,r.path,r.item LIMIT ? OFFSET ?",(limit,offset))]

def sync_dir(folder):
    fd=os.open(folder,os.O_RDONLY)
    try:
        os.fsync(fd)
    except OSError as exc:
        # Some filesystems do not support flushing directory descriptors.
        if exc.errno not in (errno.EINVAL,errno.ENOTSUP):raise
    finally:os.close(fd)

def publish(home,tmp,digest,ext):
    target=raw_path(home,digest,ext)
    for folder in (home/"Objects",target.parent):
        if folder.is_symlink():raise OSError("拒绝写入符号链接目录")
        if not folder.exists():
            folder.mkdir(mode=0o700,exist_ok=True)
            sync_dir(folder.parent)
    try:
        check_object(home,digest,ext)
    except (ValueError,FileNotFoundError):
        os.replace(tmp,target)
        sync_dir(target.parent)
        check_object(home,digest,ext)

def acknowledge(con,name,signature,ident,digest,ext):
    con.execute("""INSERT INTO objects VALUES(?,?,'ok','',?)
        ON CONFLICT(digest,ext) DO UPDATE SET status='ok',detail='',checked=excluded.checked""",(digest,ext,now()))
    con.execute("INSERT OR IGNORE INTO receipts VALUES(?,?,?)",(name,ident,now()))
    state(con,name,signature,"ok",item=ident)

def copy_one(con,home,path,kind,stamp,s,signature):
    # Stage under the private store and check size/mtime/inode before publishing.
    with tempfile.TemporaryDirectory(dir=str(home)) as folder:
        tmp=Path(folder)/"incoming"
        h=hashlib.sha256()
        with os.fdopen(os.open(str(path),os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK),"rb") as src,tmp.open("wb") as out:
            if stable_stat(os.fstat(src.fileno()))!=signature: raise BlockingIOError()
            end=s.st_size
            while end:
                b=src.read(min(end,1<<20))
                if not b: raise BlockingIOError()
                h.update(b); out.write(b); end-=len(b)
            if src.read(1) or stable_stat(path.lstat())!=signature: raise BlockingIOError()
            out.flush(); os.fsync(out.fileno())
        digest=h.hexdigest()
        with tmp.open("rb") as f: buf=f.read(64 if kind in ("voice","image") else -1)
        fields=decode(path.name,kind,stamp,buf,s.st_mtime_ns//1000000)
        publish(home,tmp,digest,fields["ext"])
        family=logical_name(path.name)
        con.execute("BEGIN IMMEDIATE")
        old=con.execute("SELECT id FROM items WHERE family=? AND digest=?",(family,digest)).fetchone()
        if old:
            acknowledge(con,path.name,signature,old[0],digest,fields["ext"])
            return 0
        if con.execute("SELECT 1 FROM items WHERE family=?",(family,)).fetchone():
            con.execute("UPDATE items SET flags=trim(flags||' '||?) WHERE family=? AND instr(flags,?)=0",
                        (CONFLICT,family,CONFLICT))
            fields["flags"]=(fields["flags"]+" "+CONFLICT).strip()
        ident=hashlib.sha256((path.name+"\0"+digest).encode()).hexdigest()
        fields.update(id=ident,source=path.name,digest=digest,first_seen=now(),family=family)
        insert(con,fields)
        acknowledge(con,path.name,signature,ident,digest,fields["ext"])
        return 1

def ingest(con,home,inbox,recheck=False,limit=300,automatic=False,reserve_mib=0):
    inbox=inbox.resolve()
    home=home.resolve()
    if not inbox.is_dir(): raise ValueError("请先在 Mac 选择可用的 LifeLog 收件目录")
    if nested(inbox,home) or nested(home,inbox): raise ValueError("收件目录和数据库必须分开")
    if reserve_mib<0:raise ValueError("保留空间不能为负")
    if limit<0:raise ValueError("收件批量不能为负")
    s=inbox.stat()
    folder=f"{inbox}:{s.st_dev}:{s.st_ino}"
    stamp_before=stable_stat(s)
    cache=con.execute("SELECT * FROM scan_cache").fetchone()
    if not cache or cache["folder"]!=folder:
        # Only transient scan state belongs to the current inbox.
        with con:
            con.execute("DELETE FROM files")
            con.execute("DELETE FROM scan_cache")
        cache=None
    deferred=0
    full=(not automatic or recheck or not cache or cache["stamp"]!=stamp_before or
          not 0<=now()-cache["refreshed"]<RECONCILE_MS)
    if full:
        # Invalidate first. Interrupted enumeration must start again even with a stable mtime.
        with con:con.execute("DELETE FROM scan_cache")
        with os.scandir(inbox) as it:
            names=sorted(e.name for e in it if classify(e.name)[0] or
                         (e.name.startswith(".") and e.name.endswith(".icloud")))
        retry={r[0] for r in con.execute("SELECT path FROM files WHERE state!='ok'")}
        for name in retry.difference(names):con.execute("DELETE FROM files WHERE path=?",(name,))
        con.commit()
        refreshed=now()
    else:
        # Bound metadata reads while draining large backlogs, then retry waiting files.
        queued=con.execute("SELECT count(*) FROM files WHERE state='queued'").fetchone()[0]
        names=[r[0] for r in con.execute("SELECT path FROM files WHERE state='queued' LIMIT ?",(limit or -1,))]
        deferred=queued-len(names)
        if not deferred:
            names.extend(r[0] for r in con.execute("SELECT path FROM files WHERE state='waiting' ORDER BY last_seen,path"))
        refreshed=cache["refreshed"]
    added=processed=0
    pending=deferred
    for name in names:
        p=inbox/name
        if name.startswith("."):
            if name.endswith(".icloud") and classify(name[1:-7])[0]:
                state(con,name,None,'waiting','等待 iCloud 下载')
            continue
        kind,stamp=classify(name)
        if not kind:continue
        sig=None
        try:
            s=p.lstat()
            if not stat.S_ISREG(s.st_mode):
                con.execute("DELETE FROM files WHERE path=?",(name,))
                continue
            if getattr(s,"st_flags",0) & 0x40000000 and sys.platform=="darwin":
                state(con,name,None,"waiting","等待 iCloud 下载，请在访达保留下载");continue
            sig=stable_stat(s)
            prev=con.execute("SELECT stamp,state FROM files WHERE path=?",(name,)).fetchone()
            if not recheck and prev and prev["stamp"]==sig and prev["state"] in ("ok","invalid"): continue
            if s.st_size>MAX_BYTES.get(kind,16384):raise ValueError("超出文件大小上限")
            if not s.st_size or time.time()-s.st_mtime<1:raise BlockingIOError()
            if limit and processed>=limit:
                pending+=1
                if not prev or prev["state"]!="queued":state(con,name,sig,"queued","等待下一批导入")
                continue
            if reserve_mib and shutil.disk_usage(home).free < (reserve_mib<<20)+s.st_size:
                state(con,name,sig,"waiting","磁盘空间不足，保留 "+str(reserve_mib)+" MiB，稍后重试")
                continue
            processed+=1
            con.commit()
            with con: added+=copy_one(con,home,p,kind,stamp,s,sig)
        except (BlockingIOError,FileNotFoundError):
            state(con,name,sig,"waiting","文件正在同步或写入")
        except (ValueError,OverflowError) as exc:
            state(con,name,sig,"invalid",str(exc)[:160])
        except OSError as exc:
            state(con,name,sig,"waiting","读取或写入错误 "+str(exc.errno))
    if full or pending!=cache["remaining"]:
        con.execute("INSERT OR REPLACE INTO scan_cache VALUES(1,?,?,?,?)",(folder,stamp_before,refreshed,pending))
    con.commit()
    return dict(added=added,remaining=pending)

def maclog(con,data):
    for e in data:
        if e['kind'] not in ["open","close","gap","note"]:raise ValueError("未知 Mac 动作")
        ident=str(uuid.UUID(e["id"])); t=int(e["at"])
        if con.execute("SELECT 1 FROM items WHERE id=?",(ident,)).fetchone():continue
        insert(con,dict(id=ident,source="mac:"+ident,device="Mac",kind=e["kind"],app=e.get("app","")[:250],
            at=t,first_seen=now(),precision="ms",origin="Mac",body=e.get("body","")[:100000],
            ext=None,digest=None,flags="",original_time=string_at(t),filetime=None))
    con.commit()

def bounds(day):
    start=ms(dt.datetime.strptime(day,"%Y-%m-%d").replace(tzinfo=CN))
    return start,start+86400000

def merge_ms(parts):
    total=0;last=None
    for a,b in sorted(parts):
        total+=max(0,b-(max(a,last) if last is not None else a))
        last=max(last,b) if last is not None else b
    return total
def sessions(con,day):
    a,b=bounds(day)
    active={}; windows=[]; issues=[]
    def bad(r,why):
        if a<=r['at']<b: issues.append(dict(at=r['at'],app=r['app'],device=r['device'],why=why))
    rows=con.execute("""SELECT id,at,device,app,kind,flags FROM items WHERE at>=? AND at<?
        AND kind IN ('open','close','gap') ORDER BY at,CASE kind WHEN 'close' THEN 0 WHEN 'gap' THEN 1 ELSE 2 END,id""",(a-MAX_INTERVAL,b+MAX_INTERVAL))
    # Two Shortcuts automations may finish a few milliseconds out of order.
    # Keep the outgoing app for a short grace period. Never invent a close.
    overlaps={}
    for r in rows:
        device=r['device']; t=r['at']; key=(device,r['app'])
        for k,until in list(overlaps.items()):
            if until<t:
                bad(active.pop(k),"下一次打开前缺关闭")
                del overlaps[k]
        old=active.get(key)
        if r['kind']=='gap' or '同名文件内容变更' in r['flags']:
            for k in list(active):
                if k[0]==device:
                    bad(active.pop(k),"采集中断或内容变更")
                    overlaps.pop(k,None)
            continue
        if r['kind']=='open':
            if old:bad(old,"下一次打开前缺关闭")
            overlaps.pop(key,None)
            for k in active:
                if k[0]==device and k!=key:overlaps.setdefault(k,t+2000)
            active[key]=r
        elif old:
            del active[key]
            overlaps.pop(key,None)
            if not 0<t-old['at']<=MAX_INTERVAL:
                bad(old,"时长异常，未计入");continue
            if old['at']<b and t>a:
                windows.append(dict(app=r['app'],device=device,start=max(a,old['at']),end=min(b,t),openID=old['id'],closeID=r['id']))
        else:bad(r,"缺少匹配的打开事件")
    for r in active.values():bad(r,"等待关闭或记录缺失")
    return dict(coverage=merge_ms((x['start'],x['end']) for x in windows),sessions=windows,issues=issues)

def events(con,home,day,query="",all_days=False,limit=0,offset=0,compact=False,conflicts=False):
    a,b=bounds(day); values=[]; where=["1"]
    if not all_days:
        where.append("i.at>=? AND i.at<?"); values.extend([a,b])
    if conflicts:where.append("instr(i.flags,'同名文件内容变更')>0")
    words=list(dict.fromkeys(query.split()))
    if len(words)>16:raise ValueError("一次最多使用 16 个搜索词")
    for word in words:
        where.append("instr(lower(i.app||char(10)||i.body||char(10)||i.source||char(10)||coalesce(t.content,'')),lower(?))>0")
        values.append(word)
    sql="""SELECT i.*,t.content AS recognized,t.method FROM items i LEFT JOIN texts t ON t.id=i.id WHERE """+" AND ".join(where)+" ORDER BY i.at DESC,i.id"
    if limit:
        sql+=" LIMIT ? OFFSET ?";values.extend([limit,offset])
    out=[]
    for row in con.execute(sql,values):
        e=dict(row)
        e["when"]=string_at(e["at"])
        e["received"]=string_at(e["first_seen"])
        e["label"]=TITLE[e["kind"]]
        e["path"]=str(raw_path(home,e["digest"],e["ext"])) if e['digest'] else ""
        if compact:
            e["body"]=e["body"][:800]; e["recognized"]=(e["recognized"] or "")[:800]
        out.append(e)
    return out

def report(con,home,day,q="",all_days=False,offset=0,conflicts=False):
    a,b=bounds(day)
    rows=events(con,home,day,q,all_days,101,offset,True,conflicts)
    extra=sessions(con,day)
    counts={r[0]:r[1] for r in con.execute("SELECT kind,count(*) FROM items WHERE at>=? AND at<? GROUP BY kind",(a,b))}
    totals=collections.Counter()
    for win in extra['sessions']: totals[(win['device'],win['app'])]+=win['end']-win['start']
    fault_sql="""SELECT (SELECT source FROM items i WHERE i.digest=o.digest AND i.ext=o.ext LIMIT 1) path,
              status state,detail FROM objects o WHERE status IN ('missing','damaged','error')"""
    problems=[dict(r) for r in con.execute(fault_sql+" LIMIT 50")]
    problems.extend(dict(r) for r in con.execute("SELECT path,state,detail FROM files WHERE state!='ok' ORDER BY path LIMIT ?",(50-len(problems),)))
    health=audit_status(con)
    conflicts=con.execute("SELECT count(DISTINCT family) FROM items WHERE instr(flags,'同名文件内容变更')>0").fetchone()[0]
    latest=con.execute("SELECT max(received) FROM receipts").fetchone()[0]
    return dict(day=day,rows=rows[:100],more=len(rows)>100,coverage=extra['coverage'],
                stats=[dict(device=d,app=app,elapsed=val) for (d,app),val in totals.most_common()],
                counts=counts,issues=extra['issues'][:50],unpaired=len(extra['issues']),
                audit=health,conflicts=conflicts,lastReceipt=string_at(latest) if latest is not None else None,
                problems=problems,problemCount=health["faults"]+con.execute("SELECT count(*) FROM files WHERE state!='ok'").fetchone()[0],
                total=sum(counts.values()),latest=con.execute("SELECT max(at) FROM items").fetchone()[0])
def duration(t):
    s=t//1000;return f"{s//3600:02}:{(s//60)%60:02}:{s%60:02}"
def output_dir(home,prefix):
    parent=home/"Exports";parent.mkdir(exist_ok=True)
    return Path(tempfile.mkdtemp(prefix=prefix+"-",dir=str(parent)))
def write_html(folder,day,data,spans,demo=False):
    esc=lambda s:html.escape(s,quote=True)
    template=Path(__file__).with_name("timeline.html").read_text(encoding="utf-8")
    cards=[]
    for r in data:
        detail=r["body"] if r["kind"] not in ("open","close") else ""
        if r["recognized"]:detail+="\n"+r["recognized"]
        ref=r.get("attachment")
        link='<a href="'+esc(ref)+'">原件 ↗</a>' if ref else ""
        cards.append('<article data-type="'+esc(r["kind"])+'"><time>'+esc(r["when"][11:23])+
            '</time><div><small>'+esc(r["device"])+'　/　'+esc(r["label"])+'</small>'+
            '<h3>'+esc(r["app"] or r["label"])+'</h3>'+
            ('<p>'+esc(detail)+'</p>' if detail else '')+
            ('<em>'+esc(r["flags"])+'</em>' if r["flags"] else '')+'</div>'+link+'</article>')
    values={"DATE":day,"COUNT":str(len(data)),"DURATION":duration(spans["coverage"]),
            "ISSUES":str(len(spans["issues"])),"MODE":"模拟数据 · 仅供体验" if demo else "私人导出 · 含原始内容",
            "LIST":"".join(cards) or '<p>当日未收到记录。</p>'}
    view=re.sub(r"@@([A-Z]+)@@",lambda m:values[m[1]],template)
    (folder/"Timeline.html").write_text(view,encoding="utf-8")
def markdown(value):
    return "".join(("\\"+c if c in r"\<>[]!*_()#&`" else c) for c in value.replace("\n"," "))
def export_day(con,home,day):
    # User-initiated private export. Contains the original files, not a cloud upload.
    data=events(con,home,day)
    spans=sessions(con,day)
    folder=output_dir(home,day)
    (folder/"media").mkdir()
    (folder/"INCOMPLETE").touch()
    lines=["# LifeLog  /  "+day,"","北京时间 · 所有记录按源时间排列。前台覆盖时间为已配对区间的并集，仅供估算。",
           "",f"共 {len(data)} 条记录，已配对覆盖 {duration(spans['coverage'])}，配对待核 {len(spans['issues'])} 条。","",
           "没有观测到事件的时段不代表没有使用设备。","","## 已配对的前台时段",""]
    for w in spans["sessions"]:
        lines.append(f"- {w['device']} · {markdown(w['app'])}　{string_at(w['start'])[11:23]} 至 {string_at(w['end'])[:23]}　{duration(w['end']-w['start'])}")
    lines+=["","## 待核对",""]
    for w in spans["issues"]:lines.append(f"- {string_at(w['at'])[11:23]} {w['device']} · {markdown(w['app'])}　{w['why']}")
    lines+=["","## 事件与原件",""]
    missing=[]
    with (folder/"events.jsonl").open("w",encoding="utf-8") as f:
        for r in reversed(data):
            source=r.pop("path")
            r["attachment"]=None
            if source:
                p=Path(source)
                target=folder/"media"/p.name
                try:
                    if not target.exists():
                        try:check_object(home,r["digest"],r["ext"],target)
                        except Exception:
                            target.unlink(missing_ok=True)
                            raise
                    r["attachment"]="media/"+p.name
                except (FileNotFoundError,ValueError):
                    missing.append(r["id"])
                    r["flags"]=(r["flags"]+" 原件缺失或损坏").strip()
            f.write(json.dumps(r,ensure_ascii=False)+"\n")
            lines+=["- "+r['when'][11:23]+"　"+r['device']+" · "+r["label"]+" "+markdown(r["app"])+"　"+r["flags"]+
                    (" [原件]("+r["attachment"]+")" if r["attachment"] else "")]
            if r['kind'] in ('share','note','gap','notify') and r['body']:lines+=["",*["      "+s for s in r["body"].splitlines()],""]
            if r['recognized']:lines+=["",*["      "+s for s in r["recognized"].splitlines()],""]
    if missing:lines.append(f"\n原件缺失或损坏 {len(missing)} 件，详见 sessions.json。")
    (folder/"sessions.json").write_text(json.dumps(dict(spans,missing=missing),ensure_ascii=False,indent=2),encoding="utf-8")
    write_html(folder,day,data,spans)
    (folder/"Daily.md").write_text("\n".join(lines)+"\n",encoding="utf-8")
    (folder/"INCOMPLETE").unlink()
    return dict(output=str(folder),missing=len(missing))
def snapshot_files(db,src,dest):
    count=0
    for digest,ext in db.execute("SELECT DISTINCT digest,ext FROM items WHERE digest IS NOT NULL"):
        target=raw_path(dest,digest,ext)
        target.parent.mkdir(mode=0o700,parents=True,exist_ok=True)
        check_object(src,digest,ext,target)
        count+=1
    if count:
        for prefix in (dest/"Objects").iterdir():sync_dir(prefix)
        sync_dir(dest/"Objects")
    return count

def check_db(db):
    db.execute("PRAGMA trusted_schema=OFF")
    if db.execute("PRAGMA user_version").fetchone()[0] not in (1,2):
        raise ValueError("不支持此备份版本")
    if db.execute("PRAGMA integrity_check").fetchone()[0]!="ok":
        raise ValueError("备份数据库校验失败")
    required={"items","files","texts"}
    if db.execute("PRAGMA user_version").fetchone()[0]==2:
        required.update({"objects","receipts","scan_cache","audit_job"})
    tables={r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    if not required<=tables:raise ValueError("备份缺少数据表")
    if db.execute("SELECT 1 FROM items WHERE device='iPhone' AND (digest IS NULL OR ext IS NULL) LIMIT 1").fetchone():
        raise ValueError("备份缺少原件索引")
    return db.execute("SELECT count(*) FROM items").fetchone()[0]

def complete(folder):
    sync_dir(folder)
    (folder/"INCOMPLETE").unlink()
    sync_dir(folder)

def backup(con,home):
    con.commit()
    folder=output_dir(home,"Backup")
    (folder/"INCOMPLETE").touch()
    dst=folder/"LifeLog.sqlite3"
    with contextlib.closing(sqlite3.connect(str(dst))) as db:
        con.backup(db)
        items=check_db(db)
        count=snapshot_files(db,home,folder)
    manifest={"format":1,"database":file_digest(dst),"items":items,"objects":count}
    with (folder/"snapshot.json").open("x",encoding="utf8") as f:
        json.dump(manifest,f)
        f.flush()
        os.fsync(f.fileno())
    complete(folder)
    return {"output":str(folder),"items":items,"objects":count}

def restore(source,target):
    # Never open an existing target for writing. Leave failures marked and isolated.
    if source.is_symlink() or target.is_symlink():raise ValueError("请选择实际目录")
    source=source.resolve(strict=True)
    target=target.resolve()
    if nested(target,source) or nested(source,target):raise ValueError("备份和恢复目录须独立")
    if target.exists():raise ValueError("恢复目标必须是全新的目录")
    if os.path.lexists(source/"INCOMPLETE"):raise ValueError("备份未完成")
    original=source/"LifeLog.sqlite3"
    manifest=source/"snapshot.json"
    if original.is_symlink() or not original.is_file():raise ValueError("没有有效的备份数据库")
    if any(os.path.lexists(str(original)+s) for s in ("-wal","-journal","-shm")):
        raise ValueError("请使用已完成的独立快照")
    if manifest.is_symlink() or not manifest.is_file() or manifest.stat().st_size>4096:
        raise ValueError("缺少新版快照清单，请先在原库生成新版备份")
    info=json.loads(manifest.read_bytes())
    if not isinstance(info,dict) or info.get("format")!=1:
        raise ValueError("备份清单格式不支持")
    target.mkdir(mode=0o700)
    (target/"INCOMPLETE").touch()
    sync_dir(target)
    sync_dir(target.parent)
    dst=target/"LifeLog.sqlite3"
    with original.open('rb') as src,dst.open('xb') as out:
        shutil.copyfileobj(src,out,1<<20)
        out.flush()
        os.fsync(out.fileno())
    if file_digest(dst)!=info.get("database"):raise ValueError("数据库 SHA-256 不符")
    with contextlib.closing(sqlite3.connect(dst.as_uri()+"?mode=ro&immutable=1",uri=True)) as db:
        items=check_db(db)
        count=snapshot_files(db,source,target)
        if items!=info.get("items") or count!=info.get("objects"):
            raise ValueError("备份清单数量不符")
    with contextlib.closing(sqlite3.connect(str(dst))) as db:
        with db:
            if db.execute("PRAGMA user_version").fetchone()[0]==2:
                db.execute("DELETE FROM scan_cache")
                db.execute("DELETE FROM audit_job")
                db.execute("UPDATE objects SET status='ok',detail='',checked=?",(now(),))
            db.execute("DELETE FROM files")
        check_db(db)
    complete(target)
    return dict(output=str(target),items=items,objects=count)

def run(args):
    if args.cmd=="restore":
        if not args.snapshot:raise ValueError("请选择备份目录")
        return restore(Path(args.snapshot).expanduser(),Path(args.home).expanduser())
    home=Path(args.home).expanduser().resolve()
    inbox=Path(args.inbox).expanduser().resolve() if args.inbox else None
    if inbox and (nested(home,inbox) or nested(inbox,home)):raise ValueError("数据库和收件目录不能相互包含")
    with database(home) as con:
        if args.cmd=="scan":
            if not inbox:raise ValueError("请选择收件目录")
            before=con.total_changes
            result=ingest(con,home,inbox,args.verify,args.limit,args.auto,args.reserve_mib)
            return dict(result,changed=con.total_changes!=before)
        if args.cmd=="audit":return audit(con,home,args.limit,args.restart)
        if args.cmd=="receipts":return {"rows":receipts(con,args.limit,args.offset,args.conflicts)}
        if args.cmd=="list":
            return report(con,home,args.day,sys.stdin.read().strip() if args.query else "",args.all_days,args.offset,args.conflicts)
        if args.cmd=="log":
            data=json.load(sys.stdin);maclog(con,data);return {"saved":len(data)}
        if args.cmd=="daily":return export_day(con,home,dt.date.fromisoformat(args.day).isoformat())
        if args.cmd=="backup":return backup(con,home)
        if args.cmd=="ocr":
            d=json.load(sys.stdin)
            if not con.execute("SELECT id FROM items WHERE id=? AND kind='image'",(d['id'],)).fetchone():raise ValueError("未找到原图")
            con.execute("INSERT OR REPLACE INTO texts VALUES(?,?,?)",(d["id"],d["content"][:200000],"Apple Vision"))
            return {"saved":1}
        if args.cmd=="next":
            r=con.execute("SELECT i.id,i.digest,i.ext FROM items i LEFT JOIN texts t ON t.id=i.id WHERE kind='image' AND t.id IS NULL ORDER BY at DESC LIMIT 1").fetchone()
            return {"id":r[0],"path":str(raw_path(home,r[1],r[2]))} if r else {}
def main():
    os.umask(0o077)
    p=argparse.ArgumentParser()
    p.add_argument("cmd",choices=["scan","list","daily","log","backup","next","ocr","audit","receipts","restore"])
    p.add_argument("--home",required=True)
    p.add_argument("--inbox")
    p.add_argument("--snapshot")
    p.add_argument("--day",default=local(now()).date().isoformat())
    p.add_argument("--reserve-mib",type=int,default=0)
    p.add_argument("--auto",action="store_true")
    p.add_argument("--restart",action="store_true")
    p.add_argument("--conflicts",action="store_true")
    p.add_argument("--verify",action="store_true")
    p.add_argument("--query",action="store_true")
    p.add_argument("--all-days",action="store_true")
    p.add_argument("--limit",type=int,default=300)
    p.add_argument("--offset",type=int,default=0)
    args=p.parse_args()
    try: print(json.dumps(run(args),ensure_ascii=False))
    except (OSError,ValueError,sqlite3.Error,KeyError) as e:
        print(str(e),file=sys.stderr);return 1
    return 0
if __name__=="__main__":sys.exit(main())
