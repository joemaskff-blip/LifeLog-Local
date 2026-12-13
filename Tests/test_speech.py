from pathlib import Path
from unittest import TestCase
import json
from test_worker import Tests as Fixture, L, DAY

TONE=Path(__file__).resolve().parents[1]/"examples"/"Phone-synthetic-tone.m4a"
R=L.recognition

class Speech(TestCase):
    setUp=Fixture.setUp
    put=Fixture.put
    scan=Fixture.scan
    call=Fixture.call

    def add(self, review=False):
        self.put("voice_20250115_190000_003.m4a",TONE.read_bytes())
        self.scan(review_media=review)
        self.db.commit()
        R.initialize(self.db)
        return L.events(self.db,self.home,DAY)

    def test_no_default_engine_or_public_speech_commands(self):
        row=self.add()[0]
        R.enqueue(self.db,row["id"],"speech",L.now())
        R.pause(self.db,False)
        self.assertEqual(L.process_speech(self.db,self.home,row["id"])["state"],"unavailable")
        self.assertEqual(self.db.execute("SELECT attempts FROM recognition_jobs").fetchone()[0],0)
        self.assertIsNone(self.call("list")["rows"][0]["transcript_method"])

    def test_review_voice_not_eligible(self):
        self.assertEqual(self.add(review=True),[])
        with self.assertRaises(ValueError):
            R.enqueue(self.db,"unknown","speech",L.now())

    def test_verified_synthetic_audio_search_and_export_reopen(self):
        row=self.add()[0]
        key=row["id"]
        R.enqueue(self.db,key,"speech",L.now())
        seen=[]
        def stub(path):
            seen.append(path)
            self.assertNotEqual(path,Path(row["path"]))
            self.assertEqual(path.read_bytes(),TONE.read_bytes())
            self.assertEqual(path.stat().st_mode & 0o077,0)
            return "合成转写 <单独字段> 中文检索"
        self.assertEqual(L.process_speech(self.db,self.home,key,offline_adapter=stub)["state"],"paused")
        self.assertFalse(seen)
        R.pause(self.db,False)
        self.assertEqual(L.process_speech(self.db,self.home,key,offline_adapter=stub),
                         {"state":"done","has_text":True})
        self.assertFalse(seen[0].exists())
        self.assertEqual(Path(row["path"]).read_bytes(),TONE.read_bytes())
        with L.database(self.home) as reopened:
            hit=L.events(reopened,self.home,DAY,query="合成转写 中文检索")[0]
            self.assertEqual(hit["body"],row["body"])
            self.assertIsNone(hit["recognized"])
            self.assertEqual(hit["transcript"],"合成转写 <单独字段> 中文检索")
            self.assertEqual(hit["transcript_method"],"本机转写")
            export=Path(L.export_day(reopened,self.home,DAY)["output"])
        self.assertIn("语音转写 · 本机",(export/"Daily.md").read_text())
        self.assertIn("&lt;单独字段&gt;",(export/"Timeline.html").read_text())
        self.assertEqual(json.loads((export/"events.jsonl").read_text())["transcript"],hit["transcript"])

del Fixture
