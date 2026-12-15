"""Privacy-only revision for live research snapshots (not a backup or lock)."""
import sqlite3
import uuid

TABLE = 'll_live_visibility_v1'
PREFIX = 'll_live_visibility_'
ITEMS = frozenset(PREFIX+n+'_v1' for n in ('item_delete','item_update','item_insert'))
REVIEW = frozenset(PREFIX+n+'_v1' for n in ('review_insert','review_update','review_delete'))
_BUMP = 'UPDATE ll_live_visibility_v1 SET epoch=epoch+1,content=content+1 WHERE id=1;'


def exists(con,name):
    return bool(con.execute("SELECT 1 FROM sqlite_schema WHERE type='table' AND name=?",(name,)).fetchone())


def installed(con):
    return {row[0] for row in con.execute(
        "SELECT name FROM sqlite_schema WHERE type='trigger' AND name GLOB 'll_live_visibility_*_v1'")}


DERIVED = {'texts':'text','local_media':'media','recognition_jobs':'recognition'}


def derived_names(table):
    return frozenset(PREFIX+'derived_'+DERIVED[table]+'_'+op+'_v1' for op in ('insert','update','delete'))


def derived_tables(con):
    return {r[0] for r in con.execute(
        "SELECT name FROM sqlite_schema WHERE type='table' AND name IN ('texts','local_media','recognition_jobs')")}


def needs_derived(tables):
    return frozenset().union(*(derived_names(table) for table in tables))


def media_definitions(tables):
    # Visibility includes OCR/ASR payloads, not queue-only fields. Avoid JSON
    # SQL functions inside the triggers: system SQLite's trusted_schema=OFF
    # may disallow such functions; comparing the full payload is conservative.
    found={}
    nonempty=lambda row,col: f"coalesce(length({row}.{col}),0)>0"
    text=lambda row: nonempty(row,'content')
    media=lambda row: f"{row}.state='done' AND {nonempty(row,'payload')}"
    rec=lambda row: f"{row}.state='done' AND {nonempty(row,'result')}"
    for table in sorted(tables):
        if table=='texts':
            published=text
            key=('id',);watch=('id','content','method')
            fallback=("EXISTS(SELECT 1 FROM items i JOIN local_media m ON m.hash=i.digest AND m.kind=i.kind "
                      "WHERE i.id=NEW.id AND i.kind='image' AND "+media('m')+")") if 'local_media' in tables else "0"
        elif table=='local_media':
            published=media
            key=('hash','kind');watch=('hash','kind','state','payload')
            fallback="0"
        else:
            published=rec
            key=('item','engine');watch=('item','engine','digest','ext','state','result')
            paths=["(NEW.engine='ocr' AND EXISTS(SELECT 1 FROM texts t WHERE t.id=NEW.item AND "+text('t')+"))"] if 'texts' in tables else []
            if 'local_media' in tables:
                paths.append("EXISTS(SELECT 1 FROM local_media m WHERE m.hash=NEW.digest AND m.kind="
                             "CASE NEW.engine WHEN 'ocr' THEN 'image' WHEN 'speech' THEN 'voice' END AND "+media('m')+")")
            fallback=' OR '.join(paths) or '0'
        changed=lambda row: ' OR '.join(f"{row}.{col} IS NOT NEW.{col}" for col in watch)
        same=' AND '.join(f"p.{col} IS NEW.{col}" for col in key)
        replaces=f"EXISTS(SELECT 1 FROM {table} p WHERE {same} AND ({published('p')}) AND ({changed('p')}))"
        # BEFORE INSERT sees the replaced row even with SQLite's default
        # recursive_triggers=OFF. Pure new extraction doesn't revoke all views.
        predicates={
            'insert': f"({replaces}) OR (({published('NEW')}) AND ({fallback}) AND "
                      f"NOT EXISTS(SELECT 1 FROM {table} p WHERE {same} AND ({published('p')})))",
            'update': f"(({published('OLD')}) AND ({changed('OLD')})) OR "
                      f"(NOT ({published('OLD')}) AND ({published('NEW')}) AND ({fallback}))",
            'delete': f"({published('OLD')})"}
        for op,predicate in predicates.items():
            name=PREFIX+'derived_'+DERIVED[table]+'_'+op+'_v1'
            found[name]=f"CREATE TRIGGER {name} BEFORE {op.upper()} ON {table} WHEN {predicate} BEGIN {_BUMP} END"
    return found


