#!/usr/bin/env python3
"""Write actual synthetic CP25 human/machine reports and example research output."""
import argparse
import datetime as dt
import json
import importlib.util
from pathlib import Path
import tempfile

spec=importlib.util.spec_from_file_location('_cp25_benchmark',Path(__file__).resolve().with_name('bench_cp25_research.py'))
sample=importlib.util.module_from_spec(spec)
spec.loader.exec_module(sample)


def examples(folder):
    folder.mkdir(parents=True,exist_ok=False,mode=0o700)
    with tempfile.TemporaryDirectory(prefix='lifelog-cp25-synthetic-examples-') as scratch:
        home=Path(scratch)
        with sample.api.database(home) as con:
            for i in range(30):
                if i not in (8,19,24):
                    sample.add(con,i)
            anchor=sample.BASE+dt.timedelta(days=29)
            for period in ('day','week','month','quarter','year'):
                result=sample.stats.run(con,home,sample.api,dict(mode='report',period=period,anchor=anchor.isoformat(),limit=12))
                result['fixture']='Synthetic; no real or device data.'
                text='# 合成数据 · 不代表用户真实资料\n\n'+result['report']['markdown']
                (folder/(period+'-human.md')).write_text(text,encoding='utf-8')
                (folder/(period+'-structured.json')).write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
        engine=sample.load('research','_ll_cp25_demo_engine')
        study=engine.finite_examples()
        assert study['synthetic']
        (folder/'Research-Examples.json').write_text(json.dumps(study,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
        explanation=['# 合成行为研究结果','', '不代表个人真实变化。只比较预登记时段，不能归因。','']
        for row in study['examples']:
            explanation.append('- {scenario}：{status}；差值 {effect}；有效配对 {observed_pairs}；缺失 {missing_pairs}。'.format(**row))
        (folder/'Research-Examples.md').write_text('\n'.join(explanation)+'\n',encoding='utf-8')


if __name__=='__main__':
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument('output',type=Path)
    examples(cli.parse_args().output)
