"""Measure real pinned-weight SHA pass count/cost without running or simulating inference."""
from pathlib import Path
import argparse
import hashlib
import json
import resource
import time
from WorkerSource import understanding_model as m

def counters():
    raw=Path('/proc/self/io').read_text()
    return {k:int(v) for k,v in (line.split(':',1) for line in raw.splitlines())}

def read_once(weight):
    start=time.monotonic();before=counters()
    actual=m.file_hash(weight)
    end=time.monotonic();after=counters()
    if actual!=m.WEIGHT_SHA:raise ValueError('not the pinned Qwen 1.7B weights')
    return dict(sha256=actual,seconds=round(end-start,6),logical_weight_bytes=weight.stat().st_size,
                os_reported_block_reads_bytes=after['read_bytes']-before['read_bytes'])

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('weight',type=Path);p.add_argument('report',type=Path)
    a=p.parse_args()
    if a.weight.stat().st_size!=m.WEIGHT_BYTES:raise ValueError('model file size mismatch')
    before=[read_once(a.weight),read_once(a.weight)]
    full=read_once(a.weight)
    expected=m.path_stamp(a.weight)
    start=time.monotonic();io=counters()
    m._check_stamps({a.weight:expected},lambda:None)
    stat_only=dict(seconds=round(time.monotonic()-start,6),logical_weight_bytes=0,
                   os_reported_block_reads_bytes=counters()['read_bytes']-io['read_bytes'])
    v=dict(scope='Linux CPU real pinned 1.7B file SHA-256; same cold/hot OS cache not controlled',
           baseline_two_pages=before,same_identity_two_pages=[full,stat_only],
           checksum_file_payload_bytes_avoided=full['logical_weight_bytes'],
           peak_python_rss_kib=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
           inference_run=False,weight_loading_or_model_process_reused=False,
           full_runtime_policy_verified_via_synthetic_test_only=True)
    a.report.write_text(json.dumps(v,ensure_ascii=False,indent=2)+'\n');print(json.dumps(v,ensure_ascii=False,indent=2))

if __name__=='__main__':main()
