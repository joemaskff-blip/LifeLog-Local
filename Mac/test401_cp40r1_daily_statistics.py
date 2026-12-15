"""Real worker rollups, conservative invalidation and exact uncached parity."""
import datetime as dt
import tempfile
from pathlib import Path
import unittest
from unittest.mock import patch
import uuid
from test140_memory import api,load

stats=load('statistics')
start=dt.date(2026,7,6)
D=dt.timedelta(days=1)
MIN=60_000
MAX_EVENT=200


class DailyRollup(unittest.TestCase):
    def setUp(self):
        t=tempfile.TemporaryDirectory(prefix='lifelog-rollup-r1-')
        self.addCleanup(t.cleanup)
        self.home=Path(t.name)
        with api.database(self.home) as c:
            c.execute('CREATE TABLE ll_review(id TEXT PRIMARY KEY,state TEXT,correction TEXT)')
            self.src={}
            for i in range(18):
                base=api.bounds(str(start+i*D))[0]
                for name, dev, kind, app, at, body in (
                    ('a','Mac','open','Safari',500,''),
                    ('b','Mac','close','Safari',665,''),
                    ('c','iPhone','open','Safari',501,''),
                    ('d','iPhone','close','Safari',505,''),
                    ('e','iPhone','open','Xcode',1435,''),
                    ('f','iPhone','close','Xcode',1445,''),
                    ('g','Mac','web','www.example.invalid',570,'合成\n前台采样 15200 ms'),
                    ('h','Mac','note','',550,'合成随记'),
                    ('i','Mac','gap','',600 if i%3==0 else 680,'')):
                    ident=str(uuid.UUID(int=i*32+ord(name)))
                    self.src[(i,name)]=ident
                    api.maclog(c,[dict(id=ident,at=base+at*MIN,kind=kind,app=app,body=body)])
                    with c:c.execute('UPDATE items SET device=? WHERE id=?',(dev,ident))
    def tick(self,c):
        for _ in range(10):
            state=stats.rollup_tick(c,api)
            if not state['stat_pending']:return
        self.fail('historical cursor failed to finish')
    def request(self,**overrides):
        ret={'mode':'dashboard','from':str(start),'through':str(start+17*D),'limit':36,'distribution':True}
        return {**ret,**overrides}
    def compare(self,c,**overrides):
        req=self.request(**overrides)
        ready=stats.run(c,self.home,api,req)
        with patch.object(stats._rollup,'read_span',return_value=None):
            raw=stats.run(c,self.home,api,req)
        hit=ready.pop('quality')['cache_hits'];raw.pop('quality')
        self.assertEqual(ready,raw)
        return ready,hit

    def test_parity_report_overlap_points_and_distribution(self):
        with api.database(self.home) as c:
            before=stats.run(c,self.home,api,self.request())
            self.tick(c)
            out,hits=self.compare(c)
            self.assertEqual(hits,18)
            self.assertEqual(out['totals'],before['totals'])
            self.assertEqual(out['distribution'],before['distribution'])
            self.assertEqual(out['coverage'],before['coverage'])
            _,hits=self.compare(c,mode='report',distribution=False,include_content=True,compare=True)
            self.assertEqual(hits,18)
            _,hits=self.compare(c,category='浏览')
            self.assertEqual(hits,0)
            self.assertTrue(stats._rollup.guard_state(c,stats,api)[0])

    def test_atomic_late_edit_hide_exclude_and_cross_midnight(self):
        with api.database(self.home) as c:
            self.tick(c)
            before=stats.run(c,self.home,api,self.request(through=str(start+5*D)))
            ids=[self.src[4,'f'], self.src[5,'g']]
            with c:c.execute('INSERT INTO ll_review VALUES(?,?,?)',(ids[0],'隐藏',''))
            after,hits=self.compare(c,through=str(start+5*D))
            self.assertLess(after['totals']['observed_ms'],before['totals']['observed_ms'])
            self.assertNotIn(ids[0],str(after))
            self.assertLess(hits,6)
            sibling=stats.run(c,self.home,api,self.request(**{'from':str(start+11*D)}))
            self.assertEqual(sibling['quality']['cache_hits'],7)
            with c:c.execute('UPDATE items SET body=? WHERE id=?',('网页\n前台采样 60100 ms',ids[1]))
            self.compare(c)
            with c:c.execute('INSERT OR REPLACE INTO ll_review VALUES(?,?,?)',(ids[1],'排除',''))
            self.tick(c)
            data,_=self.compare(c)
            self.assertNotIn(ids[1],str(data))
            with c:c.execute('UPDATE ll_review SET state=?,correction=? WHERE id=?',('纠正','统计分类：截图',ids[1]))
            fixed,_=self.compare(c,**{'from':str(start+5*D),'through':str(start+5*D),'limit':MAX_EVENT})
            self.assertEqual(next(x for x in fixed['evidence'] if x['id']==ids[1])['category'],'截图')
            with c:
                c.execute('UPDATE items SET at=at-? WHERE id=?',(8*86_400_000,self.src[10,'a']))
            self.tick(c)
            self.compare(c)
            with c:c.execute('DELETE FROM ll_review WHERE id=?',(ids[0],))
            self.compare(c)

    def test_missing_guard_falls_back_and_repair_discards_previous_values(self):
        with api.database(self.home) as c:
            self.tick(c)
            with c:
                c.execute('DROP TRIGGER ll_stats_rollup_guard_r1_items_update')
                c.execute("UPDATE items SET flags='待审核' WHERE id=?",(self.src[17,'b'],))
            data,hits=self.compare(c)
            self.assertEqual(hits,0)
            self.assertNotIn(self.src[17,'b'],str(data))
            self.tick(c)
            self.assertEqual(self.compare(c)[1],18)

    def test_late_prefix_and_partial_cache_without_unknown_zero(self):
        with api.database(self.home) as c:
            self.tick(c)
            earlier=start-4*D
            rid=str(uuid.UUID(int=555555))
            api.maclog(c,[dict(id=rid,at=api.bounds(str(earlier))[0]+11*MIN,kind='note',app='',body='历史补录')])
            self.tick(c)
            result,hits=self.compare(c,**{'from':str(earlier)})
            backdated,_=self.compare(c,**{'from':str(earlier),'through':str(earlier)})
            self.assertEqual([event['id'] for event in backdated['evidence']],[rid])
            self.assertEqual(result['days'][0]['status'],'partial')
            self.assertGreaterEqual(hits,20)
            self.assertIsNone(result['days'][1]['observed_ms'])
            self.assertEqual(result['days'][1]['status'],'unknown')

    def test_uncommitted_changes_do_not_invalidate_permanently(self):
        with api.database(self.home) as c:
            self.tick(c)
            c.execute('BEGIN')
            c.execute('UPDATE items SET flags=? WHERE id=?',('待审核',self.src[5,'b']))
            result,_=self.compare(c)
            c.rollback()
            visible,hits=self.compare(c)
            self.assertGreater(visible['totals']['observed_ms'],result['totals']['observed_ms'])
            self.assertEqual(hits,18)

    def test_insert_replace_move_invalidates_both_windows(self):
        with api.database(self.home) as c:
            self.tick(c)
            begin=start
            finish=start+17*D
            rid=self.src[(0,'h')]
            with c:
                columns=[r[1] for r in c.execute('PRAGMA table_info(items)')]
                at=api.bounds(str(finish))[0]+17*MIN
                select=','.join('?' if name=='at' else name for name in columns)
                c.execute('INSERT OR REPLACE INTO items ('+','.join(columns)+') SELECT '+
                          select+' FROM items WHERE id=?',(at,rid))
            result,hits=self.compare(c,**{'from':str(begin),'through':str(finish)})
            self.assertEqual(hits,14)
            self.assertNotIn(rid,str(stats.run(c,self.home,api,self.request(through=str(begin)))))
            moved=stats.run(c,self.home,api,self.request(**{'from':str(finish),'through':str(finish),'limit':200}))
            self.assertIn(rid,str(moved))
            self.tick(c)
            self.assertEqual(self.compare(c)[1],18)

    def test_corrupt_derived_payload_falls_back_without_touching_source(self):
        with api.database(self.home) as c:
            self.tick(c)
            with c:c.execute("UPDATE ll_stats_rollup_r1 SET body=? WHERE day=?",(b'not-zlib',str(start)))
            _,hits=self.compare(c)
            self.assertEqual(hits,17)
            self.assertEqual(len(c.execute('SELECT id FROM items').fetchall()),18*9)

    def test_bad_summary_falls_back_to_authoritative_day(self):
        import zlib
        with api.database(self.home) as c:
            self.tick(c)
            with c:
                c.execute("UPDATE ll_stats_rollup_r1 SET body=? WHERE day=?",
                          (zlib.compress(b'{"status":"partial","events":1}'),str(start)))
            _,hits=self.compare(c)
            self.assertEqual(hits,17)

    def test_dispatch_is_backfill_only_and_rejects_client_paths(self):
        with api.database(self.home) as c:
            with self.assertRaises(ValueError):
                api.statistics_value(c,stats,self.home,api,None,{'mode':'stats_tick','home':'not accepted'})
            initial=api.statistics_value(c,stats,self.home,api,None,{'mode':'stats_tick'})
            self.assertGreater(initial['stat_days'],0)
            self.assertLessEqual(initial['stat_days'],stats._rollup.MAX_TICK_DAYS)
            self.assertTrue(initial['stat_pending'])
