"""Pinned Qwen long-evidence stage comparison. Synthetic inputs, offline by design.

The target is preservation of labeled ORIGINAL evidence, not proof that a model
understands or generated a faithful open-ended summary. Use an untouched holdout
only after recording the candidate implementation/fixture digests.
"""
from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import os
import platform
import resource
from pathlib import Path
import sqlite3
import statistics
import tempfile
import time

import bench_cp36_qwen as prior
from WorkerSource import understanding_model as model

POLICY_FILE=Path(model.__file__)
EVAL_PAGE_LIMIT=24

def load_policy(path,digest):
    if prior.sha(path)!=digest:raise ValueError('baseline source hash mismatch')
    spec=importlib.util.spec_from_file_location('baseline_v3',path)
    base=importlib.util.module_from_spec(spec);spec.loader.exec_module(base)
    return base

def io_chars():
    try:
        blocks=dict(line.split(':',1) for line in Path('/proc/self/io').read_text().splitlines())
        return int(blocks['rchar']),int(blocks['read_bytes'])
    except (ValueError,FileNotFoundError,KeyError):return None,None

def import_documents(path,sha):
    raw=path.read_bytes()
    if hashlib.sha256(raw).hexdigest()!=sha:raise ValueError('fixture hash mismatch')
    docs=[]
    for line in raw.splitlines():
        item=json.loads(line)
        if isinstance(item,dict):
            item=[item['id'],item['source'],item.get('category','long-independent'),
                  item['text'],[a['exact'] for a in item['anchors']]]
        ident,source,cat,body,marks=item
        if source not in prior.SOURCE_TYPES or not cat or not body or len(set(marks))!=len(marks):
            raise ValueError('not a bounded labeled document')
        if any(not code or code not in body for code in marks):raise ValueError('bad fixture anchor')
        docs.append(item)
    if not docs or len({d[0] for d in docs})!=len(docs):raise ValueError('missing or duplicate fixtures')
    return docs

def run_profile(doc,launch,profile,baseline):
    ident,source,category,text,phrases=doc
    kind,channel=prior.SOURCE_TYPES[source];rules=model.local_module('understandings')
    root={'record_kind':kind}
    use_v3=profile=='baseline'
    engine=baseline if use_v3 else model
    evidence=[];pages=[];visible=set();offset=0
    connection=sqlite3.connect(':memory:')
    connection.execute("""CREATE TABLE ll_qwen_spans_v1(ref TEXT,offset INTEGER,input_sha256 TEXT,
                       policy TEXT,weights TEXT,runtime TEXT,payload TEXT)""")
    try:
        for _ in range(EVAL_PAGE_LIMIT):
            rows,nxt,status=(engine.window if use_v3 else model.semantic_window)(text,offset)
            r={'offset':offset,'next_offset':nxt,'window':status,'candidates':len(rows),'requests':[]}
            if status=='ready':
                visible.update(i for i,p in enumerate(phrases) if any(p in row[2] for row in rows))
                def execute(inputs):
                    try:
                        raw,elapsed,first,size=launch(inputs,engine)
                    except (TimeoutError,ValueError,UnicodeError) as err:
                        r['requests'].append(dict(stage=getattr(inputs,'stage','v3_or_short'),error=type(err).__name__))
                        raise
                    r['requests'].append(dict(stage=getattr(inputs,'stage','v3_or_short'),seconds=elapsed,
                                              first_stdout_seconds=first,model=size,original_stdout=raw.decode('utf-8','replace')))
                    return raw
                try:
                    if profile in ('integrity','hybrid'):
                        chosen,ledger=model.infer_page(execute,rows,ident,root,channel,rules)
                    else:
                        chosen=engine.validate(execute(rows),rows,ident,root,channel,rules)
                        ledger=dict(rows=[],review_passes=1,unchecked_semantics=True,
                                    complete_meaning_claimed=False)
                    r['result']='selected' if chosen else 'empty_selection'
                    r['selected_spans']=[e['span'] for e in chosen]
                    if profile in ('segmented-links','integrity','hybrid'):
                        r['structure']=model.document_structure(connection,ident,'fixture',text,offset,nxt,chosen,ledger)
                        r['integrity']=ledger
                        stripped=[{k:v for k,v in e.items() if k!='quote'} for e in chosen]
                        connection.execute("INSERT INTO ll_qwen_spans_v1 VALUES(?,?,?,?,?,?,?)",
                                     (ident,offset,'fixture',model.VERSION,model.WEIGHT_SHA,model.RUNTIME_SHA,
                                      json.dumps(dict(evidence=stripped,next_offset=nxt,integrity=ledger),ensure_ascii=False)))
                    evidence.extend(chosen)
                except (TimeoutError,ValueError,UnicodeError) as error:r['result']=type(error).__name__
            pages.append(r)
            if nxt is None:break
            if nxt<=offset:raise ValueError('cursor did not advance')
            offset=nxt
    finally:connection.close()
    kept=[p for p in phrases if any(p in e['quote'] for e in evidence)]
    exact=sum(e['quote']==text[slice(*e['span'])] and e['ref']==ident for e in evidence)
    return dict(id=ident,source=source,category=category,expected=len(phrases),visible_in_windows=len(visible),
                retained=len(kept),omitted=[i for i,p in enumerate(phrases) if p not in kept],
                fragments=len(evidence),exact_matches=exact,unbacked_generated_text=len(evidence)-exact,
                source_attribution_matches=sum(e['attribution'] in prior.expected_author(source,e['quote']) for e in evidence),
                specific_asserted_author_matches_not_measured=True,
                expected_refusal=not phrases,correct_refusal=not phrases and not evidence and
                    all(p.get('result') in ('empty_selection',None) for p in pages),
                pages=pages,bounded_to_24_pages=pages[-1]['next_offset'] is not None)

