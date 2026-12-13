import unittest
from pathlib import Path
from unittest.mock import patch
from test_worker import DAY
from test_worker import Tests as Fixture, L, PNG
import recognition as R

class Recognition(unittest.TestCase):
    setUp=Fixture.setUp
    put=Fixture.put
    scan=Fixture.scan
    rows=Fixture.rows
    call=Fixture.call
    def add_job(self):
        self.put("IMG_001.png",PNG)
        self.scan()
        item=self.rows()["rows"][0]["id"]
        self.db.commit()
        R.initialize(self.db)
        self.assertTrue(R.enqueue(self.db,item,"ocr",100))
        return item
    def test_default_paused_and_duplicate(self):
        item=self.add_job()
        self.assertFalse(R.enqueue(self.db,item,"ocr",100))
        self.assertIsNone(R.claim(self.db,"ocr",100))
        R.pause(self.db,False)
        self.assertEqual(R.claim(self.db,"ocr",100)["item"],item)
    def test_review_and_type_gate(self):
        self.put("IMG_001.png",PNG)
        self.scan(review_media=True)
        self.db.commit()
        self.assertEqual(self.rows()["total"],0)
        R.initialize(self.db)
        with self.assertRaises(ValueError):R.enqueue(self.db,"not-indexed","ocr",1)
        item=self.add_job_after_review()
        with self.assertRaises(ValueError):R.enqueue(self.db,item,"speech",1)
    def add_job_after_review(self):
        self.put("IMG_002.png",PNG+b"x")
        self.scan()
        self.db.commit()
        return self.rows()["rows"][0]["id"]
    def test_claim_is_exclusive_recovers_and_rejects_stale_worker(self):
        item=self.add_job()
        R.pause(self.db,False)
        old=R.claim(self.db,"ocr",100)
        with L.database(self.home) as second:
            R.initialize(second)
            self.assertIsNone(R.claim(second,"ocr",101))
            at=100+R.LEASE_MS
            new=R.claim(second,"ocr",at)
            self.assertEqual(new["item"],item)
            self.assertNotEqual(old["token"],new["token"])
            self.assertFalse(R.finish(self.db,old,at,text="过期"))
            self.assertTrue(R.finish(second,new,at,text="本地识别"))
        self.assertEqual(self.db.execute("SELECT result FROM recognition_jobs").fetchone()[0],"本地识别")
        self.assertEqual(self.db.execute("SELECT count(*) FROM texts").fetchone()[0],0)
        self.assertEqual(self.rows()["rows"][0]["body"],"")
    def test_backoff_failed_manual_retry_and_empty_valid_result(self):
        item=self.add_job()
        R.pause(self.db,False)
        at=100
        for attempt in range(1,R.ATTEMPTS+1):
            job=R.claim(self.db,"ocr",at)
            self.assertEqual(job["attempt"],attempt)
            self.assertTrue(R.finish(self.db,job,at,problem="engine_error"))
            self.assertIsNone(R.claim(self.db,"ocr",at+1))
            at+=30000*attempt
        self.assertIsNone(R.claim(self.db,"ocr",at))
        self.assertTrue(R.retry(self.db,item,"ocr",at))
        job=R.claim(self.db,"ocr",at)
        self.assertTrue(R.finish(self.db,job,at,text=""))
        self.assertEqual(R.status(self.db)["counts"],[("ocr","done",1)])

    def test_production_cli_preserves_pause_and_does_not_auto_run(self):
        self.put("IMG_001.png",PNG)
        self.call("scan","--inbox",str(self.inbox))
        before=self.call("list","--all-days")
        item=before["rows"][0]["id"]
        self.assertTrue(before["ocrPaused"])
        for _ in range(2):
            self.assertEqual(self.call("ocr-run","--item",item),{"state":"paused"})
        self.call("ocr-control","--ocr-control","resume")
        queue=self.call("list","--all-days")
        self.assertFalse(queue["ocrPaused"])
        self.assertEqual(queue["rows"][0]["ocr_state"],"queued")
        self.assertEqual(self.db.execute("SELECT attempts FROM recognition_jobs").fetchall()[0][0],0)
        self.call("ocr-control","--ocr-control","pause")
        self.assertTrue(self.call("list","--all-days")["ocrPaused"])

    def test_verified_copy_is_selected_searchable_and_exported_separately(self):
        self.put("IMG_001.png",PNG)
        self.put("IMG_002.png",PNG+b"other")
        self.scan()
        rows=L.events(self.db,self.home,DAY,all_days=True)
        a,b=rows
        self.db.commit()
        R.initialize(self.db)
        when=L.now()
        R.enqueue(self.db,a["id"],"ocr",when-1)
        R.enqueue(self.db,b["id"],"ocr",when)
        R.pause(self.db,False)
        copies=[]
        def fake(image):
            copies.append(image)
            source=Path(b["path"])
            self.assertNotEqual(image,source)
            self.assertEqual(image.read_bytes(),source.read_bytes())
            self.assertEqual(image.stat().st_mode&0o077,0)
            return "合成文字 <原样> <script> 另一个词"
        self.assertEqual(L.process_ocr(self.db,self.home,b["id"],fake),{"state":"done","has_text":True})
        self.assertFalse(copies[0].exists())
        self.assertEqual(L.process_ocr(self.db,self.home,b["id"],fake)["state"],"done")
        self.assertEqual(len(copies),1)
        hit=L.events(self.db,self.home,DAY,"合成文字 另一个词",all_days=True)
        self.assertEqual([(r["id"],r["body"],r["method"]) for r in hit],[(b["id"],"","Apple Vision")])
        self.assertTrue(Path(b["path"]).exists())
        self.assertEqual(self.db.execute("SELECT count(*) FROM texts").fetchone()[0],0)
        self.assertEqual(self.db.execute("SELECT state FROM recognition_jobs WHERE item=?",(a["id"],)).fetchone()[0],"queued")
        export=Path(L.export_day(self.db,self.home,L.local(b["at"]).date().isoformat())["output"])
        self.assertIn("图片识别 · Apple Vision",(export/"Daily.md").read_text())
        html=(export/"Timeline.html").read_text()
        self.assertIn("&lt;script&gt;",html)
        self.assertNotIn("合成文字 <原样>",html)
        restored=self.root/"restore-recognition"
        backup=L.backup(self.db,self.home)["output"]
        L.restore(Path(backup),restored)
        with L.database(restored) as copy:
            result=L.events(copy,restored,DAY,"合成文字 另一个词",all_days=True)
            self.assertEqual([(r["id"],r["recognized"]) for r in result],
                             [(b["id"],"合成文字 <原样> <script> 另一个词")])


    def test_bad_digest_and_permission_never_reach_engine_then_can_retry(self):
        item=self.add_job()
        R.pause(self.db,False)
        source=Path(L.events(self.db,self.home,DAY,all_days=True)[0]["path"])
        source.write_bytes(b"changed")
        def forbidden(_):
            self.fail("unverified data reached engine")
        got=L.process_ocr(self.db,self.home,item,forbidden)
        self.assertEqual(got,{"state":"failed","problem":"unreadable"})
        R.retry(self.db,item,"ocr",L.now())
        source.write_bytes(PNG)
        with patch.object(L,"check_object",side_effect=PermissionError):
            self.assertEqual(L.process_ocr(self.db,self.home,item,forbidden),{"state":"failed","problem":"permission"})
        R.retry(self.db,item,"ocr",L.now())
        self.assertEqual(L.process_ocr(self.db,self.home,item,lambda _: ""),{"state":"done","has_text":False})

    def test_oversize_and_timeout_fail_without_writing_text(self):
        item=self.add_job()
        R.pause(self.db,False)
        with patch.object(L,"OCR_MAX_BYTES",1):
            got=L.process_ocr(self.db,self.home,item,lambda _: self.fail("oversized object reached engine"))
        self.assertEqual(got,{"state":"failed","problem":"too_large"})
        R.retry(self.db,item,"ocr",L.now())
        def timeout(_):
            raise L.subprocess.TimeoutExpired("synthetic",30)
        self.assertEqual(L.process_ocr(self.db,self.home,item,timeout),{"state":"queued","problem":"engine_error"})
        self.assertEqual(self.db.execute("SELECT count(*) FROM texts").fetchone()[0],0)

    def test_distinct_job_not_claimed_while_other_job_in_progress(self):
        first=self.add_job()
        self.put("IMG_002.png",PNG+b"b")
        self.scan()
        self.db.commit()
        second=next(r["id"] for r in L.events(self.db,self.home,DAY,all_days=True) if r["id"]!=first)
        R.enqueue(self.db,second,"ocr",100)
        R.pause(self.db,False)
        job=R.claim(self.db,"ocr",100,item=first)
        with L.database(self.home) as other:
            self.assertIsNone(R.claim(other,"ocr",101,item=second))
            self.assertTrue(R.finish(self.db,job,102,text="first"))
            self.assertEqual(R.claim(other,"ocr",103,item=second)["item"],second)

del Fixture
