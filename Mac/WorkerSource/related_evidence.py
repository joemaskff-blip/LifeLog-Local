"""Bounded, extractive links. A candidate shares wording, not necessarily an event."""
from itertools import islice
from collections import Counter, defaultdict, deque
import datetime as dt
import difflib
import hashlib
import re
import unicodedata

VERSION='related-r2-v8'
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
# Similar text in navigation, generic prompts and transaction states is
# poor evidence even at high embedding similarity. Preserve surrounding nouns.
BOILER=re.compile(
    r'请?(?:先|立即|重新)?(?:点击|查看|打开|前往|进入|返回|扫描|关注|选择|输入|注册|登录|启动|允许|开启|获取|发送|提交|安装|下载|设置|搜索|显示|加载|刷新|接受|同意)'
    r'|账户|账号|密码|验证码|二维码|公众号|个人中心|服务条款|用户协议|技术支持|反馈|隐私|按钮|首页|窗口|菜单|系统设置'
    r'|文件夹|文件名|未找到|无结果|相关结果|暂无|内容为空|异常|提示|消息|通知|位置|地址|路径|链接|时间戳'
    r'|手机系统|操作系统|帮助中心|通知中心|浏览器|详情|链接|更多|原文|全文|下方|这里|权限|广告|客户端'
    r'|(?:将|暂定|安排|定)?在?周[一二三四五六日天]|今年|本月|本周|即将|以便|已(?:送达|到账|过期|处理|发货|生成|保存|付款|开启)|请|及时'
    r'|版本|支付|扫码|附件|查收|体验|账户|最新版本|使用|继续|浏览|访问|无法|失效|过期|重试|连接|网络|列表|没有更多|操作|至本地|目录|保存至|保存到|一键|给朋友'
    r'|正在|成功|失败|更新于|更新时间|时间为|营业时间|工作时间|服务时间|申请|编号|单号|金额|订单|日期|完成|确认|取消')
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


# Short common substrings are especially unreliable within two longer
# unrelated names (e.g. the shared suffix of two institutions).
_LEADING=re.compile(r'^(?:请|立即|立即体验|一键|免费|你的|您的|你已|您已|您有|系统|当前|默认|自动|正在|欢迎|感谢|您可以|为了|继续|即将|无法|建议您|暂时|查询|提示|更多|已为|关于|是否|仅供|如需|本次|由于)')
_INTRO=re.compile(r'(?:看|读|发|去|在|到|做|写|问|参加|份|了|的|下|有|上次|打算|核对|关于|有关|研究|讨论|通知|不再|取消|推迟|整理|改动|完成|准备|修改|参与|安排|检查|计划|确认|阅读|学习|处理|更新|发布|了解|预订|报名|购买|支持|停止|延期|撤回|修订|申请|好|新|版|执行|设计|要求|需要|可能|参观|调研)$')
_SECTION=re.compile(r'(?:\s+[|·•/—–-]\s+|[丨｜：:、，。；;\r\n]+)')
def template_only(phrase,left,right):
    # Two distinct titles followed by the same status or site suffix
    # do not establish a topic. Require independent context in another field.
    def parts(text):
        return [part.strip().casefold() for part in _SECTION.split(text) if part.strip()]
    a,b=parts(left),parts(right)
    if len(a)<2 or len(b)<2:return False
    if not ((a[-1]==b[-1] and phrase in a[-1]) or (a[0]==b[0] and phrase in a[0])):
        return False
    x=' '.join(p for p in a if phrase not in p)
    y=' '.join(p for p in b if phrase not in p)
    return bool(x and y and len(shared(x,y))<4)


def bounded_phrase(phrase,left,right):
    if phrase.isascii() or len(phrase)==4:return True
    if _LEADING.search(phrase) or re.search(r'(?:的|里的|后|之前|可以|用于|需要|一下|相关|如下|下方|服务平台)$',phrase):return False
    if len(phrase)>=9:return True
    for s in (left,right):
        at=s.find(phrase)
        if at==0 or at>0 and (not re.match('[一-鿿]',s[at-1]) or _INTRO.search(s[:at])):
            return True
    return False


