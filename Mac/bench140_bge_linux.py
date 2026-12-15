"""Run the existing synthetic BGE benchmark using a pinned CPU Linux adapter.

Download the two exact model artifacts specified in Mac/runtime/fetch.sh,
verify both SHA-256 hashes, then invoke:
  python3 -B Mac/bench140_bge_linux.py --model-dir <prepared-model-directory>
Requires NumPy and CPU ONNX Runtime 1.32.0 in a disposable Linux environment.
There are no downloads here; real user records are never loaded. The native
macOS executable and Apple resource usage are not exercised by this adapter.
"""
import argparse
import contextlib
import hashlib
import io
import json
import shlex
import sqlite3
import sys
import tempfile
import time
from pathlib import Path

REVISION='75c43b069aac4d136ba6bc1122f995fedcfd2781'
ORT='1.32.0'
HASHES={
    'vocab.txt':'45bbac6b341c319adc98a532532882e91a9cefc0329aa57bac9ae761c27b291c',
    'model.onnx':'69a0b846f4f116b5e6aabf9546ea6754d02264f3211a13a1bd69b31b8040749a',
}


def forbid_network(event, args):
    if event.startswith('socket.'):
        raise PermissionError('benchmark prohibits network access')


def runtime():
    import numpy as np
    import onnxruntime as ort
    if ort.__version__ != ORT:
        raise ValueError(f'expected ONNX Runtime {ORT}, got {ort.__version__}')
    ort.disable_telemetry_events()
    return np,ort


def sha(path):
    with path.open('rb') as f:
        return hashlib.file_digest(f,'sha256').hexdigest()


def embed(model):
    np,ort=runtime()
    opts=ort.SessionOptions()
    opts.intra_op_num_threads=1
    opts.inter_op_num_threads=1
    opts.graph_optimization_level=ort.GraphOptimizationLevel.ORT_ENABLE_EXTENDED
    native=ort.InferenceSession(str(model),opts,providers=['CPUExecutionProvider'])
    # Input and output match Mac/Source/Embed.cpp: tokenize outside this
    # executable, pool token zero, L2-normalize, return 512 float32.
    for line in sys.stdin:
        line=line.split()
        n=int(line[0])
        ids=np.asarray([int(x) for x in line[1:]],dtype=np.int64)
        if not 2<=n<=512 or ids.shape!=(n,) or np.any(ids<0) or np.any(ids>=21128):
            raise ValueError('invalid Embed token protocol')
        vec=native.run(['last_hidden_state'],dict(input_ids=ids.reshape(1,n),
                      attention_mask=np.ones((1,n),dtype=np.int64),
                      token_type_ids=np.zeros((1,n),dtype=np.int64)))[0][0,0]
        norm=float(np.sum(vec*vec,dtype=np.float64))
        if vec.shape!=(512,) or not np.isfinite(norm) or norm<1e-12:
            raise ValueError('invalid Embed vector')
        sys.stdout.buffer.write((vec/norm**.5).astype('<f4').tobytes())


def run(model):
    from unittest.mock import patch
    import test140_memory as bench
    np,ort=runtime()
    for name,expected in HASHES.items():
        if sha(model/name) != expected:
            raise ValueError(f'model integrity failed: {name}')
    start=time.monotonic()
    with tempfile.TemporaryDirectory(prefix='lifelog-bge-bench-') as tmp:
        path=Path(tmp)
        for name in HASHES:
            (path/name).symlink_to(model/name)
        helper=path/'Embed'
        interpreter=shlex.quote(sys.executable)
        adapter=shlex.quote(str(Path(__file__).resolve()))
        helper.write_text(f'#!/bin/sh\nexec {interpreter} -B {adapter} --embed "$1"\n')
        helper.chmod(0o500)
        buffer=io.StringIO()
        with patch.object(bench.memory,'MODEL',path), contextlib.redirect_stdout(buffer):
            code=bench.benchmark(True)
        report=json.loads(buffer.getvalue())
        # Out-of-domain probes are a held-out diagnostic, not tuning data
        # or part of the original benchmark gate.
        probes=(('钛合金土星海运',(),None),('南极潜艇声纳',(),None),
                ('培训考核结果',(),None))
        with (patch.object(bench.memory,'MODEL',path),
              patch.object(bench.api,'now',return_value=bench.CLOCK),
              patch.object(bench.atlas.daily,'model_ready',return_value=False)):
            vault=path/'synthetic-vault'
            with bench.api.database(vault) as conn:
                bench.seed(conn,vault)
                update=bench.search(conn,vault,mode='update')
                def inventory():
                    with contextlib.closing(sqlite3.connect(vault/'Memory-BGE1.sqlite3')) as db:
                        return list(db.execute('select k,v from vectors order by k'))
                original=inventory()
                native=bench.measure(conn,vault,probes)
                compare=[]
                for query,_,_ in probes:
                    hits=bench.search(conn,vault,query)
                    turn=bench.atlas.run(conn,vault,bench.api,bench.settings(),
                                         dict(mode='ask',q=query))['turns'][0]
                    compare.append(dict(query=query,similarities=[round(r['similarity'],4)
                                        for r in hits['rows']],chat_citations=len(turn['sources']),
                                        chat_answer=turn['answer']))
                bench.search(conn,vault,mode='rebuild')
                rebuilt=inventory()
                with contextlib.closing(sqlite3.connect(vault/'Memory-BGE1.sqlite3')) as db:
                    residual=db.execute('select count(*) from rebuild_state').fetchone()[0]
                bench.api.maclog(conn,[dict(kind='note',app='SyntheticBGE',body='离线增量验证唯一样本',
                    id='00000000-0000-4000-8000-000000000123',at=bench.CLOCK)])
                increment=bench.search(conn,vault,mode='update')
                final=inventory()
                report['real_rebuild']=dict(before=len(original),rebuilt=len(rebuilt),
                    identical_vectors=original==rebuilt,staged_markers=residual,
                    after_increment=len(final),increment_worker_ready=increment['ready'],
                    passed=bool(original and original==rebuilt and not residual
                                and len(final)==len(original)+1 and set(original)<=set(final)))
    report['diagnostic_semantic_negatives']=native
    report['diagnostic_search_vs_chat']=compare
    report['adapter']=dict(platform=sys.platform,native=False,model_revision=REVISION,
                           hashes=HASHES,onnxruntime=ort.__version__,numpy=np.__version__,threads=1,
                           seconds=round(time.monotonic()-start,3),
                           indexed=update['ready'],total_chunks=update['total'],
                           mandatory_real_model=True)
    print(json.dumps(report,ensure_ascii=False,indent=2))
    return code if report['semantic']['status']=='passed' and update['total']==update['ready'] and report['real_rebuild']['passed'] else 1


if __name__=='__main__':
    sys.addaudithook(forbid_network)
    parser=argparse.ArgumentParser(description=__doc__)
    group=parser.add_mutually_exclusive_group(required=True)
    group.add_argument('--model-dir',type=Path)
    group.add_argument('--embed',type=Path,help=argparse.SUPPRESS)
    args=parser.parse_args()
    if args.embed:
        embed(args.embed)
    else:
        if sys.platform!='linux':
            parser.error('this CPU compatibility harness targets Linux')
        sys.exit(run(args.model_dir.expanduser().resolve()))
