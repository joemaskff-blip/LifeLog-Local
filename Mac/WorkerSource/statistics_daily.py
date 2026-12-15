"""Disposable local day rollups. SQLite triggers invalidate the exact expanded
civil-day dependency window in the same transaction as source/review writes.
No extracted text or report bodies are stored. Evidence is sampled live.
"""
import datetime as dt
import json
import zlib
from collections import Counter, defaultdict

DAY = dt.timedelta(days=1)
SHIFT = 28_800_000
FORMAT = 2
MAX_BODY = 512 * 1024
MAX_TICK_DAYS = 14
MAX_TICK_ROWS = 40_000
MAX_READ_BYTES = 12 * 1024 * 1024
MAX_DECODE_BYTES = 24 * 1024 * 1024
TABLE = 'll_stats_rollup_r1'
META = 'll_stats_rollup_meta_r1'
PREFIX = 'll_stats_rollup_guard_r1_'


def definitions(has_review):
    # MAX_INTERVAL is 12 hours. Invalidate all three civil days even when the
    # event is outside their expanded windows; never fewer than required.
    def date_window(expr):
        points = 'SELECT -1 d UNION ALL SELECT 0 UNION ALL SELECT 1'
        expr_day = f"date(({expr}+{SHIFT})/1000.0,'unixepoch',printf('%+d day',d))"
        return (f"UPDATE {TABLE} SET body=NULL WHERE body IS NOT NULL AND day BETWEEN "
                f"date(({expr}+{SHIFT})/1000.0,'unixepoch','-1 day') AND "
                f"date(({expr}+{SHIFT})/1000.0,'unixepoch','+1 day');"
                f"INSERT INTO {TABLE} SELECT requested,NULL FROM (SELECT {expr_day} requested FROM ({points})) "
                f"WHERE requested<(SELECT cursor FROM {META} WHERE id=1) AND requested>='1970-01-01' "
                f"AND NOT EXISTS(SELECT 1 FROM {TABLE} r WHERE r.day=requested);")
    def lookup(which):
        return f"(SELECT at FROM items WHERE id={which}.id)"
    defs = {}
    def add(table, op, body):
        name = PREFIX + table + '_' + op
        defs[name] = f"CREATE TRIGGER {name} BEFORE {op.upper()} ON {table} BEGIN {body} END"
    # BEFORE INSERT also invalidates the replaced OLD id/time in an INSERT
    # OR REPLACE on the primary key, with recursive_triggers OFF.
    add('items','insert',date_window('NEW.at') + date_window(lookup('NEW')))
    add('items','delete',date_window('OLD.at'))
    add('items','update',date_window('OLD.at') + date_window('NEW.at') + date_window(lookup('NEW')))
    if has_review:
        for op, which in (('insert',['NEW']),('delete',['OLD']),('update',['OLD','NEW'])):
            add('ll_review',op,''.join(date_window(lookup(w)) for w in which))
    return defs


def guard_state(con, st, api):
    review = st.table_exists(con,'ll_review')
    defs = definitions(review)
    installed = dict(con.execute("SELECT name,sql FROM sqlite_schema WHERE type='trigger' AND name GLOB ?", (PREFIX+'*',)))
    correct = installed == defs
    schema = (FORMAT, st.VERSION, api.MAX_INTERVAL, int(review))
    marker = None
    if st.table_exists(con,META) and st.table_exists(con,TABLE):
        marker = con.execute(f'SELECT format, stats, max_span, review FROM {META} WHERE id=1').fetchone()
    return bool(correct and marker and tuple(marker)==schema), defs, installed, schema


