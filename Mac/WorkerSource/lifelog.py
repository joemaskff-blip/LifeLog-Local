#!/usr/bin/env python3
"""LifeLog: one-shot, offline worker. All writes stay outside the inbox."""
import argparse
import collections
import contextlib
import datetime as dt
import errno
import fcntl
import hashlib
import html
import json
import os
from pathlib import Path
import re
import shutil
import sqlite3
import subprocess
import stat
import sys
import tempfile
import time
from types import SimpleNamespace
import uuid

# The isolated worker imports only the module beside this script, not a cwd/PYTHONPATH module.
import importlib.util
_recognition_spec = importlib.util.spec_from_file_location(
    "_lifelog_recognition", Path(__file__).resolve().with_name("recognition.py"))
recognition = importlib.util.module_from_spec(_recognition_spec)
_recognition_spec.loader.exec_module(recognition)
_mt5_spec = importlib.util.spec_from_file_location(
    "_lifelog_mt5", Path(__file__).resolve().with_name("mt5_history.py"))
mt5_history = importlib.util.module_from_spec(_mt5_spec)
_mt5_spec.loader.exec_module(mt5_history)

_vs=importlib.util.spec_from_file_location("_lifelog_vault",Path(__file__).resolve().with_name("vault.py"))
vault=importlib.util.module_from_spec(_vs)
_vs.loader.exec_module(vault)

def available(home):
    free=shutil.disk_usage(home).free
    if home.name==vault.STORE and home.parent.name==vault.MOUNT:
        free=min(free,shutil.disk_usage(home.parent.parent).free)
    return free

CN = dt.timezone(dt.timedelta(hours=8))
EPOCH = dt.datetime(1970,1,1,tzinfo=dt.timezone.utc)
FORMAT = "%Y%m%d_%H%M%S_%f"
STAMP = r"(\d{8}_\d{6}_\d{3})"
EVENT = re.compile(r"(open|close|notify|share|voice|note)_" + STAMP + r"(?:-\d+| \d+| \(\d+\))?\.(txt|m4a)", re.I)
PICTURE = re.compile(r".+\.(png|webp|jpg|jpeg|heic|heif)", re.I)
TITLE = dict(article="网页正文",web="Dia 网站",open="打开",close="关闭",notify="通知触发",share="收藏",voice="语音",image="截屏/图片",note="随记",gap="记录中断")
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
# A slash cannot occur in a single entry name. This transient metadata row
# stores only an aggregate, never names or bytes of unrelated inbox files.
UNSUPPORTED_SUMMARY = "/unsupported"

def logical_name(name):
    match=EVENT.fullmatch(event_name(name))
    if match:
        return (match[1]+"_"+match[2]+"."+match[3]).lower()
    return name

def migrate(con):
    # Existing v1 records only attest to intake. Do not infer present-day health.
    con.executescript("BEGIN IMMEDIATE;\n"+SCHEMA)
    if con.execute("PRAGMA user_version").fetchone()[0]>=2:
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
def event_name(name):
    # Only tolerate whitespace at known Shortcuts token boundaries.
    return re.sub(r"^[ \t]*(open|close|notify|share|voice|note)_[ \t]*(\d{8}_\d{6}_\d{3})[ \t]*(?=\.(?:txt|m4a)$)",r"\1_\2",name,flags=re.I)

def classify(name):
    name=event_name(name)
    legacy=re.fullmatch(r"(voice)_(?:-\d+)?\.m4a|(notify|share|note)_(?:-\d+)?\.txt",name,re.I)
    if legacy:return (legacy[1] or legacy[2]).lower(),None
    m=EVENT.fullmatch(name)
    if m: return m.group(1).lower(),m.group(2)
    if PICTURE.fullmatch(name): return "image",None
    if name.lower().startswith(tuple(k+"_" for k in ["open","close","voice","notify","share","note"])):
        return "invalid",None
    return None,None

def decode(name,kind,stamp,buf,mtime):
    app=""; body=""; flags=[]; original=""
    filetime=ms(dt.datetime.strptime(stamp,FORMAT).replace(tzinfo=CN)) if stamp else None
    at=filetime; precision="ms"; origin="文件名"
    ext=Path(name).suffix.lower()
    if kind=="invalid" or (kind=="note" and ext!=".txt") or (kind=="voice")!=(ext==".m4a"):
        raise ValueError("文件名或后缀不合约定")
    if stamp is None and kind in ("voice","notify","share","note"):
        at=mtime; precision="unknown"; origin="文件修改时间"; flags.append("缺少时间戳，时间为估算")
    if kind in ("open","close","notify","share","note"):
        body=buf.decode("utf-8-sig").strip()
        if not body or "\x00" in body: raise ValueError("空白或无效文本")
        if kind not in ("share","note"):
            fields=body.rsplit("|",2)
            if len(fields)!=3: raise ValueError("缺少应用、动作或时间字段")
            app,action,original=[s.strip() for s in fields]
            if not app or len(app)>250 or "\n" in app or action!=TITLE[kind]:
                raise ValueError("名称缺失或动作与文件名不符")
            if kind=="notify" and not original and stamp is None:
                flags.append("手填来源标签")
            else:
                at,precision=parse_date(original)
                origin="正文"; flags.clear()
                if filetime is not None and precision!="ms":
                    flags.append("旧格式正文")
                    scale={"sec":1000,"min":60000}[precision]
                    if at//scale==filetime//scale:
                        at=filetime; precision="ms"; origin="旧记录按文件名估时"
                if filetime is not None and abs(at-filetime)>2000: flags.append("正文与文件名时间差异")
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

def visibility_module():
    spec=importlib.util.spec_from_file_location('_ll_research_visibility',Path(__file__).with_name('research_visibility.py'))
    module=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module

RESTORE_STAGING_PREFIX=".LifeLog-Restore-"

def incomplete(home):
    # A crash can happen between private staging-directory creation and
    # marker creation. Never interpret even that empty staging name as a vault.
    return home.name.startswith(RESTORE_STAGING_PREFIX) or os.path.lexists(home/"INCOMPLETE")

@contextlib.contextmanager
def database(home):
    if incomplete(home):raise ValueError("恢复未完成，禁止打开")
    home.mkdir(mode=0o700,parents=True,exist_ok=True)
    con=sqlite3.connect(str(home/"LifeLog.sqlite3"),timeout=8)
    con.row_factory=sqlite3.Row
    try:
        con.execute("PRAGMA synchronous=FULL")
        con.execute("PRAGMA trusted_schema=OFF")
        version=con.execute("PRAGMA user_version").fetchone()[0]
        if version not in (0,1,2,3):
            raise ValueError("数据库版本较新或无效，请核对备份与应用版本")
        if version<2:migrate(con)
        if version<3:upgrade3(con,home)
        visibility_module().ensure(con)
        con.commit()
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
class MediaFormatError(ValueError):pass

def check_object(home,digest,ext,destination=None,max_bytes=None,structure=False):
    """Stream only a regular object. Optionally create and verify a private copy."""
    src=raw_path(home,digest,ext)
    if src.parent.is_symlink() or src.parent.parent.is_symlink():
        raise ValueError("原件目录是符号链接")
    s=src.lstat()
    if not stat.S_ISREG(s.st_mode):
        raise ValueError("原件不是普通文件")
    if max_bytes is not None and s.st_size > max_bytes:
        raise RecognitionFailure("too_large")
    h=hashlib.sha256()
    with contextlib.ExitStack() as stack:
        f=stack.enter_context(os.fdopen(os.open(src,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK),"rb"))
        if stable_stat(os.fstat(f.fileno()))!=stable_stat(s):raise BlockingIOError()
        out=stack.enter_context(os.fdopen(os.open(destination,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600),"wb")) if destination else None
        read=0
        for chunk in iter(lambda:f.read(1<<20),b""):
            read+=len(chunk)
            if max_bytes is not None and read>max_bytes:
                raise RecognitionFailure("too_large")
            h.update(chunk)
            if out:out.write(chunk)
        if structure and ext in (".m4a",".png",".jpeg",".jpg",".webp",".heic",".heif") and h.hexdigest()==digest:
            f.seek(0)
            try:check_media_structure(f,read,ext)
            except ValueError as exc:raise MediaFormatError("归档副本结构异常，摘要一致，请核对原始来源") from exc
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
            try:used+=check_object(home,row['digest'],row['ext'],structure=True)
            except MediaFormatError as exc:
                status,detail='format',str(exc)
                used+=budget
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
    result["faults"]=con.execute("SELECT count(*) FROM objects WHERE status IN ('missing','damaged','error','format')").fetchone()[0]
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

def upgrade3(con,home):
    with con:
        con.execute("BEGIN IMMEDIATE")
        if con.execute("PRAGMA user_version").fetchone()[0]>=3:return
        con.execute("CREATE TABLE decisions(token TEXT PRIMARY KEY, verdict TEXT NOT NULL)")
        con.execute("CREATE TABLE capacity(id INTEGER PRIMARY KEY CHECK(id=1), used INTEGER NOT NULL)")
        con.execute("INSERT INTO capacity VALUES(1,0)")
        con.execute("CREATE TABLE object_bytes(digest TEXT,ext TEXT,size INTEGER NOT NULL,PRIMARY KEY(digest,ext))")
        con.execute("""CREATE TRIGGER count_bytes AFTER INSERT ON object_bytes
            BEGIN UPDATE capacity SET used=used+NEW.size WHERE id=1; END""")
        for digest,ext in con.execute("SELECT digest,ext FROM objects"):
            path=raw_path(home,digest,ext)
            try:
                size=path.lstat().st_size
            except FileNotFoundError:continue
            con.execute("INSERT INTO object_bytes VALUES(?,?,?)",(digest,ext,size))
        con.execute("PRAGMA user_version=3")

