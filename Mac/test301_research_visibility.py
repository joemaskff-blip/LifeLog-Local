"""Isolated SQLite privacy races for live research and report evidence; no Mac."""
import argparse
import io
import json
import sqlite3
import sys
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from test140_memory import api, atlas

DAY='2026-12-15'
ID='00000000-0000-4000-8000-000000000301'
SECRET='旧可见资料（合成）；不能在隐藏之后发出。'


class ResearchVisibilityRace(unittest.TestCase):
    def setUp(self):
        root=tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.home=Path(root.name)
        self.db=self.home/'LifeLog.sqlite3'
        with api.database(self.home) as con:
            con.execute('PRAGMA journal_mode=WAL')
            atlas.schema(con)
            api.visibility_module().ensure(con)
            api.maclog(con,[dict(id=ID,at=api.bounds(DAY)[0]+3_600_000,kind='note',body=SECRET)])

    def call(self,mode,**kwargs):
        payload=json.dumps(dict(mode=mode,**kwargs)).encode()
        args=argparse.Namespace(cmd='statistics',item=None,day=DAY,vault_id='fixture-synthetic')
        with (patch.object(sys,'stdin',SimpleNamespace(buffer=io.BytesIO(payload))),
              patch.dict(sys.modules,{api.__name__:api})):
            return api.research_request(self.home,args)

    def stamp(self):
        return api.visibility_module().fresh(self.db)

    def mutate(self,state,text=''):
        with closing(sqlite3.connect(self.db)) as write,write:
            write.execute('INSERT OR REPLACE INTO ll_review VALUES (?,?,?)',(ID,state,text))

    def test_initial_generation_stable_across_ordinary_insert_updates_on_edits(self):
        start=self.stamp()
        first=self.call('source',ref=ID)
        self.assertEqual(first['_privacy'],start)
        with api.database(self.home) as con:
            api.maclog(con,[dict(id='00000000-0000-4000-8000-000000000302',kind='note',at=api.bounds(DAY)[0]+42_000_000,body='合成迟到资料')])
        after=self.call('source',ref=ID)
        self.assertEqual(start,after['_privacy'])
        self.assertGreater(after['_content'],first['_content'])
        with closing(sqlite3.connect(self.db)) as write,write:
            write.execute('UPDATE items SET flags=flags WHERE id=?',(ID,))
        self.assertEqual(start,self.stamp())
        self.mutate('纠正','只显示这条更正。')
        entry=self.call('source',ref=ID)
        self.assertNotEqual(start,entry['_privacy'])
        self.assertEqual(entry['text'],'只显示这条更正。')
        self.assertFalse(entry['path'])
        self.assertNotIn(SECRET,json.dumps(entry,ensure_ascii=False))

    def test_hide_committed_after_source_read_cannot_publish_stale_result(self):
        original=api.statistics_value
        def after(*a):
            result=original(*a)
            self.assertIn(SECRET,result['text'])
            self.mutate('隐藏')
            return result
        with patch.object(api,'statistics_value',side_effect=after):
            with self.assertRaisesRegex(ValueError,'可见性已变化'):
                self.call('source',ref=ID)
        with self.assertRaisesRegex(ValueError,'未公开'):
            self.call('source',ref=ID)

    def test_dashboard_comparison_snapshot_revoked_before_return(self):
        original=api.statistics_value
        def after(*a):
            result=original(*a)
            with closing(sqlite3.connect(self.db)) as write,write:
                write.execute("UPDATE items SET flags='待审核' WHERE id=?",(ID,))
            return result
        for mode in ('dashboard','comparison','report'):
            with self.subTest(mode=mode):
                with closing(sqlite3.connect(self.db)) as write,write:
                    write.execute("UPDATE items SET flags='' WHERE id=?",(ID,))
                with patch.object(api,'statistics_value',side_effect=after):
                    with self.assertRaisesRegex(ValueError,'可见性已变化'):
                        extra=dict(period='custom') if mode=='report' else {}
                        self.call(mode,**{'from':DAY,'through':DAY},**extra)

    def test_old_history_cannot_open_separate_current_evidence(self):
        report=self.call('publish',period='day',anchor=DAY)['report_id']
        self.assertEqual(self.call('report_read',report_id=report)['status'],'available')
        self.assertIn(SECRET,self.call('source',report_id=report,ref=ID)['text'])
        original=api.statistics_value
        def after(*a):
            result=original(*a)
            self.assertEqual(result['status'],'available')
            self.mutate('排除')
            return result
        with patch.object(api,'statistics_value',side_effect=after):
            with self.assertRaisesRegex(ValueError,'可见性已变化'):
                self.call('report_proof',report_id=report)
        self.assertEqual(self.call('report_read',report_id=report)['status'],'stale')
        with self.assertRaisesRegex(ValueError,'历史版本或证据'):
            self.call('source',report_id=report,ref=ID)

    def test_missing_trigger_fails_closed_and_repair_rotates_generation(self):
        first=self.stamp()
        with closing(sqlite3.connect(self.db)) as write,write:
            write.execute('DROP TRIGGER ll_live_visibility_review_insert_v1')
        self.assertIsNone(self.stamp())
        with self.assertRaisesRegex(ValueError,'可见性已变化'):
            self.call('source',ref=ID)
        with api.database(self.home):
            pass
        self.assertTrue(self.stamp())
        self.assertNotEqual(first,self.stamp())

    def test_final_publication_sqlite_reservation_orders_privacy_mutation(self):
        shown=self.stamp()
        with closing(sqlite3.connect(self.db,timeout=0)) as publisher,closing(sqlite3.connect(self.db,timeout=0)) as review:
            publisher.execute('BEGIN IMMEDIATE')
            self.assertEqual(api.visibility_module().current(publisher),shown)
            with self.assertRaisesRegex(sqlite3.OperationalError,'locked'):
                review.execute("INSERT INTO ll_review VALUES (?,'隐藏','')",(ID,))
            publisher.rollback()
            with review:review.execute("INSERT INTO ll_review VALUES (?,'隐藏','')",(ID,))
        self.assertNotEqual(shown,self.stamp())


if __name__=='__main__':
    unittest.main()
