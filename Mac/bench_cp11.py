"""CP11. Real BGE Chinese synthetic relevance benchmark (320 labelled queries).

Run --phase calibrate on development projects only, then freeze the chosen
policy and run --phase held-out exactly once without tuning. CPU model and
runtime match bench140_bge_linux.py. No network calls or real records.
"""
import argparse
import contextlib
import hashlib
import json
import shlex
import statistics
import sys
import tempfile
import time
import uuid
from pathlib import Path
from unittest.mock import patch

import bench140_bge_linux as cpu
import test140_memory as base
from fixtures.semantic_cn_v1 import DEV, HELD

api,memory=base.api,base.memory
DATE='2026-12-15'
START=api.bounds(DATE)[0]
TOPICAL_KNOB=(0,.34,.38,.40,.42,.44,.46,.48,.50,.52,.54,.56)


def uid(name,kind):
    return str(uuid.uuid5(uuid.NAMESPACE_URL,'lifelog-cp11-v1/'+name+'/'+kind))


def label(projects):
    case=[]
    for name,web,wp,voice,vp,image,ip in projects:
        p=name+'项目'
        facts=[
            ('literal',f'“{p}”',('note','article','image','voice'),None),
            ('date_source',f'{DATE} {p} 随记',('note',),'note'),
            ('exact',f'{p} {web} 网页',('article',),'article'),
            ('exact',f'{p} {voice} 语音',('voice',),'voice'),
            ('paraphrase',f'{p} {wp} 网页',('article',),'article'),
            ('paraphrase',f'{p} {vp} 语音',('voice',),'voice'),
            ('paraphrase',f'{p} {ip} 截图',('image',),'image'),
            ('missing_fact',f'{p} 航空运营许可证撤销编号 随记',(),None),
            ('wrong_project',f'假{p} {web} 网页',(),None),
            ('wrong_date',f'2099-01-01 {p} 随记',(),None),
            ]
        for label,q,kinds,top in facts:
            case.append(dict(project=name,category=label,query=q,
                             relevant=[uid(name,k) for k in kinds],top=uid(name,top) if top else None))
    return case


def corpus(c,home,projects):
    base.atlas.daily.schema(c)
    sources={}
    for i,(name,web,_,voice,_,image,_) in enumerate(projects):
        for n,(kind,line) in enumerate((('note','按本地证据保留查阅索引。'),
                    ('article',web),('voice',voice),('image',image))):
            txt=f'{name}项目：{line}'
            ident=uid(name,kind)
            t=START+9*3600000+i*60000+n*1000
            media=kind in ('voice','image')
            device='iPhone' if media else 'Mac'
            api.maclog(c,[dict(id=ident,at=t,kind='note' if media else kind,
                              app='docs.example.invalid' if kind=='article' else '',body='' if media else txt)])
            blob=None
            if media:
                blob=f'CP11 dedicated synthetic original {name} {kind}'.encode()
                digest=hashlib.sha256(blob).hexdigest()
                ext='.png' if kind=='image' else '.m4a'
                path=api.raw_path(home,digest,ext)
                path.parent.mkdir(parents=True,exist_ok=True)
                path.write_bytes(blob)
                with c:
                    c.execute('update items set kind=?,device=?,digest=?,ext=? where id=?',
                              (kind,device,digest,ext,ident))
                    c.execute('insert into local_media values(?,?,"done",?,1,0)',
                              (digest,kind,json.dumps(dict(text=txt),ensure_ascii=False)))
            sources[ident]=dict(text=txt,device=device,blob=blob,day=DATE)
    return sources


def provenance(c,home,source,hit):
    if hit['id'] not in source or not hit['text']:
        return False
    orig=source[hit['id']]
    detail=base.search(c,home,item=hit['id'])
    valid=(hit['source']==detail['source'] and orig['device']==hit['device']
           and hit['when'].startswith(orig['day']) and hit['text'] in detail['text']
           and detail['text']==orig['text'])
    if orig['blob'] is not None:
        valid=valid and bool(detail['path']) and not detail['warning'] and Path(detail['path']).read_bytes()==orig['blob']
    return valid


