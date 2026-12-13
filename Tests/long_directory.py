"""Synthetic local workload. Measures worker operations, not application memory."""
import os, sys, tempfile, time, resource
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"Core"))
import lifelog as L

with tempfile.TemporaryDirectory() as tmp:
    root=Path(tmp)
    inbox=root/"Phone"
    inbox.mkdir()
    home=root/"Store"
    def write(i):
        name=L.local(L.bounds('2025-01-15')[0]+i).strftime(L.FORMAT)[:-3]
        p=inbox/('share_'+name+'.txt')
        p.write_text('合成资料 '+str(i),encoding='utf8')
        os.utime(p,(946684800,)*2)
    for i in range(10000):write(i)
    with L.database(home) as con:
        def timed(mode,expected,count=1,**options):
            start=time.perf_counter()
            for _ in range(count):
                assert L.ingest(con,home,inbox,**options)['added']==expected
            print(mode,round(1000*(time.perf_counter()-start)/count,3),'ms/call',flush=True)
        timed('initial 10000',10000,limit=0)
        timed('manual replay',0)
        timed('idle auto x50',0,50,automatic=True)
        write(10000)
        timed('new name',1,automatic=True)
        assert con.execute('SELECT count(*) FROM receipts').fetchone()[0]==10001
        peak=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        print('PASS · 10001 receipts, peak RSS %.1f MiB'%(peak/(1048576 if sys.platform=='darwin' else 1024)))
