"""Deterministic local activity statistics; no inference, model, or network.

All day buckets use the application's fixed UTC+08:00 civil clock. Durations
are unions of observed, verified open/close pairs, never attention or time
spent outside instrumentation. Only explicit refresh mutates derived cache.
"""
import datetime as dt
import hashlib
import importlib.util
from pathlib import Path
import json
import re
from types import SimpleNamespace
from collections import Counter, defaultdict

_display_spec=importlib.util.spec_from_file_location('_ll_stat_activity_display',
    Path(__file__).resolve().with_name('activity_display.py'))
_display=importlib.util.module_from_spec(_display_spec)
_display_spec.loader.exec_module(_display)

_rollup_spec=importlib.util.spec_from_file_location('_ll_stat_daily',
    Path(__file__).resolve().with_name('statistics_daily.py'))
_rollup=importlib.util.module_from_spec(_rollup_spec)
_rollup_spec.loader.exec_module(_rollup)

def stat_api():
    return SimpleNamespace(**globals())

def rollup_tick(con,api):
    return _rollup.tick(con,stat_api(),api)

VERSION=3
DAY_MS=86_400_000
MAX_DAYS=3660
MAX_REFRESH_DAYS=31
MAX_DAY_ROWS=12000
# Adjacent civil days share their endpoint window. Bound both unique rows
# read per operation and repeated in-memory visits; never fill unscanned days.
MAX_REQUEST_ROWS=320000
MAX_REQUEST_VISITS=640000
MAX_EVIDENCE=200
TIMEZONE='UTC+08:00'
CATEGORIES=('浏览','AI 工具','沟通','文档','开发','创作','交易软件','影音','随记','录音','截图','通知','分享','采集缺口','未知')
ROLES={
    'safari':('浏览',),'google chrome':('浏览',),'chrome':('浏览',),
    'zen':('浏览',),'dia':('浏览',),'arc':('浏览',),'firefox':('浏览',),
    '微信':('沟通',),'wechat':('沟通',),'slack':('沟通',),'telegram':('沟通',),
    '信息':('沟通',),'messages':('沟通',),'microsoft teams':('沟通',),
    'notion':('文档',),'obsidian':('文档',),'pages':('文档',),'numbers':('文档',),
    'microsoft word':('文档',),'microsoft excel':('文档',),
    'visual studio code':('开发',),'xcode':('开发',),'terminal':('开发',),'终端':('开发',),
    'chatgpt':('AI 工具',),'claude':('AI 工具',),'codex':('AI 工具',),
    'figma':('创作',),'adobe photoshop':('创作',),'adobe premiere pro':('创作','影音'),
    'metatrader 5':('交易软件',),'metatrader5':('交易软件',),'mt5':('交易软件',),
    'quicktime player':('影音',),'vlc':('影音',),'spotify':('影音',),
}
POINT_KIND=dict(web='浏览',article='浏览',note='随记',voice='录音',image='截图',notify='通知',share='分享',gap='采集缺口')
DEVICES={'mac':'Mac','iphone':'iPhone','ipad':'iPad'}
HIDDEN={'隐藏','排除'}
BAD_CLOCK=('时间差异','估算','估时','拍摄时间待核实')
PERIODS={'day','week','month','quarter','year','custom'}


def encoded(x):
    return json.dumps(x,ensure_ascii=False,sort_keys=True,separators=(',',':'),allow_nan=False)


def sha(x):
    return hashlib.sha256(encoded(x).encode()).hexdigest()


def day(value):
    if not isinstance(value,str) or not re.fullmatch(r'\d{4}-\d{2}-\d{2}',value):
        raise ValueError('需要 YYYY-MM-DD 本地日期')
    value=dt.date.fromisoformat(value)
    if not 1970<=value.year<=2100:
        raise ValueError('统计日期支持 1970 至 2100 年')
    return value


def next_month(d,steps=1):
    y,m=divmod(d.year*12+d.month-1+steps,12)
    return dt.date(y,m+1,1)


