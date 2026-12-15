"""Versioned history attestations; independent of the global privacy epoch."""
from bisect import bisect_left
import datetime as dt
import hashlib
import importlib.util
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
    for name in ('statistics.py','comparison.py','chat_queries.py','chat_synthesis.py','meaning.py','grounded_relations.py','activity_display.py','understanding_model.py'):
        stamp.update(name.encode())
        if (root/name).is_file():stamp.update((root/name).read_bytes())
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



def query_tool():
    spec=importlib.util.spec_from_file_location('_ll_history_query',Path(__file__).with_name('chat_queries.py'))
    out=importlib.util.module_from_spec(spec);spec.loader.exec_module(out);return out


def targeted(con,api,plan,lo,hi):
    """A target interval can depend on *another* app opening on its device.
    Keep competitor opens/gaps in the envelope of the target's observed
    attempts. Outside that envelope they cannot change the target pair.
    """
    alias=plan.get('app')
    domain=plan.get('domain')
    platform=plan.get('platform')
    sites=plan['kind']=='sites'
    if plan.get('recap') or plan.get('focus') or plan['kind'] in ('overview','event') or not (alias or (domain and sites)):
        return None,False
    tool=query_tool()
    aliases=set(tool.ALIAS.get(alias,(alias,))) if alias else set()
    if sites:aliases=set()
    target_domain=domain.casefold().removeprefix('www.') if domain else None
    devices={s.casefold() for s in (plan.get('devices') or [plan.get('device','')]) if s}
    rows=[]
    begin,end=lo-api.MAX_INTERVAL,hi+api.MAX_INTERVAL
    for row in con.execute("""SELECT id,at,device,app,kind,flags FROM items INDEXED BY events_time
                              WHERE at>=? AND at<? ORDER BY at,id LIMIT ?""",(begin,end,MAX_ROWS+1)):
        rows.append(tuple(row))
        if len(rows)>MAX_ROWS:return None,True
    # Unrelated rows can still force resource truncation. Bind boundary
    # transitions, not raw counts, preserving ordinary unrelated appends.
    timestamps=[r[1] for r in rows]
    day_size=86_400_000;seen=0
    caps=[]
    stats_spec=importlib.util.spec_from_file_location('_ll_scope_statistics',Path(__file__).with_name('statistics.py'))
    stats=importlib.util.module_from_spec(stats_spec);stats_spec.loader.exec_module(stats)
    for start in range(lo,hi,day_size):
        n=bisect_left(timestamps,start+day_size+api.MAX_INTERVAL)-bisect_left(timestamps,start-api.MAX_INTERVAL)
        seen+=min(n,stats.MAX_DAY_ROWS+1)
        caps.append([n>stats.MAX_DAY_ROWS,seen>stats.MAX_REQUEST_ROWS])
    relevant=[];endpoints={};extra=[]
    left=plan.get('hours',[0,24])[0]*3600000;right=plan.get('hours',[0,24])[1]*3600000
    for ident,at,device,app,kind,flags in rows:
        if devices and device.casefold() not in devices:continue
        host=app.casefold().removeprefix('www.')
        if kind=='web' and lo<=at<hi and right>(at-lo)%86_400_000>=max(0,left-72_000) and (
                platform and tool.douyin_host(host) or sites and host==target_domain):
            relevant.append([ident,at,device,kind]);continue
        if aliases and kind in ('open','close') and tool.norm(app) in aliases:
            relevant.append([ident,at,device,kind])
            endpoints.setdefault(device,[[],[]])[0 if kind=='open' else 1].append(at)
        elif aliases and (kind in ('open','gap') or (kind=='close' and '同名文件内容变更' in flags)):
            extra.append((ident,at,device,kind))
    for ident,at,device,kind in extra:
        if device not in endpoints:continue
        starts,ends=endpoints[device]
        if not starts:continue
        # With no matching close yet, a competitor may close the possible
        # coverage window; stay conservative on its bounded MAX_INTERVAL.
        last=max(ends[-1] if ends else 0,min(hi+api.MAX_INTERVAL,starts[-1]+api.MAX_INTERVAL) if not ends or ends[-1]<=starts[-1] else 0)
        if starts[0]<=at<=last:relevant.append([ident,at,device,kind])
    return [caps,relevant],True


def fingerprint(con,api,plan,memo=None):
    """Existing items can only change under the independent privacy gate.
    Observe appends in the fixed query day and adjacent session boundaries.
    Numeric histories retain their previous observed proof, not a live total.
    """
    out=[]
    for a,b in bounds(plan,api):
        key=(a,b, json.dumps([plan.get(k) for k in ('kind','app','domain','platform','recap','focus','devices','device','hours')],sort_keys=True))
        if memo is not None and key in memo:
            counts=memo[key]
        else:
            narrow,used=targeted(con,api,plan,a,b)
            if used:
                if narrow is None:return None
                counts=('target',narrow)
            else:
                margin=api.MAX_INTERVAL
                counts=(_scope_count(con,a,b),_scope_count(con,a-margin,a,True),_scope_count(con,b,b+margin,True))
            if memo is not None:memo[key]=counts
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
    for name in ('app','domain'):
        if plan.get(name) is not None and (not isinstance(plan[name],str) or len(plan[name])>253):
            raise ValueError('旧查询对象无法核验')
    f=plan.get('focus')
    if f is not None and (not isinstance(f,dict) or f.get('mode') not in ('research','recurrence','perspective','decisions')
                           or not isinstance(f.get('subject'),str) or len(f['subject'])>40):
        raise ValueError('旧查询主题无法核验')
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
    if not stale and '_model_v1' in row and row['_model_v1']!=model:
        stale='model_revised'
    # Intentionally projected allowlist: no plan, scope, privacy stamp, stale
    # raw context, query, or generated proof appears in public history.
    value=dict(turn_id=seq,question=row['question'],answer=row.get('answer',''),sources=row['sources'],
               status='needs_refresh' if stale else 'available',can_revalidate=bool(stale and can))
    if type(row.get('answered_ms')) is int:
        value['answered_ms']=row['answered_ms']
    if row.get('answer_basis') in ('observed_statistics','evidence_review','source_lookup','source_quotes'):
        value['answer_basis']=row['answer_basis']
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
