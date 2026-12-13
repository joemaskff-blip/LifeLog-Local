"""Run a synthetic 1,000-file import, replay and report check with no iCloud access."""
import sys, time, os, tempfile, resource
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'Core'))
import lifelog as L
def run():
    day='2025-01-15'
    with tempfile.TemporaryDirectory() as tmp:
        root=Path(tmp)
        inbox=root/'Phone'; inbox.mkdir()
        home=root/'local'
        for i in range(1000):
            key='open' if i%2==0 else 'close'
            at=L.bounds(day)[0]+i*60000+199
            stamp=L.local(at).strftime(L.FORMAT)[:-3]
            file=inbox/(key+'_'+stamp+'.txt')
            file.write_text('测试应用'+str(i//2%10)+' |'+L.TITLE[key]+'|'+L.string_at(at)[:23].replace("T"," "),encoding='utf-8')
            os.utime(file,(946684800,)*2)
        with L.database(home) as con:
            start=time.monotonic()
            a=L.ingest(con,home,inbox,limit=0)
            mid=time.monotonic()
            b=L.ingest(con,home,inbox)
            finish=time.monotonic()
            snap=L.report(con,home,day)
            assert (a['added'],b['added'],snap['unpaired'],snap['coverage'])==(1000,0,0,30000000)
            peak=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
            print("PASS · 1000 files, 500 sessions, 30000000 ms, 0 duplicates, 0 unmatched")
            print("Synthetic local worker only |",sys.platform,sys.version.split()[0],
                  "| import %.3fs | replay %.3fs | max RSS %.1f MiB" %
                  (mid-start,finish-mid,peak/(1024*1024 if sys.platform=="darwin" else 1024)))
if __name__=='__main__':run()
