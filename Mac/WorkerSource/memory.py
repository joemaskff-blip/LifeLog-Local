"""Offline retrieval. Cache contains only hashes and unit vectors, never raw queries."""
import array,collections,datetime as dt,hashlib,json,math,os,re,sqlite3,subprocess,unicodedata,contextlib
from pathlib import Path
import ctypes
MODEL=Path.home()/'Library/Application Support/LifeLogModels/BGE-zh-small-1'
SIZE=2048
# Raw BGE cosine is not a truth probability. Exact lexical matches keep priority.
SEMANTIC_FLOOR=0.44
ENFORCE_PROJECT_ANCHOR=True
TOPICAL_FLOOR=0.42
EVIDENCE_POLICY=True
RELEVANCE_POLICY=True
# CP40-R1: bounded deterministic reranking, with the real BGE model unchanged.
# The same logic works when the model is unavailable; no new dependencies.
CONTRAST_SCOPE=True
RECORD_CODE=re.compile(r'(?<![a-z0-9_-])[a-z]{1,10}[-_][0-9][a-z0-9_-]{0,22}(?![a-z0-9_-])')
AMBIGUOUS_RELATION=re.compile(r'不是|没[有能]|未|不要|如果|前提|除非|才|但是|原先|最初|后来|之后|改过|假如')
NATURAL_QUERY=re.compile(r'[\u3400-\u9fff]{7,}')
BROAD_QUERY=re.compile(r'还要|还是|或者|分别|同时|以及|对比|怎么变|有没有改|新旧|原来|旧安排|哪些|哪几|有没有.*变|过去|先后')
# Strict only when the question actually supplies an identity. Natural
# descriptions without one must not lose valid semantic alternatives.
QUOTED_TITLE=re.compile(r'《([^《》\r\n]{2,48})》')
EXPLICIT_KEY=re.compile(r'(?:项目编号|合同编号|工单编号|订单号|单号|项目代号|活动代码)\s*[:：#]?\s*([a-z]{1,10}[-_][a-z0-9][a-z0-9_-]{0,22})(?![a-z0-9_-])')
EXACT_SPAN=re.compile(r'[\u3400-\u9fff]{2,}|[a-z0-9]{2,}')

def scoped_identity(q):
 # Identity evidence is matched against the complete original or correction,
 # not against the short embedding window, and never altered by the model.
 titles=tuple(x.strip() for x in QUOTED_TITLE.findall(q) if x.strip())
 keys=tuple(dict.fromkeys(EXPLICIT_KEY.findall(q)+(RECORD_CODE.findall(q) if CONTRAST_SCOPE else [])))
 def permits(text):
    return (all(title in text for title in titles) and
            all(re.search(r'(?<![a-z0-9_-])'+re.escape(key)+r'(?![a-z0-9_-])',text) for key in keys))
 return permits

def lexical_fragments(value):
 # Do not award spurious credit for spaces, punctuation, or character
 # concatenation across independent sentences. Keep CJK bigrams and Latin terms.
 result=set()
 for span in EXACT_SPAN.findall(value):
    if re.fullmatch(r'[a-z0-9]+',span):result.add(span)
    else:result.update(span[i:i+2] for i in range(len(span)-1))
 return result

def relevant_tail(query,hits,support=None):
 # Explicit matches remain stable. The overlap ranking does not turn a
 # theme into a co-reference, especially for "which changed" or conditions.
 if not RELEVANCE_POLICY or ' + ' in query or BROAD_QUERY.search(query):
    return hits
 leader=next((r for _,r in hits),None)
 if not leader:return hits
 out=hits
 protected=AMBIGUOUS_RELATION.search(query) or project_anchors(query) or re.search('因为|理由|为何|为什么',query)
 if NATURAL_QUERY.search(query) and leader['similarity']>=(.70 if protected else .60):
    # Retain close alternatives. Do not narrow comparisons or conditions.
    margin=.20 if protected else .10
    floor=leader['similarity']-margin
    out=[(score,r) for score,r in hits if r['match_reason']!='语义相近' or r['similarity']>=floor
         or (support and support.get(r['id'],0)>=.43 and r['similarity']>=leader['similarity']-.20)]
 if not CONTRAST_SCOPE or not support or len(out)<2 or AMBIGUOUS_RELATION.search(query):
    return out
 if (leader['match_reason']=='原词匹配' and support.get(leader['id'],0)>=.80
         and len(lexical_fragments(topic_query_or_self(query)))>=4):
    # If the requested description occurs literally in a single scoped
    # source, do not pad with records sharing only boilerplate/context.
    # Another high-similarity or independently supported candidate remains.
    return [(score,r) for score,r in out if r is leader or r['match_reason']!='语义相近'
            or r['similarity']>=max(.63,leader['similarity']-.08) or support.get(r['id'],0)>=.43]
 if leader['similarity']<.70 or project_anchors(query) or support.get(leader['id'],0)<.32:
    return out
 return [(score,r) for score,r in out if r is leader or r['match_reason']!='语义相近'
         or r['similarity']>=max(.53,leader['similarity']-.16) or support.get(r['id'],0)>=.13]
