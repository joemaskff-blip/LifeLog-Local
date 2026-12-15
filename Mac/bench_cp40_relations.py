"""Offline Linux 1.7B + BGE smoke through the worker's real handlers, synthetic only.
No device, system mount, idle-state, or Apple executable is emulated as a pass.
Set PYTHONPATH to preinstalled pinned ORT and use --assets with qwen/ and bge/.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import resource
import sqlite3
import sys
import tempfile
import time
from types import SimpleNamespace
from unittest.mock import patch
import uuid

from cp17_offline_linux import block_network


def main(assets):
    block_network()
    import bench_cp36_qwen as cpu
    import bench_cp11 as bge
    import test060 as packaged
    sys.addaudithook(bge.cpu.forbid_network)
    api=packaged.api
    atlas=packaged.load('atlas')
    memory=atlas.memory
    model=api.research_worker('understanding_model')
    queue=api.research_worker('understanding_queue')
    background=api.research_worker('background_understanding')
    rules=api.research_worker('understandings')
    stats=api.research_worker('statistics')
    w=assets/'qwen/model.gguf'
    if (w.stat().st_size,cpu.sha(w))!=cpu.WEIGHTS['1.7B']:raise ValueError('wrong model')
    day='2026-12-14'
    clock=api.bounds(day)[0]+60000000
    ticks=[]
    calls=[]
    with tempfile.TemporaryDirectory(prefix='cp40-relations-') as tmp:
        root=Path(tmp)
        exe=cpu.runtime_files(assets/'qwen/llama.tar.gz',root)
        bge.attach(assets/'bge',root)
        home=root/'synthetic'
        args=SimpleNamespace(home=home,day=day,auto=False,item=None,reserve_mib=0,
                             vault_id='synthetic-linux',cmd='statistics',session_parent=os.getppid())
        def launch(engine,name):
            def run(h,rows,check):
                check()
                raw,elapsed,first=cpu.run_page(exe,w,root,rows,engine)
                check()
                calls.append(dict(stage=name,seconds=elapsed,first_output=first,
                    output=raw.decode('utf8'),policy=engine.VERSION))
                print(name,elapsed,file=sys.stderr,flush=True)
                return raw
            return run
        # Only replace the platform-specific subprocess. Keep validation, SQL,
        # queue state transitions, prompt, grammar, access checks and rendering.
        original=model.run
        def dispatch(*a,**kw):
            return original(*a,**kw,execute=launch(model,'background'))
        loader=atlas.relations.module
        def load(key):
            m=loader(key)
            if key=='understanding_model':m.local_run=launch(m,'atlas.ask')
            return m
        with (api.database(home) as c,patch.object(api,'now',return_value=clock),
              patch.object(api.vault,'checked_target',return_value=home),
              patch.object(memory,'MODEL',root),patch.object(model,'run',dispatch),
              patch.object(atlas.relations,'module',load)):
            atlas.daily.schema(c,api.visibility_module())
            atlas.schema(c)
            bodies=['读书会会议记录。\n我原先认为云雀阅读计划应该每天读完一章。',
                    '本周的读书会记录。\n我后来改变了对云雀阅读计划的看法，改为每周精读一篇，因为时间有限。']
            ids=[str(uuid.uuid5(uuid.NAMESPACE_DNS,'fixture.example.cp40.'+str(i))) for i in range(2)]
            api.maclog(c,[dict(id=ids[i],kind='note',app='随记',at=clock-1000-(1-i)*86400000,body=t)
                          for i,t in enumerate(bodies)])
            c.commit()
            token=uuid.uuid4().hex
            for _ in range(4):
                x=background.run(c,home,api,stats,args,dict(mode='understand_auto_tick',lease=token,kinds=['note']),
                    modules=(queue,model,rules),clock_check=lambda *_:None)
                ticks.append(x['state'])
                if len(calls)>=2 or x['counts'].get('ready',0)==2:break
            args.cmd='memory'
            atlas_result=atlas.run(c,home,api,args,dict(mode='period',key=day))
            count=sum('本机模型选段' in r['title'] for r in atlas_result['blocks'])
            card_count=sum(bool(json.loads(r[0]).get('selected_evidence')) for r in c.execute('SELECT data FROM ll_cards'))
            data,details=atlas.daily.summary(c,home,api,day)
            journal=len(data.get('selected_evidence',[]))
            md=atlas.daily.render(data,details,api)
            bge_start=time.monotonic()
            result=memory.run(c,home,api,args,{'mode':'update','q':'云雀阅读计划'})
            bge_time=round(time.monotonic()-bge_start,3)
            with sqlite3.connect(home/'Memory-BGE1.sqlite3') as index:
                added=sum(index.execute('SELECT 1 FROM vectors WHERE k=? AND length(v)=2048',
                          (hashlib.sha256(t.splitlines()[-1].encode()).digest(),)).fetchone() is not None for t in bodies)
            out=atlas.run(c,home,api,args,dict(mode='ask',q='过去30天我对云雀阅读计划的看法怎么变了？'))
            answer=out['turns'][-1]
            refs={ref for s in answer['sources'] for ref in s['refs']}
            atlas.run(c,home,api,args,dict(mode='review',state='隐藏',key=ids[1]))
            after=atlas.run(c,home,api,args,dict(mode='chat',key=out['key']))['turns'][-1]
            report=dict(platform='Linux CPU / seccomp / isolated synthetic vault; mount, clock, lease, launcher adapter supplied',
                        model=cpu.WEIGHTS['1.7B'][1],runtime=cpu.RUNTIME,bge=bge.cpu.HASHES,
                        background=ticks,calls=calls,cards=card_count,journal=journal,
                        md_selection='本机模型选段' in md,period_sample=count,bge_seconds=bge_time,
                        indexed_paragraphs=added,bge_ready=result['ready'],bge_total=result['total'],
                        bge_hits=len(result['rows']),bge_scores=[x['similarity'] for x in result['rows']],
                        answer=answer,exact_source_set=refs==set(ids),
                        history_revoked=not after['sources'] and after.get('freshness_reason')=='privacy_changed',
                        peak_child_rss_kib=resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss)
            print(json.dumps(report,ensure_ascii=False,indent=2))


if __name__=='__main__':
    ap=argparse.ArgumentParser()
    ap.add_argument('--assets',type=Path,required=True)
    main(ap.parse_args().assets.resolve())
