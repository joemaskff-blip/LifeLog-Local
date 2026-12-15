"""Synthetic proof that streaming chronological windows do not change pairing."""
import datetime as dt
from pathlib import Path
import tempfile
import unittest
import uuid
from unittest.mock import patch

from test140_memory import api,load

stats=load('statistics')
FIRST=dt.date(2026,12,8)
D=dt.timedelta(days=1)
M=60_000


class SlidingStatistics(unittest.TestCase):
    def setUp(self):
        t=tempfile.TemporaryDirectory(prefix='lifelog-cp40-cursors-')
        self.addCleanup(t.cleanup)
        self.home=Path(t.name)
        with api.database(self.home) as c:
            for j in range(5):
                base=api.bounds(str(FIRST+(j-1)*D))[0]
                events=[('open','同日',base+500*M),('close','同日',base+900*M),
                        ('open','跨午夜',base+1410*M),('close','跨午夜',base+1465*M),
                        ('note','随记',base+1466*M),
                        ('open','时钟相同',base+1467*M),('close','时钟相同',base+1470*M),
                        ('gap','',base+1470*M),('open','时钟相同',base+1470*M),
                        ('close','时钟相同',base+1480*M)]
                for i,(kind,app,stamp) in enumerate(events):
                    rid=str(uuid.uuid4())
                    api.maclog(c,[dict(id=rid,kind=kind,app=app,at=stamp,body='合成' if kind=='note' else '')])
                    if i%3==0:
                        with c:c.execute('UPDATE items SET device=? WHERE id=?',('iPhone',rid))

    def test_sliding_cursor_matches_independent_reads_and_raw_pairing(self):
        with api.database(self.home) as c:
            before=c.total_changes
            c.execute('BEGIN')
            slide=stats.SlidingRows(c,api)
            old_total=actual=0
            for i in range(4):
                key=str(FIRST+i*D)
                expected,cap=stats.rows_for(c,api,key)
                got,clipped,cost=slide.read(key)
                self.assertEqual((got,clipped),(expected,cap))
                self.assertEqual(api.sessions(c,key,source_rows=got),api.sessions(c,key))
                self.assertEqual(stats.build_day(c,api,key,got,cap),
                                 stats.build_day(c,api,key,expected,cap,api.sessions(c,key)))
                actual+=cost
                old_total+=len(expected)
            self.assertLess(actual,old_total)
            c.rollback()
            self.assertEqual(c.total_changes,before)

    def test_clipped_window_is_never_reused(self):
        with api.database(self.home) as c:
            c.execute('BEGIN')
            slide=stats.SlidingRows(c,api)
            key=str(FIRST)
            with patch.object(stats,'MAX_DAY_ROWS',2):
                rows,clipped,_=slide.read(key)
            self.assertTrue(clipped)
            self.assertIsNone(slide.prev)
            next_key=str(FIRST+D)
            got,cap,cost=slide.read(next_key)
            self.assertEqual((got,cap),stats.rows_for(c,api,next_key))
            self.assertEqual(cost,len(got))
            c.rollback()

    def test_rolling_window_not_shared_without_transaction(self):
        with api.database(self.home) as c:
            self.assertFalse(c.in_transaction)
            slide=stats.SlidingRows(c,api)
            for i in range(2):
                rows,_,cost=slide.read(str(FIRST+i*D))
                self.assertEqual(len(rows),cost)
                self.assertIsNone(slide.prev)

    def test_bounded_reports_label_unvisited_days_not_zero(self):
        with api.database(self.home) as c:
            c.execute('BEGIN')
            key=str(FIRST)
            initial,_=stats.rows_for(c,api,key)
            with patch.object(stats,'MAX_REQUEST_ROWS',len(initial)):
                data=stats.span(c,api,FIRST,FIRST+2*D,None,None,0)
            self.assertTrue(data['truncated'])
            self.assertEqual(len(data['days']),3)
            self.assertEqual([x['observed_ms'] for x in data['days'][1:]],[None,None])
            self.assertEqual(data['days'][1]['reason'],'range_scan_limit')
            c.rollback()
