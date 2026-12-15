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


def compare(current,prior):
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
    for x,y in zip(a,b):
        if _observed(x) and _observed(y):
            matched.append((x,y))
    result.update(matched_days=len(matched),paired_days=[
                  dict(current=x['day'],prior=y['day']) for x,y in matched])
    if current['truncated'] or prior['truncated']:
        return dict(result,reason='range_truncated')
    if not aligned:
        return dict(result,reason='weekday_mismatch')
    if len(matched)<MIN_PAIRS or len(matched)*100<n*MIN_MATCHED_PCT:
        return dict(result,reason='insufficient_pairs')
    x=sum(left['observed_ms'] for left,_ in matched)
    y=sum(right['observed_ms'] for _,right in matched)
    return dict(result,status='observed_only',reason='matched_weekday_and_observed_status',
                current_total_ms=x,prior_total_ms=y,observed_delta_ms=x-y)


def dashboard_pair(con,home,api,stats,payload):
    request=dict(payload,mode='dashboard')
    a=stats.run(con,home,api,request)
    n=len(a['days'])
    first=dt.date.fromisoformat(a['range']['from'])
    # Previous equal-length period on the same DB snapshot and same filters.
    prior_last=first-dt.timedelta(days=1)
    prior_first=first-dt.timedelta(days=n)
    if prior_first.year<1970:
        return dict(current=a,prior=None,comparison=None)
    b=stats.run(con,home,api,dict(request,**{'from':prior_first.isoformat(),'through':prior_last.isoformat(),'limit':0}))
    return dict(current=a,prior=b,comparison=compare(a,b))
