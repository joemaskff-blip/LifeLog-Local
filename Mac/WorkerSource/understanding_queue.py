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

# CP37. Raw text never lives in the scheduler. A model page is checkpointed
# using the SAME visible-source cache used by the manual inference path.
MODEL_TABLE='ll_understanding_model_jobs_v1'
MODEL_META='ll_understanding_model_meta_v1'
MODEL_KINDS=('note','image','voice','article','share')
MODEL_KINDS_SQL="('note','image','voice','article','share')"
MODEL_RETRY_MS=60_000
MODEL_TRANSIENT_ATTEMPTS=2
MODEL_PERMANENT=frozenset(('protocol_error','duplicate_model_id','model_id_out_of_range','output_truncated'))
MODEL_TRANSIENT=frozenset(('model_timeout','source_read_failed','process_failed'))
MODEL_REASONS=MODEL_PERMANENT|MODEL_TRANSIENT|frozenset(('user_interrupted','privacy_revoked','vault_replaced',
              'model_missing','model_integrity_failed','model_busy','no_valid_evidence','no_content_candidates',
              'background_batch_timeout'))
MODEL_LEASE_MS=10*60_000  # one claim; next launch can recover sooner under the process lock
MODEL_SEED=512
MODEL_MAX_PAGES=4096
MODEL_MAX_OFFSET=10_000_000


def model_setup(c,version):
    setup(c)
    c.execute(f"""CREATE TABLE IF NOT EXISTS {MODEL_TABLE}(
       ref TEXT PRIMARY KEY,kind TEXT NOT NULL,first_seq INTEGER NOT NULL,last_seq INTEGER NOT NULL,
       offset INTEGER NOT NULL DEFAULT 0,pages INTEGER NOT NULL DEFAULT 0,missing INTEGER NOT NULL DEFAULT 0,
       due INTEGER NOT NULL DEFAULT 0,attempts INTEGER NOT NULL DEFAULT 0,state TEXT NOT NULL DEFAULT 'pending',
       reason TEXT NOT NULL DEFAULT '',owner TEXT NOT NULL DEFAULT '') WITHOUT ROWID""")
    c.execute(f"""CREATE TABLE IF NOT EXISTS {MODEL_META}(
       id INTEGER PRIMARY KEY CHECK(id=1),version TEXT NOT NULL,
       cursor TEXT NOT NULL DEFAULT '',seeded INTEGER NOT NULL DEFAULT 0,counter INTEGER NOT NULL DEFAULT 0,
       model_blocked_until INTEGER NOT NULL DEFAULT 0,hooks TEXT NOT NULL DEFAULT '')""")
    c.execute(f"INSERT OR IGNORE INTO {MODEL_META}(id,version) VALUES(1,?)",(version,))
    c.execute(f"CREATE INDEX IF NOT EXISTS ll_understanding_model_status_v1 ON {MODEL_TABLE}(kind,state)")
    for idx,order in (('old','first_seq,ref'),('new','last_seq DESC,ref')):
        c.execute(f"CREATE INDEX IF NOT EXISTS ll_understanding_model_{idx}_v1 ON {MODEL_TABLE}(state,kind,{order},due)")
    # A failed v5 page has no valid receipt at this offset. Recover only
    # obsolete generic codes, not completed pages or interrupted cursors.
    # The new adapter never writes these legacy reasons. Bound each sweep.
    c.execute(f"CREATE INDEX IF NOT EXISTS ll_understanding_model_reason_v1 ON {MODEL_TABLE}(reason,state)")
    c.execute(f"""UPDATE {MODEL_TABLE} SET due=0,attempts=0,state='pending',reason='fragment_policy_changed',owner=''
        WHERE ref IN (SELECT ref FROM {MODEL_TABLE}
        WHERE state IN ('failed','deferred') AND reason IN ('model_rejected','failed') LIMIT 32)""")
    c.execute(f"""UPDATE {MODEL_TABLE} SET due=0,attempts=0,state='pending',reason='fragment_policy_changed',
        pages=pages-1,missing=missing-1,owner=''
        WHERE ref IN (SELECT ref FROM {MODEL_TABLE}
        WHERE state='partial' AND reason='no_supported_spans' AND pages>=1 AND missing>=1 LIMIT 32)""")
    # These hooks run in the same transaction as the existing dirty-source
    # hooks; a projection sweep can drain its own queue without losing model jobs.
    desired={}
    for event in ('insert','update'):
        key=f'll_cp37_model_dirty_{event}_v1'
        desired[key]=f"""CREATE TRIGGER {key} AFTER {event} ON {TABLE} BEGIN
        DELETE FROM {MODEL_TABLE} WHERE ref=NEW.ref AND NOT EXISTS(
          SELECT 1 FROM items WHERE id=NEW.ref AND kind IN {MODEL_KINDS_SQL});
        INSERT INTO {MODEL_TABLE}(ref,kind,first_seq,last_seq)
          SELECT id,kind,NEW.first_seq,NEW.last_seq FROM items WHERE id=NEW.ref AND kind IN {MODEL_KINDS_SQL}
          ON CONFLICT(ref) DO UPDATE SET kind=excluded.kind,last_seq=excluded.last_seq,
            offset=0,pages=0,missing=0,due=0,attempts=0,state='pending',reason='',owner='';
        END"""
    saved=dict(c.execute("SELECT name,sql FROM sqlite_schema WHERE type='trigger' AND name IN (?,?)",tuple(desired)).fetchall())
    dirty_hook_hash=c.execute(f"SELECT hooks FROM {META} WHERE id=1").fetchone()[0]
    expected=hashlib.sha256(json.dumps([desired,dirty_hook_hash,'reseed-from-first-page-v1'],sort_keys=True).encode()).hexdigest()
    prior=c.execute(f"SELECT version,hooks FROM {MODEL_META} WHERE id=1").fetchone()
    if tuple(prior)!=(version,expected) or desired!=saved:
        for name in desired:
            if desired[name]==saved.get(name):continue
            if name in saved:c.execute(f"DROP TRIGGER {name}")
            c.execute(desired[name])
        # A once-per-version bounded reseed; caches dedupe unchanged pages.
        # Avoid scanning the corpus inside this transaction.
        c.execute(f"UPDATE {MODEL_META} SET version=?,hooks=?,cursor='',seeded=0,model_blocked_until=0 WHERE id=1",
                  (version,expected))


