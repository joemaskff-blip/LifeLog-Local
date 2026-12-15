"""Typed Chinese read-only routing for Atlas. No model, network, or arbitrary SQL."""
import datetime as dt
import hashlib
import importlib.util
from pathlib import Path
import json
import re
import unicodedata
from collections import defaultdict

DAY=dt.timedelta(days=1)
MAX_DAYS=366
MAX_PROOF_ROWS=60000
DOUYIN_HOSTS=("douyin.com",)
DOUYIN_NAMES=("抖音","douyin","抖音短视频","抖音极速版","douyin lite")
ALIAS={'抖音':DOUYIN_NAMES,'douyin':DOUYIN_NAMES,'微信':('微信','wechat'),
       'wechat':('微信','wechat'),'b站':('哔哩哔哩','bilibili','b站'),
       '哔哩哔哩':('哔哩哔哩','bilibili','b站'),'chatgpt':('chatgpt',),
       'mt5':('mt5','metatrader5','metatrader 5')}
TIME=r'多久|多长时间|多少(?:分钟|小时|时间)|时长|耗时|用时|时间.{0,8}(?:哪里|分布|分配|用在|花)'
OVER=r'做了(?:些什么|什么|哪些事)|主要(?:行为|活动|在做|做)|忙(?:了)?什么|活动.{0,7}(?:分布|概况|总结|概览|回顾)|(?:总结|回顾).{0,6}(?:活动|一天)'
HISTORY=r'重要事件|重要(?:的)?事|有哪些(?:事情|事件)|有什么(?:事情|事件)'
SITE=r'网站|站点|浏览(?:了|过)?哪些|网页使用时长'
COMPARE=r'变化|对比|比较|相比|区别|差多少|比(?=(?:昨天|今天|前天|上周|本周|[0-9]{1,4}月))'
REF=r'(?:第|来源\s*|引用\s*|\[)([1-8一二三四五六七八])(?:条|个|项|\]|$)'


def module(name):
    spec=importlib.util.spec_from_file_location('_ll_chat_'+name,Path(__file__).with_name(name+'.py'))
    value=importlib.util.module_from_spec(spec);spec.loader.exec_module(value);return value


synthesis=module('chat_synthesis')
_display_path=Path(__file__).with_name('activity_display.py')
shared_duration=module('activity_display').duration_cn if _display_path.is_file() else None


def norm(x):
    return unicodedata.normalize('NFKC',x).casefold()


def normalized_dates(q):
    q=re.sub('过去(?:的)?一(?:个)?月|近来一个月','最近30天',q)
    for a,b in [('昨晚','昨天晚上'),('昨早','昨天早上'),('今早','今天早上'),('今晚','今天晚上')]:
        q=q.replace(a,b)
    q=re.sub(r'(\d)\s*([年月日号])\s*(?=\d)',r'\1\2',q)
    q=re.sub('这个月','本月',q)
    q=re.sub('这个星期','本周',q)
    q=re.sub('上一(?:个)?月','上月',q)
    q=re.sub('本星期|这个星期|这星期','本周',q)
    return re.sub('过去一周|近一周|近七天','最近7天',q)