def selected_period(period,anchor):
    if period=='day':return anchor,anchor
    if period=='week':
        start=anchor-dt.timedelta(days=anchor.weekday())
        return start,start+dt.timedelta(days=6)
    if period=='month':
        start=anchor.replace(day=1)
        return start,next_month(start)-dt.timedelta(days=1)
    if period=='quarter':
        start=anchor.replace(month=((anchor.month-1)//3)*3+1,day=1)
        return start,next_month(start,3)-dt.timedelta(days=1)
    if period=='year':return anchor.replace(month=1,day=1),anchor.replace(month=12,day=31)
    raise ValueError('不支持的统计周期')


def filters(payload):
    category=payload.get('category') or ''
    device=payload.get('device') or ''
    if category not in ('',*CATEGORIES):
        raise ValueError('不支持的统计分类')
    if device not in ('',*DEVICES.values(),'未知设备'):
        raise ValueError('不支持的设备分类')
    return category,device


def safe_device(value):
    return DEVICES.get(str(value).casefold(),'未知设备')


def corrections(state,text):
    # Opt-in labels only: plain correction prose is not a classification rule.
    if state!='纠正' or not isinstance(text,str) or len(text)>256:return ()
    match=re.fullmatch(r'\s*(?:统计分类|分类标签)[：:]\s*(.*?)\s*',text)
    if match:
        values=tuple(dict.fromkeys(x.strip() for x in re.split(r'[、,，/]',match[1])))
        if values and all(x in CATEGORIES for x in values):return values
    return ()


def labels(kind,app,manual=()):
    if manual:return manual,'manual_category_label'
    if kind in POINT_KIND:return (POINT_KIND[kind],),'record_type'
    known=ROLES.get(app.strip().casefold())
    return (known,'app_role_not_intent') if known else (('未知',),'unknown_role')


def table_exists(con,table):
    return con.execute('SELECT 1 FROM sqlite_master WHERE type=\'table\' AND name=?',(table,)).fetchone() is not None


def rows_between(con,left,right,limit):
    optional=table_exists(con,'ll_review')
    state=",r.state,r.correction" if optional else ",'',''"
    join=" LEFT JOIN ll_review r ON r.id=i.id" if optional else ""
    q=("SELECT i.id,i.at,i.first_seen,i.kind,i.device,i.app,i.precision,i.origin,i.flags"
       +state+" FROM items i INDEXED BY events_time"+join+" WHERE i.at>=? AND i.at<? ORDER BY i.at,i.id LIMIT ?")
    source=list(con.execute(q,(left,right,limit+1)))
    projected=[]
    for i,t,first,kind,dev,app,prec,origin,flags,review,text in source[:limit]:
        projected.append(dict(id=i,at=t,first=first,kind=kind,device=dev,app=app,precision=prec,origin=origin,
                              flags=flags,state=review or '',tags=corrections(review,text)))
    return projected,len(source)>limit


def rows_for(con,api,key):
    left,right=api.bounds(key)
    return rows_between(con,left-api.MAX_INTERVAL,right+api.MAX_INTERVAL,MAX_DAY_ROWS)


class SlidingRows:
    """At most one complete adjacent-day window, inside the same SQL snapshot."""
    def __init__(self,con,api):
        self.con,self.api=con,api
        self.window=[];self.prev=None

    def read(self,key):
        left,right=self.api.bounds(key)
        lo,hi=left-self.api.MAX_INTERVAL,right+self.api.MAX_INTERVAL
        prev=self.prev
        if (self.con.in_transaction and prev is not None and
                prev[0]<=lo<=prev[1]<=hi):
            retained=[r for r in self.window if r['at']>=lo]
            fresh,clipped=rows_between(self.con,prev[1],hi,MAX_DAY_ROWS-len(retained))
            current=retained+fresh
        else:
            fresh,clipped=rows_between(self.con,lo,hi,MAX_DAY_ROWS)
            current=fresh
        # Never reuse a clipped or out-of-transaction projection. It might
        # be missing the very endpoint the subsequent civil day needs.
        self.prev=(lo,hi) if self.con.in_transaction and not clipped else None
        self.window=current if self.prev is not None else []
        return current,clipped,len(fresh)


BLOCKED_FLAGS=('待审核','待审','待核','隔离','内容变更','待确认')


def eligible_flags(flags):
    return isinstance(flags,str) and not any(
        marker in flags.replace('拍摄时间待核实','') for marker in BLOCKED_FLAGS
    )


def acceptable(row,api):
    return row['state'] not in HIDDEN and eligible_flags(row['flags'] or '')


def observed_clock(row):
    return (row['precision'] in ('ms','sec','min') and row['origin'] not in ('文件修改时间','旧记录按文件名估时')
            and not any(tag in (row['flags'] or '') for tag in BAD_CLOCK))


def build_day(con,api,key,rows,clipped,paired=None):
    left,right=api.bounds(key)
    if clipped:
        # Do not pair across a source slice with missing endpoints.
        return dict(day=key,sessions=[],points=[],signals=[],truncated=True)
    source={x['id']:x for x in rows}
    points=[];sessions=[];signals=[]
    for row in rows:
        if not left<=row['at']<right or not acceptable(row,api):continue
        values,basis=labels(row['kind'],row['app'],row['tags'])
        points.append(dict(id=row['id'],day=key,kind=row['kind'],device=safe_device(row['device']),app=row['app'],
                           category=values[0],categories=list(values),classification_basis=basis,start_ms=row['at'],
                           end_ms=None,refs=[row['id']],time_observed=observed_clock(row),precision=row['precision']))
    grouped=api.sessions(con,key,source_rows=rows) if paired is None else paired
    for p in points:
        if p['kind']=='gap':signals.append(dict(kind='gap',device=p['device'],categories=[],refs=p['refs']))
    for window in grouped['sessions']:
        first,last=(source.get(window[x]) for x in ('openID','closeID'))
        if not first or not last or not all(acceptable(x,api) for x in (first,last)):continue
        tags=tuple(dict.fromkeys(first['tags']+last['tags']))
        v,basis=labels('open',window['app'],tags)
        if not all(observed_clock(x) for x in (first,last)):
            signals.append(dict(kind='unreliable',device=safe_device(window['device']),categories=list(v),refs=[first['id'],last['id']]))
            continue
        refs=[first['id'],last['id']]
        sessions.append(dict(id=':'.join([key,*refs]),day=key,kind='session',device=safe_device(window['device']),
                             app=window['app'],category=v[0],categories=list(v),classification_basis=basis,
                             start_ms=window['start'],end_ms=window['end'],refs=refs,time_observed=True,
                             precision=('min' if 'min' in (first['precision'],last['precision']) else
                                        'sec' if 'sec' in (first['precision'],last['precision']) else 'ms')))
    visible={(p['start_ms'],p['app'],p['device']):p for p in points}
    for issue in grouped['issues']:
        p=visible.get((issue['at'],issue['app'],safe_device(issue['device'])))
        if p:signals.append(dict(kind='pairing_issue',device=p['device'],categories=p['categories'],refs=p['refs']))
    return dict(day=key,sessions=sessions,points=points,signals=signals,truncated=False)


def within(item,category,device):
    return (not category or category in item['categories']) and (not device or item['device']==device)


def duration(api,windows):
    return api.merge_ms((x['start_ms'],x['end_ms']) for x in windows) if windows else None


def sidebar_activity(con,api,key,paired,as_of):
    """Exact labels per device; the same eligible sessions as numerical chat.

    The sidebar is intentionally not a cross-device alias bucket. Machine
    coverage_ms is nullable; legacy scalar report.coverage stays backward
    compatible while current UI uses the nullable metric.
    """
    rows,clipped=rows_for(con,api,key)
    current=build_day(con,api,key,rows,clipped,paired)
    windows=current['sessions']
    groups=defaultdict(list)
    for w in windows:
        groups[(w['device'],w['app'])].append(w)
    metrics=[dict(device=device,app=app,elapsed=duration(api,group),
                  observed_through_ms=max(w['end_ms'] for w in group))
             for (device,app),group in groups.items()]
    metrics.sort(key=lambda m:(-m['elapsed'],m['device'],m['app']))
    observed=duration(api,windows)
    uncertain=current['truncated'] or bool(current['signals'])
    status='limited' if current['truncated'] else 'observed' if observed is not None and not uncertain else 'partial' if current['points'] or uncertain else 'unknown'
    return metrics,dict(day=key,timezone=TIMEZONE,unit='ms',observed_ms=observed,
        snapshot_at_ms=as_of,observed_through_ms=max((w['end_ms'] for w in windows),default=None),
        status=status,complete_coverage=False,unknown_intervals_excluded=True,
        basis='single_device_exact_app_foreground',total_basis='observed_foreground_union')


def setup_cache(con):
    con.execute("""CREATE TABLE IF NOT EXISTS ll_stats_days(
      day TEXT PRIMARY KEY, version INTEGER NOT NULL, fingerprint TEXT NOT NULL, body TEXT NOT NULL)""")


def per_day(con,api,key,rows,clipped,cache,write):
    signature=sha([VERSION,"review-filter-2",TIMEZONE,rows,clipped])
    prev=con.execute('SELECT body FROM ll_stats_days WHERE day=? AND version=? AND fingerprint=?',
                     (key,VERSION,signature)).fetchone() if cache else None
    if prev:
        try:
            val=json.loads(prev[0])
            if val['day']==key and all(isinstance(val[k],list) for k in ('sessions','points','signals')):
                return val,True
        except (TypeError,ValueError,KeyError):pass
    val=build_day(con,api,key,rows,clipped)
    if write:
        con.execute('INSERT OR REPLACE INTO ll_stats_days VALUES (?,?,?,?)',(key,VERSION,signature,encoded(val)))
    return val,False


def dimension_add(bank, name,api,sessions,points,bases=None):
    count=duration(api,sessions)
    item=bank.setdefault(name,{'observed_ms':None,'ids':set(),'events':0,'bases':set()})
    if count is not None:item['observed_ms']=(item['observed_ms'] or 0)+count
    item['ids'].update(tuple(s['refs']) for s in sessions)
    item['events']+=len(points)
    item['bases'].update(bases or set())


def website_windows(con,api,points,lower=0,upper=24,domain=None):
    """Verified Dia sample metadata only; never return web body."""
    accepted={x['id']:x for x in points if x['kind']=='web' and x['time_observed']}
    keys=list(accepted)
    for start in range(0,len(keys),256):
        batch=keys[start:start+256]
        for rid,app,body in con.execute("SELECT id,app,body FROM items WHERE id IN ("+
                                      ','.join('?' for _ in batch)+")",batch):
            host=app.casefold().removeprefix('www.')
            if (not re.fullmatch(r'(?:[a-z0-9-]+[.])+[a-z0-9-]+',host)
                    or (domain and host!=domain.casefold().removeprefix('www.'))):continue
            marker=re.search(r'\n前台采样 (\d{1,6}) ms$',body or '')
            if not marker or not 0<int(marker[1])<=72000:continue
            point=accepted[rid]
            midnight=api.bounds(point['day'])[0]
            a=max(point['start_ms'],midnight+lower*3600000)
            b=min(point['start_ms']+int(marker[1]),midnight+upper*3600000)
            if a<b:yield host,dict(start_ms=a,end_ms=b,refs=[rid])


def add_distribution(target,key,api,windows):
    if not windows:return
    ds=duration(api,windows)
    old=target.setdefault(key,dict(observed_ms=0,refs=[]))
    old['observed_ms']+=ds
    if len(old['refs'])<8:
        for w in windows:
            for ref in w['refs']:
                if ref not in old['refs']:old['refs'].append(ref)
                if len(old['refs'])==8:break
            if len(old['refs'])==8:break


def span(con,api,first,last,category,device,limit,write=False,provenance=None,content_limit=0,distribution=False):
    if not (category or device or write or provenance is not None):
        ready=_rollup.read_span(con,stat_api(),api,first,last,limit,content_limit,distribution)
        if ready is not None:return ready
    cache=table_exists(con,'ll_stats_days')
    days=[];cats={};devs={};samples=[];content=[];refs=set()
    app_totals={};site_totals={};hour_totals={}
    seen_ms=event_count=anomalies=unreliable=gaps=used=visits=hits=total_samples=0
    slider=SlidingRows(con,api)
    uncertain=truncated=False
    range_n=(last-first).days+1
    for delta in range(range_n):
        key=(first+dt.timedelta(days=delta)).isoformat()
        if uncertain:
            days.append(dict(day=key,observed_ms=None,events=0,status='unknown',reason='range_scan_limit'))
            continue
        rows,clipped,fresh=slider.read(key)
        if used+fresh>MAX_REQUEST_ROWS or visits+len(rows)>MAX_REQUEST_VISITS:
            uncertain=truncated=True
            days.append(dict(day=key,observed_ms=None,events=0,status='unknown',reason='range_scan_limit'))
            continue
        used+=fresh
        visits+=len(rows)
        current,hit=per_day(con,api,key,rows,clipped,cache,write)
        hits+=int(hit)
        if current['truncated']:
            truncated=True
            days.append(dict(day=key,observed_ms=None,events=0,status='unknown',reason='day_scan_limit'))
            continue
        ss=[s for s in current['sessions'] if within(s,category,device)]
        pts=[p for p in current['points'] if within(p,category,device)]
        ms=duration(api,ss)
        if distribution:
            apps=defaultdict(list);sites=defaultdict(list);hours=defaultdict(list)
            midnight=api.bounds(key)[0]
            for w in ss:
                app=w['app'].strip()
                if app:apps[app].append(w)
                a,b=w['start_ms'],w['end_ms']
                while a<b:
                    hour=(a-midnight)//3600000
                    end=min(b,midnight+(hour+1)*3600000)
                    if 0<=hour<24:hours[hour].append(dict(start_ms=a,end_ms=end,refs=w['refs']))
                    a=end
            for host,w in website_windows(con,api,pts):sites[host].append(w)
            for groups,total in ((apps,app_totals),(sites,site_totals),(hours,hour_totals)):
                for name,windows in groups.items():add_distribution(total,name,api,windows)
        seen_ms+=ms or 0
        event_count+=len(pts)
        refs.update(tuple(x['refs']) for x in ss)
        signals=[x for x in current['signals'] if (not device or x['device']==device) and
                 (not category or not x['categories'] or category in x['categories'])]
        qc=Counter(x['kind'] for x in signals)
        anomalies+=len(signals);unreliable+=qc['unreliable'];gaps+=qc['gap']
        status='observed' if ms is not None else 'partial' if pts or signals else 'unknown'
        if signals and status=='observed':status='partial'
        days.append(dict(day=key,observed_ms=ms,events=len(pts),status=status))
        if provenance is not None:
            provenance(key,ss,pts,signals)
        sgroups=defaultdict(list);pgroups=defaultdict(list)
        sdev=defaultdict(list);pdev=defaultdict(list)
        for e in ss:
            for label in e['categories']:
                if not category or label==category:sgroups[label].append(e)
            sdev[e['device']].append(e)
        for e in pts:
            for label in e['categories']:
                if not category or label==category:pgroups[label].append(e)
            pdev[e['device']].append(e)
        for label in set(sgroups)|set(pgroups):
            a,b=sgroups[label],pgroups[label]
            dimension_add(cats,label,api,a,b,{x['classification_basis'] for x in a+b})
        for d in set(sdev)|set(pdev):dimension_add(devs,d,api,sdev[d],pdev[d])
        total_samples+=len(ss)+len(pts)
        if limit>0:
            samples=sorted(samples+ss+pts,key=lambda x:(-x['start_ms'],x['id']))[:limit]
        if content_limit:
            content=sorted(content+[x for x in pts if x['kind'] in ('note','article','image','voice','share')],
                           key=lambda x:(-x['start_ms'],x['id']))[:content_limit]
    use_ms=seen_ms if refs else None
    unknown=sum(d['status']=='unknown' for d in days)
    partial=sum(d['status']=='partial' for d in days)
    category_rows=[dict(category=name,observed_ms=cats[name]['observed_ms'],intervals=len(cats[name]['ids']),
                    events=cats[name]['events'],classification_basis=sorted(cats[name]['bases']),ratio_of_observed=
                    round(cats[name]['observed_ms']/use_ms,6) if use_ms and cats[name]['observed_ms'] is not None else None)
                   for name in CATEGORIES if name in cats]
    device_rows=[dict(device=name,observed_ms=d['observed_ms'],intervals=len(d['ids']),events=d['events'])
                 for name,d in sorted(devs.items())]
    details=None
    if distribution:
        def top(bank):
            return [dict(name=name,**obj) for name,obj in
                    sorted(bank.items(),key=lambda x:(-x[1]['observed_ms'],x[0]))[:24]]
        details=dict(applications=top(app_totals),websites=top(site_totals),
                     hours=[dict(hour=h,**hour_totals.get(h,dict(observed_ms=None,refs=[]))) for h in range(24)],
                     basis='observed_only_dimensions_overlap')
    return dict(version=VERSION,mode='dashboard',range=dict(**{'from':str(first),'through':str(last)},timezone=TIMEZONE),
                coverage=dict(status='unknown' if unknown==range_n else 'partial' if unknown or partial or truncated else 'observed',
                              days_with_evidence=range_n-unknown,days_unknown=unknown,days_partial=partial,
                              anomalies=anomalies,excluded_uncertain_intervals=unreliable,recorded_gaps=gaps,unknown_minutes=None),
                totals=dict(observed_ms=use_ms,observed_intervals=len(refs),events=event_count),
                days=days,categories=category_rows,devices=device_rows,evidence=samples,content_samples=content,distribution=details,truncated=truncated,
                evidence_truncated=total_samples>len(samples) if limit else False,
                quality=dict(cache_hits=hits,rows_examined=used,duration_basis='observed_foreground_union',
                  attention_measured=False,coverage_proven=False,timezone_basis='fixed_utc_plus_08_no_dst',
                  category_denominator_ms=use_ms,overlapping_category_shares=True,
                  event_basis='visible_observed_records_including_open_and_close_markers',
                  classification_basis='controlled app role, record type, or explicit correction label'))


def previous_period(period,first,last):
    marker=first-dt.timedelta(days=1)
    if period=='custom':
        return first-dt.timedelta(days=(last-first).days+1),marker
    return selected_period(period,marker)


def reference_ids(records,subset=None):
    return list(dict.fromkeys(x for a in records if subset is None or subset(a) for x in a['refs']))[:32]


def metric_label(value):
    return _display.duration_cn(value)


def coverage_comparison(current,prior,period):
    spec=importlib.util.spec_from_file_location('_ll_stats_coverage_comparison',Path(__file__).resolve().with_name('comparison.py'))
    comparison=importlib.util.module_from_spec(spec);spec.loader.exec_module(comparison)
    return comparison.compare(current,prior,period)


def annotated_content(con,data):
    # Witnesses come from the locked, scope-filtered statistics snapshot.
    # All source text stays quoted and can never be executed or become a prompt.
    names={'note':'随记','article':'文章','image':'截图','voice':'语音','share':'分享'}
    rows=[]
    reviewed=table_exists(con,'ll_review')
    for row in data.get('content_samples',[]):
        key=row['id']
        corrected=con.execute('SELECT state,correction FROM ll_review WHERE id=?',(key,)).fetchone() if reviewed else None
        if corrected and corrected[0] in HIDDEN:continue
        raw=con.execute('SELECT app,body FROM items WHERE id=?',(key,)).fetchone()
        if not raw:continue
        source=names[row['kind']]
        excerpt=None
        if corrected and corrected[0]=='纠正':
            excerpt=' '.join((corrected[1] or '')[:1024].split())[:240] or None
        elif row['kind'] in ('note','article','share'):
            excerpt=' '.join((raw[1] or '')[:1024].split())[:240] or None
        rows.append(dict(id=key,day=row['day'],type=source,
                         provenance='user_record' if row['kind']=='note' else 'source_material',
                         excerpt=excerpt,source=raw[0],time_observed=row.get('time_observed',False)))
    return rows


def report(con,api,data,period,first,last,category,device,compare,previous=None):
    total=data['totals']
    coverage=data['coverage']
    sample=data['evidence']
    content=annotated_content(con,data)
    facts=[]
    if total['observed_ms'] is not None:
        facts.append(dict(label='已观测前台区间并集',value=total['observed_ms'],
                          refs=reference_ids(sample,lambda a:a['kind']=='session')))
    if total['events']:
        facts.append(dict(label='已观测记录数',value=total['events'],
                          refs=reference_ids(sample,lambda a:a['kind']!='session')))
    unknown=[dict(label='未观测区间、实际专注及意图',value=None,refs=[])]
    if coverage['days_unknown']:
        unknown.append(dict(label='没有足够观测的天数',value=coverage['days_unknown'],refs=[]))
    if data['truncated']:
        unknown.append(dict(label='超过扫描上限；剩余范围未纳入',value=None,refs=[]))
    if total['observed_ms'] is None:
        unknown.append(dict(label='没有可确定的前台时长',value=None,refs=[]))
    comparison=None
    if compare:
        p,q=previous_period(period,first,last)
        if p.year>=1970:
            prev=previous if previous is not None else span(con,api,p,q,category,device,0)
            prior=prev['totals']['observed_ms']
            matched=coverage_comparison(data,prev,period)
            comparison=dict(range=prev['range'],observed_ms=prior,delta_observed_ms=matched['observed_delta_ms'],
                            status=prev['coverage']['status'],basis='only_observed_foreground_union_not_completeness',
                            matched=matched)
    lines=[f"# LifeLog {period}报告",f"{first} 至 {last} · {TIMEZONE}（固定，不按 DST 自动变更）",'',
           '## 实际观测','- 前台区间并集：'+metric_label(total['observed_ms']),
           f"- 可用记录：{total['events']}；有证据的天数：{coverage['days_with_evidence']}。",
           '- 分类是已观察到的应用功能或明确标签，不是使用目的。分类之间可重叠。','',
           '## 推测','本报告不调用模型，不生成推测。','',
           '## 未知','- 实际专注、意图、覆盖率和未观测时长未知。']
    for item in unknown[1:]:
        lines.append('- '+item['label']+('：'+str(item['value']) if item['value'] is not None else '')+'。')
    if content:
        lines+=['','## 可回查的内容记录（近期样本）']
        for source in content[:8]:
            stamp=source['day']+('（时间待核）' if not source['time_observed'] else '')
            excerpt=source['excerpt']
            lines.append(f"- {stamp} · {source['type']}"+(" · 引文「"+excerpt+"」" if excerpt else " · 内容请回查原始来源"))
        lines.append('此处是来源样本，并非重要性排名，也不把文章内容当作用户观点。')
    if comparison:
        text=comparison['range']
        desc=comparison['matched']['description']
        lines+=['','## 同类周期描述（不是行为变化或因果关系）',
                f"上一期：{text['from']} 至 {text['through']}。"]
        for label,key in [('本期','current'),('上期','prior')]:
            cell=desc[key]
            lines.append(f"- {label}已观测：{metric_label(cell['observed_ms'])}；有效观测 {cell['valid_days']}/{cell['calendar_days']} 天，"
                         f"部分 {cell['partial_days']} 天，缺失 {cell['missing_days']} 天。")
        overlap=desc['ordinal_coverage']
        lines.append(f"- 两段对应第 N 天均有有效观测：{overlap['observed_on_both']}/{overlap['positions']} 个位置（仅表示覆盖，不比较差值）。")
        if desc['current']['truncated'] or desc['prior']['truncated']:
            lines.append('- 扫描达到资源上限；上述已观测总量仅包括已扫描部分。')
        lines+=['','## 严格匹配比较（只比较可观测部分）',
                '- 匹配星期、双方有可靠观测的日期：'+str(comparison['matched']['matched_days'])+'/'+str(comparison['matched']['calendar_days'])+'。',
                '- 可比较的已观测并集差：'+metric_label(comparison['delta_observed_ms'])+'。']
    lines.extend(['','所列来源是有上限的回查示例，不是对聚合计算输入的完整清单。'])
    # Hash canonical report values, excluding warm/cold cache diagnostics.
    item=dict(facts=facts,hypotheses=[],unknown=unknown,comparison=comparison,content_records=content,
              model_observations={'status':'not_generated','observations':[]},markdown='\n'.join(lines)+'\n')
    item['digest']=sha(dict(report=item,range=data['range'],days=data['days'],dimensions=data['categories'],filter=[category,device]))
    return item


def run(con,home,api,payload):
    if not isinstance(payload,dict):raise ValueError('无效统计请求')
    mode=payload.get('mode','dashboard')
    if mode not in ('dashboard','report','refresh'):raise ValueError('统计操作无效')
    category,device=filters(payload)
    limit=payload.get('limit',30)
    if type(limit) is not int or not 0<=limit<=MAX_EVIDENCE:raise ValueError('证据返回上限无效')
    period=payload.get('period','custom') if mode=='report' else 'custom'
    compare=payload.get('compare',True) if mode=='report' else False
    content=payload.get('include_content',False)
    details=payload.get('distribution',False)
    if type(details) is not bool or (details and mode!='dashboard'):raise ValueError('仅仪表盘支持活动维度')
    if type(content) is not bool or (content and mode!='report'):
        raise ValueError('仅本机报告可明确请求内容样本')
    if period not in PERIODS or type(compare) is not bool:raise ValueError('报告请求无效')
    if period=='custom':
        first,last=day(payload.get('from')),day(payload.get('through'))
    else:
        anchor=day(payload.get('anchor') or payload.get('through'))
        first,last=selected_period(period,anchor)
    count=(last-first).days+1
    if not 1<=count<=(MAX_REFRESH_DAYS if mode=='refresh' else MAX_DAYS):
        raise ValueError('统计区间超出上限')
    # Hold a single SQL snapshot for both current and comparison ranges.
    # Dashboard/report can run on a true read-only handle; no migrations.
    owned=not con.in_transaction
    if mode=='refresh' and not owned:raise ValueError('刷新需要独立资料库事务')
    if owned:con.execute('BEGIN IMMEDIATE' if mode=='refresh' else 'BEGIN')
    try:
        if mode=='refresh':setup_cache(con)
        out=span(con,api,first,last,category,device,limit,write=mode=='refresh',content_limit=min(limit,24) if content else 0,distribution=details)
        out['mode']=mode
        if mode=='report':
            out['period']=period
            out['report']=report(con,api,out,period,first,last,category,device,compare)
        if owned:
            if mode=='refresh':con.commit()
            else:con.rollback()
        return out
    except Exception:
        if owned:con.rollback()
        raise
