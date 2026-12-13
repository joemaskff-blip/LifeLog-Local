"""Supply the unchanged Dashboard view with the built-in synthetic day."""
from pathlib import Path
import json,runpy
def capture(db,home,day,*args,**kwargs):
    import lifelog as L
    for name,q in [('timeline',''),('search','阅读')]:
        data=L.report(db,home,day,q)
        data['lastReceipt']='2025-01-15T20:04:02+08:00'
        for row in data['rows']:
            row['path']='demo/'+row['source'] if row['path'] else ''
        assert data['total']==18 and data['rows']
        Path(name+'.json').write_text(json.dumps(data,ensure_ascii=False))
demo=runpy.run_path('Tests/make_demo.py')
worker=demo['L']
maclog=worker.maclog
def insert(db,events):
    result=maclog(db,events)
    home=Path(db.execute('PRAGMA database_list').fetchone()[2]).parent
    capture(db,home,'2025-01-15')
    return result
worker.maclog=insert
demo['main']()
