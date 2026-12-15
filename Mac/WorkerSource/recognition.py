"""Opt-in, local recognition queue. Engine execution lives outside transactions."""
import contextlib
import uuid

KIND = {"ocr": "image", "speech": "voice"}
LEASE_MS = 5 * 60 * 1000
ATTEMPTS = 3
REASONS = {"missing", "engine_error", "permission", "interrupted", "unreadable", "too_large"}

@contextlib.contextmanager
def write(db):
    # Use a fresh LifeLog connection, not another worker's active transaction.
    db.execute("BEGIN IMMEDIATE")
    try:
        yield
        db.commit()
    except BaseException:
        db.rollback()
        raise

def initialize(db,visibility=None):
    with write(db):
        had_jobs=visibility.exists(db,'recognition_jobs') if visibility else False
        db.execute("""CREATE TABLE IF NOT EXISTS recognition_control(
            id INTEGER PRIMARY KEY CHECK(id=1), paused INTEGER NOT NULL)""")
        db.execute("INSERT OR IGNORE INTO recognition_control VALUES(1,1)")
        db.execute("""CREATE TABLE IF NOT EXISTS recognition_jobs(
            item TEXT NOT NULL, engine TEXT NOT NULL, digest TEXT NOT NULL, ext TEXT NOT NULL,
            state TEXT NOT NULL, scheduled INTEGER NOT NULL, attempts INTEGER NOT NULL DEFAULT 0,
            token TEXT, expires INTEGER, problem TEXT, result TEXT,
            PRIMARY KEY(item,engine))""")
        db.execute("""CREATE INDEX IF NOT EXISTS recognition_pending
            ON recognition_jobs(engine,state,scheduled,item)""")
        db.execute("""CREATE INDEX IF NOT EXISTS recognition_expires
            ON recognition_jobs(state,expires)""")
        if visibility:visibility.ensure(db,new=() if had_jobs else ('recognition_jobs',))

def enqueue(db, item, engine, at):
    if engine not in KIND:
        raise ValueError("不支持的识别任务")
    with write(db):
        media = db.execute("SELECT digest,ext FROM items WHERE id=? AND kind=?",
                           (item, KIND[engine])).fetchone()
        if not media or not media[0] or not media[1]:
            raise ValueError("仅可处理已入库的对应类型原件")
        return bool(db.execute("""INSERT OR IGNORE INTO recognition_jobs
            (item,engine,digest,ext,state,scheduled) VALUES(?,?,?,?,'queued',?)""",
            (item, engine, *media, at)).rowcount)

def pause(db, paused):
    with write(db):
        db.execute("UPDATE recognition_control SET paused=? WHERE id=1",(bool(paused),))

def is_paused(db):
    return bool(db.execute("SELECT paused FROM recognition_control WHERE id=1").fetchone()[0])

def claim(db, engine, at, item=None):
    if engine not in KIND:
        raise ValueError("不支持的识别任务")
    with write(db):
        if is_paused(db):
            return None
        db.execute("""UPDATE recognition_jobs SET state=CASE WHEN attempts>=? THEN 'failed'
            ELSE 'queued' END, token=NULL,expires=NULL,scheduled=?,problem='interrupted'
            WHERE state='running' AND expires<=?""", (ATTEMPTS,at,at))
        if db.execute("SELECT 1 FROM recognition_jobs WHERE state='running' LIMIT 1").fetchone():
            return None
        row = db.execute("""SELECT j.item,j.digest,j.ext,j.attempts FROM recognition_jobs j
            JOIN items i ON i.id=j.item AND i.digest=j.digest AND i.ext=j.ext AND i.kind=?
            WHERE j.engine=? AND j.state='queued' AND j.scheduled<=?
              AND (? IS NULL OR j.item=?)
            ORDER BY j.scheduled,j.item LIMIT 1""",(KIND[engine],engine,at,item,item)).fetchone()
        if row is None:
            return None
        item,digest,ext,attempts = row
        token = uuid.uuid4().hex
        db.execute("""UPDATE recognition_jobs SET state='running',token=?,expires=?,
            attempts=attempts+1,problem=NULL WHERE item=? AND engine=?""",
            (token,at+LEASE_MS,item,engine))
        return dict(item=item,engine=engine,digest=digest,ext=ext,token=token,attempt=attempts+1)

def finish(db, job, at, *, text=None, problem=None):
    if (text is None)==(problem is None) or (problem is not None and problem not in REASONS):
        raise ValueError("无效识别结果")
    if text is not None and (not isinstance(text,str) or len(text)>200000):
        raise ValueError("识别文本超出限制")
    if text is not None:
        scheduled, state = at, "done"
    elif job["attempt"]>=ATTEMPTS or problem in {"missing","permission","unreadable","too_large"}:
        scheduled, state = at, "failed"
    else:
        scheduled, state = at+min(90000,30000*job["attempt"]), "queued"
    with write(db):
        row = db.execute("""UPDATE recognition_jobs
            SET result=?,problem=?,state=?,scheduled=?,token=NULL,expires=NULL
            WHERE item=? AND engine=? AND token=? AND state='running' AND expires>?
              AND EXISTS (SELECT 1 FROM items i WHERE i.id=recognition_jobs.item
                AND i.digest=recognition_jobs.digest AND i.ext=recognition_jobs.ext AND i.kind=?)""",
            (text,problem,state,scheduled,job["item"],job["engine"],job["token"],at,KIND[job["engine"]]))
        return bool(row.rowcount)

def retry(db, item, engine, at):
    with write(db):
        return bool(db.execute("""UPDATE recognition_jobs SET state='queued', attempts=0,scheduled=?,
            problem=NULL WHERE item=? AND engine=? AND state='failed'""",(at,item,engine)).rowcount)

def status(db):
    with contextlib.closing(db.cursor()) as cur:
        paused = is_paused(db)
        counts = cur.execute("""SELECT engine,state,count(*) FROM recognition_jobs
            GROUP BY engine,state ORDER BY engine,state""")
        return {"paused":paused,"counts":[tuple(r) for r in counts]}
