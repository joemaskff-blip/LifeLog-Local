#!/usr/bin/env python3
"""Validate documentary evidence pointers without using any user data."""
import json
from pathlib import Path

root=Path(__file__).resolve().parents[1]
d=json.loads((root/'docs/dev/CAPABILITY-MATRIX.json').read_text('utf-8'))
allowed={'implemented','partial','prototype','not_implemented','unverified'}
if [row['stage'] for row in d['rows']]!=[f'CP{i:02}' for i in range(1,26)]:
    raise ValueError('matrix must cover CP01–25 in order')
for row in d['rows']:
    assert row['status'] in allowed and row['device_verified'] is False
    assert all(row.get(k) for k in ('execution_chain','goal','persistence','input_output','known_defect','device_acceptance','ci','test_status'))
    for f in row['source']+row['tests']:
        p=(root/f).resolve()
        if not p.is_relative_to(root) or not p.is_file():
            raise ValueError(f'missing cited source: {row["stage"]}: {f}')
print('PASS · CP01–CP25 documentary completeness and exact source references')