def current(con):
    """Return a token only if every current privacy-mutating table is fenced."""
    if not exists(con,TABLE):
        return None
    reviews=exists(con,'ll_review')
    need=(ITEMS|REVIEW if reviews else ITEMS)|needs_derived(derived_tables(con))
    if not need<=installed(con):
        return None
    row=con.execute("SELECT lineage,epoch,reviews FROM ll_live_visibility_v1 WHERE id=1").fetchone()
    if not row or bool(row[2])!=reviews:
        return None
    return f"{row[0]}:{row[1]}"


def content(con):
    if current(con) is None:return None
    return con.execute("SELECT content FROM ll_live_visibility_v1 WHERE id=1").fetchone()[0]


def ensure(con,*,new=()):
    """Install inexpensive triggers in a normal writable vault command only."""
    if current(con) is not None:
        return
    has_review=exists(con,'ll_review')
    tables=derived_tables(con)
    # Only the owned table-creation path can attest a previously absent,
    # empty producer. Existing installations/missing hooks fail closed:
    # an unfenced change cannot be excluded, so rotate once on repair.
    new=set(new)
    can_preserve=False
    if new and new<=tables and exists(con,TABLE):
        row=con.execute(f"SELECT reviews FROM {TABLE} WHERE id=1").fetchone()
        old_need=(ITEMS|REVIEW if has_review else ITEMS)|needs_derived(tables-new)
        can_preserve=bool(row and bool(row[0])==has_review and old_need<=installed(con))
        for source in sorted(new):
            if con.execute(f"SELECT 1 FROM {source} LIMIT 1").fetchone():can_preserve=False

    con.execute("""CREATE TABLE IF NOT EXISTS ll_live_visibility_v1(
                  id INTEGER PRIMARY KEY CHECK(id=1),lineage TEXT NOT NULL,
                  epoch INTEGER NOT NULL CHECK(epoch>=0),reviews INTEGER NOT NULL,content INTEGER NOT NULL)""")
    if 'content' not in {r[1] for r in con.execute("PRAGMA table_info(ll_live_visibility_v1)")}:
        con.execute("ALTER TABLE ll_live_visibility_v1 ADD COLUMN content INTEGER NOT NULL DEFAULT 0")
    # Rotating on installation or repair cannot reauthorize an old snapshot.
    if not can_preserve:
        con.execute("INSERT OR REPLACE INTO ll_live_visibility_v1 VALUES (1,?,0,?,0)",
                    (uuid.uuid4().hex,int(has_review)))
    con.execute("""CREATE TRIGGER IF NOT EXISTS ll_live_visibility_item_insert_v1 AFTER INSERT ON items
                BEGIN UPDATE ll_live_visibility_v1 SET content=content+1 WHERE id=1; END""")
    con.execute("CREATE TRIGGER IF NOT EXISTS ll_live_visibility_item_delete_v1 AFTER DELETE ON items BEGIN "+_BUMP+" END")
    con.execute("""CREATE TRIGGER IF NOT EXISTS ll_live_visibility_item_update_v1
        AFTER UPDATE OF id,at,app,device,kind,flags,body,digest,ext,source ON items
        WHEN OLD.id IS NOT NEW.id OR OLD.at IS NOT NEW.at OR OLD.app IS NOT NEW.app OR
        OLD.device IS NOT NEW.device OR OLD.kind IS NOT NEW.kind OR OLD.flags IS NOT NEW.flags OR
        OLD.body IS NOT NEW.body OR OLD.digest IS NOT NEW.digest OR OLD.ext IS NOT NEW.ext OR OLD.source IS NOT NEW.source
        BEGIN """+_BUMP+" END")
    if has_review:
        for event in ("INSERT","UPDATE","DELETE"):
            compare=(" WHEN OLD.id IS NOT NEW.id OR OLD.state IS NOT NEW.state OR OLD.correction IS NOT NEW.correction"
                     if event=="UPDATE" else "")
            con.execute(f"CREATE TRIGGER IF NOT EXISTS ll_live_visibility_review_{event.lower()}_v1 "
                        f"AFTER {event} ON ll_review"+compare+" BEGIN "+_BUMP+" END")

    drafts=media_definitions(tables)
    existing=dict(con.execute("SELECT name,sql FROM sqlite_schema WHERE type='trigger' AND name GLOB 'll_live_visibility_derived_*_v1'"))
    for name,sql in drafts.items():
        if existing.get(name)==sql:continue
        if name in existing:con.execute(f"DROP TRIGGER {name}")
        con.execute(sql)


def fresh(path):
    """Use a distinct SQLite snapshot after the original read has closed."""
    con=sqlite3.connect(path.as_uri()+"?mode=ro",uri=True,timeout=2)
    try:
        con.execute("PRAGMA query_only=ON")
        con.execute("BEGIN")
        return current(con)
    finally:
        con.close()