def topic_query_or_self(q):
 return topical_query(q) or q

def identity_terms(query):
 # A similarity score is not proof of a specific identifier.
 return [w for w in query.split() if re.search(r'编号|证件号|账号|验证码|单号',w)]
def complete_excerpt(material,fragment):
 # Use the full original around a unique excerpt, not a truncated window
 # that could start after a negation or end before a condition.
 start=material.find(fragment) if fragment else -1
 if start<0 or material.find(fragment,start+1)>=0:return None
 end=start+len(fragment)
 bounds='。！？!?\n'
 lo=max(material.rfind(v,0,start) for v in bounds)+1
 stops=[material.find(x,end) for x in bounds]
 hi=min((x+1 for x in stops if x>=0),default=len(material))
 if material[end-1:end] in bounds:hi=end
 value=material[lo:hi].strip()
 return value if 4<=len(value)<=240 else None
def project_anchors(query):
 return [w for w in query.split() if re.fullmatch(r'[\w-]{2,20}项目',w)]
def topical_query(query):
 anchors=project_anchors(query)
 return ' '.join(w for w in query.split() if w not in anchors) if anchors else ''
def semantic_allowed(query,material,score,topical,topical_required):
 if not math.isfinite(score) or not math.isfinite(topical) or score<SEMANTIC_FLOOR or ' + ' in query:return False
 if EVIDENCE_POLICY and any(term not in material for term in identity_terms(query)):return False
 if ENFORCE_PROJECT_ANCHOR and not all(name in material for name in project_anchors(query)):return False
 return not topical_required or topical>=TOPICAL_FLOOR
SOURCES={'网页':('web','article','share'),'截图':('image',),'语音':('voice',),'随记':('note',)}
def normalize(text):
 return unicodedata.normalize('NFKC',text).casefold()
def tokens(text,vocab):
 result=[101]
 for word in re.findall(r'[\u3400-\u9fff]|[a-z0-9]+|[^\s]',normalize(text)):
    if word in vocab:result.append(vocab[word])
    elif len(word)>100:result.append(100)
    else:
        pos=0;part=[]
        while pos<len(word):
            for end in range(len(word),pos,-1):
                key=('##' if pos else '')+word[pos:end]
                if key in vocab:
                    part.append(vocab[key]);pos=end;break
            else:
                part=[100];break
        result.extend(part)
    if len(result)>=255:break
 return result[:255]+[102]
def check_idle_channel():
 # Only host-launched automatic commands opt in. stdin is a revocable
 # lifetime signal, not a data stream. EOF, data or errors all mean stop.
 if os.environ.get("LIFELOG_IDLE_CHANNEL")=="1":
    import select
    try:
        if not select.select([0],[],[],0)[0]:return
    except (OSError,ValueError):pass
    raise InterruptedError('空闲任务已撤销')

def idle_guard(minimum=30):
 idle=ctypes.CDLL('/System/Library/Frameworks/CoreGraphics.framework/CoreGraphics').CGEventSourceSecondsSinceLastEventType
 idle.restype=ctypes.c_double
 idle.argtypes=[ctypes.c_int,ctypes.c_uint32]
 def check():
    check_idle_channel()
    if min(idle(0,0xffffffff),idle(1,0xffffffff))<minimum:raise InterruptedError('已让出资源')
 check.idle_process=True
 return check

