"""Local evidence-linked L0–L4 projections. Deterministic, no model or network."""
import datetime as dt
import hashlib
import json
import re
import unicodedata
from urllib.parse import urlsplit

POLICY='lifelog.understandings.v1'
MAX_EXTRACT=262_144
MODES=('understand_source','knowledge_refresh','knowledge_timeline','knowledge_alias','knowledge_episode')
KINDS={'open':'app_edge','close':'app_edge','gap':'gap','web':'website_sample','article':'source_article',
       'image':'image_object','voice':'audio_object','note':'saved_note','share':'shared_source','notify':'notification'}
NAMES={'话题':'topic','主题':'topic','项目':'project','书籍':'book','网站':'domain'}
CUES={
    'opinion': r'认为|相信|不认同|不赞成|我看来',
    'plan': r'计划|打算|准备|决定|不打算|暂不',
    'question': r'是否|为什么|怎么|？|\?',
    'emotion_self_report': r'感到|感觉|有点难过|焦虑|害怕',
    'event': r'发生|结束|开始|完成|收到|在.+遇到',
    'reason': r'因为|由于|理由|所以',
    'condition': r'如果|只有|除非|前提|否则|一旦',
    'negation': r'不是|没有|并非|不再|从未|并不|不认同|不打算',
    'exception': r'但|除了|除非|例外|不过|仅限',
    'uncertain': r'不确定|可能|也许|无法判断',
    'change_cue': r'以前|之前|现在|后来|改为|改变',
}
ATTR_CAVEAT=re.compile(r'["“”「」『』]|原话|引用|转述|他说|她说|原文|文章认为|作者认为|同事说')
FIRST_PERSON=re.compile(r'(?:^|[。！？；;：:\s])我(?:曾|本来|以前|现在|并|不|认为|相信|感觉|感到|觉得|决定|计划|打算|准备|有点|仍|还)')
TOPIC_LINE=re.compile(r'(?m)^[ \t]*(主题|话题|项目|书籍|网站)[：:][ \t]*([^\r\n]{1,80})$')
URL_LINE=re.compile(r'(?m)^https?://[^\s<>]{1,2048}$',re.IGNORECASE)
HEX=re.compile(r'[0-9a-f]{64}\Z')


def enc(x):
    return json.dumps(x,ensure_ascii=False,sort_keys=True,separators=(',',':'),allow_nan=False)


def sha(x):
    return hashlib.sha256(enc(x).encode()).hexdigest()


def require(value,error='资料理解请求无效'):
    if not value:raise ValueError(error)


def exists(c,name):
    return c.execute("SELECT 1 FROM sqlite_schema WHERE type='table' AND name=?",(name,)).fetchone() is not None


def visible(c,stats,ref):
    req=c.execute("SELECT kind,flags FROM items WHERE id=?",(ref,)).fetchone()
    if not req or not stats.eligible_flags(req[1]):return False
    r=c.execute("SELECT state,correction FROM ll_review WHERE id=?",(ref,)).fetchone() if exists(c,'ll_review') else None
    return False if r and r[0] in ('隐藏','排除') else tuple(r) if r else (None,None)


def extract(c,home,api,stats,ref):
    review=visible(c,stats,ref)
    if review is False:return None
    rows=api.events(c,home,'1970-01-02',all_days=True,item_id=ref)
    if not rows:return None
    e=rows[0];kind=e['kind']
    corrected=review[0]=='纠正' and bool(review[1])
    if corrected:text,method=review[1],'reviewer_correction'
    elif kind=='image':text,method=e['recognized'] or '',e['method'] or None
    elif kind=='voice':text,method=e['transcript'] or '',e['transcript_method'] or None
    elif kind in ('open','close','gap'):text,method='',None
    else:text,method=e['body'],'capture_text'
    channel=('correction' if corrected else 'ocr' if kind=='image' else 'asr' if kind=='voice'
             else 'metadata' if kind in ('web','open','close','gap') else 'captured_text')
    root=dict(level='L0',ref=ref,kind=KINDS.get(kind,'other_capture'),record_kind=kind,device=e['device'],
              app=e['app'],observed_ms=e['at'],time_origin=e['origin'],time_precision=e['precision'],
              object_sha256=e['digest'],object_extension=e['ext'],object_integrity='not_checked' if e['digest'] else 'not_applicable')
    return root,text,method,channel,sha([POLICY,root,text,method,channel,e['flags'],review])


