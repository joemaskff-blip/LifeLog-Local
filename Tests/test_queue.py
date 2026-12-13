import sys, json, subprocess, sqlite3, os, unittest, time, tempfile, uuid
from pathlib import Path
from unittest.mock import patch
from test_worker import Tests as Fixture, L, T, DAY, ROOT, PNG, point

class Case(unittest.TestCase):
    setUp=Fixture.setUp
    put=Fixture.put
    add=Fixture.add
    scan=Fixture.scan
    call=Fixture.call
    rows=Fixture.rows
    def stage(self,batch):
        out=sqlite3.connect(self.home/'Outbox.sqlite3')
        with out:
            out.execute("CREATE TABLE IF NOT EXISTS batches(seq INTEGER PRIMARY KEY AUTOINCREMENT,payload BLOB NOT NULL)")
            out.execute('INSERT INTO batches(payload) VALUES(?)',(json.dumps(batch).encode(),))
        out.close()
del Fixture

class Outbox(Case):
    def test_relaunch(self):
        self.stage([point('open',T)])
        self.stage([point('gap',T+500)])
        self.stage([point('close',T+1000)])
        self.assertEqual(self.call('drain'),dict(saved=3,blocked=0))
        self.assertEqual(self.call('drain')['saved'],0)
        self.assertEqual(self.rows()['coverage'],0)
    def test_kill_before_ack(self):
        self.stage([point("note",T,text="断点")])
        code="""import os,sys
from pathlib import Path
sys.path.insert(0,sys.argv[1])
import lifelog as L
L.ack_batch=lambda *args:os._exit(77)
with L.database(Path(sys.argv[2])) as db:L.drain(db,Path(sys.argv[2]))
"""
        proc=subprocess.run([sys.executable,'-I','-B','-c',code,str(ROOT/'Core'),str(self.home)])
        self.assertEqual(proc.returncode,77)
        self.assertEqual(self.rows()['total'],1)
        self.assertEqual(self.call('drain'),dict(saved=0,blocked=0))
        self.assertEqual(self.rows()['total'],1)
    def test_atomic_bad_batch(self):
        self.stage([point('open',T),{'id':'bad'}])
        self.stage([point('note',T,text='完整')])
        self.assertEqual(self.call('drain'),dict(saved=1,blocked=1))
        self.assertEqual(self.call('drain'),dict(saved=0,blocked=1))
        self.assertEqual(self.rows()['total'],1)
    def test_collision_not_acknowledged(self):
        event=point('note',T,text='最初')
        self.stage([event])
        self.stage([dict(event,body='冲突')])
        self.assertEqual(self.call('drain'),dict(saved=1,blocked=1))
        self.assertEqual(self.rows()['rows'][0]['body'],'最初')
    def test_arrival_during_ack(self):
        self.stage([point('open',T)])
        original=L.ack_batch
        def inject(*args):
            self.stage([point('close',T+999)])
            original(*args)
        with patch.object(L,'ack_batch',inject):
            self.assertEqual(L.drain(self.db,self.home)['saved'],1)
        self.assertEqual(self.call('drain')['saved'],1)
        self.assertEqual(self.rows()['coverage'],999)

