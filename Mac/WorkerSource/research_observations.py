"""Bounded local views of observed material, not inferred intentions or emotion."""
import datetime as dt
import re
import unicodedata

MAX_SCAN = 1000
MAX_RESULTS = 48
BODY_SCAN = 8192
QUOTE = 360
MINUTES = frozenset((15, 30, 60))
SOURCES = {"note": "recorded_note_author_unverified", "article": "captured_external_source",
           "share": "shared_source_author_unverified"}

def need(ok, message="研究观察范围无效"):
    if not ok:
        raise ValueError(message)

def norm(value):
    return unicodedata.normalize("NFKC", value).casefold()

def day(value):
    need(isinstance(value,str) and re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}",value))
    return dt.date.fromisoformat(value)

def visibility(stats,con):
    if stats.table_exists(con,"ll_review"):
        return (" LEFT JOIN ll_review r ON r.id=i.id", " AND coalesce(r.state,'')=''")
    return "", ""

def timeline(con,api,stats,payload):
    need(set(payload)=={"mode","topic","from","through"})
    topic=payload["topic"]
    need(isinstance(topic,str) and 2<=len(topic)<=72 and topic==topic.strip() and topic.isprintable())
    first,last=day(payload["from"]),day(payload["through"])
    now=api.now()
    need(0<=(last-first).days<=90 and last<=api.local(now).date())
    left,right=api.bounds(first.isoformat())[0],min(api.bounds(last.isoformat())[1],now+1)
    join,review=visibility(stats,con)
    args=(BODY_SCAN+1,left,right,MAX_SCAN+1)
    rows=con.execute("""SELECT i.id,i.kind,i.at,i.device,i.precision,i.origin,i.flags,substr(i.body,1,?)
      FROM items i INDEXED BY events_time"""+join+"""
      WHERE i.at>=? AND i.at<? AND i.kind IN ('note','article','share')
      AND coalesce(i.flags,'')=''"""+review+" ORDER BY i.at,i.id LIMIT ?",args)
    hits=[]
    scan_limit=False
    long_prefix=False
    result_limit=False
    needle=norm(topic)
    for index,(ident,kind,at,device,precision,origin,flags,body) in enumerate(rows):
        if index==MAX_SCAN:
            scan_limit=True
            break
        if not isinstance(body,str):
            continue
        long_prefix|=len(body)>BODY_SCAN
        if needle not in norm(body[:BODY_SCAN]):
            continue
        if len(hits)==MAX_RESULTS:
            result_limit=True
            break
        trusted=stats.observed_clock(dict(precision=precision,origin=origin,flags=flags))
        exact=(body if 0<len(body)<=QUOTE and "\x00" not in body else None)
        hits.append(dict(ref=ident,day=api.local(at).date().isoformat(),record_ms=at,precision=precision,
                         can_anchor=bool(trusted and stats.safe_device(device)!="未知设备"),source=SOURCES[kind],excerpt=exact))
    full=not (scan_limit or result_limit or long_prefix)
    return dict(schema="lifelog.research.theme.v1",from_day=first.isoformat(),through_day=last.isoformat(),
                source_relation="literal_topic_match_not_inferred_viewpoint",time_basis="record_clock_not_authorship",
                incomplete=not full,scan_limited=scan_limit,result_limited=result_limit,long_source_prefix_only=long_prefix,
                status="found" if hits else "unknown_incomplete" if not full else "no_matching_observed_source",
                records=hits,authors_verified=False,mental_state_inferred=False,causal_claim=False)

def anchor(con,stats,ident):
    join,review=visibility(stats,con)
    row=con.execute("""SELECT i.at,i.device,i.precision,i.origin,i.flags,i.kind FROM items i"""+join+"""
      WHERE i.id=? AND coalesce(i.flags,'')=''"""+review,(ident,)).fetchone()
    need(row is not None,"没有可核对的本机事件")
    at,device,precision,origin,flags,kind=row
    require_clock=stats.observed_clock(dict(precision=precision,origin=origin,flags=flags))
    safe=stats.safe_device(device)
    need(kind in SOURCES and safe!="未知设备" and require_clock,"事件的来源时间或设备未经核实")
    return at,safe,precision