def named(kind,text):
    normalized=unicodedata.normalize('NFKC',text).strip().casefold()
    require(kind in NAMES.values() and 1<=len(normalized)<=80 and not re.search(r'[\x00-\x1f\x7f]',normalized))
    if kind=='domain':
        require(re.fullmatch(r'[a-z0-9.-]+',normalized) and '.' in normalized and '..' not in normalized)
    require(any(ch.isalnum() for ch in normalized))
    return dict(key=sha([kind,normalized]),kind=kind,label=text.strip(),normalized=normalized)


def canonical_page(text,app):
    # An exact captured URL is valid site identity only when its host agrees
    # with acquisition metadata. Do not strip query parameters or merge
    # unrelated pages solely because they are on the same domain.
    matches=URL_LINE.findall(text)
    if len(matches)!=1:return None
    try:
        u=urlsplit(matches[0])
        if u.username or u.password or not u.hostname or u.hostname.lower()!=app.strip().lower():return None
    except ValueError:return None
    return matches[0]


def topics(root,text,channel):
    out=[]
    if channel in ('captured_text','correction') and root['record_kind'] in ('note','article'):
        for m in list(TOPIC_LINE.finditer(text[:MAX_EXTRACT]))[:16]:
            # Do not accept a topic cut at the scan boundary.
            if m.end()==MAX_EXTRACT and len(text)>MAX_EXTRACT:continue
            try:t=named(NAMES[m[1]],m[2])
            except ValueError:continue
            out.append(dict(t,basis='explicit_text_heading',span=list(m.span(2))))
    if root['record_kind'] in ('article','web') and channel!='correction':
        try:out.append(dict(named('domain',root['app']),basis='capture_domain',span=None))
        except ValueError:pass
    return list({t['key']:t for t in reversed(out)}.values())[::-1]


def content_identity(root,text,channel):
    if channel=='correction':return None
    if root['record_kind'] in ('image','voice') and root['object_sha256']:
        return dict(key=sha([root['record_kind'],root['object_sha256']]),basis='exact_object_sha256')
    if root['record_kind']=='article' and len(text)>=64 and canonical_page(text,root['app']):
        return dict(key=sha(['article',text]),basis='exact_complete_article')
    return None


def interpretation(root,text,method,channel,fingerprint):
    ty=root['record_kind']
    analysis=[];limited=len(text)>MAX_EXTRACT
    # A whole paragraph (not a snippet) is the unit of evidence; later
    # paragraphs remain readable at L1 when heuristic indexing is bounded.
    scope=text[:MAX_EXTRACT]
    clipped_early=limited
    for m in re.finditer(r'[^\r\n]+',scope):
        if m.end()==len(scope) and clipped_early:break
        clause=m[0]
        if not clause.strip():continue
        if len(clause)>4096:limited=True;continue
        if len(analysis)>=64:limited=True;break
        tags=[tag for tag,pattern in CUES.items() if re.search(pattern,clause)]
        if not tags:continue
        if ty=='article' and channel!='correction':author='source_document_not_user'
        elif channel=='ocr':author='visible_text_author_unknown'
        elif channel=='asr':author='speaker_unknown'
        elif ATTR_CAVEAT.search(clause):author='quoted_or_mixed_author_unknown'
        elif channel=='correction':author='reviewer_text_not_verified_claim'
        elif ty=='note' and FIRST_PERSON.search(clause):author='first_person_in_saved_note_unverified'
        else:author='unknown'
        analysis.append(dict(ref=root['ref'],span=list(m.span()),attribution=author,cues=tags))
    return dict(level='L2',parent_level='L1',source_refs=[root['ref']],input_sha256=fingerprint,
                model_version=None,policy_version=POLICY,generation_status='metadata_only' if not text else 'indexed_partial' if limited else 'indexed',
                evidence=analysis,topics=topics(root,text,channel),content_identity=content_identity(root,text,channel),
                uncertainty=['author_not_authenticated','semantic_cues_not_facts','no_inferred_purpose_or_attention'],
                ai_inference='not_run',summary={'status':'not_generated'},generated_ms=None,previous_revision=None)