def percentile(values,p):
    values=sorted(values)
    return round(values[max(0,min(len(values)-1,int((len(values)-1)*p)))],3) if values else 0.0


def summarize(rows):
    ds=sum(r['want'] for r in rows)
    unseen=sum(r['returned'] for r in rows)
    hit=sum(r['hit'] for r in rows)
    negatives=[r for r in rows if not r['want']]
    positives=[r for r in rows if r['want']]
    divide=lambda a,b: round(a/b,4) if b else None
    return dict(queries=len(rows),recall_at5=divide(hit,ds),precision_at5=divide(hit,unseen),
                mrr_at5=divide(sum(r['rr'] for r in positives),len(positives)),
                false_hits=sum(r['returned']-r['hit'] for r in rows),
                negatives=len(negatives),negative_false_queries=sum(r['all']>0 for r in negatives),
                reference_accuracy=divide(sum(r['valid_ref'] for r in rows),unseen),
                p50_ms=round(statistics.median(r['ms'] for r in rows),3),
                p95_ms=percentile([r['ms'] for r in rows],.95))


def run_cases(c,home,source,cases,floor,anchor_guard,topical=0.0):
    rows=[]
    with (patch.object(memory,'SEMANTIC_FLOOR',floor),
          patch.object(memory,'ENFORCE_PROJECT_ANCHOR',anchor_guard),
          patch.object(memory,'TOPICAL_FLOOR',topical)):
        for case in cases:
            start=time.perf_counter()
            result=base.search(c,home,case['query'])
            ms=(time.perf_counter()-start)*1000
            refs=result['rows'][:5]
            wanted=set(case['relevant'])
            matches=[i for i,r in enumerate(refs,1) if r['id'] in wanted]
            rows.append(dict(**case,ms=round(ms,4),want=len(wanted),hit=len(matches),
                             returned=len(refs),all=result['count'],rr=(1/matches[0] if matches else 0),
                             valid_ref=sum(provenance(c,home,source,r) for r in refs),
                             hit_refs=[r['id'] for r in refs],scores=[round(r['similarity'],5) for r in refs]))
    return dict(overall=summarize(rows),categories={k:summarize([r for r in rows if r['category']==k])
                      for k in sorted({r['category'] for r in rows})},rows=rows)


def prepare(c,home,source,cases):
    # Same real model output as separate calls. Batching is used for calibration
    # and to avoid repeatedly paying helper process startup; separately measure
    # normal end-to-end latency on a fixed subset without this query cache.
    e=api.events(c,home,DATE,memory_only=True)
    parts={v for row in e for k,v in memory.chunks(memory.content(row))}
    q={memory.intent(case['query'],'全部',api.local(base.CLOCK).date())[0].replace('iphone','').strip(' 的')
       for case in cases if not case['query'].startswith('“')}
    ordered=sorted((parts|q|{memory.topical_query(t) for t in q})-{''})
    encode=time.perf_counter()
    vectors=dict(zip(ordered,memory.embed(ordered)))
    encode_ms=round((time.perf_counter()-encode)*1000,3)
    if len(vectors)!=len(ordered):
        raise RuntimeError('real model did not produce the expected embeddings')
    # Existing production index path, bounded batches. Prevent fake embedding
    # fallback and confirm the cache is complete before scoring.
    with patch.object(memory,'embed',side_effect=lambda texts:[vectors[t] for t in texts]):
        for _ in range(8):
            state=base.search(c,home,mode='update')
            if state['ready']==state['total']:
                break
        else:raise RuntimeError('index did not finish in eight updates')
    return vectors,dict(vector_count=len(vectors),corpus_chunks=state['ready'],batch_embedding_ms=encode_ms)


def attach(model,path):
    for name,val in cpu.HASHES.items():
        if cpu.sha(model/name)!=val:
            raise ValueError('model integrity failed: '+name)
        (path/name).symlink_to(model/name)
    builder=path/'Embed'
    builder.write_text(f'#!/bin/sh\nexec {shlex.quote(sys.executable)} -B '+
                       f'{shlex.quote(str(Path(cpu.__file__).resolve()))} --embed "$1"\n')
    builder.chmod(0o500)


