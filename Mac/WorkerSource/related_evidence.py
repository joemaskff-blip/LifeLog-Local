"""Bounded, extractive links. A candidate shares wording, not necessarily an event."""
from collections import Counter, defaultdict, deque
import datetime as dt
import difflib
import hashlib
import re
import unicodedata

VERSION='related-r2-v2'
WINDOW=7
RECENT=3
RESERVE=4
MAX_HISTORY_PER_KIND=2
CAP=32
ORDER=('voice','image','note','article','share','web')
LABEL=dict(voice='语音转写',image='截图识别',note='随记',article='保存的正文',share='分享',web='网页采样')
SAMPLE=re.compile(r'(?m)^前台采样 [0-9]+ ms\s*$')
URL=re.compile(r'(?i)https?://\S+|\b(?:[a-z0-9-]+\.)+[a-z]{2,}\b(?:/\S*)?')
UI=re.compile(r'登录账户|请登录|完整内容|点击下载|新建标签页|搜索或输入网址|上一页|下一页|隐私政策|使用条款|展开全文|查看更多|进入首页|返回首页')
# Strip page chrome and generic timing/framing only when assessing overlap.
# Never change the evidence shown to the user or turn negation into agreement.
FRAME=re.compile(r'今天|明天|昨天|上午|下午|晚上|准备|整理|参加|同事说|我打算|我计划|我决定|我认为|我觉得|计划|决定|前往|原来|目前|已经|现在|这个|那个|需要|可以')
CUES=re.compile(r'不|没|无|否|取消|暂停|除非|如果|改为|暂缓|但是|但|引用|原话|[“”「」"]|他说|她说|同事说')
TEXT=re.compile(r'[一-鿿]+|[a-z]{3,}',re.I)
CHROME=re.compile(r'^\s*[（(\[]\d{1,4}[）)\]]\s*')
def fingerprint(text):
    return hashlib.sha256(text.encode()).hexdigest()


def clean(text,kind,app=''):
    if kind in ('web','article'):
        text=SAMPLE.sub('',text)
        if app and text.startswith(app+' '):text=text[len(app)+1:]
        if kind=='web':text=CHROME.sub('',text)
    return URL.sub(' ',text).strip()


def excerpt(text):
    if len(text)<=320:return text
    lines=[v.strip() for v in re.split(r'(?<=[。！？!?])|[\r\n]+',text[:8192]) if v.strip()]
    # Keep a qualifying sentence where available, rather than two UI labels.
    best=sorted(range(len(lines)),key=lambda i:(-bool(CUES.search(lines[i])),-min(len(lines[i]),90),i))[:2]
    return ' … '.join(lines[i][:160] for i in sorted(best))


def subject(text):
    return ' '.join(s for s in TEXT.findall(FRAME.sub(' ',UI.sub(' ',text.casefold()))) if len(s)>=2)


def qualify(text):
    meaningful=subject(text)
    return len(text)>=8 and len(set(meaningful.replace(' ','')))>=5