def idle_run(command,*,guard,timeout,input=None,check=False,**options):
 if guard is None:
    return subprocess.run(command,input=input,timeout=timeout,check=check,**options)
 guard()
 from concurrent.futures import ThreadPoolExecutor,wait
 if input is not None:options['stdin']=subprocess.PIPE
 # communicate must own the whole pipe exchange, including partial writes.
 with subprocess.Popen(command,**options) as child, ThreadPoolExecutor(max_workers=1) as io:
    try:
        operation=io.submit(child.communicate,input,timeout=timeout)
        while not wait([operation],timeout=.25).done:guard()
        out,err=operation.result()
        guard()  # A short child may finish before the first polling tick.
    finally:
        if child.poll() is None:child.kill();child.wait()
 result=subprocess.CompletedProcess(command,child.returncode,out,err)
 if check:result.check_returncode()
 return result

def embed_chunk(texts,guard):
 if getattr(guard,'idle_process',False) is True:return embed(texts,guard=guard)
 return embed(texts)

def embed(texts,guard=None):
 if not texts:return []
 vocab={w:i for i,w in enumerate((MODEL/'vocab.txt').read_text().split('\n'))}
 encoded=[tokens(t,vocab) for t in texts]
 payload=''.join(str(len(t))+' '+' '.join(map(str,t))+'\n' for t in encoded)
 # ORT can initialize native telemetry before its Python API can opt out.
 # The production helper must inherit the explicit disable flag from launch.
 child_env=dict(os.environ,ORT_DISABLE_TELEMETRY='1')
 r=idle_run(['/usr/bin/nice','-n','12',str(MODEL/'Embed'),str(MODEL/'model.onnx')],input=payload.encode(),stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,timeout=20,check=True,env=child_env,guard=guard)
 if len(r.stdout)!=SIZE*len(texts):raise ValueError('向量长度异常')
 result=[r.stdout[i:i+SIZE] for i in range(0,len(r.stdout),SIZE)]
 if any(not valid_vector(v) for v in result):raise ValueError('本地向量无效')
 return result
def valid_vector(v):
 if not isinstance(v,bytes) or len(v)!=SIZE:return False
 # BGE returns normalized float32. Also reject infinities and NaN.
 vec=vector(v)
 return .98<=dot(vec,vec)<=1.02
def vector(buf):return array.array('f',buf)
# Use the system BLAS for 512-dimensional cosine products.
try:
 _dot=ctypes.CDLL('/System/Library/Frameworks/Accelerate.framework/Accelerate').cblas_sdot
 _dot.restype=ctypes.c_float
 _dot.argtypes=[ctypes.c_int,ctypes.c_void_p,ctypes.c_int,ctypes.c_void_p,ctypes.c_int]
except (OSError,AttributeError):_dot=None
def dot(a,b):
 if len(a)!=len(b):raise ValueError('向量长度异常')
 if _dot:return _dot(len(a),a.buffer_info()[0],1,b.buffer_info()[0],1)
 return sum(i*j for i,j in zip(a,b))