def windows(con,api,stats,payload):
    need(set(payload)=={"mode","ref","minutes"})
    ref,minutes=payload["ref"],payload["minutes"]
    need(isinstance(ref,str) and 0<len(ref)<=100 and ref.isprintable())
    need(type(minutes) is int and minutes in MINUTES)
    at,device,precision=anchor(con,stats,ref)
    span=minutes*60000
    start,end=at-span,at+span
    base=dict(schema="lifelog.research.window.v1",anchor_ref=ref,anchor_precision=precision,
              window_minutes=minutes,device=device,timezone="UTC+08:00",windows=[],
              causal_claim=False,attention_measured=False,coverage_proven=False)
    if end>api.now():
        return dict(base,status="window_not_closed")
    first,last=api.local(start).date(),api.local(end-1).date()
    sources={}
    grouped=[]
    for i in range((last-first).days+1):
        key=(first+dt.timedelta(days=i)).isoformat()
        rows,clipped=stats.rows_for(con,api,key)
        # Use the production pairing/clock checks. Reviewed and flagged data
        # is withheld from this finer-grained view even if still local.
        safe_rows=[r for r in rows if not r["flags"] and not r["state"]]
        sources.update((r["id"],r["at"]) for r in safe_rows)
        grouped.append(stats.build_day(con,api,key,safe_rows,clipped))
    trimmed=any(v["truncated"] for v in grouped)
    result=[]
    for name,a,b in (("before",start,at),("after",at,end)):
        intervals={}
        issues=set()
        points=set()
        for bucket in grouped:
            for s in bucket["sessions"]:
                if s["device"]!=device:
                    continue
                x,y=max(a,s["start_ms"]),min(b,s["end_ms"])
                if x<y:
                    intervals[(x,y,tuple(s["refs"]))]=dict(start_ms=x,end_ms=y)
            for point in bucket["points"]:
                if point["device"]==device and a<=point["start_ms"]<b and point["id"]!=ref:
                    points.add(point["id"])
            for signal in bucket["signals"]:
                if signal["device"]!=device:
                    continue
                clock=[sources[key] for key in signal["refs"] if key in sources]
                if clock and min(clock)<b and max(clock)>=a:
                    issues.update(signal["refs"])
        duration=stats.duration(api,intervals.values()) if not trimmed else None
        cited=set(points)|issues|{i for _,_,rs in intervals for i in rs}
        quality=("scan_limited" if trimmed else "partial" if issues else
                 "observed_fragment" if duration is not None or points else "unknown")
        result.append(dict(side=name,from_ms=a,through_exclusive_ms=b,observed_foreground_ms=duration,
                           recorded_points=None if trimmed or not points else len(points),
                           quality=quality,refs=sorted(cited)[:MAX_RESULTS],
                           refs_limited=len(cited)>MAX_RESULTS))
    return dict(base,status="descriptive_only",windows=result)


