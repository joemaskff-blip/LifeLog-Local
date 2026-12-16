"""Native CPU replay of fixed synthetic R1 fixtures. No user vault."""
import argparse, json, sys, tempfile, time, resource
from pathlib import Path
import bench_cp40_r1_long as bench
import bench140_bge_linux as cpu
sys.addaudithook(cpu.forbid_network)
model=bench.model
fixture=Path(__file__).parent/'fixtures/cp40_r1_long_development.jsonl'
digest='0f732258f5096c7040e15f6e2474ee2327c726e92306e2863797afb2aaf6c21c'
if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('--held',action='store_true')
    held=parser.parse_args().held
    if held:digest=bench.prior.SEALED['held']
    docs=bench.prior.read_fixture('held') if held else bench.import_documents(fixture,digest)
    with tempfile.TemporaryDirectory() as tmp:
        def launch(rows,engine):
            start=time.monotonic()
            raw=model.local_run(Path(tmp),rows,lambda:None)
            return raw,time.monotonic()-start,None,model.MODEL_NAME
        model.installed()
        for doc in docs:
            item=bench.run_profile(doc,launch,'integrity',None)
            item.update(fixture=digest,policy=bench.prior.sha(bench.POLICY_FILE),weight=model.WEIGHT_SHA,
                        runtime=model.RUNTIME_SHA,peak_child_bytes=resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss)
            print(json.dumps(item,ensure_ascii=False),flush=True)