def intent(raw,source,today):
 q=normalize(raw.strip())
 if len(q)>2 and (q[0],q[-1]) in [('“','”'),('"','"')]:
    return q[1:-1],source,None,None,(0,24),source if source in SOURCES else ''
 delta=dt.timedelta(days=1)
 mon=today-delta*today.weekday()
 first=today.replace(day=1)
 ranges={'今天':(today,today+delta),'昨天':(today-delta,today),'前天':(today-2*delta,today-delta),
         '本周':(mon,today+delta),'这周':(mon,today+delta),'上周':(mon-7*delta,mon),
         '上个月':((first-delta).replace(day=1),first),'上月':((first-delta).replace(day=1),first),
         '本月':(first,today+delta),'最近一周':(today-6*delta,today+delta),'最近7天':(today-6*delta,today+delta)}
 start=end=None;hours=(0,24);filters=[]
 q=q.replace('上个星期','上周').replace('上星期','上周').replace('这几天','最近7天').replace('最近一个月','最近30天').replace('近一个月','最近30天').replace('最近两周','最近14天')
 span=re.search(r'(?:最近|过去|近)(\d{1,3})(天|周|个月)',q)
 if span:
    n=int(span[1])*{'天':1,'周':7,'个月':30}[span[2]]
    if n<1:raise ValueError('请检查天数')
    ranges={span[0]:(today-(n-1)*delta,today+delta),**ranges}
 ranges['最近']=(today-13*delta,today+delta)
 m=re.search(r'(?<!\d)(?:(\d{4})[-年/](\d{1,2})[-月/](\d{1,2})|(\d{1,2})月(\d{1,2}))[日号]?(?!\d)',q)
 if m:
    try:start=dt.date(int(m[1] or today.year),int(m[2] or m[4]),int(m[3] or m[5]));end=start+delta
    except (ValueError,OverflowError):raise ValueError('请检查日期')
    filters.append(str(start));q=q[:m.start()]+' '+q[m.end():]
    other=re.match(r'\s*(?:到|至|~|—|-)\s*(?:(?:(\d{4})[-年/])?(\d{1,2})[-月/])?(\d{1,2})[号日]?(?!\d)',q[m.start():])
    if other:
        try:end=dt.date(int(other[1] or start.year),int(other[2] or start.month),int(other[3]))+delta
        except (ValueError,OverflowError):raise ValueError('请检查结束日期')
        if end<=start:raise ValueError('结束日期早于开始日期')
        filters.append('至 '+str(end-delta));q=q[:m.start()]+' '+q[m.start()+other.end():]
 else:
    for key,interval in ranges.items():
        if key in q:
            start,end=interval;filters.append(key);q=q.replace(key,' ');break
 for key,span in [('凌晨',(0,6)),('早上',(5,10)),('上午',(6,12)),('中午',(11,14)),('下午',(12,18)),('晚上',(18,24))]:
    if key in q:hours=span;q=q.replace(key,' ');filters.append(key);break
 # A separated trailing source selector is stronger than generic words
 # in the subject (e.g. audio engineering or screenshot guides). It is not
 # a workaround for unknown source syntax; non-selector wording stays data.
 explicit_source=False
 if CONTRAST_SCOPE and source=='全部':
    selector=re.search(r'\s+(网页|截图|语音|随记)\s*[?。？]*$',q)
    if selector:
        source=selector[1];q=q[:selector.start()];explicit_source=True
 if source=='全部':
    names=[k for k,v in [('截图','截图|截屏'),('语音','语音|录音'),('随记','随记|笔记'),('网页','网页|网站')] if re.search(v,q)]
    if len(names)>1:
        source='+'.join(names);filters.append(source)
        q=re.sub('截图|截屏|语音|录音|随记|笔记|网页|网站',' ',q)
        q=re.sub(r'\s+(?:以及|和|与|或|、)\s+',' ',q)
 for name,pattern in [('截图','截图|截屏|屏幕快照'),('语音','语音|录音'),('随记','随记|笔记|随手记'),('网页','网页|网站|浏览记录|文章')]:
    if not explicit_source and re.search(pattern,q) and source in ('全部',name):
        source=name;q=re.sub(pattern,' ',q);break
 if source in SOURCES:filters.append(source)
 q=re.sub(r'我研究过|帮我回顾|所有记录|研究过|我之前看到|看到的|我最近|帮我找一下|帮我找找|帮我找|找一下|找找|帮我查一下|我之前|我曾经|我看过|我浏览过|看过|浏览过|访问过|我说过|我提到过|提到过|提到|讲的是|说的是|讲过|有关|关于|写过|记录过|那一张|那一条|哪一条|有哪些|哪些|哪一张|是什么|在哪里|在哪儿|相关',' ',q)
 q=re.sub(r'(?<=[a-z0-9一-龥])(?:以及|并且|同时包含|而且)(?=[a-z0-9一-龥])',' + ',q)
 q=' '.join(w.strip(' ,。?') for w in q.split()).strip()
 q=re.sub(r'^(?:我在|之前的|之前|那一篇|那张|那个|那条|那段|那篇|里面|里的|的|里|说过|说的|写的|一张|一条|一段|一篇| )+','',q)
 q=re.sub(r'(?:的|了吗|吗|那条|那张|那篇|那段|那个| )+$','',q)
 return q,source,start,end,hours,' · '.join(filters)

def content(e):
 if e['kind']=='image':return ((e['recognized'] or '')+e.get('visual','')).strip()
 if e['kind']=='voice':return (e['transcript'] or '').strip()
 body=e['body']
 if e['kind']=='web':body=re.sub(r'前台采样 \d+ ms$','',body)
 return ((e['app']+'\n' if e['kind'] in ('web','article') else '')+body).strip()

