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


def current(con):
    """Return a token only if every current privacy-mutating table is fenced."""
    if not exists(con,TABLE):
        return None
    reviews=exists(con,'ll_review')
    need=ITEMS|REVIEW if reviews else ITEMS
    if not need<=installed(con):
        return None
    row=con.execute("SELECT lineage,epoch,reviews FROM ll_live_visibility_v1 WHERE id=1").fetchone()
    if not row or bool(row[2])!=reviews:
        return None
    return f"{row[0]}:{row[1]}"


def content(con):
    if current(con) is None:return None
    return con.execute("SELECT content FROM ll_live_visibility_v1 WHERE id=1").fetchone()[0]


def ensure(con):
    """Install inexpensive triggers in a normal writable vault command only."""
    if current(con) is not None:
        return
    has_review=exists(con,'ll_review')
    con.execute("""CREATE TABLE IF NOT EXISTS ll_live_visibility_v1(
                  id INTEGER PRIMARY KEY CHECK(id=1),lineage TEXT NOT NULL,
                  epoch INTEGER NOT NULL CHECK(epoch>=0),reviews INTEGER NOT NULL,content INTEGER NOT NULL)""")
    if 'content' not in {r[1] for r in con.execute("PRAGMA table_info(ll_live_visibility_v1)")}:
        con.execute("ALTER TABLE ll_live_visibility_v1 ADD COLUMN content INTEGER NOT NULL DEFAULT 0")
    # Rotating on installation or repair cannot reauthorize an old snapshot.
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


def fresh(path):
    """Use a distinct SQLite snapshot after the original read has closed."""
    con=sqlite3.connect(path.as_uri()+"?mode=ro",uri=True,timeout=2)
    try:
        con.execute("PRAGMA query_only=ON")
        con.execute("BEGIN")
        return current(con)
    finally:
        con.close()