def source(c,home,api,stats,q):
    require(set(q)<=set(('mode','ref','offset','limit')))
    ref=q.get('ref');off=q.get('offset',0);n=q.get('limit',4000)
    require(isinstance(ref,str) and 1<=len(ref)<=100 and type(off) is int and 0<=off<=10_000_000
            and type(n) is int and 1<=n<=16_384)
    data=extract(c,home,api,stats,ref)
    require(data,'该来源未公开给本机资料理解')
    root,text,method,channel,fp=data
    end=min(off+n,len(text))
    l1=dict(level='L1',parent_level='L0',source_refs=[ref],channel=channel,method=method,
            status='available' if text else 'not_available',full_length=len(text),complete_sha256=hashlib.sha256(text.encode()).hexdigest(),
            offset=off,text=text[off:end],next_offset=end if end<len(text) else None,span_units='unicode_code_points')
    understanding=interpretation(*data)
    if exists(c,'ll_understanding_heads_v1'):
        saved=c.execute("""SELECT r.projection FROM ll_understanding_heads_v1 h JOIN ll_understanding_revisions_v1 r
            USING(ref,revision) WHERE h.ref=? AND r.input_sha256=?""",(ref,fp)).fetchone()
        if saved:
            metadata=json.loads(saved[0])
            understanding.update({k:metadata[k] for k in ('generated_ms','revision','previous_revision')})
    return dict(raw=root,extraction=l1,understanding=understanding)


def schema(c):
    c.execute("""CREATE TABLE IF NOT EXISTS ll_understanding_revisions_v1(
       ref TEXT NOT NULL,revision INTEGER NOT NULL,input_sha256 TEXT NOT NULL,observed_ms INTEGER NOT NULL,
       generated_ms INTEGER NOT NULL,projection TEXT NOT NULL, PRIMARY KEY(ref,revision))""")
    c.execute("""CREATE TABLE IF NOT EXISTS ll_understanding_heads_v1(
       ref TEXT PRIMARY KEY,revision INTEGER NOT NULL,observed_ms INTEGER NOT NULL)""")
    c.execute("CREATE INDEX IF NOT EXISTS ll_understanding_order_v1 ON ll_understanding_heads_v1(observed_ms DESC,ref)")
    c.execute("CREATE TABLE IF NOT EXISTS ll_understanding_sweep_v1(id INTEGER PRIMARY KEY CHECK(id=1), cursor TEXT NOT NULL)")
    c.execute("INSERT OR IGNORE INTO ll_understanding_sweep_v1 VALUES(1,'')")
    c.execute("""CREATE TABLE IF NOT EXISTS ll_knowledge_alias_v1(
      seq INTEGER PRIMARY KEY,alias TEXT NOT NULL,target TEXT NOT NULL,active INTEGER NOT NULL,
      reason TEXT NOT NULL,generated_ms INTEGER NOT NULL)""")
    c.execute("CREATE INDEX IF NOT EXISTS ll_knowledge_alias_head_v1 ON ll_knowledge_alias_v1(alias,seq DESC)")


def write_projection(c,home,api,stats,ref):
    data=extract(c,home,api,stats,ref)
    if not data:return None
    prior=c.execute("""SELECT r.revision,r.input_sha256 FROM ll_understanding_heads_v1 h
       JOIN ll_understanding_revisions_v1 r USING(ref,revision) WHERE h.ref=?""",(ref,)).fetchone()
    if prior and prior[1]==data[-1]:return dict(ref=ref,revision=prior[0],changed=False)
    l2=interpretation(*data)
    seq=prior[0]+1 if prior else 1
    l2.update(generated_ms=api.now(),previous_revision=prior[0] if prior else None,revision=seq)
    at=data[0]['observed_ms']
    c.execute("INSERT INTO ll_understanding_revisions_v1 VALUES(?,?,?,?,?,?)",(ref,seq,l2['input_sha256'],at,l2['generated_ms'],enc(l2)))
    c.execute("INSERT INTO ll_understanding_heads_v1 VALUES(?,?,?) ON CONFLICT(ref) DO UPDATE SET revision=excluded.revision,observed_ms=excluded.observed_ms",(ref,seq,at))
    return dict(ref=ref,revision=seq,changed=True)


def refresh(c,home,api,stats,q):
    require(set(q)<=set(('mode','ref','limit')))
    ref=q.get('ref');n=q.get('limit',8)
    require(type(n) is int and 1<=n<=16 and (ref is None or isinstance(ref,str) and 1<=len(ref)<=100))
    c.execute("BEGIN IMMEDIATE")
    schema(c)
    if ref is not None:
        out=write_projection(c,home,api,stats,ref)
        require(out,'该来源未公开给本机资料理解')
        return out
    cursor=c.execute("SELECT cursor FROM ll_understanding_sweep_v1 WHERE id=1").fetchone()[0]
    refs=[r[0] for r in c.execute("""SELECT id FROM items WHERE id>? AND kind NOT IN ('open','close','gap')
                                   ORDER BY id LIMIT ?""",(cursor,n+1))]
    done=len(refs)<=n
    outputs=[write_projection(c,home,api,stats,i) for i in refs[:n]]
    c.execute("UPDATE ll_understanding_sweep_v1 SET cursor=? WHERE id=1",('' if done else refs[n-1],))
    return dict(scanned=len(outputs),changed=sum(bool(r and r['changed']) for r in outputs),cycle_complete=done)


