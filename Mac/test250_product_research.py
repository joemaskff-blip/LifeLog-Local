"""End-to-end tests for the same isolated worker protocol used by SwiftUI."""
import json
import os
import subprocess
import sys
import unittest

import test060 as base

api=base.api
DAY='2026-12-15'
MS=api.bounds(DAY)[0]
BASE_PAYLOAD=dict(mode='dashboard',**{'from':DAY,'through':DAY},limit=25)


class ProductResearch(unittest.TestCase):
    setUp=base.ArchiveTest.setUp
    add=base.ArchiveTest.add

    def worker(self, payload, action='statistics', allowed=True):
        cmd=[sys.executable,'-IB',api.__file__,action,'--home',str(self.home)]
        r=subprocess.run(cmd,input=json.dumps(payload),capture_output=True,text=True,timeout=12)
        if allowed:
            self.assertEqual(r.returncode,0,r.stderr)
            return json.loads(r.stdout)
        self.assertNotEqual(r.returncode,0)
        self.assertFalse(r.stdout.strip())

    def setup_items(self):
        api.maclog(self.c,[dict(id='5b62669e-07d4-41be-9f08-910ca562e701',at=MS+1000,kind='open',app='Books'),
                           dict(id='5b62669e-07d4-41be-9f08-910ca562e702',at=MS+361000,kind='close',app='Books'),
                           dict(id='5b62669e-07d4-41be-9f08-910ca562e703',at=MS+1200,kind='note',app='随记',body='星河项目记录：这是一条合成本机原件。')])
        self.c.commit()

    def test_dashboard_report_same_truth_and_readonly(self):
        self.setup_items()
        db=self.home/'LifeLog.sqlite3'
        before=(db.read_bytes(),db.stat().st_mtime_ns)
        dash=self.worker(BASE_PAYLOAD)
        report=self.worker(dict(BASE_PAYLOAD,mode='report',period='custom',compare=False))
        self.assertEqual(dash['totals'],report['totals'])
        self.assertEqual(dash['range'],report['range'])
        self.assertEqual(dash['totals']['observed_ms'],360_000)
        self.assertEqual(dash['coverage']['days_unknown'],0)
        self.assertNotEqual(report['report']['markdown'],'')
        self.assertEqual(before,(db.read_bytes(),db.stat().st_mtime_ns))

    def test_evidence_revalidates_current_exclusion(self):
        self.setup_items()
        ref='5b62669e-07d4-41be-9f08-910ca562e703'
        got=self.worker(dict(mode='source',ref=ref))
        self.assertEqual(got['id'],ref)
        self.assertIn('合成本机原件',got['text'])
        self.c.execute("UPDATE items SET flags='待审核' WHERE id=?",(ref,))
        self.c.commit()
        self.worker(dict(mode='source',ref=ref),allowed=False)
        self.assertFalse(any(ref in item['refs'] for item in self.worker(BASE_PAYLOAD)['evidence']))
        self.c.execute("UPDATE items SET flags='拍摄时间待核实' WHERE id=?",(ref,))
        self.c.commit()
        self.assertEqual(self.worker(dict(mode='source',ref=ref))['id'],ref)
        self.c.execute('CREATE TABLE IF NOT EXISTS ll_review(id TEXT PRIMARY KEY,state TEXT NOT NULL,correction TEXT NOT NULL)')
        self.c.execute("INSERT INTO ll_review VALUES(?, '排除','')",(ref,))
        self.c.commit()
        self.worker(dict(mode='source',ref=ref),allowed=False)
        self.worker(dict(mode='source',ref='../not-a-record'),allowed=False)

    def test_detached_worker_cannot_persist_or_open_incomplete(self):
        self.setup_items()
        self.worker(dict(BASE_PAYLOAD,mode='refresh'),allowed=False)
        self.worker(dict(mode='publish',period='day',anchor=DAY),allowed=False)
        self.worker(dict(mode='commit',plan={},confirmed=True),action='research-study',allowed=False)
        verdict=self.worker(dict(mode='list'),action='research-study')
        self.assertEqual(verdict['studies'],[])
        (self.home/'INCOMPLETE').touch()
        self.worker(BASE_PAYLOAD,allowed=False)
        self.worker(dict(mode='list'),action='research-study',allowed=False)