def model_seed(c):
    cur,done=c.execute(f"SELECT cursor,seeded FROM {MODEL_META} WHERE id=1").fetchone()
    if done:return True
    # A legacy retry may already be pending at a boundary from an older
    # selector. Restart it once when the versioned seed cursor reaches it.
    # Normal same-policy resumes after seeding retain their checkpoint.
    # Inspect a bounded number of physical rows even in an activity-heavy
    # corpus, then filter kinds. Don't scan for 32 matches across years.
    rows=c.execute("SELECT id,kind FROM items WHERE id>? ORDER BY id LIMIT ?",(cur,MODEL_SEED+1)).fetchall()
    # Skip sparse activity runs quickly, but bound writes for dense archives.
    consumed=0
    eligible=0
    for ref,kind in rows[:MODEL_SEED]:
        consumed+=1
        if kind not in MODEL_KINDS:continue
        c.execute(f"""INSERT INTO {MODEL_TABLE}(ref,kind,first_seq,last_seq) VALUES(?,?,0,0)
                  ON CONFLICT(ref) DO UPDATE SET offset=0,pages=0,missing=0,due=0,
                    attempts=0,state='pending',reason='',owner='' WHERE state<>'pending' OR offset<>0 OR pages<>0 OR missing<>0""",(ref,kind))
        eligible+=1
        if eligible>=32:break
    done=consumed==len(rows)
    c.execute(f"UPDATE {MODEL_META} SET cursor=?,seeded=? WHERE id=1",
              ('' if done else rows[consumed-1][0],int(done)))
    return done


def model_status(c,kinds):
    state={key:0 for key in ('pending','working','ready','partial','failed','extraction','deferred')}
    if not c.execute("SELECT 1 FROM sqlite_schema WHERE type='table' AND name=?",(MODEL_TABLE,)).fetchone():
        return state
    for kind in kinds:
        for status,count in c.execute(f"SELECT state,count(*) FROM {MODEL_TABLE} WHERE kind=? GROUP BY state",(kind,)):
            # Retired/private sources aren't a UI progress category.
            if status in state:state[status]+=count
    return state