def one_alias(c,key):
    if not exists(c,'ll_knowledge_alias_v1'):return key
    row=c.execute("SELECT target,active FROM ll_knowledge_alias_v1 WHERE alias=? ORDER BY seq DESC LIMIT 1",(key,)).fetchone()
    if row and row[1]:return row[0]
    return key


def alias(c,api,q):
    require(set(q)=={'mode','action','kind','alias','canonical','reason','confirmed'} and q['confirmed'] is True)
    require(q['action'] in ('merge','undo') and isinstance(q['alias'],str) and isinstance(q['canonical'],str)
            and isinstance(q['reason'],str) and 1<=len(q['reason'].strip())<=240)
    a,b=named(q['kind'],q['alias']),named(q['kind'],q['canonical'])
    require(a['key']!=b['key'])
    c.execute("BEGIN IMMEDIATE");schema(c)
    current=one_alias(c,a['key'])
    active=q['action']=='merge'
    if active:
        require(current==a['key'] and one_alias(c,b['key'])==b['key'],'请先撤销交叠的主题合并')
        require(not c.execute("""SELECT 1 FROM ll_knowledge_alias_v1 x WHERE x.target=? AND x.active=1
                 AND x.seq=(SELECT max(y.seq) FROM ll_knowledge_alias_v1 y WHERE y.alias=x.alias) LIMIT 1""",(a['key'],)).fetchone(),
                 '不允许嵌套主题合并')
    else:require(current==b['key'],'没有这个有效合并可撤销')
    seq=c.execute("INSERT INTO ll_knowledge_alias_v1(alias,target,active,reason,generated_ms) VALUES(?,?,?,?,?)",
                  (a['key'],b['key'],int(active),q['reason'].strip(),api.now())).lastrowid
    return dict(alias=a,canonical=b,action=q['action'],revision=seq,basis='explicit_confirmed_local_review')


def timeline(c,home,api,stats,q):
    require(set(q)<=set(('mode','topic','before','limit')))
    n=q.get('limit',20);key=q.get('topic');before=q.get('before')
    require(type(n) is int and 1<=n<=40 and (key is None or isinstance(key,str) and HEX.fullmatch(key)))
    require(before is None or isinstance(before,list) and len(before)==2 and type(before[0]) is int and
            isinstance(before[1],str) and len(before[1])<=100)
    if not exists(c,'ll_understanding_heads_v1'):return dict(level='L4',items=[],topics=[],duplicates=[],next_cursor=None,coverage='not_indexed')
    vals=() if before is None else (before[0],before[0],before[1])
    cap=n*4
    rows=c.execute("""SELECT r.ref,r.observed_ms,r.input_sha256,r.projection FROM ll_understanding_heads_v1 h
         JOIN ll_understanding_revisions_v1 r USING(ref,revision) """+
         ("" if before is None else "WHERE h.observed_ms<? OR (h.observed_ms=? AND h.ref>?) ")+
         "ORDER BY h.observed_ms DESC,h.ref LIMIT ?",(*vals,cap+1)).fetchall()
    items=[];groups={};end=None;consumed=0
    for ref,at,fp,raw in rows[:cap]:
        end=[at,ref];consumed+=1
        data=extract(c,home,api,stats,ref)
        if not data or data[-1]!=fp:continue  # no old claims after hiding/correction/new OCR
        doc=json.loads(raw)
        labels=[dict(t,canonical_key=one_alias(c,t['key'])) for t in doc['topics']]
        if key is not None and all(t['canonical_key']!=key for t in labels):continue
        for t in labels:
            cell=groups.setdefault(t['canonical_key'],dict(key=t['canonical_key'],original_names=[],refs=[]))
            if t['label'] not in cell['original_names']:cell['original_names'].append(t['label'])
            if ref not in cell['refs']:cell['refs'].append(ref)
        cues={t for e in doc['evidence'] for t in e['cues']}
        # These are indexes into source claims, not accepted propositions.
        types=['event_memory'] if 'event' in cues else []
        types+=['opinion_memory'] if 'opinion' in cues else []
        types+=['plans_decisions'] if 'plan' in cues else []
        types+=['unverified_inference'] if 'uncertain' in cues else []
        types+=['personal_knowledge_candidate'] if data[0]['record_kind'] in ('article','note') else []
        items.append(dict(ref=ref,observed_ms=at,revision=doc['revision'],topics=labels,
                          memory_types=types or ['unclassified'],content_identity=doc['content_identity'],
                          policy_version=POLICY,source_refs=[ref]))
        if len(items)>=n:break
    copies={}
    for row in items:
        value=row['content_identity']
        if value:
            cell=copies.setdefault(value['key'],dict(value,source_refs=[]))
            cell['source_refs'].append(row['ref'])
    # Page-local presentation only. Each source remains an independent
    # occurrence; matching bytes or text do not prove matching events.
    duplicates=[dict(v,scope='this_visible_page',same_event='unknown') for v in copies.values() if len(v['source_refs'])>1]
    return dict(level='L4',parent_level='L2',items=items,topics=list(groups.values()),duplicates=duplicates,
                next_cursor=end if consumed<len(rows) else None,coverage='indexed_visible_candidates_only',
                causality='not_assessed')


