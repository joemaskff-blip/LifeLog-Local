"""Deterministic evidence grouping and incremental summary tree."""
import re,hashlib,json
from collections import Counter
LABELS={'note':'随记','voice':'录音','share':'分享','image':'截图','article':'正文','web':'浏览','notify':'通知'}
TOPICS=[('交易与行情','止损|开仓|平仓|行情|仓位|交易|K线|TradingView|BTC|ETH|黄金|期货'),('工作与开发','工程|项目|任务|代码|会议|产品|开发|测试|GitHub|LifeLog'),('阅读与学习','教程|文章|学习|课程|读书|阅读|图书|书籍|研究'),('沟通','聊天|消息|微信|回复|私信|通讯录'),('日常生活','运动|睡眠|饮食|出行|旅行|购物|晚饭|早餐|健身')]
INTENTS=[('计划','计划|准备|打算|明天|待办|提醒|我想|要去'),('疑问','怎么|为什么|是否|[？?]'),('决定','决定|确定|选定'),('感受','心情|焦虑|高兴|担心|紧张|感觉')]
def hashed(x):
 return hashlib.sha256(json.dumps(x,sort_keys=True,ensure_ascii=False,separators=(',',':')).encode()).hexdigest()
def clock(t):
 return '%02d:%02d'%(((t//3600000)+8)%24,(t//60000)%60)
def pick(text,rules,fallback):
 return next((k for k,pattern in rules if re.search(pattern,text,re.I)),fallback)
def outline(doc):
 start=doc['period'][0];groups=[];seen={};last_image=None
 stats=Counter();topics=Counter()
 archive_media=doc.get('media_evidence',{}).get('records',{})
 for e in sorted(doc['events'],key=lambda x:x['at']):
    k=e['kind']
    if k not in LABELS:continue
    stats['total']+=1
    specific=(e.get('recognized') if k=='image' else e.get('transcript')) or ''
    raw=(specific if specific.strip() else '') or doc['media'].get(e.get('media_ref'),{}).get('text') or e['body']
    if k=='web':raw=raw.partition('\n前台采样')[0]
    if k in ('article','web','notify'):raw=e['app']+' '+raw
    clean=' '.join(dict.fromkeys(v.strip() for v in raw.splitlines() if v.strip()))
    if not clean:stats['missing']+=1;continue
    stats['usable']+=1
    t=e['at'];slot=(t-start)//14400000
    key=(k,hashed(clean),slot)
    old=seen.get(key) if k in ('web','article','image') else None
    if old and t-old['end']>300000:old=None
    if k=='image':
        norm=re.sub(r'\s+','',clean[:3000])
        grams={norm[i:i+4] for i in range(len(norm)-3)}
        if last_image and len(grams)>=45:
            other,ref=last_image
            if ref['slot']==slot and 0<=t-ref['end']<=90000 and len(grams&other)>=.92*len(grams|other):old=ref
    if old is None:
        media_labels=archive_media.get(e['id'],{}).get('index_labels')
        if media_labels:
            topic=media_labels['topic'];tag=media_labels['tag']
        else:
            topic=pick(clean,TOPICS,'其他')
            tag=pick(clean,INTENTS,'想法') if k in ('voice','note') else LABELS[k]
        excerpt=clean if len(clean)<=210 else clean[:110]+' … '+clean[len(clean)//2:len(clean)//2+48]+' … '+clean[-40:]
        old=dict(slot=slot,at=t,end=t,time=clock(t),kind=k,source=LABELS[k],tag=tag,topic=topic,excerpt=excerpt,ids=[])
        groups.append(old);topics[topic]+=1
    old['ids'].append(e['id']);old['end']=t;seen[key]=old
    if k=='image':last_image=grams,old
 bands=[]
 for slot in range(6):
    a=start+slot*14400000;b=a+14400000
    apps=Counter()
    for w in doc['sessions']:
        n=min(w['end'],b)-max(w['start'],a)
        if n>0:apps[w['app']]+=n
    g=[v for v in groups if v['slot']==slot]
    if apps or g:bands.append(dict(slot=slot,title='%02d:00 – %02d:00'%(slot*4,slot*4+4),apps=[name for name,_ in apps.most_common(4)],entries=g))
 return dict(bands=bands,total=stats['total'],usable=stats['usable'],missing=stats['missing'],merged=stats['usable']-len(groups),
             topics=[dict(name=k,count=v) for k,v in topics.most_common()],groups=len(groups))
def overview(doc,safe):
 o=doc['outline']
 lines=['','## 分时回顾','',f"内容记录 {o['total']} 条，{o['usable']} 条可读，归为 {o['groups']} 组。未取得文字 {o['missing']} 条。分类只作索引。"]
 for b in o['bands']:
    lines+=['', '### '+b['title'],'']
    if b['apps']:lines+=['常用应用　'+'、'.join(map(safe,b['apps'])),'']
    for g in b['entries']:
        refs=' '.join(v[:12] for v in g['ids'])
        lines.append(f"- {g['time']} · {g['source']} · {g['topic']}　{safe(g['excerpt'])}　{refs}")
 return lines
def plan(doc):
 info=doc.get('outline') or outline(doc)
 nodes=[]
 for b in info['bands']:
    entries=b['entries']
    for i in range(0,len(entries),6):
        rows=entries[i:i+6]
        fact=dict(stage='时段',date=doc['date'],period=b['title'],entries=[[g['time'],g['source'],g['tag'],g['excerpt']] for g in rows])
        nodes.append((fact,[v for g in rows for v in g['ids']]))
 facts=dict(date=doc['date'],apps=[[a['app'][:36],round(a['foreground_ms']/60000,1)] for a in doc['apps'][:5]],
    sites=[[s['host'][:50],round(s['ms']/60000,1)] for s in doc.get('websites',[])[:4]],
    counts=doc['counts'],links=[v['label']+' '+v['terms'] for v in doc.get('connections',[])[:3]])
 return hashed(['090.3',facts,nodes]+(['observed-v1'] if passive(nodes) else [])+(['mixed-v2'] if mixed(nodes) else [])),facts,nodes
def mixed(nodes):
    counts=Counter(row[1] for payload,_ in nodes for row in payload['entries'])
    return counts['浏览']>=6 and counts['浏览']*2>=sum(counts.values()) and bool(counts['随记'] or counts['录音'])


def personal_sources(nodes):
    # Keep exact, short primary evidence outside the lossy merge tree.
    periods={}
    for payload,_ in nodes:
        for time,source,_,text in payload['entries']:
            if source not in ('随记','录音') or len(text)<6 or ' … ' in text:continue
            if re.search(r'口令|验证码|密钥|密码|[0-9]{10,}',text):continue
            key=(source,payload['period'])
            if key not in periods or len(text)>len(periods[key][1]):
                periods[key]=(source,text)
    return sorted(periods.values(),key=lambda v:-len(v[1]))[:3]


def mixed_review(personal,selected,apps):
    # Free-form model prose must not be presented as an observed action.
    text=''.join(f'{source}原文「{body[:76]}'+('…' if len(body)>76 else '')+'」。' for source,body in personal)
    names=[]
    for app in apps:
        name=' '.join(app.get('app','').split())
        if not name or len(name)>32 or name in names or re.search(r'密码|口令|验证码|密钥|[0-9]{10,}',name):continue
        names.append(name)
        if len(names)==3:break
    if names:text+='前台记录包括'+'、'.join(names)+'。'
    return text+selected


def chosen_title(raw, titles):
    answer=raw.split('<|im_end|>')[0].split('[end of text]')[0].rsplit('</think>',1)[-1].strip()
    choice=re.fullmatch(r'题名编号\s*([1-8])[。.]?',answer)
    if choice and int(choice[1])<=len(titles):
        return '网页标题中出现《'+titles[int(choice[1])-1]+'》，无法确认阅读或收听。'
    return '另有网页前台采样，未确认阅读内容。'


def passive(nodes):
    return any(row[1] in ('截图','浏览','通知','正文') for payload,_ in nodes for row in payload['entries'])


def observed(nodes,apps=(),sites=()):
    # An action label cannot establish the outcome of an operation.
    rows=[row for payload,_ in nodes for row in payload['entries']]
    images=[row for row in rows if row[1]=='截图']
    detail=''
    if images:
        terms=('自动化','截屏','快捷指令','保存文件','询问保存位置','如果文件存在则覆盖',
               '麦克风','同步','添加朋友','加入购物车','领券')
        found=[word for word in terms if any(word in row[3] for row in images)]
        detail=f'截图文字共 {len(images)} 组'
        if found:detail+='，出现'+'、'.join('「'+word+'」' for word in found[:6])
        detail+='。无法确认操作结果。'
    if any(row[1] in ('浏览','正文') for row in rows):
        hosts=[s['host'] for s in sites[:3] if re.fullmatch(r'[a-zA-Z0-9.-]{3,50}',s['host'])]
        detail+=('网页采样包括'+'、'.join(hosts) if hosts else '有网页采样')+'，无法确认阅读内容。'
    if any(row[1]=='通知' for row in rows):detail+='有通知记录，处理情况未知。'
    return mixed_review(personal_sources(nodes),detail,apps) or '该时段的来源见分时回顾。'


def stage_key(payload,generation=None):
 return hashed(['cp27-staged-summary-v1',generation,payload])
def compile_day(doc,cache,call,checkpoint,generation=None):
 key,facts,nodes=plan(doc)
 def summarize(payload):
    k=stage_key(payload,generation)
    if k not in cache:
        cache[k]=call(payload)
        checkpoint(cache)
    return cache[k]
 if passive(nodes):
    chunks=[dict(title=f['period'],ids=ids,text=observed([(f,ids)])) for f,ids in nodes] if len(nodes)>1 else []
    facts=dict(date=doc['date'],parts=[])
    if mixed(nodes):
       personal=personal_sources(nodes)
       if personal:
           titles=[]
           for payload,_ in nodes:
               for _,source,_,body in payload['entries']:
                   if source!='浏览':continue
                   for title in re.findall(r'《([^《》\n]{3,54})》',body):
                       if title not in titles and not re.search(r'口令|验证码|密码|密钥|[0-9]{10,}',title):
                           titles.append(title)
                       if len(titles)>=8:break
                   if len(titles)>=8:break
               if len(titles)>=8:break
           if titles:
               # Bounded verbatim title counts, never generated action claims.
               counts=Counter(t for f,_ in nodes for _,src,_,body in f['entries'] if src=='浏览'
                              for t in titles if '《'+t+'》' in body)
               facts['parts']=[f'《{t}》出现 {n} 组' for t,n in counts.most_common()]
               facts['titles']=titles
               facts['summary_mode']='verified-title-v1'
               return mixed_review(personal,chosen_title(summarize(facts),titles),doc['apps']),chunks,key
    return observed(nodes,doc['apps'],doc.get('websites',[])),chunks,key
 if len(nodes)<=1:
    facts['entries']=nodes[0][0]['entries'] if nodes else []
    return summarize(facts),[],key
 chunks=[];results=[]
 for payload,ids in nodes:
    text=summarize(payload)
    chunks.append(dict(title=payload['period'],ids=ids,text=text))
    results.append([payload['period'],text[:200]])
 while len(results)>6:
    reduced=[]
    for i in range(0,len(results),6):
        group=results[i:i+6]
        reduced.append([group[0][0][:5]+' – '+group[-1][0][-5:],summarize(dict(stage='合并',date=doc['date'],parts=group))[:200]])
    results=reduced
 facts=dict(date=doc['date'],parts=[r[1] for r in results])
 return summarize(facts),chunks,key

def storage(c,now):
 """Count vault objects only. A policy match never authorizes a file operation."""
 result=[]
 for kind,days in [('image',30),('voice',90)]:
    rows=c.execute("""SELECT b.size,MAX(i.at),MAX(i.first_seen),
        (SELECT COUNT(*) FROM items AS linked WHERE linked.digest=i.digest AND linked.ext=i.ext),
        MAX(i.flags!=''),
        MAX(m.state),MAX(o.status)
        FROM items i LEFT JOIN object_bytes b ON i.digest=b.digest AND i.ext=b.ext
        LEFT JOIN objects o ON i.digest=o.digest AND i.ext=o.ext
        LEFT JOIN local_media m ON m.hash=i.digest AND m.kind=i.kind
        WHERE i.kind=? AND i.digest IS NOT NULL GROUP BY i.digest,i.ext""",(kind,))
    cutoff=now-days*86400000
    reasons=Counter()
    count=size=expired=eligible=estimate=0
    for length,at,first_seen,refs,flagged,state,health in rows:
        count+=1
        size+=max(0,length or 0)
        if max(at,first_seen)>=cutoff:
            reasons['未超过保留期']+=1
            continue
        expired+=1
        # Choose one primary exclusion per object so the counts reconcile.
        if length is None or length<=0 or health!='ok':reasons['原件状态异常或未校验']+=1
        elif refs!=1:reasons['多次引用']+=1
        elif flagged:reasons['有审核标记']+=1
        elif state!='done':
            reasons[{'failed':'识别失败','no_text':'未取得文字'}.get(state,'识别未完成')]+=1
        else:
            eligible+=1
            estimate+=length
    result.append(dict(kind=LABELS[kind],days=days,count=count,size=size,eligible=eligible,bytes=estimate,
        expired=expired,blocked=count,deleteAllowed=False,
        gate='仅预览：未核验归档和独立备份恢复，全部禁止删除',
        exclusions=[dict(reason=k,count=v) for k,v in sorted(reasons.items())]))
 return result
