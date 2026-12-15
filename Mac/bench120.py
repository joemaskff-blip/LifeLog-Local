"""Synthetic history. Nothing from the user vault."""
from test110 import AtlasTest,api,make
import time,resource
t=AtlasTest();t.setUp()
try:
 events=[make('note','星河项目第%d次讨论，计划学习离线检索。'%i,-i*1800000) for i in range(10000)]
 api.maclog(t.c,events)
 for name in ['period','period','topics','search']:
    n=t.c.total_changes
    start=time.monotonic()
    data=t.request(name,q='“星河项目第321次”' if name=='search' else '')
    print(name,data['count'],'writes',t.c.total_changes-n,'ms',round((time.monotonic()-start)*1000),'peak MiB',round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss/1048576))
finally:t.doCleanups()