def arm(con, st, api):
    valid, defs, existing, schema = guard_state(con,st,api)
    if valid:return
    con.execute(f'CREATE TABLE IF NOT EXISTS {TABLE}(day TEXT PRIMARY KEY,body BLOB) WITHOUT ROWID')
    con.execute(f'CREATE INDEX IF NOT EXISTS ll_stats_rollup_dirty_r1 ON {TABLE}(day) WHERE body IS NULL')
    con.execute(f'''CREATE TABLE IF NOT EXISTS {META}(
        id INTEGER PRIMARY KEY CHECK(id=1), format INTEGER NOT NULL, stats INTEGER NOT NULL,
        max_span INTEGER NOT NULL, review INTEGER NOT NULL, cursor TEXT NOT NULL)''')
    # Purge only disposable derived values after any unarmed source/review
    # interval. No original data or pre-existing report snapshot is touched.
    con.execute(f'UPDATE {TABLE} SET body=NULL WHERE body IS NOT NULL')
    for name,sql in existing.items():
        if name in defs and sql!=defs[name]:con.execute('DROP TRIGGER '+name)
        elif name not in defs and name in definitions(True):con.execute('DROP TRIGGER '+name)
    for name,sql in defs.items():
        if existing.get(name)!=sql:con.execute(sql)
    con.execute(f"INSERT OR REPLACE INTO {META} VALUES(1,?,?,?,?,'')", schema)


def summary(con,st,api,key,current):
    if current['truncated']:return dict(status='limited')
    ss,pts,signals = (current[k] for k in ('sessions','points','signals'))
    ms = st.duration(api,ss)
    left,right=api.bounds(key)
    groups,pgroups,devices,pdevices,apps,sites,hours=(defaultdict(list) for _ in range(7))
    for w in ss:
        for label in w['categories']:groups[label].append(w)
        devices[w['device']].append(w)
        app=w['app'].strip()
        if app:apps[app].append(w)
        a,b=w['start_ms'],w['end_ms']
        while a<b:
            hour=(a-left)//3_600_000
            end=min(b,left+(hour+1)*3_600_000)
            if 0<=hour<24:hours[str(hour)].append(dict(start_ms=a,end_ms=end,refs=w['refs']))
            a=end
    for p in pts:
        for label in p['categories']:pgroups[label].append(p)
        pdevices[p['device']].append(p)
    for host,w in st.website_windows(con,api,pts):sites[host].append(w)
    banks={}
    for section,group,events in (('categories',groups,pgroups),('devices',devices,pdevices)):
        d={}
        for label in group.keys()|events.keys():
            windows,points=group[label],events[label]
            d[label]=[st.duration(api,windows),len({tuple(w['refs']) for w in windows}),len(points),
                      sorted({x['classification_basis'] for x in (*windows,*points)}) if section=='categories' else []]
        banks[section]=d
    facets = [{k:v for k,win in sorted(group.items()) if (v:=facet(st,api,win))}
              for group in (apps,sites,hours)]
    # Only an interval touching the join boundary can occur twice across
    # adjacent days. Keep boundary pairs plus their dimension membership.
    def edge(win,t):
        return [[x['refs'],x['categories'],x['device']] for x in ss if x[win]==t]
    qc=Counter(x['kind'] for x in signals)
    return dict(status='partial' if signals or (ms is None and pts) else 'observed' if ms is not None else 'unknown',
                observed_ms=ms,intervals=len({tuple(w['refs']) for w in ss}),events=len(pts),
                anomalies=len(signals),gaps=qc['gap'],unreliable=qc['unreliable'],
                entering=edge('start_ms',left),leaving=edge('end_ms',right),banks=banks,facets=facets,
                samples=len(ss)+len(pts),
                content=sum(x['kind'] in ('note','article','image','voice','share') for x in pts))


def facet(st,api,win):
    out={}
    st.add_distribution(out,0,api,win)
    return out.get(0)


def serial(st, value):
    if value['status']=='unknown' and not value['samples']:
        # Known-empty is a result of a complete bounded scan, not an
        # unbuilt partition or evidence of day-long inactivity.
        body=b'{"status":"empty"}'
    else:
        body=st.encoded(value).encode()
    if len(body)>MAX_BODY:body=b'{"status":"oversize"}'
    return zlib.compress(body,level=1)


