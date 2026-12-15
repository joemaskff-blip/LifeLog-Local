"""Conservative, descriptive comparison of matched foreground-observation days."""
from __future__ import annotations

import datetime as dt

POLICY='lifelog.observation-comparison.v1'
MIN_PAIRS=3
MIN_MATCHED_PCT=80


def _calendar(rows):
    if not isinstance(rows,list) or len(rows)>3660:
        raise ValueError('invalid daily evidence')
    first=None; prev=None
    for r in rows:
        if not isinstance(r,dict):
            raise ValueError('invalid daily evidence record')
        day=dt.date.fromisoformat(r['day'])
        if prev is not None and (day-prev).days!=1:
            raise ValueError('noncontiguous observation coverage')
        if first is None:first=day
        prev=day
    return first,prev


def _observed(row):
    # Partial days may have real foreground time, but should not be in a
    # between-period delta whose missingness can be different.
    ms=row.get('observed_ms')
    return row.get('status')=='observed' and type(ms) is int and 0<=ms<=86_400_000


def _summary(data):
    rows=data['days']
    observed=[r['observed_ms'] for r in rows if type(r.get('observed_ms')) is int and 0<=r['observed_ms']<=86_400_000]
    return dict(observed_ms=sum(observed) if observed else None,
                valid_days=sum(_observed(r) for r in rows),
                partial_days=sum(r.get('status')=='partial' for r in rows),
                missing_days=sum(r.get('status')=='unknown' for r in rows),
                calendar_days=len(rows),truncated=bool(data['truncated']))


def compare(current,prior,period='custom'):
    """Strict matching unchanged; descriptive totals need not align."""
    strict=_strict(current,prior)
    a,b=map(_summary,(current,prior))
    limits=['observed_foreground_only','coverage_not_proven','no_actual_change_or_causality']
    if a['truncated'] or b['truncated']:limits.append('scan_truncated')
    if a['partial_days']+b['partial_days']+a['missing_days']+b['missing_days']:limits.append('partial_or_missing_days')
    if strict['status']!='observed_only':limits.append(strict['reason'])
    # Calendar periods can differ in length or weekday alignment. Show the
    # observed intersection by ordinal position as coverage only, never a delta.
    length=min(a['calendar_days'],b['calendar_days'])
    overlap=sum(_observed(left) and _observed(right) for left,right in zip(current['days'],prior['days']))
    return dict(strict,description=dict(mode='descriptive_only',period=period,current=a,prior=b,
                comparable=dict(matched_days=strict['matched_days'],calendar_days=strict['calendar_days'],
                                available=strict['status']=='observed_only',observed_delta_ms=strict['observed_delta_ms']),
                ordinal_coverage=dict(observed_on_both=overlap,positions=length), limitations=limits))


def _strict(current,prior):
    a,b=current['days'],prior['days']
    a0,a1=_calendar(a); b0,b1=_calendar(b)
    n=len(a); matched=[]
    result=dict(schema=POLICY,status='not_comparable',calendar_days=n,matched_days=0,weekday_aligned=False,
                current_total_ms=None,prior_total_ms=None,observed_delta_ms=None,paired_days=[],
                scope='recorded_foreground_only_not_attention_or_full_coverage',reason='')
    if not a0 or not b0 or n!=len(b) or b1>=a0:
        return dict(result,reason='range_shape')
    if current['range']['timezone']!=prior['range']['timezone']:
        return dict(result,reason='timezone')
    aligned=(a0-b0).days%7==0
    result['weekday_aligned']=aligned
    if current['truncated'] or prior['truncated']:
        return dict(result,reason='range_truncated')
    if not aligned:
        return dict(result,reason='weekday_mismatch')
    for x,y in zip(a,b):
        if _observed(x) and _observed(y):
            matched.append((x,y))
    result.update(matched_days=len(matched),paired_days=[
                  dict(current=x['day'],prior=y['day']) for x,y in matched])
    if len(matched)<MIN_PAIRS or len(matched)*100<n*MIN_MATCHED_PCT:
        return dict(result,reason='insufficient_pairs')
    x=sum(left['observed_ms'] for left,_ in matched)
    y=sum(right['observed_ms'] for _,right in matched)
    return dict(result,status='observed_only',reason='matched_weekday_and_observed_status',
                current_total_ms=x,prior_total_ms=y,observed_delta_ms=x-y)


def dashboard_pair(con,home,api,stats,payload):
    request=dict(payload,mode='dashboard')
    requested_period=request.pop('period',None)
    period=requested_period if requested_period is not None else 'custom'
    anchor=request.pop('anchor',None)
    if period not in stats.PERIODS:raise ValueError('无效比较周期')
    if period!='custom':
        if anchor is not None:
            if 'from' in request or 'through' in request:raise ValueError('不能同时指定锚点和区间')
            first,last=stats.selected_period(period,stats.day(anchor))
            request.update(**{'from':first.isoformat(),'through':last.isoformat()})
        else:
            first,last=map(stats.day,(request.get('from'),request.get('through')))
            if (first,last)!=stats.selected_period(period,first):raise ValueError('比较区间不符合自然周期')
    elif anchor is not None:raise ValueError('自定义比较需要日期区间')
    a=stats.run(con,home,api,request)
    first,last=map(dt.date.fromisoformat,(a['range']['from'],a['range']['through']))
    if requested_period is None:
        period=next((p for p in ('day','week','month','quarter','year')
                     if stats.selected_period(p,first)==(first,last)),'custom')
    # Natural periods may be different lengths. Strict matching stays
    # conservative; the descriptive view discloses coverage on both sides.
    prior_first,prior_last=stats.previous_period(period,first,last)
    if prior_first.year<1970:
        return dict(current=a,prior=None,comparison=None)
    b=stats.run(con,home,api,dict(request,**{'from':prior_first.isoformat(),'through':prior_last.isoformat(),'limit':0}))
    return dict(current=a,prior=b,comparison=compare(a,b,period))
