"""Cloud synthetic CP21/22 tests. No account, actual records, cable, Mac or model."""
import hashlib
import importlib.util
from pathlib import Path
import json
import contextlib
import sqlite3
import tempfile
import unittest
import uuid
from unittest.mock import patch

PATH=Path(__file__).resolve().parent/'WorkerSource'
def load(name):
    spec=importlib.util.spec_from_file_location(name,PATH/(name+'.py'))
    mod=importlib.util.module_from_spec(spec);spec.loader.exec_module(mod);return mod
api,stats=load('lifelog'),load('statistics')
DAY='2026-12-15'
D=api.bounds(DAY)[0]
M=60000


class Statistics(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home=Path(tmp.name)/'vault'
        ctx=api.database(self.home)
        self.c=ctx.__enter__()
        self.addCleanup(ctx.__exit__,None,None,None)

    def point(self,name,kind,app,when,device='Mac',body='',precision='ms'):
        ident=str(uuid.uuid5(uuid.NAMESPACE_URL,'cp21-fixture/'+name))
        api.maclog(self.c,[dict(id=ident,kind=kind,app=app,at=D+when,body=body)])
        if device!='Mac' or precision!='ms':
            with self.c:
                self.c.execute('UPDATE items SET device=?,precision=? WHERE id=?',(device,precision,ident))
        return ident

    def pair(self,name,app,a,b,device='Mac'):
        return (self.point(name+'/open','open',app,a,device),self.point(name+'/close','close',app,b,device))

    def ask(self,mode='dashboard',**kw):
        if 'from' not in kw and 'anchor' not in kw:kw.update({'from':DAY,'through':DAY})
        return stats.run(self.c,self.home,api,dict(mode=mode,**kw))

    def review(self,ident,state,text=''):
        with self.c:
            self.c.execute('CREATE TABLE IF NOT EXISTS ll_review(id TEXT PRIMARY KEY,state TEXT,correction TEXT)')
            self.c.execute('INSERT OR REPLACE INTO ll_review VALUES (?,?,?)',(ident,state,text))

    def test_overlapping_devices_and_categories(self):
        a=self.pair('mac-browser','Safari',10*M,15*M)
        b=self.pair('phone-chat','微信',13*M,18*M,'iPhone')
        c=self.pair('mac-multilabel','Adobe Premiere Pro',20*M,25*M)
        out=self.ask()
        self.assertEqual(out['totals'],dict(observed_ms=13*M,observed_intervals=3,events=6))
        self.assertEqual(out['coverage']['status'],'observed')
        self.assertIsNone(out['coverage']['unknown_minutes'])
        self.assertFalse(out['quality']['attention_measured'])
        categories={x['category']:x for x in out['categories']}
        self.assertEqual(set(categories),{'浏览','沟通','创作','影音'})
        for category in categories.values():
            self.assertEqual(category['observed_ms'],5*M)
            self.assertEqual(category['ratio_of_observed'],round(5/13,6))
        devs={r['device']:r['observed_ms'] for r in out['devices']}
        self.assertEqual(devs,{'Mac':10*M,'iPhone':5*M})
        self.assertGreater(sum(devs.values()),out['totals']['observed_ms'])
        self.assertTrue({a,b,c}.issubset({tuple(x['refs']) for x in out['evidence']}))
        chosen=self.ask(category='影音',device='Mac')
        self.assertEqual(chosen['totals']['observed_ms'],5*M)
        self.assertEqual(chosen['categories'][0]['ratio_of_observed'],1.0)
        self.assertEqual(self.ask(category='文档')['coverage']['status'],'unknown')

    def test_cross_midnight_late_close_and_derived_cache(self):
        a=self.point('late/open','open','Safari',-M)
        range_={'from':'2026-12-14','through':DAY}
        cold=self.ask('refresh',**range_)
        self.assertTrue(all(x['observed_ms'] is None for x in cold['days']))
        self.assertEqual(self.ask(**range_)['quality']['cache_hits'],2)
        b=self.point('late/close','close','Safari',M)
        changed=self.ask(**range_)
        self.assertEqual([x['observed_ms'] for x in changed['days']],[M,M])
        self.assertEqual(changed['totals']['observed_ms'],2*M)
        self.assertEqual(changed['totals']['observed_intervals'],1)
        self.assertEqual(changed['quality']['cache_hits'],0)
        self.assertEqual(sum(x['kind']=='session' and x['refs']==[a,b] for x in changed['evidence']),2)
        self.ask('refresh',**range_)
        self.assertEqual(self.ask(**range_)['quality']['cache_hits'],2)

    def test_visibility_and_explicit_label_changes_invalidate_without_read_write(self):
        a,b=self.pair('change','Safari',10*M,30*M)
        self.ask('refresh')
        self.review(a,'纠正','统计分类：开发、文档')
        state=self.ask()
        self.assertEqual(state['quality']['cache_hits'],0)
        valid=[x for x in state['evidence'] if x['kind']=='session']
        self.assertEqual(valid[0]['categories'],['开发','文档'])
        self.assertEqual(valid[0]['classification_basis'],'manual_category_label')
        self.ask('refresh')
        self.review(a,'隐藏','统计分类：开发、文档')
        self.assertEqual(self.ask()['quality']['cache_hits'],0)
        self.assertIsNone(self.ask()['totals']['observed_ms'])
        self.assertFalse(any(a in e['refs'] for e in self.ask()['evidence']))
        self.review(a,'纠正','任意叙述不会自动成为新分类')
        self.assertEqual(self.ask()['categories'][0]['category'],'浏览')

    def test_gap_and_uncertain_duration_are_not_zero_or_attention(self):
        self.point('unknown/open','open','Safari',10*M,precision='unknown')
        self.point('unknown/close','close','Safari',15*M)
        self.point('gap','gap','',16*M)
        self.point('unpaired','open','Notion',17*M)
        data=self.ask()
        self.assertIsNone(data['totals']['observed_ms'])
        self.assertEqual(data['coverage']['status'],'partial')
        self.assertEqual(data['coverage']['excluded_uncertain_intervals'],1)
        self.assertGreaterEqual(data['coverage']['anomalies'],1)
        self.assertEqual(self.ask(**{'from':'2026-12-14','through':'2026-12-14'})['coverage']['status'],'unknown')

    def test_unrelated_device_gap_does_not_taint_filtered_quality(self):
        self.pair('okmac','Safari',M,4*M)
        self.point('phone-unpaired','open','微信',2*M,'iPhone')
        self.point('phone-gap','gap','',5*M,'iPhone')
        whole=self.ask()
        self.assertEqual(whole['coverage']['status'],'partial')
        self.assertEqual(whole['coverage']['recorded_gaps'],1)
        mac=self.ask(device='Mac',category='浏览')
        self.assertEqual(mac['coverage']['status'],'observed')
        self.assertEqual(mac['coverage']['anomalies'],0)
        self.assertEqual(mac['totals']['observed_ms'],3*M)

    def test_read_modes_use_read_only_handle_and_never_cache_or_read_raw_body(self):
        note=self.point('note','note','',0,body='SENSITIVE_FIXTURE_SHOULD_NOT_BE_IN_RESULTS')
        path=self.home/'LifeLog.sqlite3'
        self.c.commit()
        before=(path.read_bytes(),path.stat().st_mtime_ns)
        with contextlib.closing(sqlite3.connect(path.as_uri()+'?mode=ro',uri=True)) as ro:
            ro.row_factory=sqlite3.Row
            ro.execute('PRAGMA query_only=ON')
            response=stats.run(ro,self.home,api,dict(mode='dashboard',**{'from':DAY,'through':DAY}))
            report=stats.run(ro,self.home,api,dict(mode='report',period='day',anchor=DAY))
            self.assertFalse(stats.table_exists(ro,'ll_stats_days'))
        self.assertEqual((path.read_bytes(),path.stat().st_mtime_ns),before)
        self.assertNotIn('SENSITIVE_FIXTURE_SHOULD_NOT_BE_IN_RESULTS',json.dumps([response,report]))
        self.assertEqual(response['evidence'][0]['refs'],[note])

    def test_all_report_periods_current_metrics_and_stable_digest(self):
        self.pair('same','Safari',10*M,13*M)
        self.pair('prior-week','Safari',-7*stats.DAY_MS+M,-7*stats.DAY_MS+3*M)
        cases={'day':(DAY,DAY),'week':('2026-12-14','2026-12-20'),'month':('2026-12-01','2026-12-31'),
               'quarter':('2026-10-01','2026-12-31'),'year':('2026-01-01','2026-12-31')}
        for period,(a,b) in cases.items():
            r=self.ask('report',period=period,anchor=DAY)
            s=self.ask(**{'from':a,'through':b})
            self.assertEqual((r['range'],r['totals']), (s['range'],s['totals']))
            self.assertIn('## 未知',r['report']['markdown'])
            self.assertEqual(r['report']['hypotheses'],[])
        weekly=self.ask('report',period='week',anchor=DAY)
        self.assertIsNone(weekly['report']['comparison']['delta_observed_ms'])
        self.assertEqual(weekly['report']['comparison']['observed_ms'],2*M)
        self.assertEqual(weekly['report']['comparison']['matched']['matched_days'],1)
        self.assertEqual(weekly['report']['comparison']['range']['from'],'2026-12-07')
        self.ask('refresh')
        self.assertEqual(self.ask('report',period='week',anchor=DAY)['report']['digest'],weekly['report']['digest'])
        custom=self.ask('report',period='custom',anchor=DAY,compare=False,**{'from':DAY,'through':DAY})
        self.assertIsNone(custom['report']['comparison'])
        self.assertEqual(len(custom['report']['digest']),64)

    def test_leap_fixed_tz_and_bounded_read(self):
        out=self.ask(**{'from':'2020-01-01','through':'2029-12-31'},limit=0)
        self.assertEqual(len(out['days']),3653)
        self.assertEqual(out['range']['timezone'],'UTC+08:00')
        self.assertEqual(api.bounds('2024-03-10')[1]-api.bounds('2024-03-10')[0],stats.DAY_MS)
        self.assertIn('2024-02-29',{d['day'] for d in out['days']})
        self.assertTrue(all(d['observed_ms'] is None for d in out['days']))
        with self.assertRaises(ValueError):self.ask(**{'from':'2020-01-01','through':'2030-12-31'})
        with self.assertRaises(ValueError):self.ask('refresh',**{'from':'2026-12-01','through':'2027-01-02'})
        with self.assertRaises(ValueError):self.ask(limit=True)

    def test_evidence_and_scan_caps_signal_incomplete(self):
        self.pair('cap-a','Safari',M,2*M)
        self.pair('cap-b','Notion',3*M,4*M)
        bounded=self.ask(limit=1)
        self.assertTrue(bounded['evidence_truncated'])
        self.assertFalse(bounded['truncated'])
        self.assertEqual(bounded['totals']['observed_ms'],2*M)
        with patch.object(stats,'MAX_DAY_ROWS',2):
            limited=self.ask()
            self.assertTrue(limited['truncated'])
            self.assertIsNone(limited['totals']['observed_ms'])
            self.assertEqual(limited['days'][0]['reason'],'day_scan_limit')


if __name__=='__main__':
    unittest.main()