class Privacy(Case):
    def review(self):
        return self.rows()['reviews'][0]['token']
    def test_secret_never_indexed(self):
        first=self.add(T,'share',body='验证码 123456')
        self.assertEqual(self.scan()['added'],0)
        self.assertEqual(self.rows()['reviewCount'],1)
        self.assertEqual(self.rows()['total'],0)
        self.assertEqual(L.receipts(self.db),[])
        self.assertFalse((self.home/'Objects').exists())
        out=Path(L.backup(self.db,self.home)['output'])
        db=(out/'LifeLog.sqlite3').read_bytes()
        for snippet in (first.name,str(self.inbox),'验证码 123456'):
            self.assertNotIn(snippet.encode(),db)
        self.assertNotIn('123456',str(L.events(self.db,self.home,DAY)))
        dest=Path(L.export_day(self.db,self.home,DAY)['output'])
        self.assertEqual((dest/'events.jsonl').read_bytes(),b'')
    def test_reject_and_recheck(self):
        self.put('IMG_2.png',PNG)
        self.scan(review_media=True)
        token=self.review()
        L.decide(self.db,self.home,self.inbox,token,'skip')
        self.assertEqual(self.scan(recheck=True)['added'],0)
        self.assertEqual(self.rows()['reviewCount'],0)
        self.assertEqual(self.rows()['problemCount'],0)
        self.assertEqual(self.rows()['usedBytes'],0)
    def test_exact_approval(self):
        self.put('IMG_1.png',PNG)
        self.scan(review_media=True)
        self.scan(recheck=True)
        token=self.review()
        self.assertEqual(self.call('decide','--inbox',str(self.inbox),'--decision','approve','--token',token)['added'],1)
        self.assertEqual(self.rows()['usedBytes'],len(PNG))
        self.assertEqual(self.rows()['reviewCount'],0)
        with self.assertRaises(ValueError):L.decide(self.db,self.home,self.inbox,token,'approve')
    def test_replaced_before_approval(self):
        self.add(T,'share',body='密码管理')
        self.scan()
        token=self.review()
        self.add(T,'share',body='已替换')
        with self.assertRaises(ValueError):L.decide(self.db,self.home,self.inbox,token,'approve')
        self.assertEqual(self.rows()['total'],0)
        self.scan(review_media=True)
        self.assertNotEqual(self.review(),token)
    def test_quota_dedup_retry(self):
        self.put('IMG_1.png',PNG)
        self.put('IMG_2.png',PNG)
        self.put('IMG_3.png',PNG+b'a')
        self.assertEqual(self.scan(cap=len(PNG))['added'],2)
        self.assertEqual(self.rows()['usedBytes'],len(PNG))
        self.assertEqual(self.rows()['problemCount'],1)
        self.assertEqual(len(list((self.home/'Objects').rglob('*.png'))),1)
        self.assertEqual(self.scan(automatic=True,cap=500)['added'],1)
        self.assertEqual(self.rows()['usedBytes'],2*len(PNG)+1)
    def test_wrong_folder(self):
        self.put('IMG_2.png',PNG)
        self.scan(review_media=True)
        other=self.root/'other'
        other.mkdir()
        with self.assertRaises(ValueError):L.decide(self.db,self.home,other,self.review(),'approve')
    def test_upgrade2(self):
        self.put('IMG_1.png',PNG)
        self.scan()
        with self.db:
            for table in ['decisions','capacity','object_bytes']:self.db.execute('DROP TABLE '+table)
            self.db.execute('PRAGMA user_version=2')
        self.assertEqual(self.call('list')['usedBytes'],len(PNG))
    def test_approved_repair(self):
        self.put('IMG_1.png',PNG)
        self.scan(review_media=True)
        L.decide(self.db,self.home,self.inbox,self.review(),'approve')
        Path(self.rows()['rows'][0]['path']).unlink()
        self.scan(recheck=True,review_media=True)
        self.assertEqual(self.rows()['reviewCount'],0)
        self.assertEqual(L.audit(self.db,self.home)['faults'],0)
    def test_failed_quota_still_held(self):
        self.put('IMG_1.png',PNG)
        self.scan(review_media=True)
        with self.assertRaises(L.CapacityError):L.decide(self.db,self.home,self.inbox,self.review(),'approve',cap=1)
        self.assertEqual(self.rows()['reviewCount'],1)
        self.assertEqual(self.rows()['usedBytes'],0)

