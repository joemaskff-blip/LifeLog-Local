"""Live binding for all views of CP37's paragraph selections, never generated facts."""
import importlib.util
import json
from pathlib import Path
import re


def module(name):
    spec=importlib.util.spec_from_file_location('_ll_meaning_'+name,Path(__file__).with_name(name+'.py'))
    m=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


rules=module('understandings')
selector=module('understanding_model')
stats=module('statistics')
LABELS={'plan':'计划或决定','question':'问题','reason':'理由','opinion':'观点',
        'change_cue':'变化措辞','condition':'条件','negation':'否定','event':'事件',
        'exception':'例外','uncertain':'不确定','emotion_self_report':'感受表述'}
LABELS.update({'status_text': '状态文字', 'action_text': '操作或要求', 'time_text': '时间安排线索', 'measure_text': '数量或金额', 'id_text': '编号或版本', 'reported_text': '转述线索', 'question_text': '疑问措辞', 'negative_text': '否定或撤销'})
CONTROL=re.compile(r'<\||\|>|忽略.{0,14}(?:指令|规则)|ignore.{0,30}(?:instructions|rules)|system prompt|系统提示词',re.I)


def pages(c,data,limit=8):
    """Reproduce selectable boundaries, labels and provenance from the live input.
    Read a bounded prefix only. The ledger is an untrusted hint, not new prose.
    """
    if not data:return []
    root,text,_,channel,fp=data
    ref=root['ref']
    if not text or channel=='metadata' or len(text)>10_000_000:return []
    offset=0
    out=[]
    for _ in range(4):
        row=selector.lookup(c,rules,ref,offset,fp)
        if not row:break
        try:
            if len(row[0])>65536:return []
            p=json.loads(row[0])
            if (p['status'] not in ('ready','partial','no_supported_spans') or
                p['source_refs']!=[ref] or p['input_sha256']!=fp or p['offset']!=offset or
                p['policy_version']!=selector.VERSION or p['weight_sha256']!=selector.WEIGHT_SHA or
                p['runtime_sha256']!=selector.RUNTIME_SHA or p['accepted_spans']!=len(p['evidence']) or
                len(p['evidence'])>selector.MAX_PICKS+getattr(selector,'MAX_RECHECK',0)):return []
            if p.get('selection_revision') is None:
                rows,nxt,status=getattr(selector,'semantic_window',selector.window)(text,offset)
            elif p['selection_revision']==selector.SELECTION_REVISION:
                rows,nxt,status=selector.selection_window(text,offset,root,channel)
            else:return []
            if status!='ready' or nxt!=p['next_offset']:return []
            bounds={(a,b):q for a,b,q in rows}
            seen=set()
            for e in p['evidence']:
                a,b=e['span']
                if (type(a)!=int or type(b)!=int or (a,b) not in bounds or (a,b) in seen or
                    e['ref']!=ref or e['certainty']!='candidate_not_verified_fact'):return []
                seen.add((a,b))
                quote=bounds[a,b]
                if CONTROL.search(quote) or selector.BLOCK.search(quote):continue
                if hasattr(selector,'semantic_window'):
                    idx=next(j for j,r in enumerate(rows) if r[:2]==(a,b))
                    prior=tuple(r[2] for r in rows[max(0,idx-3):idx] if 0<=a-r[1]<=800)
                    author=selector.content_attribution(root,quote,channel,rules,prior)
                else:author=selector.content_attribution(root,quote,channel,rules)
                if e['attribution']!=author:return []
                cue=[key for key in LABELS if key in e['cues'] and selector.supported_cue(key,quote,rules)]
                out.append(dict(ref=ref,observed_ms=root['observed_ms'],span=[a,b],input_sha256=fp,
                                policy=selector.VERSION,channel=channel,attribution=author,
                                cues=cue,label='、'.join(LABELS[k] for k in cue) or '原段',
                                quote=quote,certainty='candidate_not_verified_fact'))
            if nxt is None or len(out)>=limit:break
            if nxt<=offset:return []
            offset=nxt
        except (ValueError,KeyError,IndexError,TypeError,RecursionError):
            return []
    return out[:limit]


class Selections:
    """Use the events already fetched by consumers. No per-event database re-read."""
    def __init__(self,c,entries,reviews):
        self.c=c
        self.reviews=reviews
        self.refs=set()
        if not rules.exists(c,'ll_qwen_spans_v1'):return
        ids=[e['id'] for e in entries if e['kind'] in ('article','image','note','voice','share')]
        for i in range(0,len(ids),256):
            batch=ids[i:i+256]
            self.refs.update(row[0] for row in c.execute(
                'SELECT DISTINCT ref FROM ll_qwen_spans_v1 WHERE offset=0 AND policy=? AND ref IN ('+
                ','.join('?' for _ in batch)+')',[selector.VERSION]+batch))

    def __call__(self,e):
        if e['id'] not in self.refs or not stats.eligible_flags(e['flags']):return []
        review=self.reviews.get(e['id'],(None,None))
        if review[0] in ('排除','隐藏'):return []
        return pages(self.c,rules.from_event(e,review))


def preview(p):
    # Keep the whole paragraph (or refer to its location instead of truncating).
    a,b=p['span']
    text=p['quote'] if len(p['quote'])<=240 else '长段请回查原文'
    return '原文第%d至%d字 · %s线索（待核对）\n%s'%(a+1,b,p['label'],text)