def plan(text,today,memory,previous=None,categories=()):
    q=normalized_dates(norm(text))
    structured_focus=synthesis.focus(q)
    follow_q=re.sub(r'^(?:其中|那么|那)', '', q)
    short_detail=bool(re.fullmatch(r'(?:再|能否|可以)?(?:展开|解释|讲讲|详细说说|为什么|原因是什么)(?:一下|原因|这项|这个|结论)?[？?。]*',q))
    if re.search(r'看了(?:多少|几)(?:个|条)?视频|刷了(?:多少|几)(?:个|条)视频|播放次数',q):
        return dict(kind='unsupported',reason='仅有前台和浏览器采样，无法确认看了多少个视频。')
    if re.search(r'明天|后天|下周|下月|明年',q) and re.search(TIME+'|'+OVER,q):
        return dict(kind='unsupported',reason='不能用已有记录估算未来的使用时长。')
    if re.search(r'windows|安卓|android|linux',q) and re.search(TIME+'|'+OVER,q):
        return dict(kind='unsupported',reason='未验证该设备或系统的追踪口径；请选 Mac、iPhone 或 iPad。')
    if any(q.startswith(x) and q.endswith(y) for x,y in [('“','”'),('"','"')]):return None
    _,src,start,end,hours,_=memory.intent(q,'全部',today)
    y=re.search(r'(?<!\d)(19[7-9]\d|20\d\d|2100)年(?!\d{1,2}月)',q)
    if start is None and y:
        year=int(y[1]);start,end=dt.date(year,1,1),dt.date(year+1,1,1)
    if start is None and re.search(r'今年|本年|去年|上年',q):
        old=bool(re.search(r'去年|上年',q))
        start=dt.date(today.year-int(old),1,1)
        end=dt.date(today.year,1,1) if old else today+DAY
    m=re.search(r'(?:(20\d{2})年)?(1[0-2]|[1-9])月(?!\d{1,2}(?:日|号))(?!份?\d)',q)
    if start is None and m:
        year,month=int(m[1] or today.year),int(m[2])
        start=dt.date(year,month,1)
        end=dt.date(year+(month==12),1 if month==12 else month+1,1)
    category=next((x for x in categories if (q.startswith('只看'+norm(x)) or re.search(re.escape(norm(x))+r'\s*(?:时长|用时|活动统计|花了?多久)',q))),None)
    previous_scope=None
    if re.search(COMPARE,q):
        # Accept only two independently parseable named ranges; do not
        # silently replace a nonadjacent explicit prior with yesterday.
        named=[]
        split=re.split(r'和|与|对照|比起|相比|，|、|比(?=(?:昨天|今天|前天|上周|本周|[0-9]{1,4}月))',q,maxsplit=3)
        if len(split)==1 and re.search(r'(昨天|今天|前天)(昨天|今天|前天)',q):
            split=list(re.search(r'(昨天|今天|前天)(昨天|今天|前天)',q).groups())
        for part in split:
            _,_,a,b,_,_=memory.intent(part,'全部',today)
            if a and (a,b) not in named:named.append((a,b))
        if len(named)==2:
            older,newer=sorted(named)
            start,end=newer
            previous_scope=[str(older[0]),str(older[1]-DAY)]
        elif len(named)>2:raise ValueError('请每次比较两个明确区间。')
    short_follow=bool(re.fullmatch(r'(?:那|那么|再看|只看)?\s*(?:昨天|今天|前天|上周|本周|上月|本月|iphone|ipad|mac|电脑|手机|平板|上午|下午|晚上|截图|录音|语音|随记|网站)(?:呢|的)?[？?。]*',q))
    explicit_all=bool(re.fullmatch(r'(?:只看|改为|换成|那)?(?:所有|全部)设备(?:呢)?[？?。]*',q))
    ref_device=explicit_all or bool(re.fullmatch(r'(?:今天|昨天|前天)?(?:只看|在|用)?(?:电脑|手机|平板|mac|iphone|ipad)(?:上)?(?:用了|刷了|花了|用|刷|看)?(?:多久|多长时间|时长)?(?:呢)?[？?。]*',follow_q))
    ref_compare=bool(re.fullmatch(r'(?:那|那么)?(?:昨天[和与]?今天|今天[和与]?昨天|这两天|这2天|昨天|今天|上周和本周|本周|上周)(?:有|的)?(?:什么)?(?:区别|变化|差多少|比较|对比)[？?。]*',q))
    inherited=previous if (short_follow or ref_device or ref_compare or short_detail or category and q.startswith('只看')) and isinstance(previous,dict) else None
    if inherited and ref_compare and not previous_scope and inherited.get('reference_day'):
        pair=sorted(set((inherited['first'],inherited['reference_day'])))
        if len(pair)==2 and (start is None or re.search(r'这[两2]天',q)):
            start=dt.date.fromisoformat(pair[1]);end=start+DAY
            previous_scope=[pair[0],pair[0]]
    if inherited and not structured_focus:
        structured_focus=inherited.get('focus')
    if category is None and inherited:category=inherited.get('category')
    if start is None and inherited:
        start=dt.date.fromisoformat(inherited['first'])
        end=dt.date.fromisoformat(inherited['last'])+DAY
    if hours==(0,24) and inherited:hours=tuple(inherited['hours'])
    if q.startswith(('只看','再看','那')) and inherited and src=='全部':
        src=inherited.get('source','全部')
    devices=[label for pattern,label in [('iphone|苹果手机|手机','iPhone'),('ipad|平板','iPad'),('mac|电脑','Mac')]
             if re.search(pattern,q)]
    if not devices and inherited and not re.search(r'所有设备|全部设备|不分设备|不限定设备',q):
        devices=inherited.get('devices') or ([inherited['device']] if inherited.get('device') else [])
    device=devices[0] if len(devices)==1 else ''
    duration=bool(re.search(TIME,q))
    overview=bool(re.search(OVER,q))
    events=bool(re.search(HISTORY,q))
    site=bool(re.search(SITE,q) and (duration or re.search(r'主要|哪些|排行|都看|浏览了什么',q)))
    domain=re.search(r'(?<![a-z0-9.-])(?:[a-z0-9-]+\.)+[a-z]{2,}(?![a-z0-9.-])',q)
    if duration and domain:site=True
    platform=bool(re.search(r'抖音|(?<![a-z0-9])douyin(?![a-z0-9])',q)) and not site
    if inherited and inherited.get('platform') and not site:platform=True
    compare=bool(re.search(COMPARE,q) and (overview or '行为' in q or '活动' in q or duration or inherited or platform))
    report=bool(re.search(r'报告|日报|周报|月报|季报|年报',q) and not re.search('发布|撰写|我写了',q))
    if report:
        if re.search('本季度|上季度|季报',q):
            qstart=dt.date(today.year,1+3*((today.month-1)//3),1)
            start,end=((qstart-DAY).replace(day=1,month=1+3*(((qstart-DAY).month-1)//3)),qstart) if '上季度' in q else (qstart,today+DAY)
        if re.search('本年|今年|上年|去年|年报',q):
            start,end=(dt.date(today.year-1,1,1),dt.date(today.year,1,1)) if re.search('上年|去年',q) else (dt.date(today.year,1,1),today+DAY)
        if not start and '月报' in q:start,end=today.replace(day=1),today+DAY
        if not start and '周报' in q:start,end=today-today.weekday()*DAY,today+DAY
    if q.startswith('只看') and src=='全部' and not category and not devices and not inherited and start is None and hours==(0,24):
        return dict(kind='unsupported',reason='未识别这个筛选条件，请指定日期、设备、页面来源或功能类别。')
    if not (site or duration or overview or events or compare or inherited or report or structured_focus):return None
    if structured_focus and not start:
        start,end=today-29*DAY,today+DAY
    if src!='全部' and duration and not (site or events or overview):
        return dict(kind='unsupported',reason='所选资料类型没有可核实的使用时长；请指定应用或网站。')
    if not (site or overview or events or compare) and re.search('项目|计划|耗时预估|将来|预计|明天',q) and not duration and not structured_focus:return None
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
    if platform:app='抖音'
    kind='comparison' if compare else 'event' if structured_focus else 'platform' if platform else 'overview' if report else 'sites' if site else 'event' if events and not overview and not duration else 'overview' if overview else 'duration' if duration else inherited['kind']
    if inherited:
        # Elliptical turns inherit the originally requested scope, not prose
        # from a previous answer (which may be wrong or stale).
        if not site and inherited.get('kind')=='sites':kind='sites'
        if inherited.get('app') and (not duration or ref_device):app=inherited['app']
        if ref_device and not platform and kind!='sites':kind='duration'
        app=app or inherited.get('app')
        if domain is None:domain_name=inherited.get('domain')
        else:domain_name=domain[0]
    else:domain_name=domain[0] if domain else None
    topic='learning' if re.search(r'学习了?|读书|看书|阅读了?',q) and duration and not app else inherited.get('topic') if inherited else None
    # A bare measurement uses today's documented local clock, not all history.
    first,last=(start,end-DAY) if start else (today,today)
    if not 1<=(last-first).days+1<=(366 if report else MAX_DAYS):
        raise ValueError(f'该类问答单次最多查询 {366 if report else MAX_DAYS} 个自然日，请缩短范围。')
    return dict(kind=kind,first=str(first),last=str(last),hours=list(hours),source=src,device=device,devices=devices,app=app,platform=platform,domain=domain_name,topic=topic,category=category or '',explicit_prior=previous_scope,focus=structured_focus,recap=bool(overview and not report or inherited and inherited.get('recap')),
                detail='reason' if short_detail and re.search('为什么|原因',q) else '',
                reference_day=(inherited.get('reference_day') or inherited['first']) if inherited else str(first))


def render_ms(ms):
    if shared_duration is not None:return shared_duration(ms)
    if ms is None:return '未知'
    if ms%6000==0:return f'{ms/60000:.1f} 分钟'
    if ms%1000==0:return f'{ms/1000:.0f} 秒'
    return f'{ms} 毫秒'


def douyin_host(host):
    return any(host==suffix or host.endswith('.'+suffix) for suffix in DOUYIN_HOSTS)


def run(c,home,api,stats,comparison,p,block,clip,proof_request=None):
    if not c.in_transaction:raise ValueError('统一数据查询需要同一个只读快照')
    if p['kind']=='unsupported':
        return ('没有执行统计：'+p['reason'],[]) if proof_request is None else (None,[],None)
    first,last=map(dt.date.fromisoformat,(p['first'],p['last']))
    mins,maxs=p['hours']
    sources=[];days={};points=[];app_bank=defaultdict(list)
    site_bank=defaultdict(list);candidates=[];proof_result=None;synthesis_text='';synthesis_limits=''
    devices=set(p.get('devices',()))
    target_alias=ALIAS.get(p['app'],(p['app'],)) if p['app'] else ()
    kinds={'网页':('web','article','share'),'截图':('image',),'语音':('voice',),'随记':('note',)}
    limit_source={k for label in p['source'].split('+') for k in kinds.get(label,())}
    def use(key,ss,pts,_):
        midnight=api.bounds(key)[0];lo=midnight+mins*3600000;hi=midnight+maxs*3600000
        spans=[]
        for ses in ss:
            if devices and ses['device'] not in devices:continue
            a,b=max(lo,ses['start_ms']),min(hi,ses['end_ms'])
            if a>=b:continue
            win=(a,b,ses['refs'],ses['device'])
            app_bank[ses['app']].append(win)
            if not target_alias or norm(ses['app']) in target_alias:spans.append(win)
        days[key]=spans
        new=[]
        for point in pts:
            if devices and point['device'] not in devices:continue
            if (p['kind']=='sites' or p.get('platform')) and point['kind']=='web' and point['time_observed']:points.append(point)
            if not lo<=point['start_ms']<hi:continue
            if ((p['kind'] in ('overview','event') or p.get('recap')) and point['kind'] in ('note','voice','article','share','image')
                    and (not limit_source or point['kind'] in limit_source)):
                new.append(point)
        candidates.extend(synthesis.matching_candidates(c,new,p.get('focus'),stats))
        # Only the eligible date-bounded shortlist can fetch source content.
        candidates.sort(key=lambda e:(0 if e['kind'] in ('note','voice') else 1,-e['start_ms'],e['id']))
        if len(candidates)>2*synthesis.MAX_PICK:
            candidates[:]=synthesis.pick(candidates)
    data=stats.span(c,api,first,last,p['category'],p['device'],0,provenance=use)
    prior_truncated=False
    def calculated(vals):
        return sum(api.merge_ms((a,b) for a,b,_,_ in windows) for windows in vals.values()) if any(vals.values()) else None
    def add(title,text,refs,label,meta=None,windows=None):
        nonlocal proof_result
        refs=list(dict.fromkeys(refs))
        piece=block(title,text,refs[:12],label)
        if len(refs)>12:piece['more_refs']=True
        if meta:
            piece['metric']=dict(meta, scope={'from':str(first),'through':str(last),'timezone':'UTC+08:00',
                   'devices':sorted(devices),'hours':list(p['hours']),'functional_category':p['category'] or None,
                   'label':'仅这一设备' if len(devices)==1 else '所选设备按观察区间去重'},
                   coverage='observed_only', unknown_is_zero=False)
        if windows:
            rows=set();over=False
            for a,b,ids,device in windows:
                for i,rid in enumerate(ids):
                    role=('site_sample' if len(ids)==1 else 'interval_open' if i==0 else 'interval_close')
                    rows.add((a,b,role,rid,device))
                    if len(rows)>MAX_PROOF_ROWS:over=True;break
                if over:break
            if data['truncated'] or prior_truncated or over:
                piece['proof']={'status':'limited','total':None}
            else:
                ordered=sorted(rows)
                mark=hashlib.sha256(json.dumps(ordered,ensure_ascii=False,separators=(',',':')).encode()).hexdigest()
                piece['proof']={'status':'complete','total':len(ordered),'sha256':mark}
                if proof_request is not None and len(sources)==proof_request[0]:
                    off,lim=proof_request[1:]
                    proof_result=dict(status='available',refs=[dict(start_ms=a,end_ms=b,role=r,id=rid,device=d)
                                      for a,b,r,rid,d in ordered[off:off+lim]],offset=off,
                                      total=len(ordered),has_more=off+lim<len(ordered))
        sources.append(piece)
    def by_day(windows):
        out=defaultdict(list)
        for x in windows:out[api.local(x[0]).date()].append(x)
        return out
    def flat(vals):
        return [w for windows in vals.values() for w in windows]
    def ids(windows):
        return [r for a,b,refs,d in windows for r in refs]
    def sampled(pts,domain=None,platform=False):
        metadata={x['id']:x['device'] for x in pts}
        for host,w in stats.website_windows(c,api,pts,mins,maxs,domain):
            if not platform or douyin_host(host):
                yield host,(w['start_ms'],w['end_ms'],w['refs'],metadata[w['refs'][0]])
    segment=(f'，每日 {mins:02}:00–{maxs:02}:00' if p['hours']!=[0,24] else '')
    scope=f"{first} 至 {last}（UTC+08:00{segment}）"+(' · 应用功能类别：'+p['category'] if p['category'] else '')
    if devices:scope+=' · '+' / '.join(sorted(devices))
    status=data['coverage']
    coverage=f"有记录 {status['days_with_evidence']} 天，未知 {status['days_unknown']} 天；未覆盖时段不按零算。"
    if p['app'] or p['domain']:coverage='未观测到的目标时段不按零算。'
    if len(devices)>1:coverage='筛选所列设备；不以其他设备记录补足覆盖。'
    if status['days_partial'] and not (p['app'] or p['domain']):coverage+=f"其中 {status['days_partial']} 天仅部分覆盖。"
    if data['truncated']:coverage+='扫描达到上限；以下仅为已核对范围。'
    local='本机确定性查询 · '+scope
    if p['kind']=='sites':
        for host,w in sampled(points,domain=p['domain']):
            site_bank[host].append(w)
        for name,windows in sorted(site_bank.items(),key=lambda z:(-calculated(by_day(z[1])),z[0]))[:6]:
            add(name,'浏览器前台采样约 '+render_ms(calculated(by_day(windows))),
                ids(windows),'网站观测，不等于阅读或理解',{'observed_ms':calculated(by_day(windows))},windows)
        note='网站采样包含在应用观测中，不重复相加。' if sources else '网站时长未知：所选范围没有可靠的浏览器采样。'
    elif p.get('platform'):
        # Match explicit application aliases and documented first-party web
        # hosts separately. Never substitute Dia's full foreground duration.
        app=flat(days)
        web=[w for _,w in sampled(points,platform=True)]
        def combine(app,web):
            a,b=calculated(by_day(app)),calculated(by_day(web))
            return dict(observed_ms=calculated(by_day(app+web)),app_ms=a,site_ms=b,
                        overlap_removed_ms=(a+b-calculated(by_day(app+web))) if a is not None and b is not None else None,
                        basis='douyin_observed_app_and_website_union',full_coverage=False)
        now=combine(app,web);now_windows=app+web
        note='只按有据区间合并，重叠不重复算；跨设备按记录时钟，对时误差与未采到的时长未知。不折算视频数，也不把 Dia 前台总时长当成抖音时长。'
        if now['site_ms'] is None:note+=' 抖音网站时长未知，没有可信采样。'
        if now['app_ms'] is None:note+=' 抖音 App 时长未知，没有可信开关配对。'
        if p['kind']=='comparison':
            n=(last-first).days+1
            prev_begin,prev_end=(map(dt.date.fromisoformat,p['explicit_prior']) if p['explicit_prior'] else (first-n*DAY,first-DAY))
            if prev_begin.year<1970 or not 0<=(prev_end-prev_begin).days<MAX_DAYS:
                note+=' 对照区间超出范围。'
            else:
                prior_app=[];prior_points=[]
                def take(key,ss,pts,_):
                    midnight=api.bounds(key)[0];lo=midnight+mins*3600000;hi=midnight+maxs*3600000
                    for x in ss:
                        if ((not devices or x['device'] in devices) and norm(x['app']) in target_alias
                                and max(lo,x['start_ms'])<min(hi,x['end_ms'])):
                            prior_app.append((max(lo,x['start_ms']),min(hi,x['end_ms']),x['refs'],x['device']))
                    prior_points.extend(x for x in pts if x['kind']=='web' and x['time_observed'] and (not devices or x['device'] in devices))
                prev=stats.span(c,api,prev_begin,prev_end,p['category'],p['device'],0,provenance=take)
                prior_truncated=prev['truncated']
                prior_web=[w for _,w in sampled(prior_points,platform=True)]
                before=combine(prior_app,prior_web)
                now.update(prior_ms=before['observed_ms'],prior_app_ms=before['app_ms'],prior_site_ms=before['site_ms'],delta_ms=None)
                note+=f' 对照 {prev_begin} 至 {prev_end}：已观测 {render_ms(before["observed_ms"])}（App {render_ms(before["app_ms"])}；网站 {render_ms(before["site_ms"])}）。采集覆盖未证实，不把两个观测量的差解释为实际变化。'
                now_windows+=prior_app+prior_web
        observed=now['observed_ms']
        add('抖音 · 可核对的已观测区间','合并 '+render_ms(observed)+'；App '+render_ms(now['app_ms'])+'；网站采样 '+render_ms(now['site_ms']),
            ids(now_windows),'前台及浏览器采样，不是完整使用时长',now,now_windows)
        for name,windows in [('抖音 App',app),('抖音网站采样',web)]:
            if windows:add(name,render_ms(calculated(by_day(windows))),ids(windows),'只算该来源已观测区间',
                           {'observed_ms':calculated(by_day(windows))},windows)
    elif p['kind']=='comparison':
        n=(last-first).days+1
        old_first,old_last=(map(dt.date.fromisoformat,p['explicit_prior']) if p['explicit_prior'] else (first-n*DAY,first-DAY))
        usable=old_first>=dt.date(1970,1,1) and 0<=(old_last-old_first).days<MAX_DAYS
        if target_alias and usable and not p['topic']:
            previous_windows=[]
            def targeted_prior(key,ss,pts,_):
                midnight=api.bounds(key)[0];lo=midnight+mins*3600000;hi=midnight+maxs*3600000
                for ses in ss:
                    if ((not devices or ses['device'] in devices) and norm(ses['app']) in target_alias
                            and max(lo,ses['start_ms'])<min(hi,ses['end_ms'])):
                        previous_windows.append((max(lo,ses['start_ms']),min(hi,ses['end_ms']),ses['refs'],ses['device']))
            prior=stats.span(c,api,old_first,old_last,p['category'],p['device'],0,provenance=targeted_prior)
            prior_truncated=prior['truncated']
            current_windows=flat(days)
            current_ms=calculated(days)
            prior_ms=calculated(by_day(previous_windows))
            both=current_windows+previous_windows
            add(p['app']+' · 两段已观测前台',
                f"本区间 {render_ms(current_ms)}；对照区间 {old_first} 至 {old_last}：{render_ms(prior_ms)}",
                ids(both),'同应用 · 按所选设备并集去重',{'observed_ms':current_ms,'prior_ms':prior_ms,
                     'delta_ms':None,'basis':'per_app_foreground_union','prior_from':str(old_first),
                     'prior_through':str(old_last)},both)
            note='展示两段已观测时长；采集覆盖未证实，不用差值推断实际使用变化。'
            if data['truncated'] or prior_truncated:note+=' 扫描达到上限，仅显示已核对范围。'
        elif p['hours']!=[0,24] or p['app'] or p['topic'] or len(devices)>1 or not usable:
            note='该筛选下没有可核验的比较口径；不显示差值。'
        else:
            cover=[]
            def keep(key,ss,pts,_):
                cover.extend((w['start_ms'],w['end_ms'],w['refs'],w['device']) for w in ss if not devices or w['device'] in devices)
            prior=stats.span(c,api,old_first,old_last,p['category'],p['device'],0,provenance=keep)
            prior_truncated=prior['truncated']
            report_windows=flat(days)+cover
            result=comparison.compare(data,prior)
            desc=result['description']
            add('区间对比','本区间 '+render_ms(desc['current']['observed_ms'])+f'；对照区间 {old_first} 至 {old_last}：'+render_ms(desc['prior']['observed_ms']),
                ids(report_windows),'描述统计，不等于实际变化',
                {'observed_ms':desc['current']['observed_ms'],'prior_ms':desc['prior']['observed_ms'],'delta_ms':result['observed_delta_ms']},report_windows)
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
                refs=ids(flat(days))
                head='观测到的活动并集' if not p['app'] else p['app']+' · 已观测前台'
                add(head,render_ms(observed),refs,'统一统计',{'observed_ms':observed,
                    'basis':'per_app_foreground_union' if p['app'] else 'observed_foreground_union'},flat(days))
            if not p['app'] and not p['topic']:
                for app,windows in sorted(app_bank.items(),key=lambda z:(-calculated(by_day(z[1])),z[0]))[:3]:
                    # Keep ordered evidence and durations; denominators can overlap by app.
                    add(app,'前台约 '+render_ms(calculated(by_day(windows))),
                        ids(windows),'应用名称是采集标签，不是行为意图',windows=windows)
                if len(sources)>1:note+='应用间的前台时段可重叠，不直接相加。'
        else:note='以下按来源回查；未判断这些记录是否涵盖全部重要事件。'
    if p['kind'] in ('event','overview') or p.get('recap'):
            focus_=p.get('focus')
            records,details=synthesis.select(c,home,api,stats,candidates,focus_,clip,
                                            module('understandings'),module('understanding_model'),
                                            max(0,8-len(sources)))
            synthesis_text,synthesis_limits=synthesis.summary(records,focus_,details,len(sources)+1)
            for e in records:
                add(e['when']+' · '+e['label'],e['quote'],[e['ref']],e['origin']+' · '+e['label'])
                # Private exact-input receipt; kept out of Swift and exports.
                sources[-1]['_derived_receipt']=[e['ref'],e['day'],e['fingerprint']]
    if p['kind']=='duration' and not p['app'] and not p['topic'] and len(sources)==2:
        # Preserve classic one-block behavior without changing its proof.
        sources=sources[:1]
    # The front-end gets one direct claim per number; source buttons still
    # preserve summaries, complete proof metadata and pagination separately.
    primary=[(i,x) for i,x in enumerate(sources,1) if x.get('metric') is not None]
    if primary:
        i,x=primary[0]
        if p['kind']=='sites':
            opening='已观测到的网站采样：'+'；'.join(f"{a['title']} {a['text'].removeprefix('浏览器前台采样约 ')} [{j}]" for j,a in primary)
        elif p.get('platform'):
            opening='抖音：'+x['text']+'。'
        else:
            opening=x['title']+'：'+x['text']+'。'
        if p['kind']!='sites':opening+=' ['+str(i)+']'
    elif p.get('topic'):
        opening='实际学习时长未知。'
    else:
        opening=''
    if p['kind']=='overview' and len(sources)>1:
        overview=[x['title'] for x in sources if x['label']=='应用名称是采集标签，不是行为意图']
        if overview:opening+='\n主要前台应用：'+'、'.join(overview)+'。'
    if p.get('detail')=='reason':
        note+='现有记录可以说明统计依据，不能回答为什么会出现这些行为。'
    parts=[opening,synthesis_text,'范围：'+scope,coverage+' '+note,synthesis_limits]
    answer='\n\n'.join(x for x in parts if x)
    return (answer,sources[:8]) if proof_request is None else (answer,sources[:8],proof_result)
