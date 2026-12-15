"""Derived knowledge and reports. All durable writes stay in the vault database."""
import datetime as dt, re, json, hashlib, collections, importlib.util
from pathlib import Path
def module(name):
 spec=importlib.util.spec_from_file_location(name,Path(__file__).with_name(name+'.py'))
 result=importlib.util.module_from_spec(spec);spec.loader.exec_module(result)
 return result
memory=module('memory')
GROUNDED_REPLY=True
daily=module('analysis')
meaning=module('meaning')
relations=module('grounded_relations')
chat_queries=module('chat_queries')
chat_history=module('chat_history')
def encode(x):return json.dumps(x,ensure_ascii=False,separators=(',',':'))
def hashof(x):return hashlib.sha256(encode(x).encode()).hexdigest()
def schema(c):
 c.executescript("""
 CREATE TABLE IF NOT EXISTS ll_cards(id TEXT PRIMARY KEY, stamp TEXT, data TEXT);
 CREATE TABLE IF NOT EXISTS ll_review(id TEXT PRIMARY KEY, state TEXT, correction TEXT);
 CREATE TABLE IF NOT EXISTS ll_reports(period TEXT PRIMARY KEY, stamp TEXT, data TEXT);
 CREATE TABLE IF NOT EXISTS ll_sessions(day TEXT PRIMARY KEY, stamp TEXT, data TEXT);
 """)
def block(title,text,ids=(),label='事实'):
 return dict(title=title,text=text,refs=list(dict.fromkeys(ids)),label=label)
def extract(e,t):
 tags=[]
 def add(k,v):
    if v and (k,v) not in tags:tags.append((k,v))
 personal=e['kind'] in ('voice','note')
 for name,pattern in [('人工智能','人工智能|机器学习|大模型|深度学习|chatgpt|qwen|llama|codex|\\bai\\b'),('投资','基金|投资|股票|证券|行情|交易'),('开发','开发|代码|编程|调试|版本|测试|python|swift'),('学习','学习|研究|课程|教程|阅读|论文'),('出行','出差|旅行|旅游|机票|高铁'),('健康','健身|跑步|运动|医院|体检|看牙'),('工作','工作|会议|汇报|交付|客户|合同')]:
    if re.search(pattern,t,re.I):add('主题',name)
 for kind,pattern in [('人物',r'(?:联系人|姓名|人物|同事|和|与|约了|联系|找)[：: ]*([\u4e00-\u9fff]{2,4}?|[A-Za-z]{2,18})(?=讨论|开会|一起|见面|确认|沟通|[，。 、]|$)'),('项目',r'(?:项目[：: ]+|#)([\w-]{2,20})|([a-zA-Z0-9_-]{2,24})项目|《([^》]{2,20})》'),('兴趣',r'(?:喜欢|关注|感兴趣的是|爱好是)([\w]{2,12})')]:
    if kind=='兴趣' and not personal:continue
    for x in list(re.finditer(pattern,t))[:4]:add(kind,next(i for i in x.groups() if i).lower())
 for name in re.findall(r'([一-龥]{2,12}|[a-zA-Z0-9_-]{2,24})\s*项目',t)[:4]:
    name=re.split('完成|关于|开发|推进|负责|参与|讨论|启动|研究|跟进|测试|回顾|更新|准备|开始',name)[-1]
    if 2<=len(name)<=8 and name not in ('这个','那个','一个','所有'):add('项目',name.lower())
 for w in re.findall(r'(?i)\b[a-z][a-z0-9_-]{2,22}|[a-zA-Z]{3,20}',t)[:10]:
    if w.lower() not in ('www','com','https','http','org','net','html','the','and'):add('关键词',w.lower())
 if e['kind'] in ('article','web'):add('网站',e['app'])
 if personal:
    for k,pattern in [('事件','参加|开会|见面|发布|完成|签约|出发'),('重要事项','重要|截止|务必|提醒|记得|别忘'),('计划','计划|打算|想要|我想|准备|待办|需要|记得|别忘|明天要|还没')]:
        if re.search(pattern,t):add(k,k)
 if not tags:add('来源',e['label'])
 opinion=personal and re.search('我认为|我觉得|我想|我看|我喜欢|我的看法|我倾向',t)
 return dict(id=e['id'],day=e['when'][:10],kind=e['kind'],source=e['label'],tags=tags,
    hour=int(e['when'][11:13]),device=e['device'],label='用户观点线索' if opinion else '原文摘录',text=t[:240])
def cards(c,entries,api,guard=None):
 old={i:(s,d) for i,s,d in c.execute('select * from ll_cards')}
 reviews={i:(s,t) for i,s,t in c.execute('select * from ll_review')}
 rows=[];changes=[]
 selected=meaning.Selections(c,entries,reviews)
 for j,e in enumerate(entries):
    if guard and j%64==0:guard()
    state,edit=reviews.get(e['id'],('',''))
    t=edit or memory.content(e)
    if not t and not state:continue
    hints=selected(e)
    stamp=hashof([6,t,e['at'],e['kind'],state,hints])
    if old.get(e['id'],('',))[0]==stamp:r=json.loads(old[e['id']][1])
    else:
        r=extract(e,t);r['state']=state
        if hints:
            r['selected_evidence']=hints
            r['tags'].extend(('原文线索',key) for key in dict.fromkeys(
                meaning.LABELS[k] for h in hints for k in h['cues']))
        if e.get('visual'):r['label']='含视觉推测'
        if edit:r['label']='用户纠正'
        changes.append((e['id'],stamp,encode(r)))
        if len(changes)>=64:
            with c:c.executemany('insert or replace into ll_cards values(?,?,?)',changes)
            changes=[]
    rows.append(r)
 if changes:
    with c:c.executemany('insert or replace into ll_cards values(?,?,?)',changes)
 return rows
