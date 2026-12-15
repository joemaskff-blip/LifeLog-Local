"""CP30-R1: natural calendar comparison and fair bounded report persistence."""
import datetime as dt
import sqlite3
import unittest
from unittest.mock import patch

import test226_period_reports as old
import test280_cp30_comparison as previous
import test250_product_research as prod
from WorkerSource import period_reports as p, statistics as stats


class Comparison(unittest.TestCase):
    def test_strict_does_not_treat_descriptive_month_or_missing_as_comparable(self):
        m=previous.mod()
        a=previous.wave('2026-04-01',[40]*29+[None])
        a['days'][0]['status']='partial'
        b=previous.wave('2026-03-01',[50]*31)
        x=m.compare(a,b,'month')
        self.assertEqual(x['reason'],'range_shape')
        self.assertIsNone(x['observed_delta_ms'])
        d=x['description']
        self.assertEqual(d['current'],dict(observed_ms=1_160,valid_days=28,partial_days=1,missing_days=1,calendar_days=30,truncated=False))
        self.assertEqual(d['prior']['calendar_days'],31)
        self.assertEqual(d['ordinal_coverage'],dict(observed_on_both=28,positions=30))
        self.assertIsNone(d['comparable']['observed_delta_ms'])
        self.assertIn('no_actual_change_or_causality',d['limitations'])

    def test_production_ipc_natural_previous_periods_and_shape_validation(self):
        lab=prod.ProductResearch()
        lab.setUp()
        self.addCleanup(lab.doCleanups)
        lab.setup_items()
        cases={
            'day':('2026-04-05','2026-04-04','2026-04-04'),
            'week':('2026-04-05','2026-03-23','2026-03-29'),
            'month':('2026-04-05','2026-03-01','2026-03-31'),
            'quarter':('2026-04-05','2026-01-01','2026-03-31'),
            'year':('2026-04-05','2025-01-01','2025-12-31'),
        }
        for period,(anchor,a,b) in cases.items():
            with self.subTest(period=period):
                out=lab.worker(dict(mode='comparison',period=period,anchor=anchor,limit=0))
                self.assertEqual((out['prior']['range']['from'],out['prior']['range']['through']),(a,b))
                self.assertEqual(out['comparison']['description']['period'],period)
                self.assertIsNone(out['comparison']['observed_delta_ms'])


class BoundedReports(unittest.TestCase):
    setUp=old.PeriodReports.setUp
    events=old.PeriodReports.events
    now=old.PeriodReports.now
    request=old.PeriodReports.request

    def test_quarter_proof_finishes_and_annual_keeps_complete_days_when_capped(self):
        for day,count in [('2026-01-01',2),('2026-01-02',3),('2026-05-01',5),('2026-08-01',9)]:
            self.events(count,day)
        with patch.object(p,'MAX_REFS',30):
            q=self.request('publish',period='quarter',anchor='2026-01-01')['report_id']
            y=self.request('publish',period='year',anchor='2026-01-01')['report_id']
        qr=self.request('report_read',report_id=q)
        yr=self.request('report_read',report_id=y)
        self.assertEqual(qr['proof']['status'],'complete')
        self.assertEqual(yr['proof']['status'],'partial')
        self.assertEqual(yr['proof']['items'],20)
        self.assertEqual(qr['report']['totals']['observed_ms'],5*60_000)
        self.assertEqual(yr['report']['totals']['observed_ms'],19*60_000)
        self.assertEqual(len(self.request('report_proof',report_id=y,day='2026-01-02')['refs']),12)
        self.assertEqual(len(self.request('report_proof',report_id=y,day='2026-05-01')['refs']),0)
        self.assertEqual(self.c.execute('SELECT count(*) FROM items').fetchone()[0],38)

    def test_annual_body_budget_discards_explicit_details_instead_of_total(self):
        self.events(4,'2026-01-01')
        with patch.object(p,'MAX_BODY',10_000):
            y=self.request('publish',period='year',anchor='2026-01-01',compare=True)['report_id']
        out=self.request('report_read',report_id=y)
        self.assertEqual(out['report']['days'],[])
        self.assertEqual(out['report']['totals']['observed_ms'],240_000)
        self.assertIn('report_detail_bound',out['report']['report']['coverage_limits'])
        self.assertEqual(out['proof']['status'],'complete')
        self.assertEqual(self.request('report_proof',report_id=y)['index_status'],'complete')

    def test_truncated_statistics_are_labeled_and_not_strictly_compared(self):
        self.events(2,'2026-01-01')
        self.events(4,'2026-01-02')
        with patch.object(stats,'MAX_DAY_ROWS',5):
            key=self.request('publish',period='year',anchor='2026-01-01',compare=True)['report_id']
        out=self.request('report_read', report_id=key)['report']
        self.assertTrue(out['truncated'])
        self.assertIn('current_statistics_bound',out['report']['coverage_limits'])
        self.assertIsNone(out['report']['comparison']['delta_observed_ms'])

    def test_oldest_job_gets_fourth_claim_even_with_persistent_recent_traffic(self):
        self.events(1,'2026-01-01')
        clock=[self.now()]
        base=old.fixture.api
        class Api:
            def __getattr__(self,k):
                return (lambda:clock[0]) if k=='now' else getattr(base,k)
        api=Api()
        outputs=[]
        for n in range(4):
            # A fresh recent job exists on every wake. Simulate restart by
            # using a separate connection each time.
            d=dt.date.fromisoformat('2026-12-14')+dt.timedelta(days=n)
            self.events(1,d.isoformat(),offset=n)
            with old.fixture.api.database(self.home) as row:
                report=p.tick(row,stats,api)
            outputs.append(self.request('report_read',report_id=report['report_id'])['item']['first'])
            clock[0]+=p.DAY
        self.assertEqual(outputs[:3],['2026-12-14','2026-12-15','2026-12-16'])
        self.assertLess(outputs[3],'2026-03-01')

    def test_retry_never_claims_not_yet_due_job_then_resumes(self):
        self.events()
        clock=[self.now()]
        base=old.fixture.api
        class Api:
            def __getattr__(self,k):
                return (lambda:clock[0]) if k=='now' else getattr(base,k)
        api=Api()
        with patch.object(p,'compute',side_effect=sqlite3.OperationalError('fixture')):
            bad=p.tick(self.c,stats,api)
        self.assertEqual(bad['state'],'retry')
        job,due=self.c.execute("SELECT job_id,due FROM ll_period_report_jobs_v2 WHERE state='retry'").fetchone()
        p.tick(self.c,stats,api)
        self.assertEqual(self.c.execute('SELECT state,attempts FROM ll_period_report_jobs_v2 WHERE job_id=?',(job,)).fetchone()[:],('retry',1))
        clock[0]=due
        self.assertEqual(p.tick(self.c,stats,api)['state'],'published')


if __name__=='__main__':
    unittest.main()
