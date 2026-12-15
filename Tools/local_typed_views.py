"""Bounded typed projections. This module cannot activate a transport or grant access."""
from __future__ import annotations
from collections import Counter
from dataclasses import dataclass
import datetime as dt
import re

SCHEMA = 'lifelog.typed-views.v1'
OUT = 'lifelog.local-typed.v1'
PLAN_FILE = 'typed_projection.json'
MAX_PLAN = 64 << 10
MAX_EXCERPTS = 12
MAX_RANGE = 7
MAX_SELECTED = 48
CONTENT = frozenset(('note','article','image','voice'))
VIEWS = {
    'memory_search': {'from_day','through_day','term'},
    'daily_summary': {'day'},
    'project_history': {'from_day','through_day','project'},
    'evidence_excerpt': {'day','ref'},
    'activity_summary': {'day'},
    'trade_review': {'day'},
    'coverage_status': {'from_day','through_day'},
}
ID = re.compile(r'(?:[A-Fa-f0-9]{64}|[A-Fa-f0-9]{8}(?:-[A-Fa-f0-9]{4}){3}-[A-Fa-f0-9]{12})\Z')
REF = re.compile(r'[a-z][a-z0-9_-]{5,31}\Z')
PRIVATE = re.compile(r'(?i)(?:[a-z]{2,}://|www\.|[/\\](?:users|home|private)[/\\]|'
                     r'[\w.+-]+@[\w.-]+\.[a-z]{2,}|(?:\d[ -]?){7,}|'
                     r'(?:sk|ghp|gho|xoxb)[_-][A-Za-z0-9_-]{7,}|'
                     r'password|private key|bearer\s|密码|密钥|身份证|手机号|住址)')
# Prevent presentation syntax from turning an approved excerpt into an active link.
MARKUP = re.compile(r'[<>\[\]`\\]|\]\(')


def require(ok):
    if not ok:raise ValueError('invalid typed projection')


def safe_text(value,cap):
    require(isinstance(value,str) and 0<len(value)<=cap and value==value.strip()
            and value.isprintable() and not PRIVATE.search(value) and not MARKUP.search(value))
    return value


def identifier(value):
    require(isinstance(value,str) and REF.fullmatch(value))
    return value


@dataclass(frozen=True)
class Request:
    token: str
    view: str
    first: dt.date
    last: dt.date
    kinds: frozenset
    match: str|None

    def days(self):
        for i in range((self.last-self.first).days+1):
            yield (self.first+dt.timedelta(days=i)).isoformat()


def request(value,parse_date,parse_kinds,token_pattern):
    require(isinstance(value,dict) and isinstance(value.get('view'),str) and value['view'] in VIEWS)
    view=value['view']
    require(set(value)=={'token','kinds','view'}|VIEWS[view])
    token=value['token']
    require(isinstance(token,str) and token_pattern.fullmatch(token))
    selected=frozenset(parse_kinds(value['kinds']))
    first=parse_date(value['day'] if 'day' in value else value['from_day'])
    last=first if 'day' in value else parse_date(value['through_day'])
    require(0<=(last-first).days<MAX_RANGE)
    match=None
    if view=='memory_search':
        match=safe_text(value['term'],60)
        require(len(match)>=2)
    elif view=='project_history':match=safe_text(value['project'],40)
    elif view=='evidence_excerpt':match=identifier(value['ref'])
    if view in ('activity_summary','trade_review'):require(selected=={'activity'})
    if view in ('memory_search','project_history','evidence_excerpt'):require(selected<=CONTENT)
    return Request(token,view,first,last,selected,match)


def plan(value,parse_date):
    require(isinstance(value,dict) and set(value)=={'schema','views','selections'} and value['schema']==SCHEMA)
    views,items=value['views'], value['selections']
    require(isinstance(views,list) and 0<len(views)<=len(VIEWS)
            and all(isinstance(x,str) and x in VIEWS for x in views) and len(set(views))==len(views))
    require(isinstance(items,list) and len(items)<=MAX_SELECTED)
    refs=set()
    for entry in items:
        require(isinstance(entry,dict) and set(entry) in (
            {'ref','record_id','day','kind','excerpt'},{'ref','record_id','day','kind','excerpt','project'}))
        ref=identifier(entry['ref']);require(ref not in refs);refs.add(ref)
        require(isinstance(entry['record_id'],str) and ID.fullmatch(entry['record_id']))
        parse_date(entry['day'])
        require(isinstance(entry['kind'],str) and entry['kind'] in CONTENT)
        safe_text(entry['excerpt'],240)
        if 'project' in entry:safe_text(entry['project'],40)
    return frozenset(views),items


def day_counts(records, kinds, event_mapping):
    result=Counter(event_mapping.get(e['kind']) for e in records.values())
    return [dict(kind=k,count=result[k]) for k in sorted(kinds)]