def topical(anchor):
    # A common place or date is contextual, not by itself a shared topic.
    if re.search(r'(?:公园|广场|车站|机场|车库|大厦|小区|街道|酒店|餐厅|车间|路口|校园|门口|办公室|工作日|周末|星期[一二三四五六日天])$',anchor):
        return False
    if anchor.isascii():
        return anchor.lower() not in {'microsoft windows','google chrome','apple safari','mozilla firefox','app store','play store'}
    for part in BOILER.split(anchor):
        if len(set(part))<4:continue
        if len(part)>=6 or (len(part)==5 and re.search('博物馆|文化馆|图书馆|纪念馆|美术馆|音乐厅|研究所|基金会|出版社|科技园|实验室|工作室|委员会|俱乐部|游泳馆|体育馆|剧院$',part)):
            return True
    return False


def short_action(anchor,a,b,score):
    """Very short activity phrases need another object beyond the subject."""
    if len(anchor)!=4 or score is None or score<75:return False
    if not re.fullmatch(r'[去到在逛跑读看学游][一-鿿]{3}',anchor) or BOILER.search(anchor):return False
    def rest(t):
        return set(''.join(re.findall('[一-鿿]',subject(t.replace(anchor,' '))))) - set(
            '我你他她它们的一二三四五六七八九十这那有又本个次些点也了和都是要请周日天上下来去过不没有还就再的太里外')
    return bool(rest(a)&rest(b))


def subject(text):
    return ' '.join(s for s in TEXT.findall(FRAME.sub(' ',UI.sub(' ',text.casefold()))) if len(s)>=2)


def qualify(text):
    meaningful=subject(text)
    return len(text)>=8 and len(set(meaningful.replace(' ','')))>=5


# Prioritize only literal evidence shared by independent source kinds.
# A ubiquitous word, a product name alone or unrelated nearby windows
# do not justify promoting a record. No pairwise comparison of the archive.
_LATIN=re.compile(r'(?<![a-z0-9])[a-z]{3,32}(?![a-z0-9])')
_IGNORE=frozenset(('the and for with from this that these your our their open download '
                   'welcome settings account support click sign login log page new tab '
                   'privacy policy terms service home search view more help menu update '
                   'version user password continue save share copy close free here').split())
def anchors(text):
    t=UI.sub(' ',URL.sub(' ',text[:320].lower()))
    for segment in re.findall(r'[一-鿿]+',FRAME.sub(' ',t)):
        for i in range(len(segment)-5):
            key=segment[i:i+6]
            if len(set(key))>=5:yield key
    last=None
    for token in _LATIN.finditer(t):
        if token.group() in _IGNORE:
            last=None
            continue
        if last and t[last.end():token.start()] in (' ','-','_','/'):
            key=t[last.start():token.end()]
            if 9<=len(key)<=48 and len(set(key))>=6:yield key
        last=token

_ID=re.compile(r'[a-z0-9_-]{3,64}/[a-z0-9_-]{3,64}')
def lexical_link(a,b,common):
    # A shared component inside two complete but different identifiers
    # is insufficient. An OCR cut at a delimiter is only a partial quote.
    for key in sorted(common,key=lambda v:(-len(v),v)):
        if not key.isascii() or not topical(key):continue
        if '/' in key:
            for x in _ID.findall(a.lower()):
                if key not in x:continue
                for y in _ID.findall(b.lower()):
                    if key not in y:continue
                    if x==y:return x,False
                    if not (x.endswith(('-','_')) or y.endswith(('-','_'))):continue
                    m=difflib.SequenceMatcher(None,x,y,autojunk=False).find_longest_match()
                    part=x[m.a:m.a+m.size]
                    if key in part and len(part)>=16 and len(part)>=.85*min(len(x),len(y)):
                        return part,True
            continue
        if all(re.search(r'(?<![a-z0-9_/-])'+re.escape(key)+r'(?![a-z0-9_/-])',v.lower()) for v in (a,b)):
            return key,False
    return '',False


def priority(groups):
    postings=defaultdict(list)
    for row in groups:
        for key in set(anchors(row['excerpt'])):
            if not topical(key):continue
            if len(postings[key])<7:postings[key].append(row)
    preferred=set()
    for matches in postings.values():
        if 2<=len(matches)<=6 and len({r['kind'] for r in matches})>=2:
            preferred.update(r['id'] for r in matches)
    return preferred


_NAME=re.compile(r'(?=.{5,32}$)(?=.*[a-z][A-Z])[A-Za-z][A-Za-z0-9_-]*$')
_FIELD_NAME=re.compile(r'(?:项目|工程|文稿|相册|文件夹|工作区)[：:]\s*([一-鿿A-Za-z0-9_-]{4,32})$')
_OPTION=re.compile(r'(?:如果|当|询问|允许|每次|始终|仅在|默认|是否|自动|保留|使用|选择|启用|关闭|显示|隐藏|输出|保存|同步|备份)')
_COMMON={'android','iphone','ipad','macos','windows','icloud','google','chrome','safari','youtube',
         'onedrive','dropbox','chatgpt','openai','github','whatsapp','appstore','wechat','tiktok',
         'javascript','settings','airdrop','appclip','shortcuts','itunes','facetime','appstore'}
