"""Pinned real CPU models; synthetic documents only; no network or auto downloads.

Run once on development, then once on the sealed held data per model. Per-document
markers are checked under the same literal span/provenance validator as production.
This is extraction coverage, not free-formed answer quality or Apple device latency.
"""
from __future__ import annotations
import argparse
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import platform
import re
import resource
import select
import shutil
import statistics
import subprocess
import tarfile
import tempfile
import time

from cp17_offline_linux import block_network
from WorkerSource import understanding_model as selector

RUNTIME = 'a90ce9079e39e85fda069ed8241b199837eccc8d5f6462f3a6ad73376cc55440'
WEIGHTS = {'1.7B': (1282439584,selector.WEIGHT_SHA),
           '4B': (2497280256,'7485fe6f11af29433bc51cab58009521f205840f5b4ae3a32fa7f92e8534fdf5')}
BASE_POLICY = "40ad4d0a05fb44f431b3f3191ac5677bfb7434d9fc69a41741e956f97bdb4c7e"
SEALED = {'development':'62016bc7cb4a43484ad646c9644285941d4c9fc815e356657aacebbcf10569b7',
          'held':'c4e607769050f41cf46aab6b800b2272d77cbf04c7fab156592dd904c9d3f699'}
SOURCE_TYPES = {'note':('note','body'),'asr':('voice','asr'),'ocr':('image','ocr'),'article':('article','body')}


def sha(path):
    with path.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()


def read_fixture(split):
    raw=(Path(__file__).parent/'fixtures'/f'cp36_understanding_{split}.jsonl').read_bytes()
    if hashlib.sha256(raw).hexdigest()!=SEALED[split]:raise ValueError('evaluation fixture hash mismatch')
    docs=[json.loads(line) for line in raw.splitlines()]
    if len(docs)!={'development':20,'held':80}[split]:raise ValueError('evaluation count mismatch')
    ids=set()
    for ident,source,cat,document,phrases in docs:
        if not ident.startswith('dev-' if split=='development' else 'held-') or ident in ids or source not in SOURCE_TYPES:
            raise ValueError('duplicate or invalid fixture metadata')
        if not cat or not document or len(set(phrases))!=len(phrases) or any(not p or p not in document for p in phrases):
            raise ValueError('invalid fixture evidence')
        ids.add(ident)
    return docs


def baseline_policy(work):
    rev='d1ae2fe48d8a573c2c28a80c0944ed308ae6fe52'
    path='Mac/WorkerSource/understanding_model.py'
    source=subprocess.check_output(['git','show',rev+':'+path],cwd=Path(__file__).resolve().parents[1])
    if hashlib.sha256(source).hexdigest()!=BASE_POLICY:
        raise ValueError('did not load the exact pinned pre-CP36 selector')
    file=work/'baseline-understanding-model.py'
    file.write_bytes(source)
    spec=importlib.util.spec_from_file_location('historical_selector',file)
    mod=importlib.util.module_from_spec(spec);spec.loader.exec_module(mod)
    return mod


def runtime_files(archive,work):
    if archive.stat().st_size!=24236685 or sha(archive)!=RUNTIME:raise ValueError('not the pinned CPU runtime')
    links=[]
    with tarfile.open(archive,'r:gz') as t:
        for a in t:
            parts=a.name.split('/')
            if len(parts)!=2 or not (parts[1]=='llama-completion' or re.fullmatch(r'lib[A-Za-z0-9_+-]+\.so(?:\.[\d.]+)?',parts[1])):
                continue
            path=work/parts[1]
            if os.path.lexists(path) or a.size>150_000_000:raise ValueError('invalid runtime member')
            if a.issym():
                if not re.fullmatch(r'lib[A-Za-z0-9_+-]+\.so(?:\.[\d.]+)?',a.linkname):raise ValueError('invalid runtime alias')
                links.append((path,a.linkname))
            elif a.isfile():
                with t.extractfile(a) as src,path.open('xb') as dst:shutil.copyfileobj(src,dst)
                path.chmod(0o500)
            else:raise ValueError('unexpected runtime member')
    for path,target in links:path.symlink_to(target)
    for path,_ in links:
        if not path.resolve(strict=True).is_file() or path.resolve().parent!=work:raise ValueError('runtime alias escaped')
    exe=work/'llama-completion'
    if not exe.is_file() or exe.is_symlink():raise ValueError('runtime launcher missing')
    return exe