def visible(doc,hidden):
    raw=doc.get('events')
    require(isinstance(raw,list) and len(raw)<=100_000)
    rows={};seen=set()
    for row in raw:
        require(isinstance(row,dict) and isinstance(row.get('id'),str) and row['id'] not in seen)
        seen.add(row['id'])
        if not row.get('flags') and row['id'] not in hidden:
            rows[row['id']]=row
    return rows


def excerpt_proven(entry,row,doc):
    if not row or row.get('kind')!=entry['kind']:return False
    raw=row.get('body','')
    if entry['kind'] in ('image','voice'):
        pool=doc.get('media',{}).get(row.get('media_ref'),{})
        if pool.get('status')!='done':return False
        alternate=row.get('recognized' if entry['kind']=='image' else 'transcript')
        raw=alternate or pool.get('text','')
    return isinstance(raw,str) and entry['excerpt'] in raw


def activity(doc,visible_rows,hidden):
    # Recompute covered time from visible endpoint pairs; omit apps/devices and exact timestamps.
    outside=doc.get('external_endpoints',[])
    require(isinstance(outside,list) and len(outside)<=100_000)
    endpoints={*visible_rows,*(x['id'] for x in outside if not x.get('flags') and x['id'] not in hidden)}
    bounds=doc.get('period')
    require(isinstance(bounds,list) and len(bounds)==2 and all(type(x) is int for x in bounds)
            and bounds[1]-bounds[0]==86400000)
    segments=doc.get('sessions',[])
    require(isinstance(segments,list) and len(segments)<=100_000)
    spans=[]
    for x in segments:
        if x.get('openID') not in endpoints or x.get('closeID') not in endpoints:continue
        a,b=x.get('start'),x.get('end')
        require(type(a) is int and type(b) is int and bounds[0]<=a<b<=bounds[1])
        spans.append((a,b))
    continuous=[]
    for a,b in sorted(spans):
        if not continuous or a>continuous[-1][1]:continuous.append((a,b))
        elif b>continuous[-1][1]:continuous[-1]=(continuous[-1][0],b)
    return dict(status='observed_segments' if continuous else 'coverage_unknown',
                recorded_foreground_ms=sum(b-a for a,b in continuous) if continuous else None,
                paired_segments=len(spans), basis='foreground_time_not_attention')


def trade(doc):
    rows=doc.get('trading',{}).get('sources',[])
    require(isinstance(rows,list) and len(rows)<=128)
    if not rows:return dict(status='trade_coverage_unknown',imported_rows=None,day_total=None,deal_facts=None,
                             basis='no_import_is_not_zero_trades')
    require(all(type(s.get('imported_deals')) is int and 0<=s['imported_deals']<=100_000_000 for s in rows))
    status='source_overlap_unknown' if len(rows)>1 else rows[0].get('coverage')
    require(status in ('source_overlap_unknown','declared_complete','not_complete'))
    amount=sum(s['imported_deals'] for s in rows)
    facts=None
    # Distinct imported aliases may represent the same account. In that case
    # do not collapse an observed deal mix into a single real account review.
    if len(rows)==1:
        known=rows[0].get('deals')
        if isinstance(known,list) and len(known)==amount and amount<=100_000:
            entry=Counter(x.get('entry') for x in known)
            side=Counter(x.get('side') for x in known)
            if set(entry)<={'in','out','out_by','inout'} and set(side)<={'buy','sell'}:
                facts=dict(entry_fills=entry['in'],exit_fills=entry['out']+entry['out_by'],
                           reversal_fills=entry['inout'],buy_fills=side['buy'],sell_fills=side['sell'])
    return dict(status=status,imported_rows=amount,day_total=amount if status=='declared_complete' else None,
                deal_facts=facts,basis='imported_rows_only_no_decision_or_pnl_inference')


def render(req,plans,documents,hide,event_mapping):
    """Accept only committed docs and operator-approved projections; no outbound data source."""
    by={day:visible(doc,hide) for day,doc in documents.items()}
    payload=dict(schema=OUT,view=req.view,first=req.first.isoformat(),last=req.last.isoformat())
    if req.view=='coverage_status':
        return dict(payload,days=[dict(day=d,status='committed_available' if d in by else 'unavailable')
                                  for d in req.days()])
    d=req.first.isoformat()
    if req.view in ('activity_summary','trade_review'):
        if d not in by:return dict(payload,status='unavailable')
        result=activity(documents[d],by[d],hide) if req.view=='activity_summary' else trade(documents[d])
        return dict(payload,**result)
    selections=[]
    for e in plans:
        day=e['day']
        if day not in by or e['kind'] not in req.kinds:continue
        if not excerpt_proven(e,by[day].get(e['record_id']),documents[day]):continue
        if req.view=='memory_search' and req.match.casefold() not in e['excerpt'].casefold():continue
        if req.view=='project_history' and req.match!=e.get('project'):continue
        if req.view=='evidence_excerpt' and req.match!=e['ref']:continue
        row={k:e[k] for k in ('ref','kind','excerpt','day')}
        if req.view=='project_history':row['project']=e['project']
        selections.append(row)
    selections.sort(key=lambda e:(e['day'],e['ref']))
    if req.view=='daily_summary':
        if d not in by:return dict(payload,status='unavailable')
        return dict(payload,status='available',counts=day_counts(by[d],req.kinds,event_mapping),
                    evidence=selections[:MAX_EXCERPTS],limited=len(selections)>MAX_EXCERPTS,
                    basis='approved_excerpts_not_generated_summary')
    return dict(payload,status='available' if selections else 'no_approved_evidence',
                evidence=selections[:MAX_EXCERPTS],limited=len(selections)>MAX_EXCERPTS,
                basis='operator_approved_excerpts_only')