def phase(args):
    dev,held=label(DEV),label(HELD)
    both=dev+held
    if (len(both)!=320 or len({c['query'] for c in both})!=320 or
        {c['project'] for c in dev}&{c['project'] for c in held}):
        raise ValueError('project and query split are not independent')
    projects,cases=(DEV,dev) if args.phase=='calibrate' else (HELD,held)
    fixture_digest=hashlib.sha256(json.dumps(both,sort_keys=True,ensure_ascii=False).encode()).hexdigest()
    cpu.runtime()
    with tempfile.TemporaryDirectory(prefix='lifelog-cp11-') as t, patch.object(api,'now',return_value=base.CLOCK):
        root=Path(t)
        attach(args.model_dir.resolve(),root)
        home=root/'vault'
        with patch.object(memory,'MODEL',root), api.database(home) as c:
            source=corpus(c,home,projects)
            vectors,counts=prepare(c,home,source,cases)
            def cached(texts):return [vectors[str(t)] for t in texts]
            with patch.object(memory,'embed',side_effect=cached):
                if args.phase=='calibrate':
                    runs=[]
                    options=[(.44,False,0)]+[(.44,True,t) for t in TOPICAL_KNOB]
                    for floor,gate,topical in options:
                        tested=run_cases(c,home,source,cases,floor,gate,topical)
                        m,p=tested['overall'],tested['categories']['paraphrase']
                        runs.append(dict(floor=floor,anchor_guard=gate,topical_floor=topical,
                                         overall=m,paraphrases=p))
                    base_score=next(x['paraphrases']['recall_at5'] for x in runs
                                    if x['floor']==.44 and not x['anchor_guard'])
                    # Preserve at least 98% of baseline development paraphrase recall;
                    # among such configurations, minimize false associations.
                    viable=[x for x in runs if x['paraphrases']['recall_at5']>=.98*base_score]
                    winner=min(viable,key=lambda x:(x['overall']['false_hits'],
                                                    -x['overall']['recall_at5'],
                                                    -x['overall']['mrr_at5'],
                                                    not x['anchor_guard'],x['topical_floor']))
                    print(json.dumps(dict(phase=args.phase,split=counts,fixture_digest=fixture_digest,
                                          runs=runs,frozen=winner),ensure_ascii=False,indent=2))
                    return 0
                frozen=json.loads(args.policy.read_text())['frozen']
                if fixture_digest!=json.loads(args.policy.read_text())['fixture_digest']:
                    raise ValueError('frozen policy refers to a different label set')
                old=run_cases(c,home,source,cases,.44,False)
                new=run_cases(c,home,source,cases,frozen['floor'],frozen['anchor_guard'],frozen['topical_floor'])
            # Six deterministic production-like warm-index queries with actual
            # per-query CPU helper launch; this is not native Mac timing.
            subset=cases[2:8]
            latency=run_cases(c,home,source,subset,frozen['floor'],frozen['anchor_guard'],frozen['topical_floor'])['overall']
    print(json.dumps(dict(phase=args.phase,fixture_digest=fixture_digest,labels=len(both),
                          projects=dict(development=len(DEV),held_out=len(HELD)),
                          calibration_queries=len(dev),held_out_queries=len(held),
                          runtime=dict(onnx='1.32.0',model_revision=cpu.REVISION,
                                       method='real BGE CPU adapter, batched query vectors for scoring'),
                          split=counts,frozen=frozen,baseline=old,proposed=new,
                          end_to_end_warm_index=latency),ensure_ascii=False,indent=2))
    return 0


if __name__=='__main__':
    sys.addaudithook(cpu.forbid_network)
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--model-dir',type=Path,required=True)
    parser.add_argument('--phase',choices=('calibrate','held-out'),required=True)
    parser.add_argument('--policy',type=Path)
    args=parser.parse_args()
    if args.phase=='held-out' and not args.policy:
        parser.error('--held-out requires a previously frozen --policy')
    sys.exit(phase(args))