def row(e,text,reason):
 return dict(id=e['id'],when=e['when'][:19].replace('T',' '),label=e['label'],device=e['device'],
             title=e['app'],text=text,reason=reason,source=e['source'],path='',warning='')
def detail(home,api,e):
 r=row(e,e['body'],'原始记录')
 if e['kind'] in ('image','voice'):
    r['text']=content(e) or '暂无识别文字'
    try:
        api.check_object(home,e['digest'],e['ext'])
        r['path']=e['path']
    except (ValueError,OSError,TypeError):r['warning']='原件缺失或校验失败，已禁止打开'
 return r

def chunks(t):
 for i in range(0,len(t),155):
    part=t[i:i+180]
    yield hashlib.sha256(part.encode()).digest(),part
    if i+180>=len(t):break

def index(home,parts,query,batch,reserve,available,candidates=None,guard=None,topic='',topic_scores=None):
 path=home/'Memory-BGE1.sqlite3'
 scores={};known=set();warning=''
 try:
    if path.is_symlink():raise ValueError()
    with contextlib.closing(sqlite3.connect(str(path),timeout=2)) as db:
        db.execute('PRAGMA trusted_schema=OFF')
        db.execute('PRAGMA temp_store=MEMORY')
        db.execute('CREATE TABLE IF NOT EXISTS vectors(k BLOB PRIMARY KEY,v BLOB NOT NULL) WITHOUT ROWID')
        known={k for k, in db.execute('SELECT k FROM vectors WHERE length(v)=2048') if k in parts}
        todo=[k for k in parts if k not in known][:batch]
        if todo and available(home)<(max(256,reserve)+8)*1048576:
            todo=[];warning='可用空间不足，暂停更新'
        if guard:
            for pos in range(0,len(todo),6):
                guard()
                chunk=todo[pos:pos+6]
                data=embed_chunk([parts[k] for k in chunk],guard)
                with db:db.executemany('INSERT OR REPLACE INTO vectors VALUES(?,?)',zip(chunk,data))
                known.update(chunk)
            todo=[]
        requested=([query] if query else [])+([topic] if topic else [])
        data=embed(requested+[parts[k] for k in todo]) if requested or todo else []
        if query:q=vector(data.pop(0))
        if topic:tq=vector(data.pop(0))
        if todo:
            with db:db.executemany('INSERT OR REPLACE INTO vectors VALUES(?,?)',zip(todo,data))
            known.update(todo)
        if query:
            db.execute('CREATE TEMP TABLE wanted(k BLOB PRIMARY KEY) WITHOUT ROWID')
            db.executemany('insert into wanted values(?)',((k,) for k in known if candidates is None or k in candidates))
            for k,v in db.execute('SELECT k,v FROM wanted CROSS JOIN vectors USING(k)'):
                if k in known:
                    if not valid_vector(v):
                        known.discard(k)
                        warning='索引含无效向量，请重建索引'
                        continue
                    vec=vector(v);scores[k]=dot(q,vec)
                    if topic and topic_scores is not None:topic_scores[k]=dot(tq,vec)
        if not (MODEL/'Embed').is_file():warning='本地模型未安装'
 except (sqlite3.Error,subprocess.SubprocessError,OSError,ValueError):
    warning='本地模型或索引暂不可用，仍可按原词与时间搜索'
 return scores,len(known),warning