def switchback_bucket(bucket, gap_seconds=5, ai_seconds=60):
    """Bounded same-device browser→AI→browser observations, not causal claims."""
    from bisect import bisect_left, bisect_right
    from collections import defaultdict
    need(type(gap_seconds) is int and gap_seconds in (2, 5, 10))
    need(type(ai_seconds) is int and ai_seconds in (30, 60, 90))
    if bucket['truncated']:
        return dict(status='scan_limited', matched=None, opportunity=None,
                    with_web_sample=None, devices=[], examples=[], examples_truncated=False)
    by_device=defaultdict(dict)
    web=defaultdict(list)
    bad=defaultdict(list)
    point_time={}
    for p in bucket['points']:
        if p.get('time_observed') and p.get('precision') in ('ms','sec') and p['device']!='未知设备':
            point_time[p['id']]=p['start_ms']
            if p['kind']=='web':
                web[p['device']].append((p['start_ms'],p['id']))
    for signal in bucket['signals']:
        for ref in signal['refs']:
            if ref in point_time:
                bad[signal['device']].append(point_time[ref])
    for s in bucket['sessions']:
        if s.get('time_observed') and s.get('precision') in ('ms','sec') and s['device']!='未知设备' and s['start_ms']<s['end_ms']:
            key=(s['start_ms'],s['end_ms'],s['app'],s['category'])
            existing=by_device[s['device']].get(key)
            if existing is None or tuple(s['refs'])<tuple(existing['refs']):
                by_device[s['device']][key]=s
    summaries=[]; examples=[]
    for device, sessions in sorted(by_device.items()):
        ordered=[r for k,r in sorted(sessions.items())]
        # In conflicting recordings ignore every interval that overlaps another
        # observed interval on this device. Do not glue over removed intervals.
        collisions=set()
        last=-1
        for i,s in enumerate(ordered):
            if last>=0 and ordered[last]['end_ms']>s['start_ms']:
                collisions.add(i);collisions.add(last)
            if last<0 or s['end_ms']>ordered[last]['end_ms']:
                last=i
        marks=sorted(bad[device]); urls=sorted(web[device]); timestamps=[ts for ts,_ in urls]
        opp=count=positive=0
        for i in range(1,len(ordered)-1):
            a,b,c=ordered[i-1:i+2]
            if any(j in collisions for j in (i-1,i,i+1)) or b['category']!='AI 工具' or a['category']!='浏览':
                continue
            if a['app']==b['app'] or b['app']==c['app'] or b['end_ms']-b['start_ms']>ai_seconds*1000:
                continue
            if not (0<=b['start_ms']-a['end_ms']<=gap_seconds*1000 and 0<=c['start_ms']-b['end_ms']<=gap_seconds*1000):
                continue
            if bisect_left(marks,a['start_ms'])!=bisect_right(marks,c['end_ms']):
                continue
            opp+=1
            if c['category']!='浏览' or c['app']!=a['app']:
                continue
            count+=1
            sample=None
            for s in (a,c):
                j=bisect_left(timestamps,s['start_ms'])
                if j<len(urls) and urls[j][0]<s['end_ms']:
                    sample=urls[j][1];break
            positive+=sample is not None
            if len(examples)<MAX_RESULTS:
                examples.append(dict(source_refs=[*a['refs'],*b['refs'],*c['refs']],web_sample_ref=sample,
                                     transition_start_ms=a['end_ms'],return_ms=c['start_ms']))
        summaries.append(dict(device=device,eligible_intervals=len(ordered)-len(collisions),
                              overlapping_intervals_excluded=len(collisions),opportunity=opp,
                              matched=count,with_web_sample=positive))
    total=sum(x['matched'] for x in summaries)
    return dict(status='descriptive_only' if summaries else 'unknown',matched=total if summaries else None,
                opportunity=sum(x['opportunity'] for x in summaries) if summaries else None,
                with_web_sample=sum(x['with_web_sample'] for x in summaries) if summaries else None,
                devices=summaries,examples=examples,examples_truncated=total>len(examples))


def switchbacks(con,api,stats,payload):
    need(set(payload)=={'mode','day','gap_seconds','ai_seconds'})
    key=day(payload['day']).isoformat()
    need(day(key)<=api.local(api.now()).date())
    rows,clipped=stats.rows_for(con,api,key)
    safe=[r for r in rows if not r['state'] and not r['flags']]
    result=switchback_bucket(stats.build_day(con,api,key,safe,clipped),payload['gap_seconds'],payload['ai_seconds'])
    return dict(result,schema='lifelog.research.switchbacks.v1',day=key,timezone='UTC+08:00',
                gap_seconds=payload['gap_seconds'],ai_seconds=payload['ai_seconds'],
                coverage='observed_foreground_only',causal_claim=False,attention_measured=False)
