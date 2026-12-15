"""CP28 genuine statistics comparison and missing coverage contracts."""
import datetime as dt
import importlib.util
from pathlib import Path
import unittest

import test250_product_research as prod


def mod():
    loc=Path(__file__).resolve().parent/'WorkerSource'/'comparison.py'
    spec=importlib.util.spec_from_file_location('_comparison',loc)
    m=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def wave(first, observed, truncated=False, tz="UTC+08:00"):
    return dict(range=dict(timezone=tz),truncated=truncated,
                days=[dict(day=(dt.date.fromisoformat(first)+dt.timedelta(days=n)).isoformat(),
                           observed_ms=x,status='observed' if x is not None else 'unknown')
                      for n,x in enumerate(observed)])


class CoverageComparison(unittest.TestCase):
    def test_unknown_does_not_make_a_positive_delta(self):
        compare=mod().compare
        full=wave('2026-12-08',[60]*7)
        sparse=wave('2026-12-01',[60]*4+[None]*3)
        blocked=compare(full,sparse)
        self.assertEqual(blocked['matched_days'],4)
        self.assertIsNone(blocked['observed_delta_ms'])
        result=compare(full,wave('2026-12-01',[50]*6+[None]))
        self.assertEqual((result['matched_days'],result['observed_delta_ms']),(6,60))
        self.assertEqual(result['paired_days'][0],dict(current='2026-12-08',prior='2026-12-01'))

    def test_partial_truncation_timezone_and_weekday_are_not_comparable(self):
        compare=mod().compare
        full=wave('2026-12-08',[60]*7)
        self.assertEqual(compare(full,wave('2026-11-30',[60]*7))['reason'],'weekday_mismatch')
        self.assertIsNone(compare(full,wave('2026-12-01',[10]*7,truncated=True))['observed_delta_ms'])
        self.assertEqual(compare(full,wave('2026-12-01',[10]*7,tz='UTC'))['reason'],'timezone')
        partial=wave('2026-12-01',[60]*7)
        for row in partial['days'][:3]:row['status']='partial'
        self.assertIsNone(compare(full,partial)['observed_delta_ms'])

    def test_production_ipc_preserves_current_if_prior_before_1970(self):
        lab=prod.ProductResearch()
        lab.setUp()
        self.addCleanup(lab.doCleanups)
        lab.setup_items()
        d=lab.worker(dict(mode='comparison',limit=20,**{'from':'1970-01-01','through':'1970-01-01'}))
        self.assertEqual(d['current']['coverage']['status'],'unknown')
        self.assertIsNone(d['prior'])
        self.assertIsNone(d['comparison'])
