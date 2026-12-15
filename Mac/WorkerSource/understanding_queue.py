"""Durable, bounded dirty record queue for the deterministic L2 index only."""
import hashlib
import json
import sqlite3

TABLE='ll_understanding_dirty_v2'
META='ll_understanding_dirty_meta_v2'
CUTOFF=16
MAX_ATTEMPTS=4
RETRY_MS=30_000
OLDEST_SHARE=4
PREFIX='ll_understanding_dirty_hook_'
NONCONTENT="('open','close','gap')"

# Only identifiers and scheduling state, never original text or model output.
# Track changes made by existing ingestion, legacy OCR/ASR and review paths,
# including media rows shared by more than one retained source.
SOURCES={
    'items': "SELECT id FROM items WHERE id={row}.id AND kind NOT IN "+NONCONTENT,
    'texts': "SELECT id FROM items WHERE id={row}.id AND kind NOT IN "+NONCONTENT,
    'll_review': "SELECT id FROM items WHERE id={row}.id AND kind NOT IN "+NONCONTENT,
    'recognition_jobs': "SELECT id FROM items WHERE id={row}.item AND kind NOT IN "+NONCONTENT,
    'local_media': "SELECT id FROM items WHERE digest={row}.hash AND kind={row}.kind",
}


def setup(c):
    c.execute(f"""CREATE TABLE IF NOT EXISTS {TABLE}(ref TEXT PRIMARY KEY,
                    first_seq INTEGER NOT NULL,last_seq INTEGER NOT NULL,due INTEGER NOT NULL,
                    attempts INTEGER NOT NULL,failed INTEGER NOT NULL) WITHOUT ROWID""")
    c.execute(f"CREATE INDEX IF NOT EXISTS ll_understanding_recent_v2 ON {TABLE}(failed,last_seq DESC,ref,due)")
    c.execute(f"CREATE INDEX IF NOT EXISTS ll_understanding_oldest_v2 ON {TABLE}(failed,first_seq,ref,due)")
    c.execute(f"""CREATE TABLE IF NOT EXISTS {META}(id INTEGER PRIMARY KEY CHECK(id=1),
                    cursor TEXT NOT NULL,seeded INTEGER NOT NULL,epoch INTEGER NOT NULL,claims INTEGER NOT NULL,
                    hooks TEXT NOT NULL)""")
    c.execute(f"INSERT OR IGNORE INTO {META} VALUES(1,'',0,0,0,'')")
    tables={r[0] for r in c.execute("SELECT name FROM sqlite_schema WHERE type='table' AND name IN ('items','texts','ll_review','recognition_jobs','local_media')")}
    desired={}
    for table in sorted(tables):
        for event,rows in (('insert',('NEW',)),('update',('OLD','NEW')),('delete',('OLD',))):
            key=PREFIX+table+'_'+event+'_v2'
            generated=f"UPDATE {META} SET epoch=epoch+1 WHERE id=1;"
            for row in rows:
                sql=SOURCES[table].format(row=row)
                if table=='items' and event in ('update','delete') and row=='OLD':
                    # A removed source still retires any outstanding work.
                    # No JOIN to the deleted item is possible in an AFTER trigger.
                    sql=f"SELECT {row}.id AS id WHERE {row}.kind NOT IN {NONCONTENT}"
                generated+=f"""INSERT INTO {TABLE}(ref,first_seq,last_seq,due,attempts,failed)
                   SELECT id,(SELECT epoch FROM {META} WHERE id=1),(SELECT epoch FROM {META} WHERE id=1),0,0,0
                   FROM ({sql}) WHERE 1
                   ON CONFLICT(ref) DO UPDATE SET last_seq=excluded.last_seq,due=0,attempts=0,failed=0;"""
            desired[key]=f"CREATE TRIGGER {key} AFTER {event} ON {table} BEGIN {generated} END"
    active={r[0]:r[1] for r in c.execute("SELECT name,sql FROM sqlite_schema WHERE type='trigger' AND name GLOB ?",(PREFIX+'*',))}
    wanted=hashlib.sha256(json.dumps(desired,sort_keys=True).encode()).hexdigest()
    previous=c.execute(f"SELECT hooks FROM {META} WHERE id=1").fetchone()[0]
    if previous!=wanted or active!=desired:
        # Source changes while a hook was absent cannot be ruled out. Start a
        # bounded reread. Fingerprint checks still prevent stale display.
        for trigger in desired:
            if trigger in active and active[trigger]!=desired[trigger]:c.execute(f"DROP TRIGGER {trigger}")
            if active.get(trigger)!=desired[trigger]:c.execute(desired[trigger])
        for trigger in active.keys()-desired.keys():
            if trigger in {PREFIX+t+'_'+op+'_v2' for t in SOURCES for op in ('insert','update','delete')}:
                c.execute(f"DROP TRIGGER {trigger}")
        c.execute(f"UPDATE {META} SET cursor='',seeded=0,hooks=? WHERE id=1",(wanted,))