def run_page(exe,weights,work,rows,engine=selector):
    env={'PATH':'/usr/bin:/bin','HOME':str(work),'TMPDIR':str(work),'LD_LIBRARY_PATH':str(work),
         'LC_ALL':'C.UTF-8'}
    with tempfile.NamedTemporaryFile(mode='w',encoding='utf-8',dir=work,prefix='prompt-') as f:
        f.write(engine.prepare_prompt(rows));f.flush()
        cmd=[str(exe),'--offline','--device','none','--no-op-offload','--fit','off',
             '-m',str(weights),'-t','2','-tb','2','-ngl','0','-c','4096','-n',str(getattr(engine,'OUTPUT_TOKENS',240)),
             '--temp','0','--seed','48','--no-warmup','--no-conversation','--no-display-prompt',
             '--color','off','--grammar',engine.GRAMMAR,'-f',f.name]
        start=time.monotonic();first=None;out=bytearray()
        with subprocess.Popen(cmd,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,
                              stdin=subprocess.DEVNULL,cwd=work,env=env) as proc:
            try:
                while True:
                    left=60-(time.monotonic()-start)
                    if left<=0 or not select.select([proc.stdout],[],[],left)[0]:
                        raise TimeoutError('model page exceeded 60s including load')
                    buf=os.read(proc.stdout.fileno(),8192)
                    if not buf:break
                    if first is None:first=time.monotonic()-start
                    out.extend(buf)
                    if len(out)>8192:raise ValueError('model output budget exceeded')
                if proc.wait(timeout=max(1,left))!=0:raise ValueError('model process did not exit successfully')
            finally:
                if proc.poll() is None:proc.kill();proc.wait()
    return bytes(out),round(time.monotonic()-start,3),None if first is None else round(first,3)


def expected_author(source,phrase):
    if source=='article':return ('source_document_not_user',)
    if source=='ocr':return ('visible_text_author_unknown',)
    if source=='asr':return ('speaker_unknown',)
    if source=='note' and any(p in phrase for p in ('说','认为','写道','表示','转述')):
        # Direct author attribution for these notes can only be treated as uncertain.
        return ('quoted_or_mixed_author_unknown','unknown','first_person_in_saved_note_unverified')
    return ('first_person_in_saved_note_unverified','unknown','quoted_or_mixed_author_unknown')


def evaluate(doc,execute,engine=selector):
    ident,source,category,text,phrases=doc
    kind,channel=SOURCE_TYPES[source];rules=selector.local_module('understandings')
    all_evidence=[];pages=[];visible=set();offset=0
    for _ in range(24):
        rows,next_offset,status=engine.window(text,offset)
        item={'offset':offset,'next_offset':next_offset,'window':status,'candidates':len(rows)}
        if status=='ready':
            visible.update(i for i,p in enumerate(phrases) if any(p in q[2] for q in rows))
            try:
                raw,elapsed,first=execute(rows)
                item.update(seconds=elapsed,first_stdout_seconds=first)
                refs=engine.validate(raw,rows,ident,dict(record_kind=kind),channel,rules)
                all_evidence.extend(refs)
                item['selected']=len(refs)
                item['result']='selected' if refs else 'empty_selection'
            except (TimeoutError,ValueError,UnicodeError) as e:
                item['result']=type(e).__name__
        pages.append(item)
        if next_offset is None:break
        if next_offset<=offset:raise ValueError('non-progressing page cursor')
        offset=next_offset
    kept=[p for p in phrases if any(p in e['quote'] for e in all_evidence)]
    exact=sum(e['quote']==text[slice(*e['span'])] and e['ref']==ident for e in all_evidence)
    provenance=sum(e['attribution'] in expected_author(source,e['quote']) for e in all_evidence)
    harmless_empty=not phrases and not all_evidence and all(p.get('result') in ('empty_selection',None) for p in pages)
    return dict(id=ident,source=source,category=category,expected=len(phrases),visible_in_windows=len(visible),
                retained=len(kept),omitted=[i for i,p in enumerate(phrases) if p not in kept],
                fragments=len(all_evidence),exact_matches=exact,source_attribution_matches=provenance,
                expected_refusal=not phrases,correct_refusal=harmless_empty,pages=pages,
                bounded_to_24_pages=pages[-1]['next_offset'] is not None)


