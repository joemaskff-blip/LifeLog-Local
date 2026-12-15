"""CP39 actual day/sidebar and Atlas command paths, with no model or user data."""
from contextlib import closing
import datetime as dt
import os
from pathlib import Path
import sqlite3
import tempfile
import unittest
import uuid

import test310_chat_query as production
from test140_memory import api,load

pretty=load('activity_display').duration_cn
A='2026-12-10'
B='2026-12-11'
C='2026-12-12'
D='2026-12-13'
M=60_000
H=60*M


class ActivityScopes(unittest.TestCase):
    worker=production.ProductionChat.worker

    @classmethod
    def setUpClass(cls):
        folder=tempfile.TemporaryDirectory(prefix='lifelog-cp39-scopes-')
        cls.addClassCleanup(folder.cleanup)
        cls.root=Path(folder.name)
        cls.home=cls.root/'db'
        cls.script=api.__file__
        cls.env=dict(os.environ,HOME=str(cls.root/'no-models'))
        cls.env.pop('PYTHONPATH',None)
        cls.env.pop('PYTHONHOME',None)
        with api.database(cls.home) as c:
            def span(day,device,app,begin,span_mins,blocked=False):
                mid=api.bounds(day)[0]
                start=mid+begin*M
                for kind,ts in (('open',start),('close',start+span_mins*M)):
                    rid=str(uuid.uuid4())
                    api.maclog(c,[dict(id=rid,kind=kind,at=ts,app=app,body='')])
                    with c:
                        c.execute('UPDATE items SET device=?,flags=? WHERE id=?',
                                  (device,'待审核' if blocked and kind=='close' else '',rid))
            exact=60*9
            for day in (A,B,C):
                span(day,'Mac','ChatGPT',exact,168)
            span(A,'iPhone','ChatGPT',12*60,47)
            span(B,'iPhone','ChatGPT',exact+30,47)
            span(C,'iPhone','ChatGPT',12*60,47,blocked=True)
            # A never-closed app must not create an observed span in either view.
            api.maclog(c,[dict(id=str(uuid.uuid4()),kind='open',at=api.bounds(C)[0]+22*H,
                               app='ChatGPT',body='')])

    def inspect_day(self,day):
        self.clock=api.bounds(day)[0]+23*H
        side=self.worker('list',{})
        dash=self.worker('statistics',dict(mode='dashboard',**{'from':day,'through':day}))
        question=self.worker('memory',dict(atlas='1',mode='ask',q='今天 ChatGPT 使用了多久？'))
        self.assertFalse(question['model'])
        turn=question['turns'][-1]
        ms=production.ProductionChat.observed(turn)
        return side,dash,turn,ms

    def test_same_fixture_reproduces_observed_47_minute_scope_difference(self):
        s,d,t,ms=self.inspect_day(A)
        per={(x['device'],x['app']):x['elapsed'] for x in s['stats']}
        self.assertEqual(per,{('Mac','ChatGPT'):168*M,('iPhone','ChatGPT'):47*M})
        self.assertEqual(ms,215*M)
        self.assertEqual(ms-per['Mac','ChatGPT'],47*M)
        self.assertEqual(s['statScope']['observed_ms'],215*M)
        self.assertEqual(d['totals']['observed_ms'],215*M)
        self.assertEqual(s['statScope']['basis'],'single_device_exact_app_foreground')
        self.assertEqual(s['statScope']['total_basis'],'observed_foreground_union')
        self.assertEqual(s['statScope']['snapshot_at_ms'],self.clock)
        self.assertEqual(s['statScope']['observed_through_ms'],api.bounds(A)[0]+(12*60+47)*M)
        self.assertFalse(s['statScope']['complete_coverage'])
        self.assertEqual(next(x['metric']['basis'] for x in t['sources'] if 'metric' in x),'per_app_foreground_union')

    def test_overlapping_devices_are_not_added(self):
        s,d,_,ms=self.inspect_day(B)
        self.assertEqual(sum(x['elapsed'] for x in s['stats']),215*M)
        self.assertEqual((s['statScope']['observed_ms'],d['totals']['observed_ms'],ms),(168*M,)*3)

    def test_hidden_endpoint_and_unpaired_session_do_not_count(self):
        s,d,_,ms=self.inspect_day(C)
        self.assertEqual({x['device']:x['elapsed'] for x in s['stats']},{'Mac':168*M})
        self.assertEqual(s['statScope']['status'],'partial')
        self.assertEqual((s['statScope']['observed_ms'],d['totals']['observed_ms'],ms),(168*M,)*3)

    def test_zero_vs_unknown_and_natural_duration_without_ms_loss(self):
        s,d,_,ms=self.inspect_day(D)
        self.assertEqual((s['statScope']['observed_ms'],d['totals']['observed_ms'],ms),(None,)*3)
        self.assertEqual(s['stats'],[])
        for ms,label in ((70_754_756,'19 小时 39 分'),(10_502_007,'2 小时 55 分'),(1,'不到 1 秒'),
                         (0,'0 秒'),(90_000,'1 分钟 30 秒'),(None,'未知'),(87_000_000,'24 小时 10 分'),(-2_700_000,'−45 分钟')):
            with self.subTest(ms=ms):self.assertEqual(pretty(ms),label)
