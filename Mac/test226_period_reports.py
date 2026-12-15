"""CP28-A: encrypted worker internals on an explicitly disposable synthetic store."""
import datetime as dt
import hashlib
import sqlite3
import subprocess
import sys
import unittest
import uuid
from pathlib import Path
from unittest.mock import patch

import test060 as fixture
from WorkerSource import period_reports as p, statistics as stats

DAY='2026-12-14'
AFTER='2026-12-15'


class PeriodReports(unittest.TestCase):
    setUp=fixture.ArchiveTest.setUp

    def events(self,n=1,day=DAY,app="Pages",offset=0):
        a,_=fixture.api.bounds(day)
        rows=[]
        for i in range(n):
            when=a+(i+1+offset)*120000
            rows.extend((dict(kind='open',app=app,id=str(uuid.uuid4()),at=when),
                         dict(kind='close',app=app,id=str(uuid.uuid4()),at=when+60000)))
        fixture.api.maclog(self.c,rows)
        return rows

    def now(self):
        return fixture.api.bounds(AFTER)[0]+3600000

    def request(self,mode,**extra):
        return p.run(self.c,stats,fixture.api,dict(mode=mode,**extra))

    def publish(self,d=DAY,**extra):
        return self.request('publish',period='day',anchor=d,**extra)

    def test_legacy_preserved_metadata_only_and_revision_never_overwrites(self):
        self.events()
        old='{"legacy":"opaque older bytes; never render this"}'
        with self.c:
            self.c.execute("""CREATE TABLE ll_period_reports_v1(
                 period TEXT PRIMARY KEY, first TEXT NOT NULL,last TEXT NOT NULL,sha TEXT NOT NULL,payload TEXT NOT NULL)""")
            self.c.execute("INSERT INTO ll_period_reports_v1 VALUES(?,?,?,?,?)",('day',DAY,DAY,hashlib.sha256(old.encode()).hexdigest(),old))
        legacy=self.request('report_history')['items'][0]
        self.assertTrue(legacy['legacy'])
        self.assertIsNone(legacy['generated_ms'])
        self.assertEqual(self.request('report_read',report_id=legacy['report_id'])['status'],'legacy_unverified')
        new=self.publish()['report_id']
        self.assertEqual(self.request('report_read',report_id=new)['item']['revision'],2)
        self.assertEqual(self.publish()['report_id'],new)
        self.assertEqual(self.c.execute("SELECT payload FROM ll_period_reports_v1").fetchone()[0],old)
        self.assertEqual(self.c.execute("SELECT count(*) FROM ll_period_reports_v2").fetchone()[0],2)

    def test_full_proof_over_sample_cap_and_reference_pagination(self):
        events=self.events(50)
        saved=self.publish()
        found=self.request('report_read',report_id=saved['report_id'])
        self.assertEqual(found['status'],'available')
        self.assertEqual(found['report']['evidence'],[])
        self.assertEqual(found['report']['totals']['observed_ms'],50*60000)
        self.assertNotEqual(found['report']['report']['facts'][0]['refs'],[])
        self.assertEqual(found['proof']['items'],len(events)*2)
        first=self.request('report_proof',report_id=saved['report_id'],day=DAY,limit=80)
        other=self.request('report_proof',report_id=saved['report_id'],day=DAY,limit=200,offset=80)
        self.assertEqual((len(first['refs']),len(other['refs'])),(80,120))
        self.assertEqual({x['role'] for x in first['refs']+other['refs']},{'event','interval_open','interval_close'})
        self.assertEqual({x['id'] for x in first['refs']+other['refs']},{e['id'] for e in events})
        canonical=[[x["day"],x["role"],x["id"],x["occurrence"],p.encoded(x["details"])]
                   for x in first['refs']+other['refs']]
        self.assertEqual(first["evidence_sha256"],p.digest(p.encoded([p.PROOF_VERSION,canonical])))
        self.assertTrue(first['has_more'])
        self.assertFalse(other['has_more'])

    def test_late_input_and_review_update_keep_old_rows_but_refuse_stale_body(self):
        old_events=self.events()
        one=self.publish()['report_id']
        # A late, distinct interval; identical app opens at exactly the same
        # timestamp would be ambiguous rather than two measured sessions.
        self.events(offset=3)
        stale=self.request('report_read',report_id=one)
        self.assertEqual(stale['status'],'stale')
        self.assertNotIn('report',stale)
        self.assertEqual(self.request('report_proof',report_id=one)['refs'],[])
        two=self.publish()['report_id']
        with self.c:
            self.c.execute("CREATE TABLE ll_review(id TEXT PRIMARY KEY,state TEXT,correction TEXT)")
            self.c.execute("INSERT INTO ll_review VALUES(?,'排除','')",(old_events[0]['id'],))
        self.assertEqual(self.request('report_read',report_id=two)['status'],'stale')
        three=self.publish()['report_id']
        self.assertEqual(self.request('report_read',report_id=three)['report']['totals']['observed_ms'],60000)
        self.assertEqual(self.c.execute("SELECT count(*) FROM ll_period_reports_v2").fetchone()[0],3)
        self.assertEqual({x['revision'] for x in self.request('report_history',period="day")['items']},{1,2,3})
        with self.c:self.c.execute("UPDATE ll_review SET state='隐藏' WHERE id=?",(old_events[0]['id'],))
        self.assertEqual(self.request('report_read',report_id=three)['status'],'stale')

    def test_period_scope_filters_and_comparison_dependencies(self):
        self.events(day='2026-12-13')
        self.events()
        a=self.publish(compare=True)['report_id']
        b=self.publish(category='文档')['report_id']
        c=self.publish(d='2026-12-13')['report_id']
        self.assertEqual(len({a,b,c}),3)
        available=self.request('report_read',report_id=a)
        self.assertEqual(available['status'],'available')
        ref=self.request('report_proof',report_id=a)
        self.assertEqual({x['day'] for x in ref['refs']},{DAY,'2026-12-13'})
        self.events(day='2026-12-13')
        self.assertEqual(self.request('report_read',report_id=a)['status'],'stale')
        self.assertEqual(self.request('report_read',report_id=b)['status'],'stale')  # conservative cross-day dependency
        narrow=self.request('report_history',**{'from':'2026-12-13','through':'2026-12-13'})
        self.assertEqual([x['report_id'] for x in narrow['items']],[c])

    def test_backfill_retries_and_reclaims_expired_lease_after_restart(self):
        self.events()
        self.events(day='2026-10-01')
        clock=[self.now()]
        class Api:
            def __getattr__(self,k):
                return (lambda:clock[0]) if k=="now" else getattr(fixture.api,k)
        api=Api()
        with patch.object(p,"compute",side_effect=sqlite3.OperationalError("synthetic failure")):
            first=p.tick(self.c,stats,api)
        self.assertEqual(first["state"],"retry")
        key,due=self.c.execute("SELECT job_id,due FROM ll_period_report_jobs_v2 WHERE state='retry'").fetchone()
        self.assertGreater(due,clock[0])
        # An expired lease from an interrupted process is resumable.
        with self.c:
            self.c.execute("UPDATE ll_period_report_jobs_v2 SET lease=?,token='interrupted',state='running' WHERE job_id=?",(clock[0]-1,key))
        detached=sqlite3.connect(self.home/"LifeLog.sqlite3")
        detached.row_factory=sqlite3.Row
        try:
            second=p.tick(detached,stats,api)
        finally:detached.close()
        self.assertEqual(second["state"],"published")
        self.assertEqual(self.c.execute("SELECT attempts,state FROM ll_period_report_jobs_v2 WHERE job_id=?",(key,)).fetchone()[1],'done')
        self.assertGreaterEqual(self.c.execute("SELECT count(*) FROM ll_period_report_jobs_v2 WHERE state='queued'").fetchone()[0],1)
        self.assertEqual(self.c.execute("SELECT count(*) FROM ll_period_reports_v2").fetchone()[0],1)

    def test_missing_capture_trigger_does_not_revive_old_report_after_repair(self):
        self.events()
        original=self.publish()["report_id"]
        with self.c:self.c.execute("DROP TRIGGER ll_period_items_insert_v2")
        self.events(app="Safari")
        self.assertEqual(self.request("report_read",report_id=original)["status"],"stale")
        with self.c:p.prepare(self.c)
        self.assertEqual(self.request("report_read",report_id=original)["status"],"stale")
        newest=self.publish()["report_id"]
        self.assertNotEqual(newest,original)
        self.assertEqual(self.request("report_read",report_id=newest)["status"],"available")
        self.assertEqual(self.request("report_proof",report_id=original)["refs"],[])

    def test_prior_day_change_requeues_filtered_comparison_scope(self):
        self.events(day="2026-12-13");self.events()
        a=self.publish(category="文档",device="Mac",compare=True)["report_id"]
        self.events(day="2026-12-13")
        with self.c:p.queue_dirty(self.c,stats,self.now())
        row=self.c.execute("""SELECT state,settings FROM ll_period_report_jobs_v2
                             WHERE json_extract(settings,'$.period')='day'
                             AND json_extract(settings,'$.category')='文档'""").fetchone()
        self.assertIsNotNone(row)
        self.assertEqual(row[0],"queued")
        self.assertIn('"compare":true',row[1])
        self.assertEqual(self.request("report_read",report_id=a)["status"],"stale")

    def test_proof_limit_publishes_explicit_partial_without_losing_originals(self):
        rows=self.events()
        with patch.object(p,"MAX_REFS",1),patch.object(fixture.api,"now",return_value=self.now()):
            out=self.request('report_tick')
        self.assertEqual(out['state'],'published')
        read=self.request('report_read',report_id=out['report_id'])
        self.assertEqual(read['status'],'available')
        self.assertEqual(read['proof']['status'],'partial')
        self.assertEqual(read['proof']['reasons'],['reference_bound'])
        self.assertEqual(read['report']['totals']['observed_ms'],60_000)
        refs=self.request('report_proof',report_id=out['report_id'])
        self.assertEqual(refs['index_status'],'partial')
        self.assertEqual(refs['refs'],[])
        self.assertEqual(self.c.execute("SELECT count(*) FROM items").fetchone()[0],len(rows))

    def test_cli_detached_cannot_tick_or_write_and_history_is_readonly(self):
        self.events();saved=self.publish()['report_id']
        target=self.home/'LifeLog.sqlite3'
        fingerprint=(target.read_bytes(),target.stat().st_mtime_ns)
        cmd=[sys.executable,'-IB',fixture.api.__file__,'statistics','--home',str(self.home)]
        for raw,status in (('{"mode":"report_tick"}',1),('{"mode":"report_retry"}',1),
                           ('{"mode":"publish","period":"day","anchor":"2026-12-14"}',1),
                           ('{"mode":"report_history"}',0),(f'{{"mode":"report_read","report_id":"{saved}"}}',0)):
            proc=subprocess.run(cmd,input=raw,text=True,capture_output=True)
            self.assertEqual(proc.returncode,status,proc.stderr)
        self.assertEqual((target.read_bytes(),target.stat().st_mtime_ns),fingerprint)


if __name__=='__main__':
    unittest.main()
