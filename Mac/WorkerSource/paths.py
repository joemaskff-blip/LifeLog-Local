"""Conservative, read-only activity paths derived from local evidence.

A common named anchor supports an association, never causality. Clock bounds
support before/after only where both source timestamps are independently usable.
"""
import datetime as dt
import re
import unicodedata
from collections import defaultdict

SCAN_PER_DAY = 200
ANCHORS_PER_EVENT = 4
EDGE_LIMIT = 24
GAP_MS = 6 * 3600000
CATEGORIES = {'web':'article','article':'article','share':'article',
              'image':'image','voice':'voice','note':'note'}
SUCCESSORS = {('article','image'),('image','voice'),('article','note'),('image','note'),('voice','note')}
GENERIC = {'工作','学习','生活','研究','投资','交易','人工智能','新闻','计划','任务',
           '截图','录音','网页','开发','其他','未命名','一个','这个','那个','项目',
           '本次','本项目','当前','相关','这里','已有','之前'}
TIME_SOURCES = {'Mac','文件名','正文'}  # Not a file mtime or a repaired legacy estimate.
TIME_FLAGS = ('估算','估时','待核实','时间差异','来源标签','内容变更')
NAMED = re.compile(r'(?:项目|专题)[：:]\s*([\w-]{2,20})(?=[，。；、,.;\s]|$)')


def names(text, tags):
    # Use only the existing project taxonomy and explicitly written names.
    # Generic topics inferred by Atlas are intentionally not path anchors.
    raw = (v for kind, v in tags if kind == '项目')
    values = list(raw) + NAMED.findall(text[:2000])
    found = []
    for value in values:
        key = unicodedata.normalize('NFKC',value).casefold().strip()
        if 2 <= len(key) <= 20 and key not in GENERIC and key not in found:
            found.append(key)
        if len(found) == ANCHORS_PER_EVENT:
            break
    return found


def interval(e):
    if e['origin'] not in TIME_SOURCES or any(flag in e['flags'] for flag in TIME_FLAGS):
        return None
    p = e['precision']
    if p not in ('ms','sec'):
        return None
    t = e['at']
    if p == 'sec':
        return t//1000*1000, t//1000*1000+999
    return t,t


def connect(early, late):
    first, second = early['clock'], late['clock']
    close = abs(late['at'] - early['at']) <= GAP_MS
    if not close:
        return None
    if first is not None and second is not None:
        if first[1] < second[0]:
            return 'ordered'
        if second[1] < first[0]:
            # It would be false to describe the downstream source as later.
            # Keep only the association, not the apparent story.
            return 'related'
    return 'related'