def episode(c,api,stats,q):
    require(set(q)=={'mode','day'})
    key=stats.day(q['day']).isoformat()
    a,b=api.bounds(key)
    rows,clipped=stats.rows_for(c,api,key)
    if clipped:return dict(level='L3',status='unknown_scan_limit',episodes=[],raw_samples=None,foreground_ms=None,
                           distinct_content=None,website_groups=None)
    layer=stats.build_day(c,api,key,rows,False)
    groups={};windows=[];samples=0
    # Foreground union is independent of web sampling and cannot stand for attention.
    for w in layer['sessions']:
        windows.append(dict(level='L3',kind='observed_foreground_pair',source_refs=w['refs'],
                            start_ms=w['start_ms'],end_ms=w['end_ms'],app=w['app'],device=w['device'],purpose='unknown'))
    # Read the full visible event ordering so a switch/gap between same URL
    # samples breaks continuity, even if neither event is a website sample.
    for ref,at,dev,kind,app,body in c.execute("""SELECT id,at,device,kind,app,body FROM items
                     WHERE at>=? AND at<? ORDER BY at,id""",(a,b)):
        if kind not in ('open','close','gap','web'):continue
        show=visible(c,stats,ref)
        if kind!='web' or show is False or show[0]=='纠正':
            groups.pop(dev,None)
            continue
        samples+=1
        url=canonical_page(body,app)
        seen_title=re.fullmatch(r'(.*)\n前台采样 [0-9]+ ms',body,re.DOTALL)
        title=seen_title[1].strip() if seen_title else ''
        # Actual Dia writes host + title, not URL for most samples. An exact
        # nonempty title may group samples, but is not a page/video identity.
        page=('url',url,app) if url else ('title',title,app) if title else None
        old=groups.get(dev)
        # Time gap is an explicit grouping heuristic, not activity duration.
        if not old or not page or old['_page']!=page or not 0<at-old['end_ms']<=300_000:
            old=dict(level='L3',kind='website_observation_group',source_refs=[],start_ms=at,end_ms=at,
                     device=dev,app=app,purpose='unknown',grouping_basis=('same_captured_'+page[0] if page else 'no_title_or_url'),_page=page)
            groups[dev]=old;windows.append(old)
        old['source_refs'].append(ref);old['end_ms']=at
    website=sum(w['kind']=='website_observation_group' for w in windows)
    for w in windows:w.pop('_page',None)
    return dict(level='L3',parent_levels=['L0','L1'],status='observed_only',raw_samples=samples,
                distinct_content=None,reason='web_sampling_does_not_prove_independent_content',
                foreground_ms=stats.duration(api,layer['sessions']),website_groups=website,episodes=windows[:100],
                more_episodes=len(windows)>100,purpose='unknown',attention='not_measured')


def run(c,home,api,stats,q):
    mode=q['mode']
    if mode=='understand_source':return source(c,home,api,stats,q)
    if mode=='knowledge_refresh':return refresh(c,home,api,stats,q)
    if mode=='knowledge_alias':return alias(c,api,q)
    if mode=='knowledge_timeline':return timeline(c,home,api,stats,q)
    if mode=='knowledge_episode':return episode(c,api,stats,q)
    raise ValueError('未知资料理解模式')
