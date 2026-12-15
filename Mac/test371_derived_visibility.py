"""CP40 regression: open original-source/synthesis fence for derived media."""
import json
import sqlite3
from contextlib import closing
from unittest import TestCase
from unittest.mock import patch

import test301_research_visibility as base
from test301_research_visibility import api,DAY
from test060 import proc
from WorkerSource import recognition

IMG="00000000-0000-4000-8000-000000000371"
VOICE="00000000-0000-4000-8000-000000000372"
HASH_IMAGE='a'*64
HASH_VOICE='b'*64

class DerivedVisibility(TestCase):
    setUp=base.ResearchVisibilityRace.setUp
    call=base.ResearchVisibilityRace.call
    stamp=base.ResearchVisibilityRace.stamp

    def media(self):
        with api.database(self.home) as c:
            for ref,kind,digest,ext in ((IMG,'image',HASH_IMAGE,'.png'),(VOICE,'voice',HASH_VOICE,'.m4a')):
                api.insert(c,dict(id=ref,device='iPhone',kind=kind,app='',at=api.bounds(DAY)[0]+100,
                    first_seen=api.bounds(DAY)[0],precision='sec',origin='fixture',
                    body='',digest=digest,ext=ext,flags='',source='synthetic:'+ref,original_time=''))
        return self.stamp()

    def initial(self):
        with api.database(self.home) as c:proc.schema(c,api.visibility_module())

    def mutate(self,sql,values=()):
        with closing(sqlite3.connect(self.db)) as c,c:
            c.execute("PRAGMA trusted_schema=OFF")
            c.execute(sql,values)

    def result(self,kind,digest,text,state='done'):
        self.mutate("INSERT OR REPLACE INTO local_media VALUES(?,?,?,?,?,?)",
                    (digest,kind,state,json.dumps(dict(text=text)),0,0))

    def test_initial_extraction_keeps_previous_numeric_visibility_and_content(self):
        old=self.media()
        cmp=self.call('dashboard',**{'from':DAY,'through':DAY})
        self.initial()
        self.result('image',HASH_IMAGE,'第一段 OCR')
        self.result('voice',HASH_VOICE,'第一段 ASR')
        with api.database(self.home) as c:recognition.initialize(c,api.visibility_module())
        self.assertEqual(self.stamp(),old)
        self.assertEqual(self.call('dashboard',**{'from':DAY,'through':DAY})['_content'],cmp['_content'])
        self.assertEqual(self.call('understand_source',ref=IMG)['extraction']['text'],'第一段 OCR')

    def test_replace_and_delete_published_text_bump_existing_native_fence(self):
        self.media();self.initial()
        for ref,kind,tag in ((IMG,'image',HASH_IMAGE),(VOICE,'voice',HASH_VOICE)):
            self.result(kind,tag,'旧内容')
            old=self.stamp()
            # Metadata-only changes are not edits. REPLACE comes from old app.
            self.mutate('UPDATE local_media SET attempt=42 WHERE hash=?',(tag,))
            self.assertEqual(self.stamp(),old)
            self.result(kind,tag,'旧内容')
            self.assertEqual(self.stamp(),old)
            self.result(kind,tag,'新内容')
            after=self.stamp()
            self.assertNotEqual(after,old)
            self.assertEqual(self.call('understand_source',ref=ref)['extraction']['text'],'新内容')
            self.mutate('DELETE FROM local_media WHERE hash=?',(tag,))
            self.assertNotEqual(self.stamp(),after)

    def test_explicit_ocr_first_publication_and_fallback_supersession(self):
        old=self.media();self.initial()
        with api.database(self.home) as c:
            recognition.initialize(c,api.visibility_module())
            recognition.enqueue(c,IMG,'ocr',1)
            recognition.pause(c,False)
            job=recognition.claim(c,'ocr',2,item=IMG)
            self.assertTrue(recognition.finish(c,job,3,text='明确的截图内容'))
        self.assertEqual(self.stamp(),old)
        self.result('voice',HASH_VOICE,'已公开转写')
        self.mutate("INSERT INTO recognition_jobs(item,engine,digest,ext,state,scheduled,result) VALUES(?,?,?,?,'done',0,?)",
                    (VOICE,'speech',HASH_VOICE,'.m4a','取代旧转写'))
        now=self.stamp()
        self.assertNotEqual(now,old)
        self.assertEqual(self.call('understand_source',ref=VOICE)['extraction']['text'],'取代旧转写')
        self.mutate("UPDATE recognition_jobs SET state='failed' WHERE item=?",(VOICE,))
        self.assertNotEqual(self.stamp(),now)

    def test_concurrent_replacement_blocks_stale_source_snapshot_before_return(self):
        self.media();self.initial()
        self.result('image',HASH_IMAGE,'旧片段（仅供合成测试）')
        original=api.statistics_value
        def read_then_change(*args):
            result=original(*args)
            self.assertIn('旧片段',result['extraction']['text'])
            self.result('image',HASH_IMAGE,'新片段')
            return result
        with patch.object(api,'statistics_value',side_effect=read_then_change):
            with self.assertRaisesRegex(ValueError,'可见性已变化'):
                self.call('understand_source',ref=IMG)
        self.assertEqual(self.call('understand_source',ref=IMG)['extraction']['text'],'新片段')

    def test_fence_gap_fail_closed_and_repair_rotates(self):
        self.media();self.initial()
        self.result('image',HASH_IMAGE,'已公开 OCR')
        last=self.stamp()
        self.mutate('DROP TRIGGER ll_live_visibility_derived_media_delete_v1')
        self.assertIsNone(self.stamp())
        with self.assertRaisesRegex(ValueError,'可见性已变化'):
            self.call('understand_source',ref=IMG)
        with api.database(self.home):pass
        self.assertIsNotNone(self.stamp())
        self.assertNotEqual(self.stamp(),last)