def decode(body,budget):
    pull=zlib.decompressobj()
    raw=pull.decompress(body,min(MAX_BODY,budget)+1)
    if (not pull.eof or pull.unused_data or len(raw)>MAX_BODY or len(raw)>budget):
        raise ValueError('缓存超出有界大小或损坏')
    data=json.loads(raw)
    if not isinstance(data,dict) or data.get('status') not in ('limited','empty','oversize','unknown','partial','observed'):
        raise ValueError('缓存格式无效')
    # Treat semantically damaged but decodable summaries like missing cache.
    # This is an integrity check on disposable index rows, never a reason to
    # error out of the source-of-truth query.
    if data['status'] in ('unknown','partial','observed'):
        def count(v):return type(v) is int and 0<=v<=86_400_000
        def refs(v):return isinstance(v,list) and len(v)<=8 and all(isinstance(k,str) for k in v)
        def labels(v):return isinstance(v,list) and all(isinstance(k,str) for k in v)
        def edge(v):
            return isinstance(v,list) and all(isinstance(x,list) and len(x)==3 and refs(x[0])
                                               and labels(x[1]) and isinstance(x[2],str) for x in v)
        def dim(v):
            return isinstance(v,list) and len(v)==4 and (v[0] is None or count(v[0])) and count(v[1]) and count(v[2]) and labels(v[3])
        def facet(v):
            return isinstance(v,dict) and isinstance(v.get('observed_ms'),int) and count(v['observed_ms']) and refs(v.get('refs'))
        value=data.get('observed_ms')
        if ((value is not None and not count(value))
            or not all(count(data.get(k)) for k in ('samples','content','intervals','events','anomalies','gaps','unreliable'))
            or not edge(data.get('entering')) or not edge(data.get('leaving'))
            or not isinstance(data.get('banks'),dict)
            or any(not isinstance(data['banks'].get(k),dict)
                   or not all(dim(v) for v in data['banks'][k].values()) for k in ('categories','devices'))
            or not isinstance(data.get('facets'),list) or len(data['facets'])!=3
            or any(not isinstance(m,dict) or not all(facet(v) for v in m.values()) for m in data['facets'])):
            raise ValueError('缓存结构或数值损坏')
    return data,len(raw)