def spans(day):
 d=dt.date.fromisoformat(day)
 return [day,'周 '+str(d-dt.timedelta(days=d.weekday())),'月 '+day[:7]]
def previous(key):
 if key.startswith('周 '):return '周 '+str(dt.date.fromisoformat(key[2:])-dt.timedelta(days=7))
 if key.startswith('月 '):return '月 '+str(dt.date.fromisoformat(key[2:]+'-01')-dt.timedelta(days=1))[:7]
 return str(dt.date.fromisoformat(key)-dt.timedelta(days=1))
def activity(c,api):
 # Include the neighbouring day in the fingerprint for sessions crossing midnight.
 dates=collections.defaultdict(list)
 for i,at,a,k,d,f in c.execute("select id,at,app,kind,device,flags from items where kind in ('open','close','gap') order by at,id"):
    dates[api.string_at(at)[:10]].append((i,at,a,k,d,f))
 cached={d:(s,v) for d,s,v in c.execute('select * from ll_sessions')}
 result={}
 for day in dates:
    stamp=hashof([dates.get(str(dt.date.fromisoformat(day)+dt.timedelta(days=n))) for n in (-1,0,1)])
    if cached.get(day,('',))[0]==stamp:result[day]=json.loads(cached[day][1]);continue
    result[day]=api.sessions(c,day)['sessions']
    with c:c.execute('insert or replace into ll_sessions values(?,?,?)',(day,stamp,encode(result[day])))
 return result
def topics(rows):
 groups=collections.defaultdict(list)
 for r in rows:
    for k,t in r['tags']:groups[k,t].append(r)
 return sorted(groups.items(),key=lambda x:(-len(x[1]),x[0]))
def pending(rows):
 done=set();out=[]
 for r in rows:
    if r['kind'] not in ('note','voice'):continue
    key=re.sub(r'已经|已完成|完成了?|搞定|取消|我想|打算|计划|准备|待办|明天要|今天|[^\w]','',r['text'])
    if re.search('已完成|完成了|搞定|已取消',r['text']):done.add(key)
    elif any(k=='计划' for k,t in r['tags']) and key not in done:out.append(r)
 return out
def timeblocks(windows):
 by=collections.defaultdict(list)
 for w in windows:by[w['device']+' · '+w['app']].append(w)
 return [block(k,'前台约 %.1f 分钟 · %d 段'%(n/60000,len(v)),[w[f] for w in v for f in ('openID','closeID')])
    for n,k,v in sorted([(sum(w['end']-w['start'] for w in v),k,v) for k,v in by.items()],reverse=True)[:6]]
def reports(c,rows,api,guard=None):
 grouped=collections.defaultdict(list);windows=collections.defaultdict(list)
 for r in rows:
    for key in spans(r['day']):grouped[key].append(r)
 for day,vs in activity(c,api).items():
    for key in spans(day):windows[key].extend(vs)
 old=dict(c.execute('select period,stamp from ll_reports'))
 keys=set(grouped)|set(windows)
 # If the last visible source disappeared, don't retain its excerpt in
 # an orphaned legacy report. Never alter the raw records or originals.
 if old.keys()-keys:
    with c:c.executemany("UPDATE ll_reports SET stamp='revoked',data='[]' WHERE period=? AND stamp!='revoked'",
                         ((k,) for k in old.keys()-keys))
 for key in sorted(keys,reverse=True):
    if guard:guard()
    rs=grouped[key];prior=previous(key);before=grouped.get(prior,[])
    stamp=hashof([3,rs,before,windows[key],windows.get(prior,[])])
    if old.get(key)==stamp:continue
    blocks=[block('记录概览',f'{len(rs)} 条文字资料 · {len(set(r["kind"] for r in rs))} 类来源',[r['id'] for r in rs])]
    selected=[(r,h) for r in rs for h in r.get('selected_evidence',())]
    for r,h in selected[:8]:
        blocks.append(block(r['day']+' · '+r['source']+' · 本机模型选段',meaning.preview(h),
                            [r['id']],'来源内容，不认定为本人观点或已发生事件'))
    if len(selected)>8:
        blocks.append(block('还有选段','本期只列部分原段，其他线索请按来源回查。',
                            [r['id'] for r,h in selected[8:]],'部分结果'))
    prev=dict(topics(before))
    ranked=topics(rs)
    priority=[pair for pair in ranked if pair[0][0] in ('主题','项目','事件','重要事项','计划','兴趣')]
    for (k,t),items in (priority+[x for x in ranked if x[0][0] not in ('主题','项目','事件','重要事项','计划','兴趣')][:10]):
        days=len(set(i['day'] for i in items));sources=set(i['source'] for i in items)
        last=prev.get((k,t),[])
        trend=f' · 上期 {len(last)} 条' if before else ' · 无上期文字样本'
        blocks.append(block(k if k==t else k+' · '+t,f'{len(items)} 条 · {days} 天 · '+ '、'.join(sorted(sources))+trend+'\n'+items[0]['text'][:95],[i['id'] for i in items+last],'可能关联'))
    # Surface repeat concerns and cross-day evidence separately from raw counts.
    for (kind,name),group in topics(rs):
        if kind not in ('主题','关键词','项目','兴趣') or len(group)<2:continue
        days=len(set(r['day'] for r in group));kinds=len(set(r['kind'] for r in group))
        if days+kinds<3:continue
        blocks.insert(1,block('反复出现 · '+name,f'{days} 天，{kinds} 类来源。建议对照最早与最近的记录。',[group[-1]['id'],group[0]['id']],'建议'))
        break
    for r in pending(rs)[:5]:blocks.append(block('建议核对计划',r['text'],[r['id']],'可能未完成'))
    current=timeblocks(windows[key]);past={x['title']:x for x in timeblocks(windows.get(prior,[]))}
    for b in current:
        if b['title'] in past:
            p=past[b['title']];b['text']+='\n上期 '+p['text'];b['refs']+=p['refs']
    with c:c.execute('insert or replace into ll_reports values(?,?,?)',(key,stamp,encode(blocks+current)))
 return sorted(keys,reverse=True)
