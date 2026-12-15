"""Bounded, evidence-first local conversation synthesis. Captured text is data only."""
import re
from collections import Counter

KINDS = {'note':'随记', 'voice':'语音转写', 'image':'截图识别',
         'article':'外部文章', 'share':'分享内容'}
MAX_PICK = 32
MAX_TEXT = 384_000
MAX_GROUPS = 4
QUERY = (r'主要变化是什么|主要有哪些变化|发生了哪些变化|'
         r'反复(?:在)?(?:想|思考|考虑)|经常(?:想|提到|关注)|'
         r'观点.{0,10}(?:变化|改变|前后|演变|变了|怎么变)|(?:理解|看法|想法).{0,9}(?:变化|改变|前后|演变|变了|怎么变)|'
         r'做过.{0,4}(?:决定|决策)|(?:决定|决策).{0,5}(?:记录|有哪些)|'
         r'(?:证据|记录).{0,12}(?:支持|反对|反驳)|(?:支持|反对|反驳).{0,12}(?:证据|记录)|'
         r'干预.{0,9}(?:前后|效果|有没有用|观察)|复盘.{0,7}(?:想法|决定)')
DECISION = re.compile(r'决定|决策|取消|改为|改成|不再|不打算|原先|原计划|曾计划')
STANCE = re.compile(r'认为|觉得|倾向|看法|观点|不认同|改成|改为|原先|反对')
REPEATED = re.compile(r'反复|经常|重复|持续关注')
CONDITION = re.compile(r'如果|只有|除非|前提|仍然|不过|但是|不|尚未|未知|可能|条件|例外')
QUESTION_TOPIC = re.compile(r'(?:关于|围绕|对(?:于)?)([\u3400-\u9fffA-Za-z0-9 _-]{2,48}?)(?=的(?:理解|观点|想法|看法|决定|认识)|(?:有)?(?:哪些|有什么|有没有)|[，。；！？?,]|$)')


def focus(question):
    if not re.search(QUERY,question):
        return None
    term=QUESTION_TOPIC.search(question)
    subject=(term[1].strip() if term else '')
    # Strip punctuation/time phrases rather than silently applying a fuzzy match
    # to an explicit subject. Unrecognized broad wording stays partial.
    subject=re.split(r'前后|最近|过去|怎么|如何|有哪些|变了',subject)[0].strip('的 ')
    if re.search(r'假设|支持|反驳',question):
        named=re.search(r'(?:关于|围绕|针对)([\w -]{2,40}?)(?:的)?(?:研究)?假设',question)
        if not named:named=re.search(r'假设[：:「“《]([\w -]{2,40})',question)
        if named:subject=named[1].strip(' 的')
    mode=('decisions' if '决定' in question or '决策' in question else
          'research' if re.search(r'支持|反对|反驳|干预|因果|假设',question) else
          'recurrence' if REPEATED.search(question) else 'perspective')
    return dict(mode=mode,subject=subject[:40])