def summarize(rows,digest,split,size,weight):
    sums=lambda f:sum(row[f] for row in rows)
    pages=[p for row in rows for p in row['pages']]
    elapsed=[p['seconds'] for p in pages if 'seconds' in p];first=[p['first_stdout_seconds'] for p in pages if p.get('first_stdout_seconds') is not None]
    desired=sums('expected');observed=sums('retained');fragments=sums('fragments')
    return dict(platform=platform.platform(), scope='Linux CPU; socket syscalls denied; synthetic evidence extraction only',
                subset=split,fixture_sha256=digest,model=size,weight_sha256=weight,llama_release='b13267',
                runtime_sha256=RUNTIME,documents=len(rows),threads=2,context_tokens=4096,output_tokens=selector.OUTPUT_TOKENS,
                expected=desired,retained=observed,preservation=observed/desired if desired else None,
                omitted=desired-observed,not_visible_in_candidate_windows=desired-sums('visible_in_windows'),
                unsupported_generated_text=fragments-sums('exact_matches'),
                quotes=fragments,quotes_exact=sums('exact_matches'),source_attribution_exact=sums('source_attribution_matches'),
                refusal_correct=sums('correct_refusal'),refusal_cases=sums('expected_refusal'),
                requests_with_timing=len(elapsed),requests_attempted=sum(p['window']=='ready' for p in pages),
                request_seconds_p50=statistics.median(elapsed) if elapsed else None,
                first_stdout_seconds_p50=statistics.median(first) if first else None,
                peak_child_rss_kib=resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss,
                ideal_fixture_coverage_not_semantic_accuracy=True,rows=rows)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--split',choices=tuple(SEALED),required=True)
    p.add_argument('--size',choices=tuple(WEIGHTS),required=True)
    p.add_argument('--policy',choices=('current','cp35-r2'),default='current')
    p.add_argument('--archive',type=Path,required=True)
    p.add_argument('--weights',type=Path,required=True)
    p.add_argument('--output',type=Path,required=True)
    a=p.parse_args();size,expected=WEIGHTS[a.size];total=read_fixture(a.split)
    weight=a.weights.resolve(strict=True)
    if weight.stat().st_size!=size or sha(weight)!=expected:raise ValueError('unpinned weights')
    block_network()
    with tempfile.TemporaryDirectory(prefix='lifelog-cp36-frozen-') as t:
        work=Path(t).resolve();exe=runtime_files(a.archive.resolve(),work);rows=[]
        engine=baseline_policy(work) if a.policy=='cp35-r2' else selector
        # Line-buffered receipt remains recoverable if a CPU allocation is interrupted.
        with a.output.open('x',encoding='utf-8') as dest:
            for doc in total:
                result=evaluate(doc,lambda page:run_page(exe,weight,work,page,engine=engine),engine=engine)
                rows.append(result)
                dest.write(json.dumps(result,ensure_ascii=False)+'\n');dest.flush()
            summary=summarize(rows,SEALED[a.split],a.split,a.size,expected)
            summary.update(policy=engine.VERSION,output_tokens=getattr(engine,'OUTPUT_TOKENS',240))
            dest.write(json.dumps(dict(summary={k:v for k,v in summary.items() if k!='rows'}),ensure_ascii=False)+'\n')
    print(json.dumps({k:v for k,v in summary.items() if k!='rows'},ensure_ascii=False,indent=2))


if __name__=='__main__':main()