def tick(con, st, api):
    if con.in_transaction:raise ValueError('历史统计索引需独立写入')
    con.execute('BEGIN IMMEDIATE')
    try:
        arm(con, st, api)
        edges=[con.execute(f'SELECT at FROM items INDEXED BY events_time ORDER BY at {order} LIMIT 1').fetchone()
               for order in ('ASC','DESC')]
        if edges[0] is None:
            con.commit()
            return dict(stat_days=0,stat_pending=False,stat_cycle_complete=True,stat_rows=0)
        def civil(row,delta):
            return max(dt.date(1970,1,1),min(dt.date(2100,12,31),
                dt.date(1970,1,1)+DAY*((row[0]+SHIFT+delta)//86_400_000)))
        start,end=civil(edges[0],-api.MAX_INTERVAL),civil(edges[1],api.MAX_INTERVAL)
        state=con.execute(f'SELECT cursor FROM {META} WHERE id=1').fetchone()[0]
        cursor=max(start,dt.date.fromisoformat(state)) if state else start
        # Refresh at most half on old changes; the independent advancing
        # history cursor cannot starve under continuous new data.
        dirty={r[0] for r in con.execute(f'''
            SELECT day FROM {TABLE} WHERE body IS NULL AND day>=? AND day<=?
            ORDER BY day LIMIT ?''',(str(start),str(end),MAX_TICK_DAYS//2))}
        targets=set(dirty)
        cursor_slots=MAX_TICK_DAYS-len(targets)
        # Bounded unloaded/empty-day cursor, plus repair of cold/late data
        # outside the current cursor after an explicit full pass.
        for i in range(cursor_slots):
            d=cursor+i*DAY
            if d>end:break
            targets.add(str(d))
        done=set()
        rows_read=0
        slider=st.SlidingRows(con,api)
        for key in sorted(targets):
            prev=con.execute(f'SELECT body FROM {TABLE} WHERE day=?',(key,)).fetchone()
            if prev is not None and prev[0] is not None:
                done.add(key)
                continue
            rows,clip,cost=slider.read(key)
            if rows_read+cost>MAX_TICK_ROWS:break
            rows_read+=cost
            item=summary(con,st,api,key,st.build_day(con,api,key,rows,clip))
            con.execute(f'INSERT OR REPLACE INTO {TABLE} VALUES(?,?)',(key,serial(st,item)))
            done.add(key)
        next_day=cursor
        while next_day<=end and str(next_day) in done:next_day+=DAY
        complete=next_day>end
        con.execute(f'UPDATE {META} SET cursor=? WHERE id=1',(str(next_day),))
        pending=not complete or bool(con.execute(f'SELECT 1 FROM {TABLE} WHERE body IS NULL AND day BETWEEN ? AND ? LIMIT 1',(str(start),str(end))).fetchone())
        con.commit()
        return dict(stat_days=len(done),stat_pending=pending,stat_cycle_complete=complete,stat_rows=rows_read)
    except BaseException:
        con.rollback()
        raise


def read_span(con,st,api,first,last,limit,content_limit,distribution):
    """Aggregate cold and ready days in one read snapshot, never publish
    stale rollups. None asks the caller to use the existing bounded path.
    """
    if not con.in_transaction or not guard_state(con,st,api)[0]:
        return None
    any_cache = con.execute(f'SELECT 1 FROM {TABLE} WHERE day BETWEEN ? AND ? AND body IS NOT NULL LIMIT 1',
                            (str(first),str(last))).fetchone()
    if any_cache is None:return None
    days=[];sources=[];unknown=partial=anomalies=gaps=unreliable=events=pairs=total_samples=0
    seen_ms=used=visits=hits=payload_bytes=decode_bytes=0
    cold_limited=False
    truncated=False
    previous={}
    dimensions=({},{})
    facets=({},{},{})
    slider=st.SlidingRows(con,api)

    def dimension(bank,key,ms,pair_count,event_count,bases):
        m=bank.setdefault(key,[None,0,0,set()])
        if ms is not None:m[0]=(m[0] or 0)+ms
        m[1]+=pair_count
        m[2]+=event_count
        m[3].update(bases)

    def skip(key,why):
        nonlocal unknown,truncated,previous
        unknown+=1
        truncated=True
        previous={}
        days.append(dict(day=key,observed_ms=None,events=0,status='unknown',reason=why))

    for offset in range((last-first).days+1):
        key=str(first+offset*DAY)
        data=None
        entry=con.execute(f'SELECT length(CAST(body AS BLOB)),body FROM {TABLE} WHERE day=? AND length(CAST(body AS BLOB))<=?',(key,min(MAX_BODY,MAX_READ_BYTES-payload_bytes))).fetchone()
        if entry:
            try:
                payload_bytes+=entry[0]
                data,decoded=decode(entry[1],MAX_DECODE_BYTES-decode_bytes);decode_bytes+=decoded
                if data['status']=='oversize':data=None
                else:hits+=1
            except (ValueError,TypeError,KeyError,zlib.error):data=None
        if data is None:
            if cold_limited or used>=st.MAX_REQUEST_ROWS or visits>=st.MAX_REQUEST_VISITS:
                skip(key,'range_scan_limit');continue
            rows,clip,fresh=slider.read(key)
            if used+fresh>st.MAX_REQUEST_ROWS or visits+len(rows)>st.MAX_REQUEST_VISITS:
                cold_limited=True
                skip(key,'range_scan_limit');continue
            used+=fresh;visits+=len(rows)
            data=summary(con,st,api,key,st.build_day(con,api,key,rows,clip))
        if data['status']=='limited':skip(key,'day_scan_limit');continue
        if data['status']=='empty':
            days.append(dict(day=key,observed_ms=None,events=0,status='unknown'))
            previous={}
            unknown+=1
            continue
        dup={tuple(ref):(labels,dev) for ref,labels,dev in data['entering'] if tuple(ref) in previous}
        previous={tuple(ref):(labels,dev) for ref,labels,dev in data['leaving']}
        for bank,part,index in zip(dimensions,('categories','devices'),(0,1)):
            offsets=Counter()
            for ref,(labels,dev) in dup.items():
                oldlabels,olddev=prior[ref]
                offsets.update(set(labels)&set(oldlabels) if index==0 else (dev,) if dev==olddev else ())
            for label,(ms,n,p,basis) in data['banks'][part].items():
                dimension(bank,label,ms,n-offsets[label],p,basis)
        prior=previous
        if distribution:
            for bank,items in zip(facets,data['facets']):
                for name,item in items.items():
                    val=bank.setdefault(name,dict(observed_ms=0,refs=[]))
                    val['observed_ms']+=item['observed_ms']
                    val['refs']+=list(dict.fromkeys(ref for ref in item['refs'] if ref not in val['refs']))[:8-len(val['refs'])]
        n=data['events'];status=data['status'];ms=data['observed_ms']
        days.append(dict(day=key,observed_ms=ms,events=n,status=status))
        sources.append((key,data['samples'],data['content']))
        events+=n;seen_ms+=ms or 0;total_samples+=data['samples'];pairs+=data['intervals']-len(dup)
        unknown+=status=='unknown';partial+=status=='partial'
        anomalies+=data['anomalies'];gaps+=data['gaps'];unreliable+=data['unreliable']

    evidence=[];content=[];sample_rows=0
    for key,n,material in reversed(sources):
        need_events=bool(n and len(evidence)<limit)
        need_material=bool(material and len(content)<content_limit)
        if not (need_events or need_material):continue
        rows,clip=st.rows_for(con,api,key)
        if used+sample_rows+len(rows)>st.MAX_REQUEST_ROWS:break
        sample_rows+=len(rows)
        current=st.build_day(con,api,key,rows,clip)
        key_by=lambda x:(-x['start_ms'],x['id'])
        if need_events:
            evidence+=sorted(current['sessions']+current['points'],key=key_by)[:limit-len(evidence)]
        if need_material:
            content+=sorted((p for p in current['points'] if p['kind'] in ('note','article','image','voice','share')),
                            key=key_by)[:content_limit-len(content)]
    use_ms=seen_ms if pairs else None
    categories,devices=dimensions
    details=None
    if distribution:
        def top(bank):
            return [dict(name=name,**obj) for name,obj in
                    sorted(bank.items(),key=lambda x:(-x[1]['observed_ms'],x[0]))[:24]]
        details=dict(applications=top(facets[0]),websites=top(facets[1]),
            hours=[dict(hour=h,**facets[2].get(str(h),dict(observed_ms=None,refs=[]))) for h in range(24)],
            basis='observed_only_dimensions_overlap')
    return dict(version=st.VERSION,mode='dashboard',range=dict(**{'from':str(first),'through':str(last)},timezone=st.TIMEZONE),
        coverage=dict(status='unknown' if unknown==len(days) else 'partial' if unknown or partial or truncated else 'observed',
            days_with_evidence=len(days)-unknown,days_unknown=unknown,days_partial=partial,
            anomalies=anomalies,excluded_uncertain_intervals=unreliable,recorded_gaps=gaps,unknown_minutes=None),
        totals=dict(observed_ms=use_ms,observed_intervals=pairs,events=events),days=days,
        categories=[dict(category=k,observed_ms=ms,intervals=i,events=n,classification_basis=sorted(b),
            ratio_of_observed=round(ms/use_ms,6) if use_ms and ms is not None else None)
            for k in st.CATEGORIES if k in categories for ms,i,n,b in (categories[k],)],
        devices=[dict(device=k,observed_ms=ms,intervals=i,events=n)
                 for k,(ms,i,n,_) in sorted(devices.items())],
        evidence=evidence,content_samples=content,distribution=details,truncated=truncated,
        evidence_truncated=bool(limit and total_samples>len(evidence)),
        quality=dict(cache_hits=hits,rows_examined=used+sample_rows,duration_basis='observed_foreground_union',
            attention_measured=False,coverage_proven=False,timezone_basis='fixed_utc_plus_08_no_dst',
            category_denominator_ms=use_ms,overlapping_category_shares=True,
            event_basis='visible_observed_records_including_open_and_close_markers',
            classification_basis='controlled app role, record type, or explicit correction label'))