def summarize(rows,metadata):
    n=lambda k:sum(r[k] for r in rows)
    requests=[x for r in rows for p in r['pages'] for x in p['requests']]
    elapsed=[x['seconds'] for x in requests if 'seconds' in x]
    cold=[r['pages'][0]['requests'][0] for r in rows if r['pages'] and r['pages'][0]['requests']]
    expected=n('expected');retained=n('retained')
    return dict(metadata,documents=len(rows),retained=retained,expected=expected,
                preservation=retained/expected if expected else None,not_visible_in_candidate_windows=expected-n('visible_in_windows'),
                quotes_exact=n('exact_matches'),quotes=n('fragments'),unbacked_generated_text=n('unbacked_generated_text'),
                source_attribution_matches=n('source_attribution_matches'),refusal_correct=n('correct_refusal'),
                refusal_cases=n('expected_refusal'),requests_attempted=len(requests),requests_with_timing=len(elapsed),
                requests_failed=len(requests)-len(elapsed),total_inference_seconds=sum(elapsed),
                seconds_per_request_median=statistics.median(elapsed) if elapsed else None,
                first_process_seconds=[x.get('seconds') for x in cold],
                peak_child_rss_kib_process_high_water=resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss,
                limitation='字面锚点保留率及引文回查，不代表事实核验、作者身份核验、生成总结或 Mac 验收')

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--fixture',type=Path,required=True)
    p.add_argument('--fixture-sha',required=True)
    p.add_argument('--profile',choices=('baseline','segmented','segmented-links','integrity','hybrid'),required=True)
    p.add_argument('--size',choices=tuple(prior.WEIGHTS),required=True)
    p.add_argument('--weights',type=Path,required=True)
    p.add_argument('--archive',type=Path,required=True)
    p.add_argument('--output',type=Path,required=True)
    p.add_argument('--baseline-source',type=Path)
    p.add_argument('--baseline-sha')
    p.add_argument('--recheck-4b-weights',type=Path)
    a=p.parse_args()
    if a.profile=='baseline' and (not a.baseline_source or not a.baseline_sha):p.error('pin the baseline code file')
    if a.profile=='hybrid' and (a.size!='1.7B' or not a.recheck_4b_weights):p.error('hybrid: 1.7B primary and separately pinned 4B recheck')
    expected=prior.WEIGHTS[a.size]
    w=a.weights.resolve(strict=True)
    if (w.stat().st_size,prior.sha(w))!=expected:raise ValueError('model checksum mismatch')
    four=None
    if a.profile=='hybrid':
        four=a.recheck_4b_weights.resolve(strict=True)
        if (four.stat().st_size,prior.sha(four))!=prior.WEIGHTS['4B']:raise ValueError('4B checksum mismatch')
    docs=import_documents(a.fixture,a.fixture_sha)
    baseline=load_policy(a.baseline_source,a.baseline_sha) if a.profile=='baseline' else None
    meta=dict(fixture_sha256=a.fixture_sha,policy=(baseline or model).VERSION,
              policy_source_sha256=a.baseline_sha if baseline else prior.sha(POLICY_FILE),profile=a.profile,
              platform=platform.platform(),model=a.size,weight_sha256=expected[1],runtime_sha256=prior.RUNTIME,
              recheck_model_sha256=prior.WEIGHTS['4B'][1] if four else expected[1],
              document_count=len(docs),offline='socket syscalls denied, synthetic data only')
    manifest=a.output.with_suffix('.manifest.json')
    if manifest.exists():
        if json.loads(manifest.read_text())!=meta:raise ValueError('cannot resume mismatched run')
    else:
        with manifest.open('x',encoding='utf-8') as fd:json.dump(meta,fd,ensure_ascii=False,indent=2)
    done=[json.loads(line) for line in a.output.read_text().splitlines()] if a.output.exists() else []
    if [v['id'] for v in done]!=[x[0] for x in docs[:len(done)]]:raise ValueError('resume must match exact prefix')
    prior.block_network()
    with tempfile.TemporaryDirectory(prefix='lifelog-cp40-r1-') as tmp,a.output.open('a',encoding='utf-8') as output:
        work=Path(tmp).resolve();exe=prior.runtime_files(a.archive.resolve(),work)
        def launch(page,engine):
            use_four=four and getattr(page,'stage',None)=='recheck'
            raw,elapsed,first=prior.run_page(exe,four if use_four else w,work,page,engine=engine)
            return raw,elapsed,first,'4B' if use_four else a.size
        for doc in docs[len(done):]:
            start=time.monotonic()
            item=run_profile(doc,launch,a.profile,baseline)
            item['document_seconds']=round(time.monotonic()-start,3)
            done.append(item)
            output.write(json.dumps(item,ensure_ascii=False)+'\n');output.flush();os.fsync(output.fileno())
            print(item['id'],item['retained'],item['expected'],flush=True)
    report=summarize(done,meta)
    a.output.with_suffix('.summary.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n')
    print(json.dumps(report,ensure_ascii=False,indent=2))

if __name__=='__main__':main()