def usage(con):
    return con.execute("SELECT used FROM capacity WHERE id=1").fetchone()[0]

SENSITIVE=re.compile(r"验证码|驗證碼|动态口令|口令|密码|密碼|助记词|私钥|安全码|支付宝|银行卡号|"
    r"\b(otp|one.time (code|password)|verification code|password|passcode|private key|api[_ -]?key)\b|"
    r"\b(?:bitwarden|1password|passwords)\b|[?&](?:access_token|token|secret|code)=",re.I)

def review_key(folder,name,digest):
    return hashlib.sha256((folder+"\0"+name+"\0"+digest).encode()).hexdigest()

def inspect_input(con,folder,path,kind,sig,review_media,explicit=None):
    # Hash before staging. Never place a held payload in Objects, text indexes or temporary files.
    h=hashlib.sha256()
    text=bytearray()
    with os.fdopen(os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK),"rb") as src:
        if stable_stat(os.fstat(src.fileno()))!=sig:raise BlockingIOError()
        remain=os.fstat(src.fileno()).st_size
        while remain:
            chunk=src.read(min(remain,1<<20))
            if not chunk:raise BlockingIOError()
            h.update(chunk)
            if kind not in ("image","voice"):text.extend(chunk)
            remain-=len(chunk)
        if src.read(1) or stable_stat(path.lstat())!=sig:raise BlockingIOError()
    digest=h.hexdigest()
    token=review_key(folder,path.name,digest)
    if explicit is not None and explicit!=token:raise ValueError("文件已变化，请重新检查")
    row=con.execute("SELECT verdict FROM decisions WHERE token=?",(token,)).fetchone()
    verdict=row[0] if row else None
    if verdict=="skip":
        state(con,path.name,sig,"ignored","已跳过",token)
        return None
    if verdict is None and con.execute("SELECT 1 FROM items WHERE family=? AND digest=?",
                                        (logical_name(path.name),digest)).fetchone():
        return digest
    hold=(review_media and kind in ("image","voice","share","notify")) or SENSITIVE.search(text.decode('utf-8-sig',errors='replace'))
    if explicit is None and (verdict=="hold" or hold):
        con.execute("INSERT OR IGNORE INTO decisions VALUES(?,'hold')",(token,))
        state(con,path.name,sig,"review","待本人核对",token)
        return None
    return digest

def decide(con,home,inbox,token,decision,reserve_mib=0,cap=0):
    if decision not in ("approve","skip") or not token or min(reserve_mib,cap)<0:
        raise ValueError("请选择待审项目和操作")
    inbox=inbox.resolve()
    fs=inbox.stat()
    folder=f"{inbox}:{fs.st_dev}:{fs.st_ino}"
    row=con.execute("""SELECT path,stamp FROM files WHERE item=? AND state='review'
                     AND EXISTS (SELECT 1 FROM scan_cache WHERE folder=?)""",(token,folder)).fetchone()
    if not row or Path(row[0]).name!=row[0] or nested(inbox,home) or nested(home,inbox):
        raise ValueError("收件目录或待审项目已变化，请重新扫描")
    path=inbox/row[0]
    s=path.lstat()
    if not stat.S_ISREG(s.st_mode) or stable_stat(s)!=row[1]:
        raise ValueError("来源已更改，请重新扫描后再决定")
    kind,stamp=classify(path.name)
    with con:
        expected=inspect_input(con,folder,path,kind,row[1],True,token)
        if expected is None:raise ValueError("项目已跳过")
        if decision=="skip":
            con.execute("INSERT OR REPLACE INTO decisions VALUES(?,'skip')",(token,))
            state(con,path.name,row[1],"ignored","已跳过",token)
            return dict(added=0)
        if reserve_mib and available(home) < (reserve_mib<<20)+s.st_size:
            raise ValueError("可用空间不足，保留待审状态")
        added=copy_one(con,home,path,kind,stamp,s,row[1],expected,cap)
        con.execute("DELETE FROM decisions WHERE token=?",(token,))
        return dict(added=added)


class CapacityError(ValueError):pass