def rebuild_step(home,parts,batch,reserve,available,guard=None,start=False):
 """Stage verified vectors alongside the live cache. Promote in one transaction."""
 path=home/'Memory-BGE1.sqlite3'
 if not start and not path.is_file():return None
 ready=0
 try:
    if path.is_symlink():raise ValueError('索引路径异常')
    with contextlib.closing(sqlite3.connect(str(path),timeout=2)) as db:
        db.execute('PRAGMA trusted_schema=OFF')
        db.execute('PRAGMA temp_store=MEMORY')
        stage=db.execute("SELECT 1 FROM sqlite_master WHERE name='rebuild_state'").fetchone()
        marker=db.execute('SELECT model FROM rebuild_state WHERE id=1').fetchone() if stage else None
        if not start and not marker:return None
        if available(home)<(max(256,reserve)+8)*1048576:
            return '可用空间不足，保留现有索引，暂停重建'
        # This application uses a pinned model. Detect local artifact replacement
        # during a staged rebuild without re-hashing model weights on every batch.
        model=hashlib.sha256(str([(p.stat().st_size,p.stat().st_mtime_ns)
            for p in (MODEL/'Embed',MODEL/'vocab.txt',MODEL/'model.onnx')]).encode()).hexdigest()
        with db:
            db.execute('CREATE TABLE IF NOT EXISTS rebuild_state(id INTEGER PRIMARY KEY CHECK(id=1),model TEXT NOT NULL)')
            db.execute('CREATE TABLE IF NOT EXISTS rebuild_vectors(k BLOB PRIMARY KEY,v BLOB NOT NULL) WITHOUT ROWID')
            db.execute('CREATE TABLE IF NOT EXISTS vectors(k BLOB PRIMARY KEY,v BLOB NOT NULL) WITHOUT ROWID')
            db.execute('BEGIN IMMEDIATE')
            current=db.execute('SELECT model FROM rebuild_state WHERE id=1').fetchone()
            if not current or current[0].partition(':')[0]!=model:
                generation=model+':'+os.urandom(8).hex()
                db.execute('DELETE FROM rebuild_vectors')
                db.execute('INSERT OR REPLACE INTO rebuild_state VALUES (1,?)',(generation,))
            else:generation=current[0]
            known={k for k, in db.execute('SELECT k FROM rebuild_vectors WHERE length(v)=2048') if k in parts}
        todo=[k for k in parts if k not in known][:batch]
        # A resumed idle job checkpoints a small batch before yielding.
        for pos in range(0,len(todo),6 if guard else max(1,batch)):
            chunk=todo[pos:pos+(6 if guard else batch)]
            if guard:guard()
            data=embed_chunk([parts[k] for k in chunk],guard)
            if len(data)!=len(chunk) or any(len(v)!=SIZE or
                    not all(math.isfinite(x) for x in vector(v)) or
                    sum(x*x for x in vector(v))<1e-12 for v in data):
                raise ValueError('重建得到无效向量')
            with db:
                db.execute('BEGIN IMMEDIATE')
                if db.execute('SELECT model FROM rebuild_state WHERE id=1').fetchone()!=(generation,):
                    return '重建状态已变更，保留当前索引'
                db.executemany('INSERT OR REPLACE INTO rebuild_vectors VALUES (?,?)',zip(chunk,data))
        # Preserve lexically usable old data if fresh embeddings were interrupted.
        # The temp table restricts publication to the current (non-excluded) keys.
        with db:
            db.execute('BEGIN IMMEDIATE')
            if db.execute('SELECT model FROM rebuild_state WHERE id=1').fetchone()!=(generation,):
                return '重建状态已变更，保留当前索引'
            db.execute('CREATE TEMP TABLE rebuilt_wanted(k BLOB PRIMARY KEY) WITHOUT ROWID')
            db.executemany('INSERT INTO rebuilt_wanted VALUES (?)',((k,) for k in parts))
            ready=db.execute('SELECT count(*) FROM rebuilt_wanted JOIN rebuild_vectors USING(k) WHERE length(v)=2048').fetchone()[0]
            if ready==len(parts):
                db.execute('DELETE FROM vectors')
                db.execute('INSERT INTO vectors SELECT k,v FROM rebuilt_wanted JOIN rebuild_vectors USING(k)')
                db.execute('DELETE FROM rebuild_vectors')
                db.execute('DELETE FROM rebuild_state')
                return '索引重建完成'
        return f'正在重建 {ready}/{len(parts)} 段，继续使用现有索引'
 except (sqlite3.Error,subprocess.SubprocessError,OSError,ValueError):
    return '索引重建暂不可用，保留现有索引，恢复后可继续'


def visual(con,entries):
 if not con.execute("select 1 from sqlite_master where name='local_media'").fetchone():return
 labels={'cat':'猫','dog':'狗','beach':'海滩','sea':'海','mountain':'山','food':'食物','car':'汽车','flower':'花','sky':'天空','tree':'树','animal':'动物','building':'建筑','person':'人','screenshot':'截图','bird':'鸟','water':'水','forest':'森林','sunset':'日落'}
 for e in entries:
    if e['kind']!='image':continue
    row=con.execute("select payload from local_media where hash=? and kind='image' and state in ('done','no_text')",(e['digest'],)).fetchone()
    if row:
        tags=[x['label'] for x in json.loads(row[0]).get('visual_hypotheses',[]) if x.get('confidence',0)>=0.6]
        if tags:e['visual']='\n视觉推测：'+'、'.join(t+labels.get(t.lower(),'') for t in tags)