def pick(points):
    """Retain oldest and newest eligible samples per source; never scan a vault."""
    groups={}
    for r in points:groups.setdefault(r['kind'],[]).append(r)
    quota=MAX_PICK//max(len(groups),1)
    result={}
    for rows in groups.values():
        ordered=sorted(rows,key=lambda e:(e['start_ms'],e['id']))
        for row in ordered[:quota//2]+ordered[-(quota-quota//2):]:
            result[row['id']]=row
    return sorted(result.values(),key=lambda e:(e['start_ms'],e['id']))



def matching_candidates(con,points,focus_,stats):
    """Grep the named subject only within already allowed bounded identifiers.
    Materialize excerpts only from the final shortlist, after gating again.
    """
    if not focus_ or not focus_['subject'] or not points:return points
    text=focus_['subject'].lower()
    rec=stats.table_exists(con,'recognition_jobs'); media=stats.table_exists(con,'local_media')
    hay="CASE WHEN r.state='纠正' AND r.correction!='' THEN r.correction ELSE coalesce(i.body,'')||char(10)||coalesce(t.content,'')"
    joins=" LEFT JOIN ll_review r ON r.id=i.id LEFT JOIN texts t ON t.id=i.id"
    if media:
        joins+=" LEFT JOIN local_media lm ON lm.hash=i.digest AND lm.kind=i.kind AND lm.state='done'"
        hay+="||char(10)||coalesce(json_extract(lm.payload,'$.text'),'')"
    if rec:
        joins+=" LEFT JOIN recognition_jobs j ON j.item=i.id AND j.digest=i.digest AND j.ext=i.ext AND j.state='done'"
        hay+="||char(10)||coalesce(j.result,'')"
    matched=set()
    for start in range(0,len(points),128):
        ids=[row['id'] for row in points[start:start+128]]
        base="SELECT i.id FROM items i"+joins+" WHERE i.id IN ("+','.join('?' for _ in ids)+")"
        matched.update(r[0] for r in con.execute(base+" AND instr(lower("+hay+" END),?)>0",ids+[text]))
    return [r for r in points if r['id'] in matched]

def choose(raw, focus_, kind, clip):
    if focus_ and focus_['subject'] and focus_['subject'].casefold() not in raw.casefold():
        return None
    if not focus_:return clip(raw)
    if focus_['mode']=='research' and not focus_['subject']:return None
    if not clip(raw):return None  # applies Atlas instruction and complete-sentence guard
    units=[x.strip() for x in re.split(r'(?<=[。！？!?])|[\r\n]+',raw) if x.strip()]
    scored=[]
    for j,unit in enumerate(units):
        if not 4<=len(unit)<=240:continue
        if focus_['subject'] and focus_['subject'].casefold() not in unit.casefold():continue
        if focus_['mode']=='decisions' and (kind not in ('note','voice') or not (DECISION.search(unit) or re.search('收到|落实|已经|完成|后来|结果|开始|取消',unit))):continue
        if focus_['mode']=='perspective' and not (STANCE.search(unit) or DECISION.search(unit) or re.search('改变|调整|后来',unit)):continue
        if focus_['mode']=='recurrence' and not focus_['subject'] and not STANCE.search(unit) and not DECISION.search(unit) and not re.search('是否|为什么|怎么|[？?]',unit):
            continue
        linked=unit
        for n in (j+1,j-1):
            if not 0<=n<len(units) or not CONDITION.search(units[n]):continue
            variant=unit+units[n] if n>j else units[n]+unit
            if len(variant)<=240 and variant in raw:
                linked=variant;break
        scored.append((int(bool(DECISION.search(linked) or STANCE.search(linked))),-j,linked))
    return max(scored)[2] if scored else None


def select(c,home,api,stats,points,focus_,clip,understanding,model,limit):
    """Use live L0/L1, prefer a validated L2 raw span only for unspecific recaps."""
    meaning=model.local_module("meaning")
    picks=[];unrecognized=0;already=set()
    for point in pick(points):
        data=understanding.extract(c,home,api,stats,point['id'],day=point['day'])
        if not data:continue
        root,raw,method,channel,fp=data
        kind=point['kind']
        if not raw:
            if kind in ('voice','image'):unrecognized+=1
            continue
        if len(raw)>MAX_TEXT:continue  # never use clipped partial clauses as complete evidence
        # Duplicate captures from the same day aren't independent observations.
        unique=(point['day'],root['app'],kind,understanding.sha(raw))
        if unique in already:continue
        already.add(unique)
        quote=choose(raw,focus_,kind,clip)
        if not quote:continue
        if focus_ is None and quote in raw:
            after=raw[raw.find(quote)+len(quote):]
            next_=re.match(r'([^。！？!?\r\n]{4,220}[。！？!?])',after)
            if next_ and CONDITION.search(next_[1]) and len(quote+next_[1])<=240:
                quote+=next_[1]
        selected='原文'
        # Materialize only spans that can be replayed from the live input.
        # Never replace a condition-bearing quote by only part of it.
        for h in meaning.pages(c,data):
            part=h['quote'].strip()
            if not 4<=len(part)<=240 or not choose(part,focus_,kind,clip):continue
            if CONDITION.search(quote) and quote not in part:continue
            if not focus_ and clip(raw)!=quote and quote not in part:continue
            quote=part;selected='本地模型选段';break
        label=('用户更正' if channel=='correction' else
               '语音转写 · 说话人未核' if kind=='voice' else
               '截图识别 · 内容未人工核对' if kind=='image' else
               '外部来源，不等于用户观点' if kind in ('article','share') else '随记原文')
        pos=raw.find(quote)
        timestamp=api.string_at(point['start_ms'])[:16]
        picks.append(dict(kind=kind,day=point['day'],quote=quote,ref=point['id'],label=label,
                          origin=selected,when=timestamp,device=point['device'],fingerprint=fp,
                          first=pos,through=pos+len(quote) if pos>=0 else None))
    # Preserve both ends of the timeline; otherwise ensure diverse sources.
    if focus_:
        picked=(picks[:(limit+1)//2]+picks[-(limit//2):]) if len(picks)>limit and limit>=2 else picks[:limit]
    else:
        first_by_kind={r['kind']:r for r in picks}
        picked=sorted(first_by_kind.values(),key=lambda r:(r['kind'] not in ('note','voice'),r['when']))[:limit]
        included={r['ref'] for r in picked}
        picked += [r for r in reversed(picks) if r['ref'] not in included][:max(limit-len(picked),0)]
    picked.sort(key=lambda r:(r['when'],r['ref']))
    return picked,dict(visible=len(points),sampled=min(len(points),MAX_PICK),unrecognized=unrecognized,
                       local_model_excerpts=sum(r['origin']=='本地模型选段' for r in picked))


def summary(rows,focus_,info,first_claim):
    if not rows:
        return '', '所选范围没有足以回查的文字依据；若有时长，仍可单独核对。',
    counts=Counter(r['kind'] for r in rows)
    types='、'.join(KINDS[k] for k in counts)
    if focus_:
        headline={'decisions':'这些原文提到了决定或变更，不表示决定已执行。',
                  'recurrence':'下面是多天留下的主题线索，不等于已确认反复思考过。',
                  'perspective':'下面按记录时间保留不同说法；不以新说法覆盖过去。',
                  'research':'下面是相关证据线索；不能从并列记录确定影响或因果。'}[focus_['mode']]
    else:
        headline='除了应用前台记录，还可回查这些内容：'+types+'。'
    paragraphs=[]
    for i,row in enumerate(rows,first_claim):
        when=row['when'] if first_claim==1 else row['when'][5:]
        paragraphs.append(f"{when} · {row['label']}\n「{row['quote']}」 [{i}]")
    limits='这是根据可回查原文整理的部分回顾，不判断行为目的，也不代表完整记录。'
    if info['unrecognized']:limits+='部分图片或语音尚无可用识别文字。'
    if info['local_model_excerpts']:limits+='其中部分原文由本地模型选段，未据此生成新事实。'
    return headline+'\n\n'+'\n\n'.join(paragraphs),limits