def check_media_structure(stream,size,ext):
    """Cheap container/truncation check on the private staged copy. Not a decoder."""
    def invalid():
        raise ValueError("媒体结构不完整或后缀不符，保留来源，待同步完成后重查")
    head=stream.read(32)
    if len(head)<24:invalid()
    if ext==".png":
        if not head.startswith(b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR"):invalid()
        pos=8
        data=False
        for _ in range(65536):
            stream.seek(pos)
            chunk=stream.read(8)
            if len(chunk)!=8:invalid()
            length=int.from_bytes(chunk[:4],"big")
            pos+=length+12
            if pos>size:invalid()
            if chunk[4:]==b"IDAT" and length:data=True
            if chunk[4:]==b"IEND":
                if length or not data:invalid()
                return
        invalid()
    elif ext in (".jpeg",".jpg"):
        stream.seek(-min(size,4096),2)
        if not head.startswith(b"\xff\xd8\xff") or b"\xff\xd9" not in stream.read():invalid()
    elif ext==".webp":
        if head[:4]!=b"RIFF" or head[8:12]!=b"WEBP" or int.from_bytes(head[4:8],"little")+8!=size:invalid()
    elif ext in (".m4a",".heic",".heif"):
        if head[4:8]!=b"ftyp":invalid()
        pos=0
        boxes=set()
        for _ in range(65536):
            if pos==size:break
            stream.seek(pos)
            h=stream.read(16)
            if len(h)<8:invalid()
            n=int.from_bytes(h[:4],"big")
            header=8
            if n==1:
                if len(h)<16:invalid()
                n=int.from_bytes(h[8:16],"big")
                header=16
            elif n==0:n=size-pos
            if n<header or n>size-pos:invalid()
            if n>header:boxes.add(h[4:8])
            pos+=n
        required={b"ftyp",b"moov",b"mdat"} if ext==".m4a" else {b"ftyp",b"meta"}
        if pos!=size or not required<=boxes:invalid()
    else:invalid()

def copy_one(con,home,path,kind,stamp,s,signature,expected=None,cap=0):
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
        with tmp.open("rb") as f:
            if kind in ("voice","image"):
                check_media_structure(f,s.st_size,path.suffix.lower())
                f.seek(0)
                buf=f.read(64)
            else:buf=f.read()
        fields=decode(path.name,kind,stamp,buf,s.st_mtime_ns//1000000)
        if expected and digest!=expected:raise BlockingIOError()
        family=logical_name(path.name)
        con.execute("BEGIN IMMEDIATE")
        con.execute("INSERT OR IGNORE INTO object_bytes VALUES(?,?,?)",(digest,fields["ext"],s.st_size))
        if con.execute("SELECT changes()").fetchone()[0] and cap and usage(con)>cap:
            raise CapacityError("达到原件库上限，调整上限后重试")
        publish(home,tmp,digest,fields["ext"])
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

def ingest(con,home,inbox,recheck=False,limit=300,automatic=False,reserve_mib=0,review_media=False,cap=0):
    inbox=inbox.resolve()
    home=home.resolve()
    if not inbox.is_dir(): raise ValueError("请先在 Mac 选择可用的 LifeLog 收件目录")
    if nested(inbox,home) or nested(home,inbox): raise ValueError("收件目录和数据库必须分开")
    if cap<0:raise ValueError('容量上限无效')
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
        names=[]; unsupported=0
        with os.scandir(inbox) as it:
            for entry in it:
                name=entry.name
                if name.startswith("."):
                    if name.endswith(".icloud"):names.append(name)
                elif classify(name)[0]:
                    names.append(name)
                elif entry.is_file(follow_symlinks=False):
                    unsupported+=1
        names.sort()
        retry={r[0] for r in con.execute("SELECT path FROM files WHERE state!='ok'")}
        for name in retry.difference(names):con.execute("DELETE FROM files WHERE path=?",(name,))
        if unsupported:
            state(con,UNSUPPORTED_SUMMARY,str(unsupported),"unsupported",
                  f"{unsupported} 个文件的名称或格式不受支持，未读取内容，原件保留")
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
            # Retry pre-fix failures once, keeping file signatures for review intact.
            if prev and prev["state"]=="invalid" and kind!="invalid" and (event_name(name)!=name or (stamp is None and kind!="image" and s.st_size<=MAX_BYTES.get(kind,16384))):
                if con.execute("SELECT detail FROM files WHERE path=?",(name,)).fetchone()[0] in ("文件名或后缀不合约定","超出文件大小上限"):
                    prev=None
            if not recheck and prev and prev["stamp"]==sig and prev["state"] in ("ok","invalid","review","ignored"): continue
            if kind=="invalid":raise ValueError("文件名或后缀不合约定")
            if s.st_size>MAX_BYTES.get(kind,16384):raise ValueError("超出文件大小上限")
            if not s.st_size or time.time()-s.st_mtime<1:raise BlockingIOError()
            if limit and processed>=limit:
                pending+=1
                if not prev or prev["state"]!="queued":state(con,name,sig,"queued","等待下一批导入")
                continue
            if reserve_mib and available(home) < (reserve_mib<<20)+s.st_size:
                state(con,name,sig,"waiting","磁盘空间不足，保留 "+str(reserve_mib)+" MiB，稍后重试")
                continue
            processed+=1
            con.commit()
            with con:
                expected=inspect_input(con,folder,p,kind,sig,review_media)
                if expected:added+=copy_one(con,home,p,kind,stamp,s,sig,expected,cap)
        except CapacityError as exc:
            state(con,name,sig,"waiting",str(exc))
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
    if not isinstance(data,list):raise ValueError("队列批次格式错误")
    if not data:return 0
    added=0
    with con:
        # Reserve the writer before the first duplicate check. Two workers
        # replaying an outbox batch must not both observe the same ID missing.
        if not con.in_transaction:con.execute("BEGIN IMMEDIATE")
        for e in data:
            if e['kind'] not in ["open","close","gap","note","web","article"]:raise ValueError("未知 Mac 动作")
            ident=str(uuid.UUID(e["id"])); t=int(e["at"])
            app=e.get("app","");body=e.get("body","")
            if not isinstance(app,str) or not isinstance(body,str) or len(body)>100000 or len(app)>250:
                raise ValueError("Mac 记录字段格式或长度异常")
            old=con.execute("SELECT at,kind,app,body FROM items WHERE id=?",(ident,)).fetchone()
            if old:
                if tuple(old)!=(t,e["kind"],app,body):raise ValueError("同一编号出现不同记录")
                continue
            insert(con,dict(id=ident,source="mac:"+ident,device="Mac",kind=e["kind"],app=app,
                at=t,first_seen=now(),precision="ms",origin="Mac",body=body,
                ext=None,digest=None,flags="",original_time=string_at(t),filetime=None))
            added+=1
    return added

def ack_batch(out,seq,payload):
    with out:
        out.execute("DELETE FROM batches WHERE seq=? AND payload=?",(seq,payload))

BATCH_ERRORS=(KeyError,TypeError,ValueError,OverflowError,AttributeError,RecursionError)

def hold_batch(con,seq,raw):
    # Commit and verify in the main store BEFORE acknowledging the outbox.
    # The identity includes the source sequence, so a crash can replay the move.
    if isinstance(raw,str):raw=raw.encode()
    if not isinstance(raw,bytes):raise ValueError("批次类型无效，保留原队列")
    key=hashlib.sha256(str(seq).encode()+b"\0"+raw).hexdigest()
    with con:
        con.execute("BEGIN IMMEDIATE")
        con.execute("""CREATE TABLE IF NOT EXISTS held_batches(
            id TEXT PRIMARY KEY, seq INTEGER NOT NULL, payload BLOB NOT NULL, held INTEGER NOT NULL)""")
        con.execute("INSERT OR IGNORE INTO held_batches VALUES(?,?,?,?)",(key,seq,raw,now()))
        if con.execute("SELECT payload FROM held_batches WHERE id=?",(key,)).fetchone()[0]!=raw:
            raise ValueError("隔离副本不一致，保留原队列")

def held_count(con):
    if not con.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='held_batches'").fetchone():
        return 0
    return con.execute("SELECT count(*) FROM held_batches").fetchone()[0]

def retry_held(con):
    recovered=0
    if held_count(con):
        for key,seq,raw in con.execute("SELECT id,seq,payload FROM held_batches ORDER BY held,id"):
            if hashlib.sha256(str(seq).encode()+b"\0"+raw).hexdigest()!=key:continue
            try:
                data=json.loads(raw)
                if not data:continue
                maclog(con,data)
            except BATCH_ERRORS:continue
            with con:con.execute("DELETE FROM held_batches WHERE id=? AND payload=?",(key,raw))
            recovered+=1
    return dict(recovered=recovered,held=held_count(con))

def drain(con,home,quarantine=False):
    path=home/"Outbox.sqlite3"
    if path.is_symlink():raise ValueError("待写队列路径异常")
    saved=blocked=cursor=0
    if path.exists():
        with contextlib.closing(sqlite3.connect(path.as_uri()+"?mode=rw",uri=True,timeout=3)) as out:
            out.execute("PRAGMA trusted_schema=OFF")
            out.execute("PRAGMA secure_delete=ON")
            ceiling=out.execute("SELECT coalesce(max(seq),0) FROM batches").fetchone()[0]
            while cursor<ceiling:
                # Never hold the queue read lock during a main-store commit.
                row=out.execute("SELECT seq,payload FROM batches WHERE seq>? AND seq<=? ORDER BY seq LIMIT 1",
                                (cursor,ceiling)).fetchone()
                if not row:break
                cursor,raw=row
                try:
                    data=json.loads(raw)
                    if not data:raise ValueError("空批次")
                    saved+=maclog(con,data)
                except BATCH_ERRORS:
                    if not quarantine:
                        blocked+=1
                        continue
                    hold_batch(con,cursor,raw)
                # A crash here replays an already-committed UUID without duplicating it.
                ack_batch(out,cursor,raw)
    return dict(saved=saved,blocked=blocked)

def bounds(day):
    start=ms(dt.datetime.strptime(day,"%Y-%m-%d").replace(tzinfo=CN))
    return start,start+86400000

def merge_ms(parts):
    total=0;last=None
    for a,b in sorted(parts):
        total+=max(0,b-(max(a,last) if last is not None else a))
        last=max(last,b) if last is not None else b
    return total
def sessions(con,day,source_rows=None):
    a,b=bounds(day)
    active={}; windows=[]; issues=[]
    def bad(r,why):
        if a<=r['at']<b: issues.append(dict(at=r['at'],app=r['app'],device=r['device'],why=why))
    # Always cap this scan by the time index. The kind/digest replay index
    # can be cheaper across the whole vault but has no chronological prefix.
    if source_rows is None:
        rows=con.execute("""SELECT id,at,device,app,kind,flags FROM items INDEXED BY events_time WHERE at>=? AND at<?
            AND kind IN ('open','close','gap') ORDER BY at,CASE kind WHEN 'close' THEN 0 WHEN 'gap' THEN 1 ELSE 2 END,id""",(a-MAX_INTERVAL,b+MAX_INTERVAL))
    else:
        order={'close':0,'gap':1,'open':2}
        # An internal caller already selected the complete expanded snapshot;
        # use exactly SQL's tie ordering, not encounter order of equal clocks.
        rows=sorted((r for r in source_rows if r['kind'] in order and a-MAX_INTERVAL<=r['at']<b+MAX_INTERVAL),
                    key=lambda r:(r['at'],order[r['kind']],r['id']))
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

def queue_exists(con):
    return bool(con.execute("""SELECT 1 FROM sqlite_master WHERE type='table'
        AND name='recognition_jobs'""").fetchone())

class RecognitionFailure(ValueError):
    def __init__(self, reason):
        self.reason = reason
        super().__init__(reason)

OCR_MAX_BYTES = 16 << 20
SPEECH_MAX_BYTES = 32 << 20

def vision(image):
    # No executable, engine name or data destination comes from the UI or database.
    bundle = Path(__file__).resolve().parent.parent
    helper = bundle/"MacOS"/"LifeLog"
    if sys.platform != "darwin" or bundle.name != "Contents" or not helper.is_file():
        raise RecognitionFailure("engine_error")
    p = subprocess.run([str(helper),"--vision-ocr",str(image)], stdin=subprocess.DEVNULL,
                       stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=30)
    if p.returncode == 3:
        raise RecognitionFailure("too_large")
    if p.returncode or len(p.stdout)>800000:
        raise RecognitionFailure("engine_error")
    try:return p.stdout.decode("utf-8")
    except UnicodeDecodeError as exc:raise RecognitionFailure("engine_error") from exc

def process_ocr(con,home,item,engine=vision):
    return process_recognition(con,home,item,"ocr",engine,OCR_MAX_BYTES)

def process_speech(con,home,item,*,offline_adapter=None):
    # No release adapter yet. No subprocess or cloud fallback if on-device processing
    # is not independently verified, and the public CLI cannot supply this callable.
    if offline_adapter is None:
        return {"state":"unavailable","problem":"offline_unverified"}
    return process_recognition(con,home,item,"speech",offline_adapter,SPEECH_MAX_BYTES)

def process_recognition(con,home,item,kind,engine,maximum):
    # No processing unless invoked for one specifically selected item.
    if recognition.is_paused(con):
        return {"state":"paused"}
    job=recognition.claim(con,kind,now(),item=item)
    if not job:
        row=con.execute("""SELECT state,problem FROM recognition_jobs WHERE item=? AND engine=?""",
                        (item,kind)).fetchone()
        return dict(row) if row else {"state":"not_queued"}
    problem=None
    try:
        with tempfile.TemporaryDirectory(dir=home,prefix="LifeLog-Recognition-") as folder:
            media=Path(folder)/("input"+job["ext"])
            check_object(home,job["digest"],job["ext"],media,max_bytes=maximum)
            text=engine(media)
            if not isinstance(text,str) or len(text)>200000:
                raise RecognitionFailure("too_large")
    except RecognitionFailure as exc:
        problem=exc.reason
    except FileNotFoundError:
        problem="missing"
    except PermissionError:
        problem="permission"
    except (OSError, ValueError):
        problem="unreadable"
    except subprocess.TimeoutExpired:
        problem="engine_error"
    saved=recognition.finish(con,job,now(),problem=problem) if problem else recognition.finish(con,job,now(),text=text)
    if not saved:
        return {"state":"interrupted"}
    if not problem:
        return {"state":"done","has_text":bool(text)}
    row=con.execute("SELECT state FROM recognition_jobs WHERE item=? AND engine=?",(item,kind)).fetchone()
    return {"state":row[0],"problem":problem}

def events(con,home,day,query="",all_days=False,limit=0,offset=0,compact=False,conflicts=False,memory_only=False,item_id=None):
    a,b=bounds(day); values=[]; where=["1"]
    if memory_only:where.append("i.kind IN ('web','article','share','image','voice','note')")
    if item_id:where.append("i.id=?");values.append(item_id)
    if not all_days:
        where.append("i.at>=? AND i.at<?"); values.extend([a,b])
    if conflicts:where.append("instr(i.flags,'同名文件内容变更')>0")
    words=list(dict.fromkeys(query.split()))
    if len(words)>16:raise ValueError("一次最多使用 16 个搜索词")
    queue=queue_exists(con)
    recognized="CASE WHEN j.state='done' THEN j.result ELSE t.content END" if queue else "t.content"
    method="CASE WHEN j.state='done' THEN 'Apple Vision' ELSE t.method END" if queue else "t.method"
    states="j.state AS ocr_state,j.problem AS ocr_problem" if queue else "NULL AS ocr_state,NULL AS ocr_problem"
    speech="CASE WHEN s.state='done' THEN s.result END" if queue else "NULL"
    speech_method="CASE WHEN s.state='done' THEN '本机转写' END" if queue else "NULL"
    join=""" LEFT JOIN recognition_jobs j ON j.item=i.id AND j.engine='ocr'
        AND j.digest=i.digest AND j.ext=i.ext AND i.kind='image'
        LEFT JOIN recognition_jobs s ON s.item=i.id AND s.engine='speech'
        AND s.digest=i.digest AND s.ext=i.ext AND i.kind='voice'""" if queue else ""
    if con.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='local_media'").fetchone():
        join+=" LEFT JOIN local_media lm ON lm.hash=i.digest AND lm.kind=i.kind AND lm.state='done' "
        for_image="CASE WHEN i.kind='image' THEN json_extract(lm.payload,'$.text') END"
        for_voice="CASE WHEN i.kind='voice' THEN json_extract(lm.payload,'$.text') END"
        recognized=f"coalesce(nullif(({recognized}),''),{for_image})"
        method=f"coalesce(({method}),CASE WHEN i.kind='image' AND lm.state='done' THEN 'Apple Vision' END)"
        speech=f"coalesce(nullif(({speech}),''),{for_voice})"
        speech_method=f"coalesce(({speech_method}),CASE WHEN i.kind='voice' AND lm.state='done' THEN '本机转写' END)"
    for word in words:
        where.append("instr(lower(i.app||char(10)||i.body||char(10)||i.source||char(10)||coalesce("+recognized+",'')||char(10)||coalesce("+speech+",'')),lower(?))>0")
        values.append(word)
    sql=f"SELECT i.*,({recognized}) AS recognized,({method}) AS method,({speech}) AS transcript,({speech_method}) AS transcript_method,{states} FROM items i LEFT JOIN texts t ON t.id=i.id"+join+" WHERE "+" AND ".join(where)+" ORDER BY i.at DESC,i.id"
    if limit:
        sql+=" LIMIT ? OFFSET ?";values.extend([limit,offset])
    out=[]
    for row in con.execute(sql,values):
        e=dict(row)
        e["when"]=string_at(e["at"])
        e["received"]=string_at(e["first_seen"])
        e["label"]=TITLE.get(e["kind"],e["kind"])
        e["path"]=str(raw_path(home,e["digest"],e["ext"])) if e['digest'] else ""
        if compact:
            e["body"]=e["body"][:800]; e["recognized"]=(e["recognized"] or "")[:800]
            e["transcript"]=(e["transcript"] or "")[:800]
        out.append(e)
    return out

def trading_day(con,day,**options):
    a,b=bounds(day)
    # Explicit LifeLog observations only; the absence of an app event is not evidence
    # that the user did not watch charts on that day.
    seen=con.execute("""SELECT 1 FROM items WHERE at>=? AND at<?
        AND kind IN ('open','close') AND instr(flags,?)=0 AND lower(trim(app)) IN
        ('mt5','metatrader 5','metatrader5') LIMIT 1""",(a,b,CONFLICT)).fetchone()
    return mt5_history.day(con,a,b,seen is not None,**options)

def unsupported_notice(con):
    return con.execute("""SELECT CAST(stamp AS INTEGER),detail FROM files
        WHERE path=? AND state='unsupported'""",(UNSUPPORTED_SUMMARY,)).fetchone()


def report(con,home,day,q="",all_days=False,offset=0,conflicts=False):
    if not con.in_transaction:
        con.execute("BEGIN")
        try:
            return report(con,home,day,q,all_days,offset,conflicts)
        finally:
            con.rollback()
    a,b=bounds(day)
    rows=events(con,home,day,q,all_days,101,offset,True,conflicts)
    extra=sessions(con,day)
    counts={r[0]:r[1] for r in con.execute("SELECT kind,count(*) FROM items WHERE at>=? AND at<? GROUP BY kind",(a,b))}
    stat_api=SimpleNamespace(bounds=bounds,MAX_INTERVAL=MAX_INTERVAL,sessions=sessions,merge_ms=merge_ms)
    stats,stat_scope=research_worker('statistics').sidebar_activity(con,stat_api,day,extra,now())
    fault_sql="""SELECT (SELECT source FROM items i WHERE i.digest=o.digest AND i.ext=o.ext LIMIT 1) path,
              status state,detail FROM objects o WHERE status IN ('missing','damaged','error','format')"""
    problems=[dict(r) for r in con.execute(fault_sql+" LIMIT 50")]
    omitted=unsupported_notice(con)
    if omitted:
        problems.insert(0,dict(path="收件目录",state="unsupported",detail=omitted[1]))
        problems=problems[:50]
    reviews=[dict(r) for r in con.execute("SELECT path,item AS token FROM files WHERE state='review' ORDER BY path LIMIT 30")]
    problems.extend(dict(r) for r in con.execute("SELECT path,state,detail FROM files WHERE state IN ('waiting','queued','invalid') ORDER BY path LIMIT ?",(50-len(problems),)))
    health=audit_status(con)
    conflicts=con.execute("SELECT count(DISTINCT family) FROM items WHERE instr(flags,'同名文件内容变更')>0").fetchone()[0]
    latest=con.execute("SELECT max(received) FROM receipts").fetchone()[0]
    return dict(heldBatches=held_count(con),usedBytes=usage(con),reviews=reviews,trading=trading_day(con,day),
                ocrPaused=recognition.is_paused(con) if queue_exists(con) else True,
                reviewCount=con.execute("SELECT count(*) FROM files WHERE state='review'").fetchone()[0],
                day=day,rows=rows[:100],more=len(rows)>100,coverage=stat_scope['observed_ms'] or 0,
                stats=stats,statScope=stat_scope,
                counts=counts,issues=extra['issues'][:50],unpaired=len(extra['issues']),
                audit=health,conflicts=conflicts,lastReceipt=string_at(latest) if latest is not None else None,
                problems=problems,problemCount=health["faults"]+(omitted[0] if omitted else 0)+con.execute("SELECT count(*) FROM files WHERE state IN ('waiting','queued','invalid')").fetchone()[0],
                total=sum(counts.values()),latest=con.execute("SELECT max(at) FROM items").fetchone()[0])
def duration(t):
    s=t//1000;return f"{s//3600:02}:{(s//60)%60:02}:{s%60:02}"
def output_dir(home,prefix):
    parent=home/"Exports";parent.mkdir(mode=0o700,exist_ok=True)
    meta=parent.lstat()
    if not stat.S_ISDIR(meta.st_mode) or meta.st_uid!=os.getuid():
        raise ValueError("导出目录不是当前用户的实际目录")
    return Path(tempfile.mkdtemp(prefix=prefix+"-",dir=str(parent)))
def write_html(folder,day,data,spans,demo=False,trading=None):
    esc=lambda s:html.escape(s,quote=True)
    template=Path(__file__).with_name("timeline.html").read_text(encoding="utf-8")
    cards=[]
    for r in data:
        detail=r["body"] if r["kind"] not in ("open","close") else ""
        recognized=r["recognized"]
        derived=('<p><strong>图片识别 · '+esc(r["method"] or "本机")+'</strong>\n'+
                 esc(recognized)+'</p>') if recognized else ""
        transcript=r.get("transcript")
        if transcript:
            derived+='<p><strong>语音转写 · 本机</strong>\n'+esc(transcript)+'</p>'
        ref=r.get("attachment")
        link='<a href="'+esc(ref)+'">原件 ↗</a>' if ref else ""
        cards.append('<article data-type="'+esc(r["kind"])+'"><time>'+esc(r["when"][11:23])+
            '</time><div><small>'+esc(r["device"])+'　/　'+esc(r["label"])+'</small>'+
            '<h3>'+esc(r["app"] or r["label"])+'</h3>'+
            ('<p>'+esc(detail)+'</p>' if detail else '')+
            derived+('<em>'+esc(r["flags"])+'</em>' if r["flags"] else '')+'</div>'+link+'</article>')
    trading=trading or {"observed_app":False,"sources":[]}
    trade_html=esc("有 MT5 应用开关记录。" if trading["observed_app"] else "未观测到 MT5 应用开关。")
    if not trading["sources"]:
        trade_html+=" "+esc("未导入交易历史，成交情况未知。")
    for account in trading["sources"]:
        total=account["total_deals"]
        label=account["source"]
        line=(f"{label}：已导入 {account['imported_deals']} 笔，全日总数未知。" if total is None
              else f"{label}：按声明完整的导入历史，共 {total} 笔。")
        trade_html+="<br>"+esc(line)
    values={"TRADE":trade_html,"DATE":day,"COUNT":str(len(data)),"DURATION":duration(spans["coverage"]),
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
    trading=trading_day(con,day)
    folder=output_dir(home,day)
    (folder/"media").mkdir()
    (folder/"INCOMPLETE").touch()
    lines=["# LifeLog  /  "+day,"","北京时间 · 所有记录按源时间排列。前台覆盖时间为已配对区间的并集，仅供估算。",
           "",f"共 {len(data)} 条记录，已配对覆盖 {duration(spans['coverage'])}，配对待核 {len(spans['issues'])} 条。","",
           "交易只读导入，不是实时连接。没有观测到事件的时段不代表没有使用设备。","","## 交易历史","",
           "有 MT5 应用开关记录。" if trading["observed_app"] else "未观测到 MT5 应用开关。"]
    if not trading["sources"]:lines.append("未导入交易历史，成交情况未知。")
    for source in trading["sources"]:
        label=markdown(source["source"])
        if source["total_deals"] is None:
            lines.append(f"- {label}：全日覆盖不足，已导入 {source['imported_deals']} 笔，总数未知。")
        else:
            lines.append(f"- {label}：按声明完整的导入历史，共 {source['total_deals']} 笔。")
    lines+=["","## 已配对的前台时段",""]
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
            if r['kind'] in ('share','note','gap','notify','web','article') and r['body']:lines+=["",*["      "+s for s in r["body"].splitlines()],""]
            if r['recognized']:lines+=["","      图片识别 · "+(r["method"] or "本机"),
                                       *["      "+s for s in r["recognized"].splitlines()],""]
            if r["transcript"]:lines+=["","      语音转写 · 本机",
                                       *["      "+s for s in r["transcript"].splitlines()],""]
    if missing:lines.append(f"\n原件缺失或损坏 {len(missing)} 件，详见 sessions.json。")
    (folder/"sessions.json").write_text(json.dumps(dict(spans,missing=missing,trading=trading),ensure_ascii=False,indent=2),encoding="utf-8")
    write_html(folder,day,data,spans,trading=trading)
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
    if db.execute("PRAGMA user_version").fetchone()[0] not in (1,2,3):
        raise ValueError("不支持此备份版本")
    if db.execute("PRAGMA integrity_check").fetchone()[0]!="ok":
        raise ValueError("备份数据库校验失败")
    required={"items","files","texts"}
    if db.execute("PRAGMA user_version").fetchone()[0]>=2:
        required.update({"objects","receipts","scan_cache","audit_job"})
    if db.execute("PRAGMA user_version").fetchone()[0]==3:
        required.update({"capacity","object_bytes","decisions"})
    tables={r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    if not required<=tables:raise ValueError("备份缺少数据表")
    if db.execute("SELECT 1 FROM items WHERE device='iPhone' AND (digest IS NULL OR ext IS NULL) LIMIT 1").fetchone():
        raise ValueError("备份缺少原件索引")
    return db.execute("SELECT count(*) FROM items").fetchone()[0]

def complete(folder):
    sync_dir(folder)
    (folder/"INCOMPLETE").unlink()
    sync_dir(folder)

def backup(con,home,parent=None):
    con.commit()
    folder=output_dir(parent or home,"Backup")
    (folder/"INCOMPLETE").touch()
    dst=folder/"LifeLog.sqlite3"
    os.close(os.open(dst,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600))
    with contextlib.closing(sqlite3.connect(str(dst))) as db:
        con.backup(db)
        # Do not export inbox paths or filenames of pending or declined imports.
        with db:
            db.execute("PRAGMA secure_delete=ON")
            db.execute("DELETE FROM files")
            db.execute("DELETE FROM scan_cache")
        db.execute("VACUUM")
        items=check_db(db)
        count=snapshot_files(db,home,folder)
    with dst.open("rb") as f:os.fsync(f.fileno())
    manifest={"format":1,"database":file_digest(dst),"items":items,"objects":count}
    with (folder/"snapshot.json").open("x",encoding="utf8") as f:
        json.dump(manifest,f)
        f.flush()
        os.fsync(f.fileno())
    complete(folder)
    return {"output":str(folder),"items":items,"objects":count}

@contextlib.contextmanager
def snapshot_member(path, limit=None):
    # Open only a stable, independent regular snapshot member. Not a link,
    # device, pipe or SQLite database with replay state beside it.
    try:
        fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
    except OSError:
        raise ValueError("备份缺少完整的普通文件") from None
    with os.fdopen(fd,"rb") as stream:
        meta=os.fstat(stream.fileno())
        if (not stat.S_ISREG(meta.st_mode) or meta.st_nlink!=1 or
                limit is not None and meta.st_size>limit):
            raise ValueError("备份文件类型或大小异常")
        start=stable_stat(meta)
        yield stream
        if start!=stable_stat(os.fstat(stream.fileno())) or start!=stable_stat(path.lstat()):
            raise ValueError("备份文件在校验时发生变化")

def publish_directory(parent_fd,staging,target):
    # Both names are single components of the same retained directory handle.
    # Do not fall back to an exists()+rename(), which can replace an empty directory.
    import ctypes
    try:
        libc=ctypes.CDLL(None,use_errno=True)
        if sys.platform=="darwin":
            rename,flag=libc.renameatx_np,0x00000004  # Darwin RENAME_EXCL
        elif sys.platform.startswith("linux"):
            rename,flag=libc.renameat2,1  # Linux RENAME_NOREPLACE
        else:raise AttributeError()
    except AttributeError:
        raise ValueError("当前文件系统无法安全发布恢复目录") from None
    rename.argtypes=(ctypes.c_int,ctypes.c_char_p,ctypes.c_int,ctypes.c_char_p,ctypes.c_uint)
    rename.restype=ctypes.c_int
    if rename(parent_fd,os.fsencode(staging),parent_fd,os.fsencode(target),flag):
        reason=ctypes.get_errno()
        if reason==errno.EEXIST:raise ValueError("恢复目标必须是全新的目录")
        if reason in (errno.EINVAL,errno.ENOSYS,errno.ENOTSUP):
            raise ValueError("当前文件系统无法安全发布恢复目录")
        raise OSError(reason,"无法发布独立恢复目录")

def remove_restore_staging(parent,folder,identity):
    # Only remove this invocation's private scratch directory, never a
    # previous attempt, an original, or a directory substituted at this path.
    try:
        current=folder.lstat()
        if folder.parent==parent and folder.name.startswith(RESTORE_STAGING_PREFIX) and (
                current.st_dev,current.st_ino)==identity and stat.S_ISDIR(current.st_mode):
            shutil.rmtree(folder)
    except OSError:
        pass  # An interrupted staging name remains permanently ineligible.

def restore(source,target,confirm=lambda:None):
    # Never create the caller's final name until the complete copy is verified.
    if source.is_symlink() or target.is_symlink():raise ValueError("请选择实际目录")
    source=source.resolve(strict=True)
    source_stat=source.stat()
    target=target.resolve()
    if nested(target,source) or nested(source,target):raise ValueError("备份和恢复目录须独立")
    if os.path.lexists(target) or incomplete(target):raise ValueError("恢复目标必须是全新的目录")
    if incomplete(source):raise ValueError("备份未完成")
    original=source/"LifeLog.sqlite3"
    companions=("-wal","-journal","-shm")
    if any(os.path.lexists(str(original)+s) for s in companions):
        raise ValueError("请使用已完成的独立快照")
    with snapshot_member(source/"snapshot.json",4096) as manifest:
        raw=manifest.read(4097)
    try:
        def pairs(rows):
            result=dict(rows)
            if len(result)!=len(rows):raise ValueError()
            return result
        info=json.loads(raw,object_pairs_hook=pairs)
        if (len(raw)>4096 or not isinstance(info,dict) or set(info)!={"format","database","items","objects"}
                or type(info["format"]) is not int or info["format"]!=1
                or not isinstance(info["database"],str) or not re.fullmatch("[0-9a-f]{64}",info["database"])
                or any(type(info[k]) is not int or info[k]<0 for k in ("items","objects"))):
            raise ValueError()
    except (ValueError,TypeError,RecursionError):
        raise ValueError("备份清单格式不支持或不完整") from None

    confirm()
    parent=target.parent
    fd=os.open(parent,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
    stage=parent/(RESTORE_STAGING_PREFIX+uuid.uuid4().hex)
    identity=None
    try:
        pinned=os.fstat(fd)
        if pinned.st_uid!=os.getuid() or pinned.st_mode&0o022:
            raise ValueError("恢复目录须由当前用户独占写入")
        def same_parent():
            confirm()
            meta=parent.lstat()
            if ((meta.st_dev,meta.st_ino)!=(pinned.st_dev,pinned.st_ino) or not stat.S_ISDIR(meta.st_mode)
                    or meta.st_uid!=os.getuid() or meta.st_mode&0o022):
                raise ValueError("恢复目录已变化")
        same_parent()
        os.mkdir(stage.name,mode=0o700,dir_fd=fd)
        meta=os.stat(stage.name,dir_fd=fd,follow_symlinks=False)
        identity=meta.st_dev,meta.st_ino
        same_parent()
        (stage/"INCOMPLETE").touch(exist_ok=False)
        sync_dir(stage)
        sync_dir(parent)
        dst=stage/"LifeLog.sqlite3"
        with snapshot_member(original) as src, os.fdopen(os.open(dst,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600),"wb") as out:
            shutil.copyfileobj(src,out,1<<20)
            out.flush()
            os.fsync(out.fileno())
        if file_digest(dst)!=info["database"]:raise ValueError("数据库 SHA-256 不符")
        with contextlib.closing(sqlite3.connect(dst.as_uri()+"?mode=ro&immutable=1",uri=True)) as db:
            items=check_db(db)
            count=snapshot_files(db,source,stage)
            if items!=info["items"] or count!=info["objects"]:
                raise ValueError("备份清单数量不符")
        with contextlib.closing(sqlite3.connect(str(dst))) as db:
            with db:
                if db.execute("PRAGMA user_version").fetchone()[0]>=2:
                    db.execute("DELETE FROM scan_cache")
                    db.execute("DELETE FROM audit_job")
                    db.execute("UPDATE objects SET status='ok',detail='',checked=? WHERE status!='format'",(now(),))
                db.execute("DELETE FROM files")
            check_db(db)
            # Preserve structural warnings; restoration proves byte equality only.
        with dst.open("rb") as f:os.fsync(f.fileno())
        end_source=source.lstat()
        if ((end_source.st_dev,end_source.st_ino)!=(source_stat.st_dev,source_stat.st_ino)
                or any(os.path.lexists(str(original)+s) for s in companions) or incomplete(source)):
            raise ValueError("备份在恢复期间不再是独立快照")
        with snapshot_member(source/"snapshot.json",4096) as manifest:
            if manifest.read(4097)!=raw:raise ValueError("备份清单在恢复期间发生变化")
        complete(stage)
        same_parent()
        current=os.stat(stage.name,dir_fd=fd,follow_symlinks=False)
        if (current.st_dev,current.st_ino)!=identity or not stat.S_ISDIR(current.st_mode):
            raise ValueError("恢复暂存目录已变化")
        publish_directory(fd,stage.name,target.name)
        try:os.fsync(fd)
        except OSError as e:
            if e.errno not in (errno.EINVAL,errno.ENOTSUP):raise
    finally:
        os.close(fd)
        if identity is not None:remove_restore_staging(parent,stage,identity)
    return dict(output=str(target),items=items,objects=count)

def secret_input():
    raw=sys.stdin.buffer.read(1025)
    if not 12<=len(raw)<=1024 or b"\0" in raw:
        raise ValueError("口令需为 12 至 1024 个 UTF-8 字节，不能含空字符")
    return raw+b"\0"

def disk_image(args,secret=None):
    if sys.platform!="darwin":raise ValueError("加密镜像需要 macOS")
    # No shell, no password in argv, environment, logging or saved preferences.
    op=args[0]
    for delay in (0,0.5,1.5):
        if delay:time.sleep(delay)
        result=subprocess.run(["/usr/bin/hdiutil",*args],input=secret if secret else b"",
                              env=dict(os.environ,LC_ALL="C"),stdout=subprocess.DEVNULL,stderr=subprocess.PIPE)
        if not result.returncode:return
        # System diagnostics can contain private paths. Only report fixed labels.
        msg=result.stderr.lower()
        busy=any(k in msg for k in (b"resource busy",b"temporarily unavailable",b"device busy"))
        if op=="attach" and b"no mountable file systems" in msg:
            reason="镜像中未找到可挂载的文件系统"
        elif busy:
            reason="镜像设备正忙"
            if op=="detach" or (op=="attach" and not os.path.ismount(args[-2])):continue
        else:
            reason={"attach":"打开镜像失败，请检查口令和文件完整性",
                    "create":"创建加密镜像失败，请检查磁盘空间",
                    "detach":"镜像未卸载，请在访达推出 LifeLog Backup"}.get(op,"镜像操作失败")
        break
    if op=="detach":reason="镜像未卸载，请在访达推出 LifeLog Backup"
    raise ValueError(f"{reason} (hdiutil {op} {result.returncode})")

@contextlib.contextmanager
def mounted(image,secret):
    if image.is_symlink() or not image.is_file() or image.suffix.lower()!=".dmg":
        raise ValueError("请选择可信的 LifeLog 加密镜像")
    mount=Path(tempfile.mkdtemp(prefix="LifeLog-mount-"))
    try:
        disk_image(["attach","-readonly","-nobrowse","-noautoopen","-stdinpass","-mountpoint",str(mount),str(image)],secret)
        try:yield mount
        finally:disk_image(["detach",str(mount)])
    finally:
        # Never recursively remove a mount point, even if detach fails.
        with contextlib.suppress(OSError):mount.rmdir()

def sealed(con,home,secret):
    if sys.platform!="darwin":raise ValueError("加密镜像需要 macOS")
    folder=output_dir(home,"Encrypted")
    (folder/"INCOMPLETE").touch()
    image=folder/"LifeLog.dmg"
    with tempfile.TemporaryDirectory(dir=home,prefix="Backup-staging-") as work:
        snap=backup(con,home,Path(work))
        expected=(Path(snap['output'])/'snapshot.json').read_bytes()
        disk_image(["create","-srcfolder",snap["output"],"-volname","LifeLog Backup",
                    "-fs","HFS+","-format","UDZO","-encryption","AES-256","-stdinpass",str(image)],secret)
    with mounted(image,secret) as source:
        dbpath=source/"LifeLog.sqlite3"
        if (source/"snapshot.json").read_bytes()!=expected or file_digest(dbpath)!=json.loads(expected)["database"]:
            raise ValueError("加密备份回读校验失败")
        with contextlib.closing(sqlite3.connect(dbpath.as_uri()+"?mode=ro&immutable=1",uri=True)) as db:
            check_db(db)
            for d,e in db.execute("SELECT DISTINCT digest,ext FROM items WHERE digest IS NOT NULL"):
                check_object(source,d,e)
    complete(folder)
    return dict(output=str(folder),items=snap['items'],objects=snap['objects'])

def research_worker(name):
    # Fixed internal names only; a request never supplies an import or file path.
    if name not in ('statistics','research','memory','comparison','period_reports','understandings','understanding_model','background_understanding','understanding_queue'):raise ValueError("未知统计模块")
    spec=importlib.util.spec_from_file_location('_ll_research_'+name,Path(__file__).with_name(name+'.py'))
    module=importlib.util.module_from_spec(spec)
    sys.modules[spec.name]=module
    spec.loader.exec_module(module)
    return module


def research_request(home,args):
    raw=sys.stdin.buffer.read(16385)
    if not 0<len(raw)<=16384:raise ValueError("本机研究请求长度异常")
    def pairs(rows):
        out={}
        for k,v in rows:
            if k in out:raise ValueError("请求字段重复")
            out[k]=v
        return out
    def reject(_):
        raise ValueError("请求数值异常")
    try: payload=json.loads(raw,object_pairs_hook=pairs,parse_constant=reject)
    except RecursionError as e: raise ValueError("请求层级异常") from e
    if not isinstance(payload,dict):raise ValueError("本机研究请求格式异常")
    mode=payload.get('mode')
    if not isinstance(mode,str):raise ValueError("本机研究模式异常")
    target=home/'LifeLog.sqlite3'
    if incomplete(home) or target.is_symlink() or not target.is_file():
        raise ValueError("资料库未就绪，无法读取活动统计")
    api=sys.modules[__name__]
    write=mode in ('refresh','stats_tick','publish','report_tick','report_retry','knowledge_refresh','knowledge_alias','understand_model','understand_auto_tick','understand_auto_retry') if args.cmd=='statistics' else mode in ('commit','attest')
    if write and not args.vault_id:
        raise ValueError("保存研究或派生缓存需要已解锁的加密资料库")
    manager=database(home) if write else contextlib.closing(sqlite3.connect(target.as_uri()+"?mode=ro",uri=True,timeout=2))
    with manager as con:
        con.row_factory=sqlite3.Row
        con.execute("PRAGMA trusted_schema=OFF")
        con.execute("PRAGMA temp_store=MEMORY")
        if not write:
            con.execute("PRAGMA query_only=ON")
            con.execute("BEGIN")
        if con.execute("PRAGMA user_version").fetchone()[0]!=3:
            raise ValueError("当前资料库版本不支持研究")
        fences=visibility_module()
        start=fences.current(con) if not write else None
        revision=fences.content(con) if start is not None else None
        if args.cmd=='research-study':
            value=research_worker('research').run(con,home,args,payload,api)
        else:
            module=research_worker('statistics')
            value=statistics_value(con,module,home,api,args,payload)
    if not write:
        final=fences.fresh(target)
        # Detached synthetic/legacy fixtures may have no installed fence yet;
        # the live encrypted app must never display an unversioned response.
        if final!=start or (args.vault_id and start is None):
            raise ValueError("来源可见性已变化，已丢弃旧统计或证据，请重新读取")
        value["_privacy"]=start
        value["_content"]=revision
    return value


def statistics_value(con,module,home,api,args,payload):

    mode=payload['mode']
    if mode=='stats_tick':
        if set(payload)!={'mode'}:raise ValueError('无效统计准备请求')
        return module.rollup_tick(con,api)
    if mode in ('understand_auto_tick','understand_auto_retry'):
        return research_worker('background_understanding').run(con,home,api,module,args,payload)
    if mode in ('understand_model','understand_model_read'):
        return research_worker('understanding_model').run(con,home,api,module,args,payload)
    if mode in ('understand_source','knowledge_refresh','knowledge_timeline','knowledge_alias','knowledge_episode'):
        return research_worker('understandings').run(con,home,api,module,payload)
    if mode=='comparison':
        return research_worker('comparison').dashboard_pair(con,home,api,module,payload)
    if mode=='source':
        ident=payload.get('ref')
        if set(payload) not in ({'mode','ref'},{'mode','ref','report_id'}) or not isinstance(ident,str) or len(ident)>100:
            raise ValueError("证据编号无效")
        if 'report_id' in payload:
            period=research_worker('period_reports')
            meta,status,_=period.fetch(con,module,payload['report_id'])
            if status!='available' or not con.execute(
                    'SELECT 1 FROM ll_period_report_refs_v2 WHERE report_id=? AND id=? LIMIT 1',
                    (meta['report_id'],ident)).fetchone():
                raise ValueError("该历史版本或证据不再可用")
        row=con.execute("SELECT coalesce(flags,'') FROM items WHERE id=?",(ident,)).fetchone()
        reviewed=con.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='ll_review'").fetchone()
        review=con.execute("SELECT state,correction FROM ll_review WHERE id=?",(ident,)).fetchone() if reviewed else None
        if not row or not module.eligible_flags(row[0]) or review and review[0] in ('隐藏','排除'):
            raise ValueError("证据未公开给本机研究页")
        args.item=ident
        evidence=research_worker('memory').run(con,home,api,args,{})
        evidence.update(nearby=[],copies=[],url=None)
        if review and review[0]=='纠正' and review[1]:
            evidence.update(text=review[1],reason='用户纠正',path='',warning='')
        return evidence
    if mode in ('publish','report_history','report_read','report_proof','report_tick','report_retry'):
        return research_worker('period_reports').run(con,module,api,payload)
    return module.run(con,home,api,payload)

def run(args):
    if args.cmd in ("vault-open","vault-create","vault-lock"):
        root=Path(args.home).absolute()
        if args.cmd=="vault-lock":
            vault.lock(root,disk_image)
            return {"locked":True}
        opened=vault.unlock(root,args.cmd=="vault-create",secret_input(),disk_image)
        try:
            store=vault.check(root,opened["identity"])
            with database(store):pass
        except BaseException:
            with contextlib.suppress(ValueError,OSError):vault.lock(root,disk_image)
            raise
        return opened
    if args.cmd=="trade-intake" and not args.vault_id:
        raise ValueError("交易收件只能在已解锁的加密资料库运行")
    if args.vault_id:
        target=Path(args.home).absolute()
        store=vault.checked_target(target,args.cmd,args.vault_id)
        os.environ["SQLITE_TMPDIR"]=str(store)
        os.environ["TMPDIR"]=str(store)
    def confirm_restore():
        if args.vault_id:
            if vault.checked_target(target,args.cmd,args.vault_id)!=store:
                raise ValueError("加密资料库已锁定或发生变化")
    if args.cmd=="unseal":
        if not args.snapshot:raise ValueError("请选择加密备份")
        image=Path(args.snapshot).expanduser()
        if os.path.lexists(image.parent/"INCOMPLETE"):raise ValueError("加密备份未完成")
        with mounted(image,secret_input()) as source:
            return restore(source,Path(args.home).expanduser(),confirm_restore)
    if args.cmd=="restore":
        if not args.snapshot:raise ValueError("请选择备份目录")
        return restore(Path(args.snapshot).expanduser(),Path(args.home).expanduser(),confirm_restore)
    home=Path(args.home).expanduser().resolve()
    inbox=Path(args.inbox).expanduser().resolve() if args.inbox else None
    if inbox and (nested(home,inbox) or nested(inbox,home)):raise ValueError("数据库和收件目录不能相互包含")
    if args.cmd=="archive-read":
        if incomplete(home):raise ValueError("资料库恢复未完成")
        spec=importlib.util.spec_from_file_location("_daily",Path(__file__).with_name("analysis.py"))
        module=importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        pair=module.read_pair(home/"Daily",args.day)
        if pair:
            # A valid pair may still refer to an excluded, superseded or
            # replaced input. Never expose that stale archive via the viewer.
            path=home/"LifeLog.sqlite3"
            fences=visibility_module()
            with contextlib.closing(sqlite3.connect(path.as_uri()+"?mode=ro",uri=True,timeout=2)) as c:
                c.row_factory=sqlite3.Row
                c.execute("PRAGMA trusted_schema=OFF")
                c.execute("PRAGMA query_only=ON")
                c.execute("BEGIN")
                start=fences.current(c)
                if (args.vault_id and not start) or not module.archive_document_visible(c,pair[1]):
                    pair=None
                elif pair[1].get('selected_evidence'):
                    selected=pair[1]['selected_evidence']
                    if not isinstance(selected,list):raise ValueError("日记线索格式异常")
                    checked={}
                    for h in selected:
                        ref=h['ref']
                        if ref not in checked:
                            info=module.meaning.rules.extract(c,home,sys.modules[__name__],module.meaning.stats,
                                                              ref,day=args.day)
                            checked[ref]=[{k:v for k,v in e.items() if k!='quote'}
                                          for e in module.meaning.pages(c,info)]
                        if h not in checked[ref]:
                            pair=None;break
            if fences.fresh(path)!=start:pair=None
        return dict(text=pair[0].decode('utf-8') if pair else '',available=pair is not None)
    if args.cmd in ("statistics","research-study"):
        return research_request(home,args)
    request=None
    if args.cmd=="memory":
        request={} if args.auto or args.item else json.load(sys.stdin)
        if request.get("atlas") and request.get("mode")=="chat_proof":
            dbpath=home/"LifeLog.sqlite3"
            if incomplete(home) or dbpath.is_symlink() or not dbpath.is_file():
                raise ValueError("资料库未就绪，无法回查统计")
            fences=visibility_module()
            spec=importlib.util.spec_from_file_location("_ll_chat_proof",Path(__file__).with_name("chat_proof.py"))
            proof=importlib.util.module_from_spec(spec);spec.loader.exec_module(proof)
            def open_proof():
                con=sqlite3.connect(dbpath.as_uri()+"?mode=ro",uri=True,timeout=2)
                try:
                    con.row_factory=sqlite3.Row
                    con.execute("PRAGMA trusted_schema=OFF")
                    con.execute("PRAGMA query_only=ON")
                    con.execute("BEGIN")
                    return con
                except BaseException:
                    con.close()
                    raise
            with contextlib.closing(open_proof()) as con:
                start=proof.receipt(con,fences)
                values=proof.page(con,home,sys.modules[__name__],request,fences)
            scope_guard=values.pop("_scope_guard",None)
            with contextlib.closing(open_proof()) as con:
                observed=proof.receipt(con,fences)
                if start[0]!=observed[0] or (start[1]!=observed[1] and
                        (not scope_guard or not proof.scope_match(con,sys.modules[__name__],*scope_guard))):
                    return proof.empty("stale",observed[0],request["offset"])
            return values
        if request.get("atlas") and request.get("mode")=="paths":
            # The path view is evidence-only. Bypass database() so a read
            # never creates a vault, migrates the DB, or writes Atlas caches.
            dbpath=home/"LifeLog.sqlite3"
            if incomplete(home) or dbpath.is_symlink() or not dbpath.is_file():
                raise ValueError("资料库未就绪，无法只读回查")
            with contextlib.closing(sqlite3.connect(dbpath.as_uri()+"?mode=ro",uri=True,timeout=2)) as con:
                con.row_factory=sqlite3.Row
                con.execute("PRAGMA trusted_schema=OFF")
                con.execute("PRAGMA query_only=ON")
                if con.execute("PRAGMA user_version").fetchone()[0]!=3:
                    raise ValueError("当前资料库版本不支持只读回查")
                spec=importlib.util.spec_from_file_location("_atlas",Path(__file__).with_name("atlas.py"))
                atlas=importlib.util.module_from_spec(spec);spec.loader.exec_module(atlas)
                return atlas.run(con,home,sys.modules[__name__],args,request)
    with database(home) as con:
        if args.cmd=="trade-intake":
            raw=sys.stdin.buffer.read(16385)
            if len(raw)>16384:raise ValueError("交易请求超过长度限制")
            spec=importlib.util.spec_from_file_location("_trade_intake",Path(__file__).with_name("trade_intake.py"))
            service=importlib.util.module_from_spec(spec);spec.loader.exec_module(service)
            return service.run(con,home,args,json.loads(raw),sys.modules[__name__])
        if args.cmd=="memory":
            spec=importlib.util.spec_from_file_location("_memory",Path(__file__).with_name("memory.py"))
            module=importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            if args.auto:
                args.guard=module.idle_guard()
                args.guard()
            if args.auto or request.get("atlas"):
                spec=importlib.util.spec_from_file_location("_atlas",Path(__file__).with_name("atlas.py"))
                atlas=importlib.util.module_from_spec(spec);spec.loader.exec_module(atlas)
                data=atlas.run(con,home,sys.modules[__name__],args,request)
                if not args.auto:return data
            con.execute("PRAGMA query_only=ON")
            fences=visibility_module()
            privacy=fences.current(con)
            if not privacy:raise ValueError("来源尚未核验")
            values=module.run(con,home,sys.modules[__name__],args,request)
            if fences.fresh(home/"LifeLog.sqlite3")!=privacy:
                raise ValueError("来源已变化，请重新搜索")
            return values
        if args.cmd in ("analyze","center"):
            spec=importlib.util.spec_from_file_location("_daily",Path(__file__).with_name("analysis.py"))
            module=importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            if args.cmd=="center" and args.item:
                a,b=bounds(args.day)
                row=con.execute("SELECT body,digest,ext,kind FROM items WHERE id=? AND at>=? AND at<?",(args.item,a,b)).fetchone()
                stamp=visibility_module().current(con)
                if not row or stamp is None or not module.archive_sources_visible(con,[args.item]):
                    raise ValueError("当日没有可显示的来源")
                found=events(con,home,args.day,item_id=args.item)
                if not found or visibility_module().fresh((home/'LifeLog.sqlite3').absolute())!=stamp:
                    raise ValueError("来源已变化，请重新核验")
                e=found[0]
                text=(e['recognized'] if e['kind']=='image' else e['transcript'] if e['kind']=='voice' else e['body']) or ''
                return dict(text=text[:40000],truncated=len(text)>40000,_privacy=stamp)
            if args.cmd=="center":
                stamp=visibility_module().current(con)
                out=module.center(con,home,sys.modules[__name__],args.day)
                if stamp is None or visibility_module().fresh((home/'LifeLog.sqlite3').absolute())!=stamp:
                    raise ValueError("来源已变化，请重新核验")
                out["_privacy"]=stamp
                return out
            return module.run(con,home,sys.modules[__name__],args)
        if args.cmd=="decide":
            if not inbox:raise ValueError("请接入原收件目录")
            return decide(con,home,inbox,args.token,args.decision,args.reserve_mib,args.cap_mib<<20)
        if args.cmd=="drain":return drain(con,home)
        if args.cmd=="hold-batches":
            drain(con,home,quarantine=True)
            return dict(held=held_count(con))
        if args.cmd=="retry-held":return retry_held(con)
        if args.cmd=="scan":
            if not inbox:raise ValueError("请选择收件目录")
            before=con.total_changes
            result=ingest(con,home,inbox,args.verify,args.limit,args.auto,args.reserve_mib,args.review_media,args.cap_mib<<20)
            return dict(result,changed=con.total_changes!=before)
        if args.cmd=="audit":return audit(con,home,args.limit,args.restart)
        if args.cmd=="receipts":return {"rows":receipts(con,args.limit,args.offset,args.conflicts)}
        if args.cmd=="mt5-import":
            if not all((args.csv,args.source,args.start,args.end,args.offset_basis)):
                raise ValueError("请提供成交 CSV、来源别名、历史区间和偏移依据")
            file=Path(args.csv).expanduser().absolute()
            resolved=file.resolve()
            if nested(resolved,home) or (inbox and nested(resolved,inbox)):
                raise ValueError("成交 CSV 必须放在库与收件目录之外")
            return mt5_history.ingest(con,file,args.source,args.start,args.end,
                                      args.offset_basis,args.complete_history,now())
        if args.cmd=="mt5-day":
            return trading_day(con,args.day,include_deals=True,source=args.source,
                               limit=args.limit,offset=args.offset)
        if args.cmd=="list":
            return report(con,home,args.day,sys.stdin.read().strip() if args.query else "",args.all_days,args.offset,args.conflicts)
        if args.cmd=="log":
            return {"saved":maclog(con,json.load(sys.stdin))}
        if args.cmd=="daily":return export_day(con,home,dt.date.fromisoformat(args.day).isoformat())
        if args.cmd in ("seal","backup"):
            if drain(con,home)["blocked"]:raise ValueError("本机待写队列存在异常，请先核查再备份")
            if args.cmd=="seal":return sealed(con,home,secret_input())
            return backup(con,home)
        if args.cmd in ("ocr-control","ocr-run"):
            recognition.initialize(con,visibility_module())
            if args.cmd=="ocr-control":
                recognition.pause(con,args.ocr_control=="pause")
                return recognition.status(con)
            if not args.item:raise ValueError("请先选一张已入库的图片")
            recognition.enqueue(con,args.item,"ocr",now())
            if args.restart:
                recognition.retry(con,args.item,"ocr",now())
            return process_ocr(con,home,args.item)
@contextlib.contextmanager
def _coord_file(root,name,create=False):
    flags=os.O_RDWR|os.O_NOFOLLOW|os.O_NONBLOCK|os.O_CLOEXEC
    fd=os.open(root/name,flags|(os.O_CREAT if create else 0),0o600)
    try:
        st=os.fstat(fd)
        if (not stat.S_ISREG(st.st_mode) or st.st_uid!=os.getuid()
                or st.st_nlink!=1 or st.st_mode & 0o077):
            raise ValueError("资料库会话文件权限异常")
        yield fd
    finally:
        os.close(fd)


@contextlib.contextmanager
def session_gate(root,control,parent,inode):
    """Keep the vault generation stable across host crashes and normal lock.

    Session.lock is held exclusively by the GUI across all user operations.
    Worker.lock is independent, so workers from ONE session can proceed in
    parallel. A new unlock or detach cannot run while an orphan is still busy.
    These are coordination checks, not authorization against the same OS user.
    """
    if not parent or parent<=1 or not inode or os.getppid()!=parent:
        raise ValueError("应用会话已失效，请从 LifeLog 重新操作")
    directory=root.lstat()
    if (not stat.S_ISDIR(directory.st_mode) or directory.st_uid!=os.getuid()
            or directory.st_mode & 0o077):
        raise ValueError("资料库目录权限异常")
    with _coord_file(root,"Session.lock") as session:
        if str(os.fstat(session).st_ino)!=inode:
            raise ValueError("资料库会话锁已被替换")
        with _coord_file(root,"Worker.lock",create=True) as gate:
            try:
                fcntl.flock(gate,(fcntl.LOCK_EX if control else fcntl.LOCK_SH)|fcntl.LOCK_NB)
            except BlockingIOError:
                raise ValueError("仍有后台任务或资料库切换正在进行，请等待完成后重试") from None
            # Never proceed just because a lock file exists after a crash.
            try:fcntl.flock(session,fcntl.LOCK_SH|fcntl.LOCK_NB)
            except BlockingIOError:pass
            else:raise ValueError("资料库会话没有被应用锁定")
            if (os.getppid()!=parent
                    or not os.path.samestat(directory,root.lstat())
                    or not os.path.samestat(os.fstat(session),(root/"Session.lock").lstat())
                    or not os.path.samestat(os.fstat(gate),(root/"Worker.lock").lstat())):
                raise ValueError("资料库会话已变化，请重新打开")
            yield


def run_session(args):
    target=Path(args.home).expanduser().absolute()
    control=args.cmd in ("vault-open","vault-create","vault-lock")
    if not control and args.vault_id is None:
        # The isolated test CLI must never open an unlocked production
        # Records tree merely because the caller omitted --vault-id.
        resolved=target.resolve()
        if any((p.name==vault.STORE and p.parent.name==vault.MOUNT)
               for p in (resolved,*resolved.parents)) or (resolved/vault.MARK).exists():
            raise ValueError("加密资料库必须从已解锁的应用访问")
        if args.session_parent is not None or args.session_inode is not None:
            raise ValueError("缺少资料库会话标识")
        return run(args)
    if control:
        root=target
    else:
        if not args.vault_id:
            raise ValueError("资料库标识为空")
        store=target.parent if target.name.startswith("Restored-") else target
        if store.name!=vault.STORE or store.parent.name!=vault.MOUNT:
            raise ValueError("目标不在当前加密卷中")
        root=store.parent.parent
    with session_gate(root,control,args.session_parent,args.session_inode):
        return run(args)


def main():
    os.umask(0o077)
    p=argparse.ArgumentParser()
    p.add_argument("cmd",choices=["memory","center","analyze","archive-read","hold-batches","retry-held","vault-open","vault-create","vault-lock","seal","unseal","decide","drain","scan","list","daily","log","backup","statistics","research-study","ocr-control","ocr-run","trade-intake","mt5-import","mt5-day","audit","receipts","restore"])
    p.add_argument("--home",required=True)
    p.add_argument("--vault-id")
    p.add_argument("--session-parent",type=int)
    p.add_argument("--session-inode")
    p.add_argument("--item")
    p.add_argument("--csv")
    p.add_argument("--source")
    p.add_argument("--start")
    p.add_argument("--end")
    p.add_argument("--offset-basis",choices=["broker_statement","verified_manual"])
    p.add_argument("--complete-history",action="store_true")
    p.add_argument("--ocr-control",choices=["pause","resume"],default="pause")
    p.add_argument("--inbox")
    p.add_argument("--snapshot")
    p.add_argument("--day")
    p.add_argument("--reserve-mib",type=int,default=0)
    p.add_argument("--token")
    p.add_argument("--decision",choices=["approve","skip"])
    p.add_argument("--review-media",action="store_true")
    p.add_argument("--cap-mib",type=int,default=0)
    p.add_argument("--auto",action="store_true")
    p.add_argument("--summary-day")
    p.add_argument("--idle-summary",action="store_true")
    p.add_argument("--similar",action="store_true")
    p.add_argument("--restart",action="store_true")
    p.add_argument("--conflicts",action="store_true")
    p.add_argument("--verify",action="store_true")
    p.add_argument("--query",action="store_true")
    p.add_argument("--all-days",action="store_true")
    p.add_argument("--limit",type=int,default=300)
    p.add_argument("--offset",type=int,default=0)
    args=p.parse_args()
    if args.day is None and args.cmd!="analyze":args.day=local(now()).date().isoformat()
    try: print(json.dumps(run_session(args),ensure_ascii=False))
    except (OSError,ValueError,sqlite3.Error,KeyError) as e:
        if args.cmd in ("backup","seal","restore","unseal") and isinstance(e,(OSError,sqlite3.Error)):
            label="恢复" if args.cmd in ("restore","unseal") else "备份"
            print(label+"失败，请检查磁盘空间、权限和快照完整性",file=sys.stderr)
        else:print(str(e),file=sys.stderr)
        return 1
    return 0
if __name__=="__main__":sys.exit(main())