def validate_response(value,req):
    """Closed contract at the private transport boundary; no unknown field survives."""
    require(isinstance(value,dict))
    base={'schema','view','first','last'}
    require(value.get('schema')==OUT and value.get('view')==req.view
            and value.get('first')==req.first.isoformat() and value.get('last')==req.last.isoformat())
    days=list(req.days())
    def count(x,cap=100_000_000):
        return type(x) is int and 0<=x<=cap
    def evidence(rows):
        require(isinstance(rows,list) and len(rows)<=MAX_EXCERPTS)
        refs=set()
        for r in rows:
            expected={'ref','kind','excerpt','day'}
            if req.view=='project_history':expected.add('project')
            require(isinstance(r,dict) and set(r)==expected and r['kind'] in req.kinds and r['day'] in days)
            key=identifier(r['ref']);require(key not in refs);refs.add(key)
            short=safe_text(r['excerpt'],240)
            if req.view=='memory_search':require(req.match.casefold() in short.casefold())
            if req.view=='project_history':require(safe_text(r['project'],40)==req.match)
            if req.view=='evidence_excerpt':require(req.match==key)
    if req.view=='coverage_status':
        require(set(value)==base|{'days'} and isinstance(value['days'],list) and len(value['days'])==len(days))
        for day,r in zip(days,value['days']):
            require(isinstance(r,dict) and set(r)=={'day','status'} and r['day']==day
                    and r['status'] in ('committed_available','unavailable'))
    elif value.get('status')=='unavailable':
        require(req.view in ('daily_summary','trade_review','activity_summary') and set(value)==base|{'status'})
    elif req.view=='activity_summary':
        require(set(value)==base|{'status','recorded_foreground_ms','paired_segments','basis'}
                and value['basis']=='foreground_time_not_attention' and count(value['paired_segments'],100_000))
        ms=value['recorded_foreground_ms']
        require((value['status']=='coverage_unknown' and ms is None and value['paired_segments']==0)
                or (value['status']=='observed_segments' and count(ms,86_400_000) and ms>0 and value['paired_segments']>0))
    elif req.view=='trade_review':
        require(set(value)==base|{'status','imported_rows','day_total','deal_facts','basis'})
        status=value['status'];n=value['imported_rows'];total=value['day_total'];facts=value['deal_facts']
        if status=='trade_coverage_unknown':
            require(n is None and total is None and facts is None and value['basis']=='no_import_is_not_zero_trades')
        else:
            require(value['basis']=='imported_rows_only_no_decision_or_pnl_inference' and count(n,12_800_000_000))
            require((status=='declared_complete' and type(total) is int and total==n)
                    or (status in ('source_overlap_unknown','not_complete') and total is None))
            if facts is not None:
                fields=('entry_fills','exit_fills','reversal_fills','buy_fills','sell_fills')
                require(status!='source_overlap_unknown' and isinstance(facts,dict) and set(facts)==set(fields)
                        and all(count(facts[k],100_000) for k in fields)
                        and sum(facts[k] for k in fields[:3])==sum(facts[k] for k in fields[3:])==n)
    elif req.view=='daily_summary':
        require(set(value)==base|{'status','counts','evidence','limited','basis'} and value['status']=='available'
                and type(value['limited']) is bool and value['basis']=='approved_excerpts_not_generated_summary')
        counts=value['counts'];require(isinstance(counts,list) and len(counts)==len(req.kinds))
        for k,r in zip(sorted(req.kinds),counts):
            require(isinstance(r,dict) and set(r)=={'kind','count'} and r['kind']==k and count(r['count'],100_000))
        evidence(value['evidence'])
    else:
        require(set(value)==base|{'status','evidence','limited','basis'} and type(value['limited']) is bool
                and value['basis']=='operator_approved_excerpts_only')
        evidence(value['evidence'])
        require(value['status']==('available' if value['evidence'] else 'no_approved_evidence'))
    return value
