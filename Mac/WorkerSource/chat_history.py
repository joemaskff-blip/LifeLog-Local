"""Versioned history attestations; independent of the global privacy epoch."""
import datetime as dt
import hashlib
import json
import re
from pathlib import Path

KEY = re.compile(r'对话 · [0-9a-f]{8}\Z')
DAY = dt.timedelta(days=1)
FIXED = {'duration','overview','sites','event','comparison','platform'}
TITLE = {'activity':'活动查询','lookup':'资料回查','legacy':'本机对话'}
MAX_SCOPE_DAYS = 366
# Read at most a limited number of metadata rows per slice. Crossing the cap
# avoids a false "available" status rather than caching an incomplete proof.
MAX_ROWS = 320_000


def statistics_revision():
    root=Path(__file__).resolve().parent
    stamp=hashlib.sha256()
    for name in ('statistics.py','comparison.py','chat_queries.py'):
        stamp.update(name.encode())
        stamp.update((root/name).read_bytes())
    return stamp.hexdigest()


def _date(raw):
    if not isinstance(raw,str) or not re.fullmatch(r'[0-9]{4}-[0-9]{2}-[0-9]{2}',raw):
        raise ValueError('旧查询日期不可核验')
    value=dt.date.fromisoformat(raw)
    if not 1968<=value.year<=2101:
        raise ValueError('旧查询日期超出范围')
    return value


def bounds(plan,api):
    if not isinstance(plan,dict) or plan.get('kind') not in FIXED:
        raise ValueError('该回答没有固定范围')
    first,last=_date(plan.get('first')),_date(plan.get('last'))
    n=(last-first).days+1
    if not 1<=n<=MAX_SCOPE_DAYS:
        raise ValueError('旧查询范围过长')
    windows=[(first,last)]
    if plan['kind']=='comparison':
        raw=plan.get('explicit_prior')
        if raw is None:
            prior=(first-n*DAY,first-DAY)
        elif isinstance(raw,list) and len(raw)==2:
            prior=tuple(map(_date,raw))
        else:
            raise ValueError('旧对照组格式不完整')
        if dt.date(1970,1,1)<=prior[0]<=prior[1] and (prior[1]-prior[0]).days<MAX_SCOPE_DAYS:
            windows.append(prior)
    return tuple(dict.fromkeys((api.bounds(a.isoformat())[0],api.bounds(b.isoformat())[1]) for a,b in windows))


def _scope_count(con,start,end,edges=False):
    extra=" AND kind IN ('open','close','gap')" if edges else ""
    # Counting capped indexed input, not reading or hashing private text.
    row=con.execute("SELECT COUNT(*) FROM (SELECT 1 FROM items INDEXED BY events_time "
                    "WHERE at>=? AND at<?"+extra+" LIMIT ?)",(start,end,MAX_ROWS+1)).fetchone()
    return row[0] if row and row[0]<=MAX_ROWS else None


def fingerprint(con,api,plan,memo=None):
    """Existing items can only change under the independent privacy gate.
    Observe appends in the fixed query day and adjacent session boundaries.
    Numeric histories retain their previous observed proof, not a live total.
    """
    out=[]
    for a,b in bounds(plan,api):
        if memo is not None and (a,b) in memo:
            counts=memo[(a,b)]
        else:
            margin=api.MAX_INTERVAL
            counts=(_scope_count(con,a,b),_scope_count(con,a-margin,a,True),_scope_count(con,b,b+margin,True))
            if memo is not None:memo[(a,b)]=counts
        if any(x is None for x in counts):return None
        out.append([a,b,*counts])
    return hashlib.sha256(json.dumps(out,separators=(',',':')).encode()).hexdigest()


def validate_plan(plan,api):
    if not isinstance(plan,dict):
        raise ValueError('只能重新核对固定区间的统计回答')
    # Typed plans are created by chat_queries and stored locally. Reject
    # unexpected format before it can be passed to a query implementation.
    bounds(plan,api)
    hours=plan.get('hours')
    if not isinstance(hours,list) or len(hours)!=2 or not all(type(x) is int for x in hours) or not 0<=hours[0]<hours[1]<=24:
        raise ValueError('旧查询时段无法核验')
    if any(not isinstance(plan.get(k),str) for k in ('device','category','source')):
        raise ValueError('旧查询范围无法核验')
    return plan


def history_row(raw,privacy):
    try:
        row=json.loads(raw)
        if isinstance(row,dict) and row.get('_privacy')==privacy and isinstance(row.get('question'),str) and isinstance(row.get('sources'),list):
            return row
    except (TypeError,ValueError,RecursionError):
        pass
    return None


def display(row,seq,con,api,revision,model,memo):
    if row is None:
        return dict(turn_id=seq,question='旧问题已隐藏',answer='来源可见性已变化，已隐藏旧内容和证据。',
                    sources=[],status='stale',freshness_reason='privacy_changed',can_revalidate=False)
    p=row.get('plan')
    stale=None
    can=False
    if p:
        try:
            validate_plan(p,api)
            can=True
            current=fingerprint(con,api,p,memo)
        except (ValueError,TypeError,KeyError):
            current=None
        passed=row.get('_scope_v1')
        if not isinstance(passed,dict):
            stale='legacy_snapshot'
        elif passed.get('statistics')!=revision:
            stale='statistics_revised'
        elif current is None or current!=passed.get('input'):
            stale='scope_changed'
    elif '_model_v1' in row and row['_model_v1']!=model:
        stale='model_revised'
    # Intentionally projected allowlist: no plan, scope, privacy stamp, stale
    # raw context, query, or generated proof appears in public history.
    value=dict(turn_id=seq,question=row['question'],answer=row.get('answer',''),sources=row['sources'],
               status='needs_refresh' if stale else 'available',can_revalidate=bool(stale and can))
    if stale:value['freshness_reason']=stale
    return value


def labels(con):
    con.execute("""CREATE TABLE IF NOT EXISTS ll_chat_labels_v1(
        name TEXT PRIMARY KEY, ordinal INTEGER UNIQUE NOT NULL, kind TEXT NOT NULL)""")


def remember_label(con,name,kind):
    con.execute("""INSERT OR IGNORE INTO ll_chat_labels_v1(name,ordinal,kind)
              SELECT ?,coalesce(max(ordinal),0)+1,? FROM ll_chat_labels_v1""",(name,kind))


def titles(con,options):
    result={}
    permitted=set(options)
    for key,ordinal,kind in con.execute('SELECT name,ordinal,kind FROM ll_chat_labels_v1'):
        if key in permitted and type(ordinal) is int and ordinal>0:
            result[key]=TITLE.get(kind,'本机对话')+f' · {ordinal:03d}'
    return result
