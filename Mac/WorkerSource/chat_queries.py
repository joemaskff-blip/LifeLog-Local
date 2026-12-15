"""Typed Chinese read-only routing for Atlas. No model, network, or arbitrary SQL."""
import datetime as dt
import re
import unicodedata
from collections import defaultdict

DAY=dt.timedelta(days=1)
MAX_DAYS=93
ALIAS={'抖音':('抖音','douyin'),'douyin':('抖音','douyin'),'微信':('微信','wechat'),
       'wechat':('微信','wechat'),'b站':('哔哩哔哩','bilibili','b站'),
       '哔哩哔哩':('哔哩哔哩','bilibili','b站'),'chatgpt':('chatgpt',),
       'mt5':('mt5','metatrader5','metatrader 5')}
TIME=r'多久|多长时间|多少(?:分钟|小时|时间)|时长|耗时|用时|时间.{0,8}(?:哪里|分布|分配|用在|花)'
OVER=r'做了(?:些什么|什么|哪些事)|主要(?:行为|活动|在做|做)|忙(?:了)?什么|活动.{0,7}(?:分布|概况|总结|概览|回顾)|(?:总结|回顾).{0,6}(?:活动|一天)'
HISTORY=r'重要事件|重要(?:的)?事|有哪些(?:事情|事件)|有什么(?:事情|事件)'
SITE=r'网站|站点|浏览(?:了|过)?哪些|网页使用时长'
COMPARE=r'变化|对比|比较|相比'
REF=r'(?:第|来源\s*|引用\s*|\[)([1-8一二三四五六七八])(?:条|个|项|\]|$)'


def norm(x):
    return unicodedata.normalize('NFKC',x).casefold()


def normalized_dates(q):
    q=re.sub('过去(?:的)?一(?:个)?月|近来一个月','最近30天',q)
    q=re.sub('这个月','本月',q)
    q=re.sub('上一(?:个)?月','上月',q)
    q=re.sub('本星期|这个星期|这星期','本周',q)
    return re.sub('过去一周|近一周|近七天','最近7天',q)