def configuration(row):
    """An exact standalone name plus two distinct option captions. No state inference."""
    if row['kind']!='image':return None
    names=set();fields=set()
    for line in row['excerpt'].splitlines():
        v=line.strip()
        match=_FIELD_NAME.fullmatch(v)
        if match or _NAME.fullmatch(v):
            n=match[1] if match else v
            if n.lower() not in _COMMON and len(set(n.lower()))>=4:names.add(n)
        if (6<=len(v)<=32 and _OPTION.match(v) and len(set(v))>=5
                and re.fullmatch('[一-鿿]+',v) and not UI.search(v)):
            fields.add(v)
    if len(names)!=1 or len(fields)<2:return None
    return next(iter(names)),fields


def shared_config(x,y):
    left=configuration(x);right=configuration(y)
    if not left or not right or left[0]!=right[0]:return None
    if abs(x['at']-y['at'])<=90000 or x['excerpt']==y['excerpt']:return None
    if x.get('digest') and x['digest']==y.get('digest'):return None
    # Captures differing only by status bar, whitespace, a clock or a number
    # are not two independently informative observations.
    strip=lambda v:set(re.findall(r'[一-鿿]{3,}|[a-zA-Z]{4,}',v['excerpt']))
    if len(strip(x)^strip(y))<2:return None
    options=sorted(left[1]&right[1],key=lambda s:(-len(s),s))
    for i,opt in enumerate(options):
        for other in options[i+1:]:
            if (other not in opt and len(opt)+len(other)>=14
                    and opt[:2]!=other[:2]):
                return left[0],opt,other
    return None


def reserve_pairs(rows):
    """Use spare slots only. Index a bounded set, never scan all archive pairs."""
    index=defaultdict(list)
    for row in rows:
        config=configuration(row)
        if config:index[config[0]].append(row)
    for name in sorted(index,key=lambda n:(-max(r['at'] for r in index[n]),n)):
        candidates=sorted(index[name],key=lambda r:(r['at'],r['id']))
        if not 2<=len(candidates)<=12:continue
        matches=[(x,y) for j,y in enumerate(candidates) for x in candidates[:j] if shared_config(x,y)]
        if matches:yield max(matches,key=lambda p:p[1]['at']-p[0]['at'])


# Restrict web-to-web matching to structured credits. A matching domain,
# navigation, search query or repeated tab title cannot establish a topic.
_CREDIT = re.compile(
    r'(?P<title>[^|｜\n]{3,180})[|｜]\s*'
    r'(?P<author>[A-Z][a-z]{1,24}(?: [A-Z][a-z]{1,24}){1,3}|[一-鿿]{2,5})'
    r'\s*(?P<role>著(?:作)?(?=\s|$)|\[[^\]\n]{3,80}\]\s*[|｜]|[|｜]\s*(?:download on |出版))')
_GENERIC_WORDS = set('audiobook collection introduction complete official download illustrated '
                     'international university publishing essential beginners handbook advanced '
                     'guidebook textbook paperback hardcover annotated adventure adventures'.split())


def credit(text):
    m = _CREDIT.match(text)
    if not m or re.search(r'搜索|search\b|results\b|登录|注册|[?？]', text, re.I):
        return
    name = m['author']
    if m['role'].startswith('['):
        alias = m['role'].split(']')[0][1:]
        if sorted(re.findall(r'[a-z一-鿿]+', alias.lower())) != sorted(name.lower().split()):
            return
    quoted = re.search('《([^》]+)》', m['title'])
    title = (quoted[1] if quoted else m['title']).strip()
    if name.lower() in title.lower() or BOILER.search(title):
        return
    terms = {w.lower() for w in re.findall(r'\b[A-Za-z]{8,32}\b|[一-鿿]{4,16}', title)}
    return name, title, terms - _GENERIC_WORDS, m['role'].startswith('著')


def work_link(a, b):
    if not a or not b or a[0] != b[0] or a[3] == b[3]:
        return
    if a[1].lower() in b[1].lower() or b[1].lower() in a[1].lower():
        return
    terms = a[2] & b[2]
    if terms:
        return a[0], max(terms, key=lambda t: (len(t), t))