def run(c,home,api,day,extract,content):
    selected = dt.date.fromisoformat(day)
    if selected==dt.date.min:
        raise ValueError('日期超出路径回查范围')
    days = ((selected-dt.timedelta(days=1)).isoformat(),selected.isoformat())
    if not c.execute("select 1 from sqlite_master where name='items'").fetchone():
        raise ValueError('资料库尚未就绪')
    reviews = {}
    review_available = c.execute("select 1 from sqlite_master where name='ll_review'").fetchone()
    groups = defaultdict(lambda:defaultdict(list))
    source_rows = 0
    truncated = False
    evidence = {}
    for d in days:
        # Reuse the existing event adapter (including OCR and transcript provenance).
        entries = api.events(c,home,d,memory_only=True,compact=True,limit=SCAN_PER_DAY+1)
        if len(entries)>SCAN_PER_DAY:
            truncated = True
        entries = entries[:SCAN_PER_DAY]
        source_rows += len(entries)
        if review_available and entries:
            ids=[e['id'] for e in entries]
            sql='select id,state from ll_review where id in ('+','.join('?' for _ in ids)+')'
            reviews.update(c.execute(sql,ids))
        for e in entries:
            kind = CATEGORIES.get(e['kind'])
            if not kind or reviews.get(e['id']) in ('隐藏','排除'):
                continue
            # Use only archived evidence, never inferred visual labels or corrected
            # prose to assert that one source came from another.
            material = content(e)[:2000]
            if not material:
                continue
            anchors = names(material,extract(e,material)['tags'])
            if not anchors:
                continue
            item=dict(id=e['id'],at=e['at'],day=d,when=e['when'],kind=kind,
                      clock=interval(e),source=e['label'],device=e['device'],
                      excerpt=material[:160])
            evidence[e['id']] = item
            for key in anchors:
                groups[key][kind].append(item)
    edges = {}
    # At most 400 input rows and four names/event. Keep just one nearest
    # observed source per downstream event & anchor, with deterministic ties.
    for anchor, by_kind in sorted(groups.items()):
        for before, after in sorted(SUCCESSORS):
            for end in by_kind.get(after,()):
                options=[]
                for start in by_kind.get(before,()):
                    order=connect(start,end)
                    if order:
                        options.append((order!='ordered',abs(start['at']-end['at']),start['id'],order))
                if not options:
                    continue
                _,_,first,order=min(options)
                pair=(first,end['id'])
                if pair not in edges:
                    edges[pair]=dict(anchor=anchor,relation=order,refs=list(pair))
    # Include the preceding day's first link if it joins today's edge, but
    # do not surface unrelated previous-day paths in today's view.
    active={(e['anchor'],i) for e in edges.values()
            if any(evidence[j]['day']==days[1] for j in e['refs']) for i in e['refs']}
    current=[e for e in edges.values() if any((e['anchor'],i) in active for i in e['refs'])]
    ranked=sorted(current,key=lambda e:(-max(evidence[i]['at'] for i in e['refs']),
                                               e['anchor'],tuple(e['refs'])))
    if len(ranked)>EDGE_LIMIT:
        truncated=True
    ranked=ranked[:EDGE_LIMIT]
    starts=defaultdict(list)
    for edge in ranked:
        first,second=edge['refs']
        if evidence[first]['kind']=='article' and evidence[second]['kind']=='image':
            starts[(edge['anchor'],second)].append(edge)
    chains=[]
    for edge in ranked:
        middle,last=edge['refs']
        if evidence[middle]['kind']!='image' or evidence[last]['kind']!='voice':
            continue
        for begin in starts[(edge['anchor'],middle)]:
            certainty='ordered' if edge['relation']==begin['relation']=='ordered' else 'related'
            chains.append(dict(anchor=edge['anchor'],relation=certainty,refs=[begin['refs'][0],middle,last]))
    projects=[]
    for anchor, by_kind in sorted(groups.items()):
        members=sorted({item['id']:item for group in by_kind.values() for item in group}.values(),
                       key=lambda item:(item['at'],item['id']))
        if len(by_kind)<2 or not any(item['day']==day for item in members):
            continue
        projects.append(dict(anchor=anchor,source_kinds=sorted(by_kind),
                             observed_days=sorted({item['day'] for item in members}),
                             refs=[item['id'] for item in members[-EDGE_LIMIT:]],
                             basis='matching_name_in_observed_content', causal_relation='unknown'))
    projects=projects[:EDGE_LIMIT]
    blocks=[]
    for edge in ranked:
        nodes=[evidence[ident] for ident in edge['refs']]
        title='项目线索 · '+edge['anchor']
        cross_device=len({n['device'] for n in nodes})>1
        if edge['relation']=='ordered':
            label='按记录时间排序 · 跨设备时钟未核 · 非因果' if cross_device else '按记录时间排序 · 非因果'
        else:
            label='同名线索 · 不作先后判断'
        lines=[]
        for n in nodes:
            clock=n['when'][:19].replace('T',' ') if n['clock'] is not None else '时间未核'
            lines.append(f"{clock} · {n['device']} · {n['source']}\n{n['excerpt']}")
        blocks.append(dict(title=title,label=label,text='\n\n'.join(lines),refs=edge['refs']))
    warnings=['关联基于原始证据中的同名项目；无法判断因果、专注或真实意图。缺少记录不等于未发生。']
    if truncated:
        warnings.append('读取或结果达到上限，当前路径可能不完整。')
    blocks.insert(0,dict(title='路径范围',label='只读',text=' / '.join(days)+'\n'+'\n'.join(warnings),refs=[]))
    # Keep AtlasData wire shape, with machine-verifiable edge details for tests.
    return dict(blocks=blocks,options=[],key=day,count=len(ranked),turns=[],
                model=False,free=api.available(home)//1048576,
                path_summary=dict(window=list(days),scanned=source_rows,truncated=truncated,
                                  order_basis='recorded_device_time',cross_device_clock_sync='unknown',
                                  edges=ranked,chains=chains,projects=projects))