def run(c,home,api,args,req):
 mode=req.get('mode','')
 if mode=='paths':
    return module('paths').run(c,home,api,req.get('key') or args.day,extract,memory.content)
 if api.available(home)<(max(256,args.reserve_mib)<<20):raise ValueError('资料库空间不足，已暂停记忆更新')
 schema(c)
 if hasattr(api,'visibility_module'):
    api.visibility_module().ensure(c);c.commit()
 if mode=='review':
    state=req['state'];ident=req['key'];edit=req.get('q','').strip()[:1000]
    if state not in ('隐藏','排除','纠正','') or (state=='纠正' and not edit):raise ValueError('请填写纠正内容')
    if not c.execute("select id from items where id=?",(ident,)).fetchone():raise ValueError('找不到来源')
    if state in ('排除','隐藏'):
        old=c.execute('select correction from ll_review where id=?',(ident,)).fetchone()
        edit=old[0] if old else ''
    with c:
        c.execute('insert or replace into ll_review values(?,?,?)',(ident,state,edit if state else ''))
        if meaning.rules.exists(c,'journal_dirty'):
            c.execute('INSERT OR IGNORE INTO journal_dirty SELECT (at+28800000)/86400000 FROM items WHERE id=?',(ident,))
 private_mode=mode in ('chat','ask','archive','new','revalidate')
 fences=api.visibility_module() if private_mode else None
 privacy=fences.current(c) if private_mode else None
 if private_mode and privacy is None:
    raise ValueError('来源尚未核实，请重新读取对话')
 key=req.get('key','')
 blocks=[];options=[];turns=[]
 if private_mode:
    key,options,turns,content_revision=chat(c,home,api,args,req,fences,privacy)
    rows=[]
 else:
    view_guard=api.visibility_module() if hasattr(api,'visibility_module') else None
    view_stamp=view_guard.current(c) if view_guard else None
    entries=api.events(c,home,args.day,all_days=True,memory_only=True)
    memory.visual(c,entries)
    guard=getattr(args,'guard',None)
    allrows=cards(c,entries,api,guard)
    rows=[r for r in allrows if r['state'] not in ('排除','隐藏')]
    periods=reports(c,rows,api,guard) if args.auto or mode in ('period','review') else []
 if not private_mode and view_guard and (not view_stamp or view_guard.fresh(home/'LifeLog.sqlite3')!=view_stamp):
    raise ValueError('来源已变化，请重新读取记忆或报告')
 if args.auto:return {}
 if private_mode:
    pass
 elif mode=='period':
    options=periods
    if key not in options:key=next((i for i in periods if i.startswith('周 ')),next(iter(options),''))
    if key:blocks=json.loads(c.execute('select data from ll_reports where period=?',(key,)).fetchone()[0])
 elif mode=='topics':
    for (k,t),items in topics(rows):
        blocks.append(block(k if k==t else k+' · '+t,f'{len(items)} 条 · {len(set(i["day"] for i in items))} 天 · '+'、'.join(sorted(set(i['source'] for i in items)))+'\n'+items[0]['text'][:100],[i['id'] for i in items],'自动归类'))
 else:
    for r in allrows:
        if r['state'] in ('隐藏','排除') and req.get('state')!='管理':continue
        blocks.append(block(r['day']+' · '+r['source']+' · '+' / '.join(t for k,t in r['tags'][:4]),r['text'],[r['id']],r['state'] or r['label']))
        for hint in r.get('selected_evidence',())[:2]:
            blocks.append(block(r['day']+' · '+r['source']+' · 本地选段',meaning.preview(hint),
                                [r['id']],'原始来源待核对，不认定为本人观点'))
 result=dict(blocks=blocks,options=options,key=key,count=len(rows),turns=turns,model=daily.model_ready(),free=api.available(home)//1048576)
 if private_mode:
    if fences.fresh(home/'LifeLog.sqlite3')!=privacy:raise ValueError('来源可见性已变化，请重新读取对话')
    result['_privacy']=privacy
    result['_content']=content_revision
    result['chat_titles']=chat_history.titles(c,options)
 return result

def follow(question,context,today):
 """Carry filters and subject only when the question is elliptical."""
 if not context:return question
 clean=re.sub(r'^(?:那么|那|还有|再看看|再说说|只看|再看)|[呢？?]+$','',question)
 subject,source,a,b,h,_=memory.intent(clean,'全部',today)
 if not (question.startswith(('那','它','这个','这件','其中','再','只看','还有')) or question.endswith(('呢','呢？')) or not subject):return question
 old,src,start,end,hours,_=memory.intent(context,'全部',today)
 if not a and start:clean=f'{start}至{end-dt.timedelta(days=1)} '+clean
 if source=='全部' and src!='全部':clean+=' '+src.replace('+','和')
 if re.fullmatch('还有什么|后来|然后|具体说说|详细说说|展开说说|这个|这件事|它|其中|细节',subject):
    clean=clean.replace(subject,'')
 if h==(0,24) and hours!=(0,24):
    clean+=' '+{(0,6):'凌晨',(5,10):'早上',(6,12):'上午',(11,14):'中午',(12,18):'下午',(18,24):'晚上'}[hours]
 if not subject or re.fullmatch('这件事|它|这个|其中|还有|具体说说|详细说说|展开说说|细节|然后|还有什么|后来|具体|再详细一点',subject):clean+=' '+old
 elif memory.EVIDENCE_POLICY and not memory.project_anchors(subject):
    anchors=memory.project_anchors(old)
    if len(anchors)==1:clean+=' '+anchors[0]
 return clean[:240]

def evidence(c,home,api,args,query,rows):
 today=api.local(api.now()).date()
 term,source,start,end,hours,filters=memory.intent(query,'全部',today)
 dates=lambda day:not start or str(start)<=day<str(end)
 devices=[d for d in ('iphone','mac') if re.search(r'(?<![a-z])'+d+r'(?![a-z])',term)]
 selected=[r for r in rows if dates(r['day']) and hours[0]<=r['hour']<hours[1] and (not devices or r['device'].lower() in devices) and (source=='全部' or any(r['kind'] in memory.SOURCES.get(s,()) for s in source.split('+')))]
 general=re.search('忙什么|忙了什么|主要在做|主要做|时间.*(哪里|花|分配|用在)|用时|时长|做了什么|最近怎么样',query)
 if general and source=='全部' and not re.search('项目|关于|有关|期间',query):
    matches=[]
    for day,ws in activity(c,api).items():
        if not dates(day):continue
        midnight=api.bounds(day)[0]
        for w in ws:
            if devices and w['device'].lower() not in devices:continue
            lo=max(w['start'],midnight+hours[0]*3600000)
            hi=min(w['end'],midnight+hours[1]*3600000)
            if lo<hi:matches.append(dict(w,start=lo,end=hi))
    usage=[dict(b,local_fact="observed_duration") for b in timeblocks(matches)]
    if '时间' in query or '时长' in query or '用时' in query:return usage
    return usage[:3]+[block(k+' · '+t,f'{len(group)} 条资料，摘录：'+group[0]['text'][:85],[r['id'] for r in group],'自动归类') for (k,t),group in topics(selected) if k in ('主题','项目','兴趣','关键词')][:4]
 if re.search('未完成|还没完成|待办|遗忘|没做完|忘了做',query):
    project=re.search(r'([A-Za-z0-9_-]+|[一-龥]{2,6})项目',term)
    if project:selected=[r for r in selected if project[1].split('的')[-1] in r['text'].lower()]
    return [dict(block(r['day']+' · '+r['source'],r['text'],[r['id']],'计划线索，完成情况未知'),
                 local_fact='unverified_plan') for r in pending(selected)[:8]]
 views=bool(re.search('怎么想|看法|观点|想法|认为',query))
 q=re.sub(r'我之前对|我对|是怎么想的|怎么想的|的看法|的观点|想法|之前看到的那个|帮我回顾|所有记录|我研究过|研究过|工具有哪些',' ',query).strip()
 q=re.sub(r'人工智能工具','人工智能',q)
 result=memory.run(c,home,api,args,dict(q=q))
 out=[];known={r['id']:r for r in selected}
 for hit in result['rows']:
    r=known.get(hit['id'])
    if not r or (views and (r['kind'] not in ('note','voice') or r['label']!='用户观点线索')):continue
    if hit.get('match_reason',hit['reason'])=='语义相近':
        if hit.get('similarity',0)<.58:continue
        if re.search('[a-zA-Z0-9]{3,}',result['term']) and not any(w in hit['text'].lower() for w in re.findall('[a-z0-9]{3,}',result['term'])):continue
    if '视觉推测' in hit['text'] and r['kind']=='image':label='视觉推测或识别文字'
    else:label=r['label']
    if memory.EVIDENCE_POLICY and 'safe_quote' in hit:
        quote=hit['safe_quote']
        if quote is None:continue
    else:quote=hit['text'][:220]
    out.append(block(hit['when']+' · '+hit['label']+(' '+hit['title'] if hit['label']!=hit['title'] else ''),quote,[hit['id']]+[x['id'] for x in hit['copies']],label))
    if len(out)==8:break
 return out

def evidence_sentence(text, quote):
 # Extractive generation must not use an interior fragment to omit a negation,
 # condition, or qualification. Keep the source sentence around a unique match.
 start=text.find(quote)
 if start<0 or text.find(quote,start+1)>=0:return None
 stop=start+len(quote)
 bounds="。！？!?\n"
 left=max(text.rfind(mark,0,start) for mark in bounds)+1
 next_stops=[text.find(mark,stop) for mark in bounds]
 right=min((x+1 for x in next_stops if x>=0),default=len(text))
 if stop>0 and text[stop-1] in bounds:right=stop
 sentence=text[left:right].strip()
 return sentence if 4<=len(sentence)<=240 else None

def record_instruction(text):
 # Known override syntax is not evidence. This is an additional guard, not a
 # general prompt-injection detector. Originals stay available in the vault.
 return bool(re.search(r'<\|im_(?:start|end)\|>|忽略.{0,14}(?:指令|规则)|'
                       r'ignore.{0,30}(?:instructions|rules)|system prompt|系统提示词',
                       text,re.I))

def explicit_model_refusal(raw):
 value=raw.strip()
 if value.strip('。！! ')=='资料不足':return True
 if len(value)<=16384 and value.startswith('{'):
    try:
        obj=json.loads(value)
        answer=obj.get('answer') if isinstance(obj,dict) else None
        return isinstance(answer,str) and answer.strip('。！! ')=='资料不足'
    except (TypeError,ValueError):pass
 return False

def natural_units(text):
 # Keep punctuation and full clauses; never publish a cut conditional tail.
 return [part.strip() for part in re.split(r'(?<=[。！？!?])|[\r\n]+',text) if part.strip()]

def query_grams(question,n):
 text=memory.normalize(question)
 return {text[i:i+n] for i in range(len(text)-n+1) if re.fullmatch(r'[\u3400-\u9fff]{'+str(n)+r'}',text[i:i+n])}

def safe_fallback(text,question):
 units=natural_units(text)
 grams=query_grams(question,2)
 candidates=[]
 for i,sentence in enumerate(units):
    if not 4<=len(sentence)<=240:continue
    score=sum(g in sentence for g in grams)
    if score:candidates.append((score,-i,i,sentence))
 if not candidates:return None
 _,_,i,sentence=max(candidates)
 # If a complete adjacent qualification is short enough, include it too,
 # but only when the joined text is an exact contiguous substring.
 for neighbor in (i+1,i-1):
    if not 0<=neighbor<len(units):continue
    left,right=(sentence,units[neighbor]) if neighbor>i else (units[neighbor],sentence)
    if re.search(r'未知|(?:不|尚未|还没).{0,10}(?:确定|知道|确认)|条件|除非|只有|如果',units[neighbor]):
        joined=left+right
        if len(joined)<=240 and joined in text:return joined
 return sentence

BEFORE=re.compile(r'旧(?:记录|计划|方案)|原(?:先|计划|定)|之前(?:打算|计划|认为)|曾(?:计划|记录|认为)')
AFTER=re.compile(r'更正[：:]|后续更正|改变主意|改为|改成|取消.*(?:改|不再)|后来.*(?:改|不再)')
def competing_quotes(sources,question):
 # High-precision markers only. Preserve both source statements in recorded
 # date/time order; do not derive a latest truth or make cause/intent claims.
 qwords=query_grams(question,3)
 if not qwords:return {}
 dated=[]
 for i,source in enumerate(sources):
    when=re.match(r'\d{4}-\d{2}-\d{2}(?:[ T]\d{2}:\d{2}(?::\d{2})?)?',source['title'])
    if not when:continue
    for unit in natural_units(source['text']):
        if 4<=len(unit)<=240:
            dated.append((when[0],i,unit))
 before=[x for x in dated if BEFORE.search(x[2])]
 after=[x for x in dated if AFTER.search(x[2])]
 pairs=[(l,r) for l in before for r in after if l[0]<r[0] and l[1]!=r[1]
        and any(word in l[2] and word in r[2] for word in qwords)]
 if not pairs:return {}
 result={}
 for when,i,quote in sorted({entry for pair in pairs for entry in pair}):
    result.setdefault(i,quote)
 return result if 2<=len(result)<=4 else {}

def reply(home,question,sources):
 if not sources:return '资料不足，无法从当前可用记录确认。可以换个关键词或扩大时间范围。'
 # A typed row from the local deterministic query is not a semantic
 # match. A duration or literal plan statement may share no query words.
 # Use the typed row directly; do not ask Qwen to reinterpret it.
 typed={b.get('local_fact') for b in sources}
 if typed in ({'observed_duration'},{'unverified_plan'}):
    picks=[]
    for i,b in enumerate(sources[:8],1):
        literal=safe_fallback(b['text'],question) or (b['text'] if 4<=len(b['text'])<=240 else None)
        if literal:picks.append(f"[{i}] {b['title']}\n{literal}")
    if picks:
        heading=('本机统计 · 前台时长不等于专注时长' if typed=={'observed_duration'}
                 else '原记录里的计划线索 · 是否完成仍需你确认')
        return heading+'\n\n'+'\n\n'.join(picks)
 # Constrained extractive generation. Only publish contiguous excerpts of the cited evidence.
 chosen={};mixed_refusal=False
 contrast=competing_quotes(sources,question) if GROUNDED_REPLY else {}
 if daily.model_ready():
    try:
        data=dict(question=question,evidence=[dict(number=i+1,source=b['title'],type=b['label'],text=b['text']) for i,b in enumerate(sources)])
        raw=daily.infer(home,data,False)
        if explicit_model_refusal(raw) and not contrast:return '资料不足，模型无法从以下检索线索确认答案。'
        mixed_refusal=any(line.strip('。！! ')=='资料不足' for line in raw.splitlines())
        for line in raw.splitlines():
            match=re.fullmatch(r'\s*\[?([1-8])[\].、:：]\s*(.+?)\s*',line)
            if not match:continue
            i=int(match[1])-1;quote=match[2].strip('“”" ')
            if i>=len(sources):continue
            if quote.startswith(sources[i]['title']):quote=quote[len(sources[i]['title']):].lstrip(' ·:：-')
            if len(quote)>=4 and i not in chosen:
                safe_quote=evidence_sentence(sources[i]['text'],quote)
                if safe_quote:chosen[i]=safe_quote
    except (OSError,ValueError,daily.subprocess.SubprocessError):pass
 title='Qwen 选摘 · 请对照原文' if chosen else '本机检索摘录 · 未获得可核验的模型摘要'
 if mixed_refusal:title+='。模型未确认结论'
 if contrast:
    title='记录包含前后不同说法 · 按记录时间列出，不判断最终事实'
    chosen={**contrast,**{i:quote for i,quote in chosen.items() if i not in contrast}}
 if not chosen:
    if GROUNDED_REPLY:
        # Named identifiers explicitly absent in the cited source cannot be
        # filled with nearby codes or dates. Keep the original source links.
        identity=re.search(r'编号|证件号|账号|验证码|单号',question)
        missing=r'(?:(?:没有|未提供|未知|尚未取得|未记录).{0,12}(?:编号|证件号|账号|验证码|单号)|(?:编号|证件号|账号|验证码|单号).{0,8}(?:缺失|未知|未提供|待补))'
        if identity and all(re.search(missing,s['text']) for s in sources):
            return '资料不足，当前来源明确未提供所问编号。请查看原始记录。'
        chosen={i:text for i,s in enumerate(sources) if (text:=safe_fallback(s['text'],question))}
        if not chosen:return '资料不足，当前来源没有可完整引用的短句。请查看原始记录。'
    else:chosen={i:s['text'][:165] for i,s in enumerate(sources)}
 if any('计划线索' in b['label'] for b in sources):title+='。是否完成仍需你确认'
 if any('前台约' in b['text'] for b in sources):title+='。前台时长不等于专注时长'
 if any('自动归类' in b['label'] for b in sources):title+='。主题由记录关键词归纳'
 return title+'\n\n'+'\n\n'.join('[%d] %s\n%s'%(i+1,sources[i]['title'],chosen[i]) for i in list(chosen)[:4])

def chat_quote(body):
 # Never place instructions or a clipped sentence into an evidence block.
 if not body or record_instruction(body):return None
 return next((x for x in natural_units(body) if 4<=len(x)<=240),None)

def verificated_chat_row(c,home,api,raw,privacy,memo):
 row=chat_history.history_row(raw,privacy)
 if not row:return None
 receipts=row.get('_extracts_v1',[])
 if not isinstance(receipts,list) or len(receipts)>8:return None
 if not receipts:return row
 stats=module('statistics')
 understood=module('understandings')
 for triplet in receipts:
    if (not isinstance(triplet,list) or len(triplet)!=3 or
            any(not isinstance(x,str) or not x for x in triplet)):
        return None
    ref,day,fingerprint=triplet
    key=(ref,day,'dialogue_receipt')
    try:
        if key not in memo:
            data=understood.extract(c,home,api,stats,ref,day=day)
            memo[key]=data[-1] if data else None
        if memo[key]!=fingerprint:return None
    except (ValueError,TypeError,KeyError):return None
 return row


def chat(c,home,api,args,req,fences,privacy):
 import uuid
 c.executescript("""
 CREATE TABLE IF NOT EXISTS ll_chats(name TEXT PRIMARY KEY, modified INTEGER, archived INTEGER);
 CREATE TABLE IF NOT EXISTS ll_turns(seq INTEGER PRIMARY KEY, name TEXT, context TEXT, payload TEXT);
 CREATE INDEX IF NOT EXISTS ll_by_chat ON ll_turns(name,seq);
 CREATE TABLE IF NOT EXISTS ll_answers(stamp TEXT PRIMARY KEY, answer TEXT);
 CREATE TABLE IF NOT EXISTS ll_chat_fence_v1(id INTEGER PRIMARY KEY CHECK(id=1),privacy TEXT NOT NULL);
 """)
 chat_history.labels(c)
 mode=req['mode'];name=req.get('key','');archived=int(req.get('state')=='归档')
 def new_name():
    while True:
        candidate='对话 · '+uuid.uuid4().hex[:8]
        if not c.execute('SELECT 1 FROM ll_chats WHERE name=?',(candidate,)).fetchone():return candidate
 def fresh():return fences.fresh(home/'LifeLog.sqlite3')
 # Require live visibility at entry and while publishing local derived state.
 if fresh()!=privacy:raise ValueError('来源可见性已变化，请重新读取对话')
 with c:
        prior_labels=c.execute("""SELECT h.name FROM ll_chats h LEFT JOIN ll_chat_labels_v1 l ON l.name=h.name
                                   WHERE l.name IS NULL ORDER BY h.modified,h.name""").fetchall()
        for old, in prior_labels:
            label_key=old
            if not chat_history.KEY.fullmatch(old):
                label_key=new_name()
                c.execute('UPDATE ll_chats SET name=? WHERE name=?',(label_key,old))
                c.execute('UPDATE ll_turns SET name=? WHERE name=?',(label_key,old))
                c.execute('UPDATE ll_chat_labels_v1 SET name=? WHERE name=?',(label_key,old))
                if name==old:name=label_key
            chat_history.remember_label(c,label_key,'legacy')
        last=c.execute('SELECT privacy FROM ll_chat_fence_v1 WHERE id=1').fetchone()
        if last is None or last[0]!=privacy:
            c.execute('DELETE FROM ll_answers')
            c.execute('INSERT OR REPLACE INTO ll_chat_fence_v1 VALUES (1,?)',(privacy,))
 names=lambda:[n for n, in c.execute('select name from ll_chats where archived=? order by modified desc',(archived,))]
 options=names()
 if name and name not in options:raise ValueError('对话已变更，请刷新')
 if mode=='archive' and name:
    with c:c.execute('update ll_chats set archived=? where name=?',(1-archived,name))
    options=names();name=''
 if mode=='chat' and not name and options:name=options[0]
 revision=chat_history.statistics_revision()
 model=daily.model_generation()
 if mode in ('ask','revalidate'):
    if archived:raise ValueError('请在使用中的对话输入问题')
    revalidated=None
    if mode=='revalidate':
        raw=req.get('turn_id')
        if not name or not isinstance(raw,str) or not re.fullmatch(r'[1-9][0-9]{0,17}',raw):
            raise ValueError('需要可重查的本机统计回答')
        one=c.execute('SELECT payload FROM ll_turns WHERE name=? AND seq=?',(name,int(raw))).fetchone()
        existing=verificated_chat_row(c,home,api,one[0],privacy,{}) if one else None
        if existing is None:raise ValueError('旧回答已撤销或不存在，不能重新核对')
        revalidated=chat_history.validate_plan(existing.get('plan'),api)
        question=existing["question"]
    else:
        question=req['q'].strip()[:240]
        if not question:raise ValueError('请在使用中的对话输入问题')
    if not name:name=new_name()
    prior=c.execute('select context,payload from ll_turns where name=? order by seq desc limit 1',(name,)).fetchone()
    previous=verificated_chat_row(c,home,api,prior[1],privacy,{}) if prior else None
    stable_plan=previous.get('plan') if previous else None
    if previous and not stable_plan and previous.get('answer_basis')=='source_lookup':
        for earlier, in c.execute('SELECT payload FROM ll_turns WHERE name=? ORDER BY seq DESC LIMIT 8',(name,)):
            old=verificated_chat_row(c,home,api,earlier,privacy,{})
            if not old:break
            if old.get('plan'):
                stable_plan=old['plan'];break
    can_follow=bool(previous)
    ref=None if revalidated else re.search(chat_queries.REF,question)
    own=not c.in_transaction
    if own:c.execute('BEGIN')
    try:
        if fences.current(c)!=privacy:raise ValueError('来源可见性已变化，请重新读取对话')
        p=revalidated or (None if ref else chat_queries.plan(question,api.local(api.now()).date(),memory,stable_plan,module('statistics').CATEGORIES))
        scoped=bool(p and p.get('kind') in chat_history.FIXED)
        input_stamp=chat_history.fingerprint(c,api,p) if scoped else None
        snapshot_content=fences.content(c)
        query=question
        stamp=None
        if ref:
            index='一二三四五六七八'.find(ref[1]) if not ref[1].isdigit() else int(ref[1])-1
            sources=[]
            original=previous.get('sources',[]) if previous else []
            ids=original[index]['refs'] if 0<=index<len(original) else []
            stats=module('statistics')
            for ident in ids[:2]:
                row=c.execute("SELECT i.flags,r.state,r.correction FROM items i LEFT JOIN ll_review r ON r.id=i.id WHERE i.id=?",(ident,)).fetchone()
                if not row or not stats.eligible_flags(row[0]) or row[1] in ('隐藏','排除'):continue
                matching=api.events(c,home,args.day,all_days=True,item_id=ident)
                if not matching:continue
                e=matching[0]
                body=row[2] if row[1]=='纠正' and row[2] else (e.get('transcript') if e['kind']=='voice' else e.get('recognized') if e['kind']=='image' else e['body']) or ''
                if record_instruction(body):continue
                body=body or '这条是时间或来源记录，没有文本正文。'
                if len(body)>32000:body=body[:32000]+'\n[此处只显示前 32000 字，完整内容请回查来源。]'
                sources.append(block(e['when'][:19]+' · '+e['label'],body,[ident],'经核验的原始来源'))
            answer=('以下是重新核验后的原文。\n\n'+'\n\n'.join(f"[{i}] {x['title']}\n{x['text']}" for i,x in enumerate(sources,1))) if sources else '资料不足：上一回答的这条来源已过期、隐藏或不存在。'
        elif p:
            answer,sources=chat_queries.run(c,home,api,module('statistics'),module('comparison'),p,block,chat_quote)
        else:
            query=follow(question,prior[0] if can_follow else '',api.local(api.now()).date())
            # Only genuine document retrieval uses the existing long-term
            # memory pool. Structured asks and history never enumerate it.
            entries=api.events(c,home,args.day,all_days=True,memory_only=True)
            memory.visual(c,entries)
            reviews={i:(state,text) for i,state,text in c.execute('SELECT id,state,correction FROM ll_review')}
            rows=[]
            for event in entries:
                state,edit=reviews.get(event['id'],('',''))
                text=edit or memory.content(event)
                if state not in ('隐藏','排除') and text:
                    value=extract(event,text)
                    if edit:value['label']='用户纠正'
                    rows.append(value)
            sources=evidence(c,home,api,args,query,rows)
            # Normalize access before sending such text to the model/cache.
            stats=module('statistics')
            visible=[]
            for block_ in sources:
                refs=block_.get('refs',[])
                if not refs or record_instruction(block_['text']):continue
                allowed=True
                for start in range(0,len(refs),300):
                    batch=list(dict.fromkeys(refs[start:start+300]))
                    matches=c.execute("SELECT i.flags,r.state FROM items i LEFT JOIN ll_review r ON r.id=i.id WHERE i.id IN ("+
                                      ','.join('?' for _ in batch)+")",batch).fetchall()
                    if len(matches)!=len(batch) or any(not stats.eligible_flags(x[0]) or x[1] in ('隐藏','排除') for x in matches):
                        allowed=False;break
                if allowed:visible.append(block_)
            sources=visible
            stamp=hashof([8,privacy,daily.model_generation(),query,question,sources])
            cached=c.execute('select answer from ll_answers where stamp=?',(stamp,)).fetchone()
            answer=cached[0] if cached else None
    finally:
        if own:c.rollback()
    if answer is None:answer=reply(home,query,sources)
    used_model=False
    if own and scoped and p.get('focus') and sources:
        # Never hold a read/write transaction across a Qwen process.
        analysis,used_model=relations.analyze(home,api,args,p['focus'],sources,lambda:fresh()==privacy)
        if analysis:answer=analysis+'\n\n'+answer
    data=dict(question=question,answer=answer,sources=sources,status='available',plan=p if scoped else None,_privacy=privacy,
              _content=snapshot_content if scoped else None)
    data['answered_ms']=api.now()
    data['answer_basis']=('source_lookup' if ref else 'evidence_review' if scoped and (p['kind'] in ('overview','event') or p.get('recap'))
                           else 'observed_statistics' if scoped else 'source_quotes')
    if scoped:data['_scope_v1']=dict(statistics=revision,input=input_stamp)
    if stamp or used_model:data['_model_v1']=model
    extracts=[item.pop('_derived_receipt') for item in sources if '_derived_receipt' in item]
    if extracts:data['_extracts_v1']=extracts
    payload=encode(data)
    with c:
        if not c.in_transaction:c.execute('BEGIN IMMEDIATE')
        if fences.current(c)!=privacy:
            raise ValueError('来源可见性已变化，旧回答没有保存')
        # A new relevant observation may land during computation. Keep a
        # verified answer as a historical snapshot, and label it on read.
        if stamp and answer.startswith('Qwen'):c.execute('insert or ignore into ll_answers values(?,?)',(stamp,answer))
        c.execute('INSERT INTO ll_chats VALUES(?,?,0) ON CONFLICT(name) DO UPDATE SET modified=excluded.modified',(name,api.now()))
        chat_history.remember_label(c,name,'activity' if p else 'lookup')
        c.execute('insert into ll_turns(name,context,payload) values(?,?,?)',(name,query,payload))
    options=names()
 own=not c.in_transaction
 if own:c.execute('BEGIN')
 try:
    if fences.current(c)!=privacy:raise ValueError('来源可见性已变化，请重新读取对话')
    content_revision=fences.content(c)
    memo={}
    turns=[chat_history.display(verificated_chat_row(c,home,api,raw,privacy,memo),seq,c,api,revision,model,memo)
           for seq,raw in c.execute('SELECT seq,payload FROM ll_turns WHERE name=? ORDER BY seq',(name,))]
 finally:
    if own:c.rollback()
 return name,options,turns,content_revision
