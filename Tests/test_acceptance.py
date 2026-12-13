"""Independent checks, synthetic files only, run from a LifeLog Local root."""
from pathlib import Path
import sys, os, unittest
sys.path.insert(0,str(Path(__file__).resolve().parent))
from test_worker import Tests as F,L,DAY,T,PNG
class Acceptance(unittest.TestCase):
    setUp=F.setUp
    scan=F.scan
    add=F.add
    put=F.put
    call=F.call
    rows=F.rows
    def test_credential_share(self):
        self.add(T,'share',body="密码：DEMO-ONLY-SYNTHETIC")
        self.scan()
        self.assertEqual((self.rows()['reviewCount'],self.rows()['total']),(1,0))
    def test_short_media(self):
        self.put("IMG_incomplete.png",PNG[:8])
        self.put("voice_20250115_190000_003.m4a",b'\0\0\0\x20ftypM4A ')
        self.scan()
        self.assertEqual((len(L.receipts(self.db)),self.rows()['problemCount']),(0,2))
    def test_media_replaced_with_complete_source(self):
        tone=(Path(__file__).resolve().parents[1]/'examples/Phone-synthetic-tone.m4a').read_bytes()
        audio='voice_20250115_190000_003.m4a'
        for name,data in [('IMG_fix.png',PNG),(audio,tone)]:
            self.put(name,data[:-5])
        self.assertEqual(self.scan()['added'],0)
        self.assertEqual(self.rows()['problemCount'],2)
        for name,data in [('IMG_fix.png',PNG),(audio,tone)]:
            self.put(name,data)
        self.assertEqual(self.scan()['added'],2)
        self.assertEqual(self.rows()['problemCount'],0)
        self.assertEqual(self.scan(recheck=True)['added'],0)
        self.assertEqual(len(L.receipts(self.db)),2)
    def test_pending_private_text_absent_from_exports_and_snapshot(self):
        self.add(T,'share',body='临时密码：SYNTHETIC-CANARY')
        self.scan()
        for command in ['daily','backup']:
            out=Path(self.call(command)['output'])
            self.assertFalse(any(b'SYNTHETIC-CANARY' in p.read_bytes() for p in out.rglob('*') if p.is_file()))
        self.assertEqual(self.rows()['reviewCount'],1)
    def test_skip_replay_same_content(self):
        self.add(T,'share',body='普通模拟内容')
        self.scan(review_media=True)
        L.decide(self.db,self.home,self.inbox,self.rows()['reviews'][0]['token'],'skip')
        self.assertEqual(self.scan(recheck=True)['added'],0)
    def test_partial_coverage_one_ms_gap(self):
        p=self.root/'demo.csv';p.write_text(','.join(L.mt5_history.COLUMNS)+'\n')
        for a,b in [('2025-01-13T16:00:00Z','2025-01-14T11:00:00Z'),('2025-01-14T11:00:00.001Z','2025-01-14T16:00:00Z')]:
            L.mt5_history.ingest(self.db,p,'demo',a,b,'verified_manual',True,L.now())
        self.assertIsNone(L.trading_day(self.db,'2025-01-14')['sources'][0]['total_deals'])
    def test_incomplete_backup_rejected(self):
        self.add(T);self.scan()
        snap=Path(L.backup(self.db,self.home)['output'])
        next((snap/'Objects').rglob('*.txt')).write_text('damaged')
        with self.assertRaises(ValueError): L.restore(snap,self.root/'fresh')
        self.assertEqual(self.rows()['total'],1)
        self.assertTrue((self.root/'fresh/INCOMPLETE').is_file())
    def test_conflicting_phone_event_does_not_confirm_mt5(self):
        self.add(T,app='MT5');self.scan()
        self.add(T,app='模拟其他应用');self.scan(recheck=True)
        self.assertEqual(self.rows()['conflicts'],1)
        self.assertFalse(self.rows()['trading']['observed_app'])
    def test_real_date_image(self):
        image=self.put("IMG_date.png",PNG)
        os.utime(image,(T/1000-86400,)*2)
        self.scan()
        self.assertEqual(self.rows()['total'],0)
        self.assertEqual(L.report(self.db,self.home,'2025-01-14')['total'],1)
    def test_partial_secret_export(self):
        self.add(T,'share',body='合成验证码 TESTONLY')
        self.scan()
        out=Path(self.call('daily')['output'])
        self.assertFalse(any(b'TESTONLY' in p.read_bytes() for p in out.rglob('*') if p.is_file()))
    def test_claim_while_paused(self):
        self.put("IMG_q.png",PNG)
        self.scan()
        item=L.events(self.db,self.home,DAY,all_days=True)[0]['id']
        R=L.recognition
        R.initialize(self.db);R.enqueue(self.db,item,'ocr',0)
        self.assertEqual(L.process_ocr(self.db,self.home,item,lambda _: self.fail('unexpected processing')),{"state":"paused"})
del F
if __name__=='__main__':unittest.main(verbosity=2)
