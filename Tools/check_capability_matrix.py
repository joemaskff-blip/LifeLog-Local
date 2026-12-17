#!/usr/bin/env python3
"""Validate documentary evidence pointers without using any user data."""
import argparse
import json
import re
from pathlib import Path

root=Path(__file__).resolve().parents[1]
d=json.loads((root/'docs/dev/CAPABILITY-MATRIX.json').read_text('utf-8'))
allowed={'implemented','partial','prototype','not_implemented','unverified'}
if [row['stage'] for row in d['rows']]!=[f'CP{i:02}' for i in range(1,31)]+['CP30-R1']+[f'CP{i:02}' for i in range(31,36)]+['CP35-R1','CP35-R2']+[f'CP{i:02}' for i in range(36,41)]+['CP40-R1']:
    raise ValueError('matrix must cover CP01–40 and R1/R2 checkpoints in order')
for row in d['rows']:
    assert row['status'] in allowed and row['device_verified'] is False
    assert all(row.get(k) for k in ('execution_chain','goal','persistence','input_output','known_defect','device_acceptance','ci','test_status'))
    for f in row['source']+row['tests']:
        p=(root/f).resolve()
        if not p.is_relative_to(root) or not p.is_file():
            raise ValueError(f'missing cited source: {row["stage"]}: {f}')
if [row['capability'] for row in d['r1_capabilities']]!=[f'R1-{i:02}' for i in range(1,6)]:
    raise ValueError('matrix must cover the five R1 acceptance areas')
for row in d['r1_capabilities']:
    assert row['status'] in allowed and row['device_verified'] is False
    assert row['device_acceptance'] and row['ci'] and row['source'] and row['tests']
    for f in row['source']+row['tests']:
        path=(root/f).resolve()
        if not path.is_relative_to(root) or not path.is_file():
            raise ValueError(f'missing R1 evidence: {row["capability"]}: {f}')
if 'r2_40005_review' in d:
    review=d['r2_40005_review']
    assert review['build']==40005 and review['device_verified'] is False
    assert re.fullmatch('[0-9a-f]{40}', review['parent'])
    assert set(review['validation'])=={'selection','relationships_and_reports','availability_and_idle','behavior_evidence'}
    for f in [review['notes'],*review['validation'].values()]:
        p=(root/f).resolve()
        if not p.is_relative_to(root) or not p.is_file():
            raise ValueError(f'missing CP40-R2 candidate evidence: {f}')
assert len(d['known_unimplemented'])==7
assert all(not row['device_verified'] and row['status']=='not_implemented' for row in d['known_unimplemented'])
parser=argparse.ArgumentParser(description=__doc__)
parser.add_argument('--commit')
parser.add_argument('--run-url')
parser.add_argument('--output',type=Path)
a=parser.parse_args()
if a.output:
    if not a.commit or not re.fullmatch('[0-9a-f]{40}',a.commit):
        parser.error('evidence requires a full commit SHA')
    if not a.run_url or not re.fullmatch(r'https://github\.com/joemaskff-blip/LifeLog-Local/actions/runs/[0-9]+',a.run_url):
        parser.error('evidence requires the exact candidate Actions URL')
    evidence=dict(d, candidate_commit=a.commit, candidate_ci=a.run_url,
        validation_scope='source pointers only; see linked Actions jobs for conclusions')
    evidence['rows']=[dict(row, candidate_commit=a.commit,candidate_ci=a.run_url) for row in d['rows']]
    evidence['r1_capabilities']=[dict(row,candidate_commit=a.commit,candidate_ci=a.run_url) for row in d['r1_capabilities']]
    with a.output.open('x',encoding='utf-8') as output:
        json.dump(evidence,output,ensure_ascii=False,indent=2)
        output.write('\n')
elif a.commit or a.run_url:
    parser.error('--output is required with candidate provenance')
print('PASS · CP01–CP40 + R1/R2 checkpoints documentary completeness and exact source references')