def work_candidates(pool):
    # One best pair per byline, bounded independently of the number of captures.
    authors = defaultdict(list)
    for r in pool:
        if r['kind'] != 'web':
            continue
        info = credit(r['excerpt'])
        if info and len(authors[info[0]]) < 24:
            authors[info[0]].append((r, info))
    for works in authors.values():
        matches = []
        for j, (y, b) in enumerate(works):
            for x, a in works[:j]:
                if abs(x['at']-y['at']) <= 90000 or not work_link(a, b):
                    continue
                matches.append((x, y))
        if matches:
            yield max(matches, key=lambda p: (max(r['web_days'] for r in p),
                       max(r['at'] for r in p), min(r['at'] for r in p)))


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
        if kind=='web':group.setdefault('web_dates',set()).add(day)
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
        if row['kind']=='web':row['web_days']=len(group['web_dates'])
        buckets[row['kind']][row['day']].append(row)
    # Bound work even for a very large single day, interleave buckets.
    queues=[q for by_day in buckets.values() for q in by_day.values()]
    pool=list(islice((q[i] for i in range(64) for q in queues if i<len(q)),512))
    preferred=priority(pool)
    for by_day in buckets.values():
        for day,q in by_day.items():
            if recent_days is not None and day not in recent_days:
                q=deque(r for r in q if r['kind']!='web' or r['id'] in preferred)
            by_day[day]=deque(sorted(q,key=lambda r:r['id'] not in preferred))
    # One per occupied kind/day per round. No padding with weak records.
    out=[];counts=Counter();historical=Counter()
    # Reserve at most two web slots, preserving the normal historical
    # cross-source slot and the overall 8-web / 32-record budgets.
    for pair in work_candidates(pool):
        out.extend(pair)
        counts['web']+=2
        if recent_days is not None:
            historical['web']+=sum(r['day'] not in recent_days for r in pair)
        ids={r['id'] for r in pair}
        for day,q in buckets['web'].items():
            buckets['web'][day]=deque(r for r in q if r['id'] not in ids)
        break
    historical_web_limit=historical['web']+1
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
                    if recent_days is not None and day not in recent_days and kind=='web':
                        if historical[kind]>=historical_web_limit:continue
                        historical[kind]+=1
                    elif recent_days is not None and day not in recent_days:
                        limit=min(MAX_HISTORY_PER_KIND,RESERVE-recent_counts.get(kind,0))
                        if historical[kind]>=limit:continue
                        historical[kind]+=1
                    out.append(queue.popleft());counts[kind]+=1
        if len(out)==before:break
    selected_ids={r['id'] for r in out}
    reserved=0
    # Recover a non-web counterpart lost to a day quota, without
    # crowding out recency slots or admitting more pages from one site.
    selected_terms=defaultdict(set)
    for item in out:
        for key in anchors(item['excerpt']):
            if topical(key):selected_terms[key].add(item['kind'])
    for item in pool:
        kind=item['kind']
        if len(out)>=CAP or reserved>=RESERVE:break
        if kind=='web' or item['id'] in selected_ids or item['id'] not in preferred or counts[kind]>=16:continue
        if not any(selected_terms.get(key,set())-{kind} for key in anchors(item['excerpt'])):continue
        selected_ids.add(item['id']);out.append(item);counts[kind]+=1;reserved+=1
        if recent_days is not None and item['day'] not in recent_days:historical[kind]+=1
    for pair in reserve_pairs(pool):
        add=[r for r in pair if r['id'] not in selected_ids]
        if not add or len(out)+len(add)>CAP or reserved+len(add)>RESERVE or counts['image']+len(add)>16:continue
        for r in add:
            selected_ids.add(r['id']);out.append(r);counts[r['kind']]+=1;reserved+=1
            if recent_days is not None and r['day'] not in recent_days:historical[r['kind']]+=1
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
    keys_by_row=[set(anchors(r["excerpt"])) for r in rows]
    for j,right in enumerate(rows):
        for i,left in enumerate(rows[:j]):
            if left['id']==right['id'] or left['excerpt']==right['excerpt']:continue
            if left.get('digest') and left['digest']==right.get('digest'):continue
            if left['kind']==right['kind']=='web':
                link=work_link(credit(left['excerpt']),credit(right['excerpt']))
                delta=abs(left['at']-right['at'])
                if not link or delta<=90000:continue
                name,term=link
                note=f'两个不同标题均署名「{name}」，共有主题词「{term}」。'
                for side in (left,right):
                    days=side.get('web_days',1)
                    if days>1:
                        note+=f'《{credit(side["excerpt"])[1][:54]}》在 {days} 个归档日出现。'
                note+='依据标题原文，不能确认阅读、下载或收听。'
                ranked.append(((True,True,0,-len(term),delta,i,j),
                    ('credit',name),dict(first=left,second=right,score=None,reason=note,
                        delta_ms=delta,common_context=[])))
                continue
            if left['kind']==right['kind'] and abs(left['at']-right['at'])<=90000:
                a,b=left['excerpt'],right['excerpt']
                if (a in b or b in a) and not CUES.search(a.replace(b,'') if b in a else b.replace(a,'')):
                    continue
            score=scores.get((i,j))
            if left['kind']==right['kind']=='image':
                delta=abs(left['at']-right['at'])
                if delta<=90000 or score is None:continue
                config=shared_config(left,right)
                if config and score>=60:
                    name,first,second=config
                    note=f'两张截图均出现「{name}」「{first}」「{second}」。仅说明配置文字重合，不能确定选项是否启用或操作是否完成。'
                    ranked.append(((True,False,-score,-len(first+second),delta,i,j),
                                   ('configuration',name),dict(first=left,second=right,score=score,reason=note,delta_ms=delta,
                                   common_context=sorted(set(left.get('context',())) & set(right.get('context',()))))))
                    continue
                # An option by itself is not a topic. A separate substantive
                # title elsewhere remains eligible for ordinary matching.
                if _OPTION.match(shared(left['excerpt'],right['excerpt'])):continue
            compound=keys_by_row[i] & keys_by_row[j]
            anchor=shared(left['excerpt'],right['excerpt'])
            strong,cut=lexical_link(left['excerpt'],right['excerpt'],compound)
            if strong:anchor=strong
            elif anchor.isascii():continue
            # A vector, timing, domain or common app alone never authorizes a link.
            strength=len(anchor.replace(' ',''))
            # A repeated app-trigger caption or identical short utterance
            # in the same recording burst is not independent corroboration.
            if left['kind']==right['kind']=='image' and any(
                    anchor in line and re.search('已打开|已关闭|已启动|已退出',line)
                    for line in left['excerpt'].splitlines()):continue
            if (left['kind']==right['kind'] and left['kind'] in ('note','voice')
                    and abs(left['at']-right['at'])<=90000 and strength<9
                    and not short_action(anchor,left['excerpt'],right['excerpt'],score)
                    and not CUES.search(left['excerpt'].replace(anchor,'')+right['excerpt'].replace(anchor,''))):
                continue
            if anchor and not cut and template_only(anchor,left['excerpt'],right['excerpt']):continue
            if not all(anchor in x['excerpt'].lower() for x in (left,right)):continue
            if cut and (score is None or score<60 or 'image' not in (left['kind'],right['kind'])):continue
            if len(set(anchor))<4 or not bounded_phrase(anchor,left['excerpt'],right['excerpt']):continue
            if strength<5:
                if not short_action(anchor,left['excerpt'],right['excerpt'],score):continue
            elif (strength==5 and score is None) or not topical(anchor):continue
            cross=left['kind']!=right['kind']
            if score is None and not cross:continue
            note='共同词句「'+anchor[:24]+'」'
            if cut:note+='；截图与另一来源的标识不完整或有差异，需核对'
            if score is not None:note+='；本机句向量与字词匹配'
            if 'web' in (left['kind'],right['kind']):note+='；网页仅有采样，不代表阅读'
            if left.get('qualified') or right.get('qualified'):note+='；含条件、转述或否定等线索，立场需核对'
            note+='。只表示措辞相关，是否同一事件、观点或因果未知。'
            delta=abs(left['at']-right['at'])
            ranked.append(((not cross,score is None,-(score or 0),-strength,delta,i,j),
                           anchor,dict(first=left,second=right,score=score,reason=note,delta_ms=delta,
                                common_context=sorted(set(left.get('context',())) & set(right.get('context',()))))))
    out=[];used=Counter();seen=set()
    for _,evidence,pair in sorted(ranked,key=lambda v:v[0]):
        keys=[pair[k]['id'] for k in ('first','second')]
        if any(used[k]>=2 for k in keys):continue
        if evidence in seen:continue
        seen.add(evidence)
        used.update(keys);out.append(pair)
        if len(out)>=5:break
    return out