def run(con,home,api,args,request):
 entries=api.events(con,home,args.day,all_days=True,memory_only=not args.item,item_id=args.item)
 visual(con,entries)
 has_reviews=con.execute("select 1 from sqlite_master where name='ll_review'").fetchone() is not None
 if args.item:
    if not entries:raise ValueError('当前资料库中找不到该记录')
    e=entries[0];result=detail(home,api,e)
    # Discovery through an evidence card follows the same review visibility as search;
    # explicit detail by ID is still available to review/manage the original record.
    sql='select id,at,kind,app from items where at between ? and ? and id!=?'
    if has_reviews:
        sql+=" and not exists (select 1 from ll_review r where r.id=items.id and r.state in ('隐藏','排除'))"
    sql+=' order by abs(at-?),id limit 8'
    result['nearby']=[dict(id=i,title=api.string_at(at)[11:19]+' · '+api.TITLE.get(kind,kind)+' '+app)
                      for i,at,kind,app in con.execute(sql,(e['at']-900000,e['at']+900000,e['id'],e['at']))]
    if e['kind']=='article':
        line=e['body'].split('\n')[0]
        if re.fullmatch('https://'+re.escape(e['app'])+r'/[A-Za-z0-9_./-]*',line):result['url']=line
    return result
 raw=request.get('q','').strip()[:240]
 q,source,start,end,hours,filters=intent(raw,request.get('source','全部'),api.local(api.now()).date())
 literal=len(raw)>2 and (raw[0],raw[-1]) in [('“','”'),('"','"')]
 # Read the same canonical, reversible evidence as the journal and chat.
 import importlib.util
 spec=importlib.util.spec_from_file_location('_ll_memory_meaning',Path(__file__).with_name('meaning.py'))
 meaning=importlib.util.module_from_spec(spec);spec.loader.exec_module(meaning)
 parts={};records=[];blank=0
 devices=[d for d in ('iphone','mac') if not literal and re.search(r'(?<![a-z])'+d+r'(?![a-z])',q)]
 for d in devices:q=q.replace(d,'').strip(' 的');filters+=' · '+d
 reviews={}
 if has_reviews:reviews={i:(s,t) for i,s,t in con.execute('select * from ll_review')}
 selected=meaning.Selections(con,entries,reviews)
 allowed={k for src in source.split('+') for k in SOURCES.get(src,())}
 for e in entries:
    if getattr(args,'guard',None) and len(parts)%128==0:args.guard()
    state,edit=reviews.get(e['id'],('',''))
    if state in ('隐藏','排除'):continue
    t=edit or content(e)
    if edit:e['edited']=edit
    if not t:blank+=1
    # Exact paragraph starts prevent arbitrary chunk boundaries swallowing
    # negations. Keep original full-document windows and their normal ranking.
    excerpts=selected(e)
    units=list(chunks(t))
    if excerpts:
        units=list(dict.fromkeys(units+[u for p in excerpts for u in chunks(p['quote'])]))
    parts.update(units)
    if args.auto or request.get('mode')=='status':continue
    when=api.local(e['at'])
    if allowed and e['kind'] not in allowed:continue
    if devices and e['device'].lower() not in devices:continue
    if start and not start<=when.date()<end:continue
    if not hours[0]<=when.hour<hours[1]:continue
    records.append((e,units))
 mode=request.get('mode')
 batch=24 if args.auto else {'status':0,'update':48,'rebuild':48}.get(mode,12)
 rebuilding=rebuild_step(home,parts,batch,args.reserve_mib,api.available,
                         getattr(args,'guard',None),mode=='rebuild') if args.auto or mode in ('update','rebuild') else None
 if rebuilding is not None or literal or (mode not in ('update','rebuild') and not args.auto and not records):batch=0
 topic=topical_query(q) if records and TOPICAL_FLOOR>0 and not literal and ' + ' not in q else ''
 topical_scores={}
 scores,ready,warning=index(home,parts,'' if literal or not records else q,batch,args.reserve_mib,api.available,{k for _,units in records for k,_ in units},getattr(args,'guard',None),topic,topical_scores)
 hits=[];terms=[w for w in q.split() if w!='+'];grams=lexical_fragments(q)
 # Document frequencies come only from scoped, visible candidates. Repeated
 # boilerplate or punctuation cannot outvote a rare two-character clue.
 # Cap extras independently of the base retrieval budget: failure to
 # collect enough support leaves the unmodified score and recall policy.
 normalized={};freq=collections.Counter();support={};topic_grams=lexical_fragments(topic_query_or_self(q))
 adaptive=(CONTRAST_SCOPE and not literal and bool(grams) and len(records)<=256 and
           sum(len(p) for _,units in records for _,p in units)<=384_000)
 if adaptive:
    for e,units in records:
        source_text=normalize(e.get('edited') or content(e))
        normalized[e['id']]=source_text
        freq.update(grams & lexical_fragments(source_text))
 weights={g:1.0+math.log((len(records)+1)/(freq[g]+1)) for g in grams} if adaptive else {}
 denom=sum(weights.values())
 identity=scoped_identity(q) if not literal else None
 for e,units in records:
    best=None
    if q:
        if literal:
            text=e.get('edited') or content(e);pos=normalize(text).find(q)
            if pos>=0:best=(1,text[max(0,pos-50):pos+len(q)+90],'精确短语',0.0)
        if ' + ' in q and not literal and terms and all(w in normalize(e.get('edited') or content(e)) for w in terms):
            best=(1,next((part for k,part in units if terms[0] in normalize(part)),''),'原词匹配',0.0)
        normalized_record=normalized.get(e['id'])
        if normalized_record is None:normalized_record=normalize(e.get('edited') or content(e))
        if identity is not None and not identity(normalized_record):continue
        for k,part in ([] if literal else units):
            s=normalize(part);sim=scores.get(k,0)
            exact=all(w in s for w in terms)
            if not exact and not semantic_allowed(q,normalized_record,sim,topical_scores.get(k,0),bool(topic)):continue
            # Score only actual lexical overlap within the candidate window.
            lexical=lexical_fragments(s)
            overlap=grams&lexical
            lexical_support=(sum(weights[g] for g in sorted(overlap))/denom) if denom else 0.0
            score=sim+int(exact)+0.32*len(overlap)/max(1,len(grams))
            if adaptive and len(records)>1 and not project_anchors(q) and not AMBIGUOUS_RELATION.search(q):
                score+=.08*lexical_support
            topic_support=lexical_support
            if adaptive and topic_grams and topic_grams!=grams:
                topic_support=len(topic_grams & lexical)/len(topic_grams)
            if topic_support>support.get(e['id'],0):support[e['id']]=topic_support
            if best is None or score>best[0]:best=(score,part,'原词匹配' if exact else '语义相近',sim)
    elif filters or not raw:
        best=(0,units[0][1] if units else '暂无识别文字','按时间' if filters else '最近记录',0.0)
    if best:
        excerpt=best[1]
        if e['kind'] in ('article','web') and excerpt.startswith(e['app']+'\n'):
            excerpt=excerpt[len(e['app'])+1:]
        elif e['kind']=='web' and excerpt==e['app']:excerpt='仅记录域名'
        entry=row(e,excerpt,'用户纠正' if e.get('edited') else best[2])
        entry['similarity']=best[3];entry['match_reason']=best[2]
        if EVIDENCE_POLICY:
            original=e.get('edited') or content(e)
            entry['safe_quote']=complete_excerpt(original,excerpt)
            entry['quote_basis']='用户纠正' if e.get('edited') else '原始记录或已识别原文'
        entry['identity']=(e['kind'],normalize(e.get('edited') or content(e)) or e['id'])
        hits.append((best[0],entry))
 hits.sort(key=lambda pair:-pair[0])
 if not literal and '+' not in source:hits=relevant_tail(q,hits,support)
 unique={}
 for score,r in hits:
    key=r.pop('identity')
    if key in unique:unique[key][1]['copies'].append(dict(id=r['id'],title=r['when']+' · '+r['label']))
    else:r['copies']=[];unique[key]=(score,r)
 hits=list(unique.values())
 offset=max(0,int(request.get('offset',0)))
 return dict(ready=ready,total=len(parts),blank=blank,count=len(hits),filters=filters,term=q,
             warning=rebuilding or warning,rows=[r for _,r in hits[offset:offset+30]])