def model_claim(c,kinds,now,owner,retry=False):
    seeded=model_seed(c)
    count,blocked=c.execute(f"SELECT counter,model_blocked_until FROM {MODEL_META} WHERE id=1").fetchone()
    if retry:
        for kind in kinds:
            # Recover a bounded group without changing consent/visibility.
            c.execute(f"""UPDATE {MODEL_TABLE} SET state='pending',due=0,attempts=0,reason='manual_retry',
              offset=CASE WHEN state='failed' THEN offset ELSE 0 END,
              pages=CASE WHEN state='failed' THEN pages ELSE 0 END,
              missing=CASE WHEN state='failed' THEN missing ELSE 0 END
              WHERE ref IN (SELECT ref FROM {MODEL_TABLE} WHERE kind=? AND state IN ('failed','partial')
              ORDER BY first_seq,ref LIMIT 32)""",(kind,))
        c.execute(f"UPDATE {MODEL_META} SET model_blocked_until=0 WHERE id=1");blocked=0
    # The caller holds an OS-level exclusive scheduler lock; an old working
    # row is necessarily from a dead / interrupted process. Keep its offset.
    for kind in kinds:
        c.execute(f"UPDATE {MODEL_TABLE} SET state='pending',due=0,owner='',reason='interrupted' WHERE kind=? AND state='working'",(kind,))
    if blocked>now:return None,seeded,'model_unavailable'
    oldest=(count+1)%OLDEST_SHARE==0
    order='first_seq,ref' if oldest else 'last_seq DESC,ref'
    choices=[]
    for kind in kinds:
        for state in ('pending','deferred'):
            row=c.execute(f"""SELECT ref,first_seq,last_seq,offset,pages,missing,attempts
                FROM {MODEL_TABLE} WHERE kind=? AND state=? AND due<=? ORDER BY {order} LIMIT 1""",
                (kind,state,now)).fetchone()
            if row:choices.append(row)
    if not choices:return None,seeded,'idle'
    key=(lambda r:(r[1],r[0])) if oldest else (lambda r:(-r[2],r[0]))
    job=min(choices,key=key);ref=job[0]
    c.execute(f"UPDATE {MODEL_META} SET counter=? WHERE id=1",((count+1)%OLDEST_SHARE,))
    c.execute(f"UPDATE {MODEL_TABLE} SET state='working',owner=?,due=? WHERE ref=?",(owner,now+MODEL_LEASE_MS,ref))
    return tuple(job),seeded,'working'


def model_finish(c,job,owner,now,out):
    ref,_,seq,off,pages,missing,attempts=job
    status=out['status'];nxt=out.get('next_offset')
    code=out.get('reason')
    if not isinstance(code,str) or code not in MODEL_REASONS:code=None
    wait=0;state='pending'
    if status in ('model_rejected','failed') or status=='cancelled' and code in MODEL_TRANSIENT:
        attempts+=1
        code=code or ('protocol_error' if status=='model_rejected' else 'source_read_failed')
        state='failed' if code in MODEL_PERMANENT or attempts>=MODEL_TRANSIENT_ATTEMPTS else 'deferred'
        wait=0 if state=='failed' else MODEL_RETRY_MS
    elif status=='model_unavailable':
        state='deferred';wait=MODEL_RETRY_MS
        c.execute(f"UPDATE {MODEL_META} SET model_blocked_until=? WHERE id=1",(now+MODEL_RETRY_MS*10,))
    elif status in ('cancelled','paused'):
        state='pending';wait=MODEL_RETRY_MS
    elif status in ('retired','extraction','source_changed'):
        state={'retired':'retired','extraction':'extraction','source_changed':'pending'}[status]
        if status=='source_changed':off=pages=missing=attempts=0
    elif status in ('ready','complete','partial','no_supported_spans','empty','limited','paragraph_too_long','source_window_too_long','needs_review'):
        pages+=1;missing+=int(status not in ('ready','complete'))
        if nxt is None:state='partial' if missing else 'ready'
        elif type(nxt) is int and off<nxt<=MODEL_MAX_OFFSET and pages<MODEL_MAX_PAGES:off=nxt
        else:state='partial';status='bounded'
        if status=='no_supported_spans':code=code or 'no_valid_evidence'
        attempts=0
    else:
        # Unknown model-adapter statuses never represent completion.
        state='failed';status='adapter_status_unknown'
    c.execute(f"""UPDATE {MODEL_TABLE} SET state=?,reason=?,offset=?,pages=?,missing=?,attempts=?,due=?,owner=''
                WHERE ref=? AND last_seq=? AND owner=? AND state='working'""",
                (state,code or status,off,pages,missing,attempts,now+wait,ref,seq,owner))
    return state