def plan(text,today,memory,previous=None,categories=()):
    q=normalized_dates(norm(text))
    if any(q.startswith(x) and q.endswith(y) for x,y in [('“','”'),('"','"')]):return None
    _,src,start,end,hours,_=memory.intent(q,'全部',today)
    category=next((x for x in categories if (q.startswith('只看'+norm(x)) or re.search(re.escape(norm(x))+r'\s*(?:时长|用时|活动统计|花了?多久)',q))),None)
    previous_scope=None
    if re.search(COMPARE,q):
        # Accept only two independently parseable named ranges; do not
        # silently replace a nonadjacent explicit prior with yesterday.
        named=[]
        split=re.split(r'和|与|对照|比起|相比|，|、',q,maxsplit=3)
        for part in split:
            _,_,a,b,_,_=memory.intent(part,'全部',today)
            if a and (a,b) not in named:named.append((a,b))
        if len(named)==2:
            older,newer=sorted(named)
            start,end=newer
            previous_scope=[str(older[0]),str(older[1]-DAY)]
        elif len(named)>2:raise ValueError('请每次比较两个明确区间。')
    short_follow=bool(re.fullmatch(r'(?:那|那么|再看|只看)?\s*(?:昨天|今天|前天|上周|本周|上月|本月|iphone|ipad|mac|电脑|手机|平板|上午|下午|晚上|截图|录音|语音|随记|网站)(?:呢|的)?[？?。]*',q))
    inherited=previous if (short_follow or category and q.startswith('只看')) and isinstance(previous,dict) else None
    if category is None and inherited:category=inherited.get('category')
    if start is None and inherited:
        start=dt.date.fromisoformat(inherited['first'])
        end=dt.date.fromisoformat(inherited['last'])+DAY
    if hours==(0,24) and inherited:hours=tuple(inherited['hours'])
    if q.startswith(('只看','再看','那')) and inherited and src=='全部':
        src=inherited.get('source','全部')
    device=next((label for pattern,label in [('iphone|苹果手机|手机','iPhone'),('ipad|平板','iPad'),('mac|电脑','Mac')]
                 if re.search(pattern,q)),inherited.get('device','') if inherited else '')
    duration=bool(re.search(TIME,q))
    overview=bool(re.search(OVER,q))
    events=bool(re.search(HISTORY,q))
    site=bool(re.search(SITE,q) and (duration or re.search(r'主要|哪些|排行|都看|浏览了什么',q)))
    domain=re.search(r'(?<![a-z0-9.-])(?:[a-z0-9-]+\.)+[a-z]{2,}(?![a-z0-9.-])',q)
    if duration and domain:site=True
    compare=bool(re.search(COMPARE,q) and (overview or '行为' in q or '活动' in q or duration or inherited))
    report=bool(re.search(r'报告|日报|周报|月报|季报|年报',q) and not re.search('发布|撰写|我写了',q))
    if report:
        if re.search('本季度|上季度|季报',q):
            qstart=dt.date(today.year,1+3*((today.month-1)//3),1)
            start,end=((qstart-DAY).replace(day=1,month=1+3*(((qstart-DAY).month-1)//3)),qstart) if '上季度' in q else (qstart,today+DAY)
        if re.search('本年|今年|上年|去年|年报',q):
            start,end=(dt.date(today.year-1,1,1),dt.date(today.year,1,1)) if re.search('上年|去年',q) else (dt.date(today.year,1,1),today+DAY)
        if not start and '月报' in q:start,end=today.replace(day=1),today+DAY
        if not start and '周报' in q:start,end=today-today.weekday()*DAY,today+DAY
    if not (site or duration or overview or events or compare or inherited or report):return None
    if not (site or overview or events or compare) and re.search('项目|计划|耗时预估|将来|预计|明天',q) and not duration:return None
    app=None
    if duration and not site:
        found=next((name for name in sorted(ALIAS,key=len,reverse=True)
                    if re.search(r'(?<![a-z0-9])'+re.escape(name)+r'(?![a-z0-9])',q)),None)
        app=found
        if not app:
            match=re.search(r'(?:使用|刷|打开|用\s*)([\w .+-]{1,28}?)(?:花了?|用了?|看了?|了)?\s*(?:多长时间|多久|多少分钟|多少小时|时长|用时)',q)
            if match:
                value=match[1].strip(' 的时')
                if value not in ('应用','软件','时间','电脑','手机','平板','活动','多少'):app=value
    kind='comparison' if compare else 'overview' if report else 'sites' if site else 'event' if events and not overview and not duration else 'overview' if overview else 'duration' if duration else inherited['kind']
    if inherited:
        app=app or inherited.get('app')
        if domain is None:domain_name=inherited.get('domain')
        else:domain_name=domain[0]
    else:domain_name=domain[0] if domain else None
    topic='learning' if re.search(r'学习了?|读书|看书|阅读了?',q) and duration and not app else inherited.get('topic') if inherited else None
    # A bare measurement uses today's documented local clock, not all history.
    first,last=(start,end-DAY) if start else (today,today)
    if not 1<=(last-first).days+1<=(366 if report else MAX_DAYS):
        raise ValueError('问答单次最多查询 93 个自然日，请缩短范围。')
    return dict(kind=kind,first=str(first),last=str(last),hours=list(hours),source=src,device=device,app=app,domain=domain_name,topic=topic,category=category or '',explicit_prior=previous_scope)


def render_ms(ms):
    if ms is None:return '未知'
    if ms%6000==0:return f'{ms/60000:.1f} 分钟'
    if ms%1000==0:return f'{ms/1000:.0f} 秒'
    return f'{ms} 毫秒'


def run(c,home,api,stats,comparison,p,block,clip):
    if not c.in_transaction:raise ValueError('统一数据查询需要同一个只读快照')
    first,last=map(dt.date.fromisoformat,(p['first'],p['last']))
    mins,maxs=p['hours']
    sources=[];days={};points=[];category_bank=defaultdict(list);app_bank=defaultdict(list)
    site_bank=defaultdict(list); candidates=[]
    target_alias=ALIAS.get(p['app'],(p['app'],)) if p['app'] else ()
    kinds={'网页':('web','article','share'),'截图':('image',),'语音':('voice',),'随记':('note',)}
    limit_source={k for label in p['source'].split('+') for k in kinds.get(label,())}
    def use(key,ss,pts,_):
        midnight=api.bounds(key)[0];lo=midnight+mins*3600000;hi=midnight+maxs*3600000
        spans=[]
        for s in ss:
            a,b=max(lo,s['start_ms']),min(hi,s['end_ms'])
            if a>=b:continue
            win=(a,b,s['refs'])
            for label in s['categories']:category_bank[label].append(win)
            app_bank[s['app']].append(win)
            if not target_alias or norm(s['app']) in target_alias:spans.append(win)
        days[key]=spans
        for point in pts:
            if not lo<=point['start_ms']<hi:continue
            if p['kind']=='sites' and point['kind']=='web' and point['time_observed']:points.append(point)
            if (p['kind'] in ('overview','event') and point['kind'] in ('note','voice','article','share','image')
                    and (not limit_source or point['kind'] in limit_source)):
                candidates.append(point)
        # Rank before fetching text. The bounded per-day aggregation never
        # scans the all-history memory pool for a structured question.
        candidates.sort(key=lambda e:(0 if e['kind'] in ('note','voice') else 1,-e['start_ms'],e['id']))
        del candidates[32:]
    data=stats.span(c,api,first,last,p['category'],p['device'],0,provenance=use)
    def calculated(vals):
        return sum(api.merge_ms((a,b) for a,b,_ in windows) for windows in vals.values()) if any(vals.values()) else None
    def add(title,text,refs,label,meta=None):
        refs=list(dict.fromkeys(refs))
        piece=block(title,text,refs[:12],label)
        if len(refs)>12:piece['more_refs']=True
        if meta:piece['metric']=meta
        sources.append(piece)
    def by_day(windows):
        out=defaultdict(list)
        for x in windows:out[api.local(x[0]).date()].append(x)
        return out
    segment=(f'，每日 {mins:02}:00–{maxs:02}:00' if p['hours']!=[0,24] else '')
    scope=f"{first} 至 {last}（UTC+08:00{segment}）"+(' · 应用功能类别：'+p['category'] if p['category'] else '')
    status=data['coverage']
    coverage=f"有记录 {status['days_with_evidence']} 天，未知 {status['days_unknown']} 天；未覆盖时段不按零算。"
    if status['days_partial']:coverage+=f"其中 {status['days_partial']} 天仅部分覆盖。"
    if data['truncated']:coverage+='扫描达到上限；以下仅为已核对范围。'
    local='本机确定性查询 · '+scope
    if p['kind']=='sites':
        # Dia records sample starting time and exact wall duration, separate from foreground app totals.
        point_map={x['id']:x for x in points if x['kind']=='web' and x['time_observed']}
        ids=list(point_map)
        for i in range(0,len(ids),300):
            chunk=ids[i:i+300]
            for rid,app,body in c.execute("SELECT id,app,body FROM items WHERE id IN ("+','.join('?' for _ in chunk)+")",chunk):
                row=point_map[rid]
                if p['domain'] and norm(app).removeprefix('www.')!=norm(p['domain']).removeprefix('www.'):continue
                m=re.search(r'\n前台采样 (\d{1,6}) ms$',body)
                if not m or not 0<int(m[1])<=72000:continue
                a=row['start_ms']; midnight=api.bounds(row['day'])[0];b=min(a+int(m[1]),midnight+maxs*3600000)
                if b>a:site_bank[norm(app).removeprefix('www.')].append((a,b,[rid]))
        for name,windows in sorted(site_bank.items(),key=lambda z:(-calculated(by_day(z[1])),z[0]))[:6]:
            add(name,'浏览器前台采样约 '+render_ms(calculated(by_day(windows))),
                [r for a,b,ids in windows for r in ids],'网站观测，不等于阅读或理解',{'observed_ms':calculated(by_day(windows))})
        note='网站采样包含在应用观测中，不重复相加。' if sources else '网站时长未知：所选范围没有可靠的浏览器采样。'
    elif p['kind']=='comparison':
        n=(last-first).days+1
        old_first,old_last=(map(dt.date.fromisoformat,p['explicit_prior']) if p['explicit_prior'] else (first-n*DAY,first-DAY))
        if p['hours']!=[0,24] or p['app'] or p['topic'] or old_first<dt.date(1970,1,1) or not 0<=(old_last-old_first).days<MAX_DAYS:
            note='该筛选下没有可核验的比较口径；不显示差值。'
        else:
            prior=stats.span(c,api,old_first,old_last,p['category'],p['device'],0)
            result=comparison.compare(data,prior)
            desc=result['description']
            add('区间对比','本区间 '+render_ms(desc['current']['observed_ms'])+f'；对照区间 {old_first} 至 {old_last}：'+render_ms(desc['prior']['observed_ms']),
                [r for vals in days.values() for a,b,ids in vals for r in ids],'描述统计，不等于实际变化',
                {'observed_ms':desc['current']['observed_ms'],'prior_ms':desc['prior']['observed_ms'],'delta_ms':result['observed_delta_ms']})
            delta=result['observed_delta_ms']
            note=('同星期且两边都有可靠记录的观测差：'+('+' if delta>=0 else '−')+render_ms(abs(delta))+'。') if delta is not None else '覆盖或同期条件不足，不报告差值。'
    else:
        if p['kind']!='event':
            observed=calculated(days)
            if p['topic']:
                observed=None
                note='实际学习时间未知。前台应用与网页只能说明可观察的使用，不能认定在学习。'
            else:
                note='使用时长仅来自可核验的前台区间，跨设备重叠去重；不等于专注。'
                refs=[r for vals in days.values() for a,b,ids in vals for r in ids]
                head='观测到的活动并集' if not p['app'] else p['app']+' · 已观测前台'
                add(head,render_ms(observed),refs,'统一统计',{'observed_ms':observed,
                    'basis':'per_app_foreground_union' if p['app'] else 'observed_foreground_union'})
            if not p['app'] and not p['topic']:
                for app,windows in sorted(app_bank.items(),key=lambda z:(-calculated(by_day(z[1])),z[0]))[:3]:
                    # Keep ordered evidence and durations; denominators can overlap by app.
                    add(app,'前台约 '+render_ms(calculated(by_day(windows))),
                        [r for a,b,ids in windows for r in ids],'应用名称是采集标签，不是行为意图')
                if len(sources)>1:note+='应用间的前台时段可重叠，不直接相加。'
        else:note='以下按来源回查；未判断这些记录是否涵盖全部重要事件。'
        if p['kind'] in ('event','overview'):
            for point in candidates:
                one=api.events(c,home,point['day'],item_id=point['id'])
                if not one:continue
                e=one[0]
                review=c.execute("SELECT correction FROM ll_review WHERE id=? AND state='纠正' AND correction!=''",(e['id'],)).fetchone()
                if review:e['edited']=review[0]
                body=e['edited'] if 'edited' in e else (e.get('transcript') if e['kind']=='voice' else e.get('recognized') if e['kind']=='image' else e['body']) or ''
                quote=clip(body)
                if not quote:continue
                label=('用户更正' if 'edited' in e else '语音转写（说话人未核）' if e['kind']=='voice'
                       else '截图识别（未人工核对）' if e['kind']=='image' else
                       '外部来源内容，不等于用户观点' if e['kind'] in ('article','share') else '原文摘录')
                add(e['when'][:16]+' · '+e['label'],quote,[e['id']],label)
                if len(sources)>=8:break
            if not any(x['label'] not in ('统一统计','应用名称是采集标签，不是行为意图') for x in sources):
                note+='主要行为缺少可回查的文字证据。'
    if p['kind']=='duration' and not p['app'] and not p['topic'] and len(sources)==2:
        # Preserve one compact source for classic time-distribution queries.
        sources=[dict(sources[1],metric=sources[0]['metric'])]
    lines=[f"[{i}] {x['title']}\n{x['text']}" for i,x in enumerate(sources,1)]
    return local+'\n'+coverage+' '+note+ ('\n\n'+'\n\n'.join(lines) if lines else ''),sources[:8]