def choose(rows,recent_days=None):
    """Group before *any* selection cap. Exact copies share one processing slot;
    object duplicates and continuous page captures are not independent visits.
    Group only harmless page chrome, never numeric, stance or decision changes.
    """
    groups={};by_kind=Counter();seen=set();exact=set();objects={}
    for raw in sorted(rows,key=lambda r:(r['at'],r['id'])):
        key=raw['id'];kind=raw['kind']
        if key in seen or kind not in ORDER:continue
        seen.add(key)
        day=raw.get('day') or str(dt.date(1970,1,1)+dt.timedelta(days=(raw['at']+28800000)//86400000))
        recent=recent_days is None or day in recent_days
        if not recent and kind=='web':continue
        body=raw['excerpt'].strip()
        text=clean(body,kind,raw.get('app',''))
        if not qualify(text):continue
        by_kind[kind]+=1
        exact.add(fingerprint(body))
        # Full input, not a potentially identical prefix of two different decisions.
        token=raw.get('cluster') or fingerprint(' '.join(unicodedata.normalize('NFC',text).split()))
        obj=raw.get('digest') if kind in ('voice','image') else None
        if obj:token=objects.setdefault((kind,obj),token)
        group=groups.setdefault(token,dict(first_at=raw['at'],occurrences=0,
                                            origins=[],last={},objects=set(),sources=set()))
        at=raw['at']
        identity=kind,raw.get('app',''),raw.get('device',''),raw.get('page','')
        continuous=kind=='web' and at-group['last'].get(identity,-10**18)<=90000
        if not continuous and (not obj or obj not in group['objects']):
            group['occurrences']+=1
        if obj:group['objects'].add(obj)
        group['last'][identity]=at
        group['sources'].add(kind)
        group['origins'].append(key)
        old=group.get('representative')
        rank=(not recent,ORDER.index(kind))
        if old is None or rank<=group['rank']:
            group['rank']=rank
            group['representative']=dict(id=key,at=at,day=day,kind=kind,excerpt=excerpt(text),
                  context=raw.get('context',[]),label=LABEL[kind],digest=obj,cluster=token,
                  qualified=bool(CUES.search(text)))
        group['last_at']=at
    buckets=defaultdict(lambda:defaultdict(deque))
    for group in sorted(groups.values(),key=lambda g:(-g['last_at'],g['representative']['id'])):
        row=group['representative']
        row.update(first_at=group['first_at'],last_at=group['last_at'],occurrences=group['occurrences'],
                   origins=group['origins'],sources=sorted(group['sources']))
        buckets[row['kind']][row['day']].append(row)
    # One per occupied kind/day per round. No padding with weak records.
    out=[];counts=Counter();historical=Counter()
    recent_counts={kind:sum(len(q) for day,q in by_day.items() if recent_days is None or day in recent_days)
                   for kind,by_day in buckets.items()}
    days=sorted({d for by_day in buckets.values() for d in by_day},reverse=True)
    while len(out)<CAP:
        before=len(out)
        for day in days:
            for kind in ORDER:
                if len(out)>=CAP:break
                queue=buckets[kind][day]
                if queue and counts[kind]<(8 if kind=='web' else 16):
                    if recent_days is not None and day not in recent_days:
                        limit=min(MAX_HISTORY_PER_KIND,RESERVE-recent_counts.get(kind,0))
                        if historical[kind]>=limit:continue
                        historical[kind]+=1
                    out.append(queue.popleft());counts[kind]+=1
        if len(out)==before:break
    return out,dict(eligible=sum(by_kind.values()),independent_texts=len(exact),clusters=len(groups),
                    input_sources=dict(by_kind),selected_sources=dict(counts),historical_sources=dict(historical),selected=len(out))


def shared(left,right):
    a=subject(left);b=subject(right)
    # Only literal contiguous substrings can be presented as common words.
    # Never concatenate fragments across stripped stop words or domains.
    blocks=difflib.SequenceMatcher(None,a,b,autojunk=False).get_matching_blocks()
    words=(word for m in blocks for word in a[m.a:m.a+m.size].split())
    return max(words,key=len,default='')


def pairs(rows,native_edges):
    """Native proposals still require corroborating, substantive wording.
    Explicitly label deterministic cross-source fallback vs vector proposals.
    """
    scores={}
    if not isinstance(native_edges,(list,tuple)) or len(native_edges)>496:raise ValueError('invalid native result')
    for edge in native_edges:
        if (not isinstance(edge,(list,tuple)) or len(edge)!=3 or
            any(type(x) is not int for x in edge)):raise ValueError('invalid native proposal')
        i,j,score=edge
        if not (0<=i<len(rows) and 0<=j<len(rows) and i!=j and 0<=score<=100):
            raise ValueError('invalid native index')
        scores[tuple(sorted((i,j)))]=score
    ranked=[]
    for j,right in enumerate(rows):
        for i,left in enumerate(rows[:j]):
            if left['id']==right['id'] or left['excerpt']==right['excerpt']:continue
            if left.get('digest') and left['digest']==right.get('digest'):continue
            if left['kind']==right['kind']=='web':continue
            anchor=shared(left['excerpt'],right['excerpt'])
            # A vector, timing, domain or common app alone never authorizes a link.
            strength=len(anchor.replace(' ',''))
            score=scores.get((i,j))
            if strength<4 or len(set(anchor))<4:continue
            cross=left['kind']!=right['kind']
            if score is None and (not cross or strength<6):continue
            note='共同词句「'+anchor[:24]+'」'
            if score is not None:note+='；本机句向量与字词匹配'
            if 'web' in (left['kind'],right['kind']):note+='；网页仅有采样，不代表阅读'
            if left.get('qualified') or right.get('qualified'):note+='；含条件、转述或否定等线索，立场需核对'
            note+='。只表示措辞相关，是否同一事件、观点或因果未知。'
            delta=abs(left['at']-right['at'])
            ranked.append(((not cross,score is None,-(score or 0),-strength,delta,i,j),
                           dict(first=left,second=right,score=score,reason=note,delta_ms=delta,
                                common_context=sorted(set(left.get('context',())) & set(right.get('context',()))))))
    out=[];used=Counter()
    for _,pair in sorted(ranked,key=lambda v:v[0]):
        keys=[pair[k]['id'] for k in ('first','second')]
        if any(used[k]>=2 for k in keys):continue
        used.update(keys);out.append(pair)
        if len(out)>=5:break
    return out