def seed(c,n):
    cursor,done=c.execute(f"SELECT cursor,seeded FROM {META} WHERE id=1").fetchone()
    if done:return True
    rows=c.execute("SELECT id FROM items WHERE id>? AND kind NOT IN "+NONCONTENT+" ORDER BY id LIMIT ?",(cursor,n+1)).fetchall()
    # Seeded historical records receive a low sequence. An existing dirty
    # correction/new item keeps its original priority and retry state.
    c.executemany(f"INSERT OR IGNORE INTO {TABLE} VALUES(?,0,0,0,0,0)",((row[0],) for row in rows[:n]))
    finished=len(rows)<=n
    c.execute(f"UPDATE {META} SET cursor=?,seeded=? WHERE id=1",('' if finished else rows[n-1][0],int(finished)))
    return finished


def sweep(c,n,now,project):
    if not 1<=n<=CUTOFF:raise ValueError('整理批次超限')
    setup(c)
    seeded=seed(c,n)
    scanned=changed=errors=0
    claims=c.execute(f"SELECT claims FROM {META} WHERE id=1").fetchone()[0]
    for _ in range(n):
        oldest=(claims+1)%OLDEST_SHARE==0
        order='first_seq,ref' if oldest else 'last_seq DESC,ref'
        idx='ll_understanding_oldest_v2' if oldest else 'll_understanding_recent_v2'
        job=c.execute(f"""SELECT ref,attempts FROM {TABLE} INDEXED BY {idx}
                          WHERE failed=0 AND due<=? ORDER BY {order} LIMIT 1""",(now,)).fetchone()
        if job is None:break
        ref,attempts=job
        claims=(claims+1)%OLDEST_SHARE;scanned+=1
        c.execute("SAVEPOINT understand_one_v2")
        try:
            output=project(ref)
        except (ValueError,OSError,sqlite3.IntegrityError):
            c.execute("ROLLBACK TO understand_one_v2")
            c.execute("RELEASE understand_one_v2")
            attempts+=1;errors+=1
            c.execute(f"UPDATE {TABLE} SET attempts=?,due=?,failed=? WHERE ref=?",
                      (attempts,now+min(RETRY_MS*(2**(attempts-1)),600_000),int(attempts>=MAX_ATTEMPTS),ref))
            continue
        c.execute("RELEASE understand_one_v2")
        c.execute(f"DELETE FROM {TABLE} WHERE ref=?",(ref,))
        changed+=int(bool(output and output['changed']))
    c.execute(f"UPDATE {META} SET claims=? WHERE id=1",(claims,))
    remaining=c.execute(f"SELECT 1 FROM {TABLE} LIMIT 1").fetchone() is not None
    result=dict(scanned=scanned,changed=changed,cycle_complete=seeded and not remaining)
    if errors:result['deferred']=errors
    return result
