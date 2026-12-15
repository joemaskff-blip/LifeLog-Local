"""Verify private legacy daily extracts cannot republish after review."""
import json
import unittest
import uuid
import test060 as base
import test070 as center

class LegacyDailyPrivacy(unittest.TestCase):
    setUp=center.CenterTest.setUp
    call=center.CenterTest.call
    def test_existing_daily_and_related_quotes_are_masked_on_hide(self):
        ident=str(uuid.uuid4())
        note='合成私密注记。'
        base.api.maclog(self.c,[dict(id=ident,kind='note',app='随记',at=base.api.bounds('2026-12-14')[0]+3600000,body=note)])
        self.call('analyze')
        data=self.call('center','--day','2026-12-14')
        self.assertIn(note,json.dumps(data['brief'],ensure_ascii=False))
        archive=(self.home/'Daily'/'2026-12-14.json')
        raw=archive.read_bytes()
        self.c.execute("CREATE TABLE ll_review(id TEXT PRIMARY KEY,state TEXT,correction TEXT)")
        self.c.execute("INSERT INTO ll_review VALUES(?,?,?)",(ident,"隐藏",""))
        self.c.commit()
        hidden=self.call('center','--day','2026-12-14')
        self.assertNotIn(note,json.dumps(hidden['brief'],ensure_ascii=False))
        self.assertIsNone(hidden['brief']['outline'])
        self.assertEqual(archive.read_bytes(),raw)