class Snapshot(Case):
    def test_backup_flushes_queue(self):
        self.stage([point('note',T,text='已排队')])
        snap=self.call('backup')
        self.assertEqual(snap['items'],1)
    def test_corrupt_queue_blocks_backup(self):
        self.stage([{'bad':'batch'}])
        with self.assertRaises(AssertionError):self.call('backup')
        self.assertFalse((self.home/'Exports').exists())
    def test_no_secret_in_argv(self):
        from types import SimpleNamespace
        secret=os.urandom(32)
        with patch.object(L.sys,'platform','darwin'),patch.object(L.subprocess,'run',return_value=SimpleNamespace(returncode=0)) as run:
            L.disk_image(['create','-stdinpass'],secret)
            self.assertEqual(run.call_args.args[0],['/usr/bin/hdiutil','create','-stdinpass'])
            self.assertEqual(run.call_args.kwargs['input'],secret)
    def test_mounter_retries_busy_only(self):
        busy=subprocess.CompletedProcess([],1,stderr=b"Resource busy")
        ok=subprocess.CompletedProcess([],0)
        denied=subprocess.CompletedProcess([],1,stderr=b"private/path authentication error")
        cmd=['attach','-mountpoint',str(self.root/'mnt'),'image.dmg']
        with patch.object(L.sys,'platform','darwin'),patch.object(L.time,'sleep'),patch.object(L.subprocess,'run',side_effect=[busy,ok,denied]) as run:
            L.disk_image(cmd,b"synthetic")
            self.assertEqual(run.call_count,2)
            with self.assertRaises(ValueError) as err:L.disk_image(cmd,b"wrong")
            self.assertNotIn("private",str(err.exception))
            self.assertEqual(run.call_count,3)
    def test_failed_encryption_cleans_staging(self):
        self.add(T)
        self.scan()
        with patch.object(L.sys,'platform','darwin'),patch.object(L,'disk_image',side_effect=ValueError('failed')):
            with self.assertRaises(ValueError):L.sealed(self.db,self.home,b'test-only-secret')
        self.assertEqual(list(self.home.glob('Backup-staging-*')),[])
        self.assertEqual(list((self.home/'Exports').rglob('LifeLog.sqlite3')),[])
        self.assertEqual(len(list((self.home/'Exports').rglob('INCOMPLETE'))),1)
    @unittest.skipUnless(sys.platform=='darwin','requires macOS hdiutil')
    def test_real_encrypted_roundtrip(self):
        password=uuid.uuid4().hex
        self.put('IMG_1.png',PNG)
        self.scan()
        self.stage([point('note',T,text='合成内容')])
        out=self.call('seal',data=password)
        folder=Path(out['output'])
        self.assertEqual([p.name for p in folder.iterdir()],['LifeLog.dmg'])
        image=folder/'LifeLog.dmg'
        with self.assertRaises(ValueError):
            with L.mounted(image,b'wrong-synthetic-pass\0'):pass
        dest=self.root/'unsealed'
        proc=subprocess.run([sys.executable,'-B','-I',str(ROOT/'Core/lifelog.py'),'unseal',
            '--home',str(dest),'--snapshot',str(image)],input=password,text=True,capture_output=True)
        self.assertEqual(proc.returncode,0,proc.stderr)
        with L.database(dest) as db:
            self.assertEqual(db.execute('SELECT count(*) FROM items').fetchone()[0],2)
            self.assertEqual(L.audit(db,dest)['faults'],0)

class MoreChecks(Case):
    def test_review_before_copy(self):
        self.add(T,'share',body='https://example.org/page?token=fake')
        with patch.object(L,'copy_one',side_effect=AssertionError('不应暂存待审正文')):
            self.assertEqual(self.scan()['added'],0)
        self.assertEqual(self.rows()['reviewCount'],1)
    def test_cli_decision(self):
        self.add(T,kind='share',body='不含敏感词的普通资料')
        self.call('scan','--review-media','--inbox',str(self.inbox))
        token=self.call('list')['reviews'][0]['token']
        self.call('decide','--decision','skip','--inbox',str(self.inbox),'--token',token)
        self.call('scan','--inbox',str(self.inbox),'--verify')
        self.assertEqual(self.rows()['total'],0)
        self.assertEqual(self.rows()['reviewCount'],0)
    def test_approval_race(self):
        self.add(T,kind='share',body='合成初稿')
        self.scan(review_media=True)
        token=self.rows()['reviews'][0]['token']
        orig=L.copy_one
        def replace_input(*args):
            self.add(T,kind='share',body='合成改稿')
            return orig(*args)
        with patch.object(L,'copy_one',replace_input):
            with self.assertRaises(BlockingIOError):L.decide(self.db,self.home,self.inbox,token,'approve')
        self.assertEqual(self.rows()['total'],0)
        self.assertEqual(self.rows()['reviewCount'],1)
