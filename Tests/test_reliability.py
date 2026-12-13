import hashlib, os, sqlite3, subprocess, sys, time
from pathlib import Path
from unittest.mock import patch
import unittest
from test_worker import Tests as BaseCases, L, T, DAY, ROOT, PNG, point

class Reliability(unittest.TestCase):
    setUp=BaseCases.setUp
    put=BaseCases.put
    add=BaseCases.add
    scan=BaseCases.scan
    call=BaseCases.call
    rows=BaseCases.rows
    def object(self):
        return Path(self.rows()['rows'][0]['path'])
    def test_crash_around_receipt(self):
        src=self.add(T)
        original=src.read_bytes()
        code="""import sys, os
from pathlib import Path
sys.path.insert(0,sys.argv[1])
import lifelog as L
fn=L.acknowledge
def crash(*args):
    if sys.argv[4]=='after':fn(*args)
    os._exit(73)
L.acknowledge=crash
with L.database(Path(sys.argv[2])) as db:
    L.ingest(db,Path(sys.argv[2]),Path(sys.argv[3]))
"""
        for edge in ('before','after'):
            result=subprocess.run([sys.executable,'-I','-B','-c',code,str(ROOT/'Core'),str(self.home),str(self.inbox),edge])
            self.assertEqual(result.returncode,73)
            self.assertEqual(self.rows()['total'],0)
            self.assertEqual(L.receipts(self.db),[])
        self.assertEqual(self.call("scan","--inbox",str(self.inbox),"--auto")['added'],1)
        self.assertEqual(self.scan(recheck=True)['added'],0)
        self.assertEqual(len(self.call('receipts')['rows']),1)
        self.assertEqual(src.read_bytes(),original)
    def test_disk_failure(self):
        self.add(T)
        with patch.object(L,'sync_dir',side_effect=OSError(28,'full')):
            self.assertEqual(self.scan()['added'],0)
        self.assertEqual(len(L.receipts(self.db)),0)
        self.assertEqual(self.rows()['problemCount'],1)
        self.assertEqual(self.scan(automatic=True)['added'],1)
    def test_audit_resume_repair(self):
        for i in range(3):self.add(T+i,kind='share',body='内容'+str(i))
        self.scan()
        a,b,c=[Path(r['path']) for r in self.rows()['rows']]
        a.unlink()
        b.write_bytes(b'x'*b.stat().st_size)
        for i in range(3):
            result=self.call("audit","--limit","1")
            self.assertEqual(result["done"],i+1)
        self.assertEqual((result['faults'],result['active']),(2,False))
        self.assertEqual(self.rows()['problemCount'],2)
        out=L.export_day(self.db,self.home,DAY)
        self.assertEqual(out['missing'],2)
        self.assertEqual(len(list((Path(out['output'])/'media').iterdir())),1)
        self.assertEqual(self.scan(recheck=True)['added'],0)
        self.assertEqual(self.rows()['problemCount'],0)
        self.assertEqual(self.call("audit")['faults'],0)
    def test_unique_object_budget(self):
        self.put('IMG_1.png',PNG)
        self.put('IMG_2.png',PNG)
        self.add(T)
        self.scan()
        r=L.audit(self.db,self.home,budget=1)
        self.assertEqual((r['done'],r['total'],r['active']),(1,2,True))
        self.assertEqual(L.audit(self.db,self.home)['done'],2)
    def test_versions_and_alias(self):
        self.add(T)
        self.add(T+2000,kind='close')
        self.scan()
        self.assertEqual(self.rows()['coverage'],2000)
        self.add(T,suffix=' (2)')
        self.assertEqual(self.scan()['added'],0)
        self.add(T,suffix=' (2)',app='变动')
        self.assertEqual(self.scan()['added'],1)
        self.assertEqual(self.rows()['coverage'],0)
        self.assertEqual(self.rows()['conflicts'],1)
        conflicts=self.call('receipts','--conflicts')['rows']
        self.assertEqual(len(conflicts),3)
        self.assertEqual(len({r['digest'] for r in conflicts}),2)
        self.assertTrue(all('待核' in r['flags'] for r in conflicts))
    def test_automatic_queue_and_idle(self):
        for i in range(5):self.add(T+i)
        self.assertEqual(self.scan(limit=2,automatic=True)['remaining'],3)
        scandir=os.scandir
        def guard(path):
            self.assertNotEqual(path,self.inbox)
            return scandir(path)
        with patch.object(os,'scandir',side_effect=guard):
            self.assertEqual(self.scan(limit=2,automatic=True)['remaining'],1)
            self.assertEqual(self.scan(automatic=True)['added'],1)
            self.assertEqual(self.scan(automatic=True)['added'],0)
        self.add(T+5)
        self.assertEqual(self.scan(automatic=True)['added'],1)
    def test_inplace_periodic_check(self):
        self.add(T)
        self.scan()
        before=self.inbox.stat()
        self.add(T,app='其他应用')
        os.utime(self.inbox,ns=(before.st_atime_ns,before.st_mtime_ns))
        with patch.object(L,'now',return_value=L.now()+L.RECONCILE_MS+1):
            self.assertEqual(self.scan(automatic=True)['added'],1)
    def test_switch_inbox(self):
        self.add(T)
        self.put('.IMG_2.png.icloud','x')
        self.scan()
        self.inbox=self.root/'other'
        self.inbox.mkdir()
        self.add(T,app='另一个')
        self.scan(automatic=True)
        self.assertEqual(self.rows()['problemCount'],0)
        self.assertEqual(len(L.receipts(self.db)),2)
    def test_wait_then_arrive(self):
        f=self.add(T)
        os.utime(f,None)
        self.scan(automatic=True)
        os.utime(f,(time.time()-4,)*2)
        self.assertEqual(self.scan(automatic=True)['added'],1)
    def test_v1_upgrade(self):
        other=self.root/'old'
        other.mkdir()
        with sqlite3.connect(other/'LifeLog.sqlite3') as db:
            db.executescript(L.SCHEMA.split('CREATE INDEX IF NOT EXISTS item_object')[0]+'PRAGMA user_version=1;')
            db.execute('INSERT INTO items VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
                       ('old','iPhone','image','',T,T,'unknown','mtime','','a'*64,'.png','','IMG_1.png',None,''))
        db.close()
        for _ in range(2):
            with L.database(other) as db:
                self.assertEqual(len(L.receipts(db)),1)
                self.assertEqual(L.audit(db,other)['faults'],1)
                self.assertEqual(db.execute('PRAGMA user_version').fetchone()[0],3)
del BaseCases

class Restore(unittest.TestCase):
    setUp=Reliability.setUp
    put=Reliability.put
    add=Reliability.add
    scan=Reliability.scan
    def setup_backup(self):
        self.add(T)
        self.put('IMG_20.png',PNG)
        self.scan()
        L.maclog(self.db,[point('note',T,text='原文')])
        self.fresh=self.root/'恢复 #01'
        return Path(L.backup(self.db,self.home)['output'])
    def test_roundtrip_cli_and_replay(self):
        src=self.setup_backup()
        checksum=L.file_digest(src/'LifeLog.sqlite3')
        p=subprocess.run([sys.executable,'-I','-B',str(ROOT/'Core/lifelog.py'),'restore',
            '--snapshot',str(src),'--home',str(self.fresh)],capture_output=True,text=True)
        self.assertEqual(p.returncode,0,p.stderr)
        self.assertEqual(L.file_digest(src/'LifeLog.sqlite3'),checksum)
        with L.database(self.fresh) as db:
            self.assertEqual(db.execute('SELECT count(*) FROM items').fetchone()[0],3)
            self.assertEqual(len(L.receipts(db)),2)
            self.assertEqual(L.ingest(db,self.fresh,self.inbox,automatic=True)['added'],0)
            self.assertEqual(L.audit(db,self.fresh)['faults'],0)
            self.assertEqual(len(L.events(db,self.fresh,DAY,'原文')),1)
    def test_existing_or_nested(self):
        src=self.setup_backup()
        for target in (self.home,src,src/'sub',self.inbox):
            with self.assertRaises(ValueError):L.restore(src,target)
        self.assertEqual(self.db.execute('SELECT count(*) FROM items').fetchone()[0],3)
    def test_bad_db(self):
        src=self.setup_backup()
        with (src/'LifeLog.sqlite3').open('ab') as f:f.write(b'broken')
        with self.assertRaisesRegex(ValueError,'SHA-256'):L.restore(src,self.fresh)
        self.assertTrue((self.fresh/'INCOMPLETE').exists())
        with self.assertRaises(ValueError):
            with L.database(self.fresh):pass
    def test_corrupt_object(self):
        src=self.setup_backup()
        obj=next(src.rglob('*.png'))
        obj.write_bytes(b'z'*len(PNG))
        with self.assertRaisesRegex(ValueError,'SHA-256'):L.restore(src,self.fresh)
        self.assertTrue((self.fresh/'INCOMPLETE').exists())
    def test_link_not_followed(self):
        src=self.setup_backup()
        obj=next(src.rglob('*.png'))
        obj.unlink()
        obj.symlink_to(self.inbox/'IMG_20.png')
        with self.assertRaises(ValueError):L.restore(src,self.fresh)
        self.assertTrue((self.fresh/'INCOMPLETE').exists())
    def test_interrupted_restore(self):
        src=self.setup_backup()
        with patch.object(L,'snapshot_files',side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):L.restore(src,self.fresh)
        self.assertTrue((self.fresh/'INCOMPLETE').exists())
        with self.assertRaises(ValueError):L.restore(src,self.fresh)
        self.assertEqual(L.restore(src,self.root/'new')['items'],3)
    def test_incomplete_or_missing_manifest(self):
        src=self.setup_backup()
        marker=src/'INCOMPLETE'
        marker.touch()
        with self.assertRaises(ValueError):L.restore(src,self.fresh)
        marker.unlink()
        (src/'snapshot.json').unlink()
        with self.assertRaises(ValueError):L.restore(src,self.fresh)
        self.assertFalse(self.fresh.exists())

class Interaction(unittest.TestCase):
    setUp=Reliability.setUp
    put=Reliability.put
    add=Reliability.add
    scan=Reliability.scan
    call=Reliability.call
    def test_conflict_filter_protocol(self):
        self.add(T)
        self.scan()
        self.add(T,app="修订")
        self.add(T+100)
        self.scan()
        data=self.call("list","--conflicts")
        self.assertEqual(len(data["rows"]),2)
        self.assertEqual(data["conflicts"],1)
        self.assertTrue(data["lastReceipt"].endswith("+08:00"))
        for e in data["rows"]:
            self.assertTrue(e["received"].endswith("+08:00"))
            self.assertEqual(len(e["digest"]),64)
    def test_words(self):
        L.maclog(self.db,[point('note',T,app='随记',text='五分钟 收线 100%')])
        self.assertEqual(len(self.call('list','--query',data='100%  随记 五分')['rows']),1)
        self.assertEqual(len(self.call('list','--query',data='100% 一分钟')['rows']),0)
    def test_smoke_worker_contract(self):
        self.add(T,kind='share',body='模拟分享')
        note=point('note',T,text='模拟随记')
        import json
        self.call('log',data=json.dumps([note,note]))
        self.call('scan','--inbox',str(self.inbox))
        self.assertEqual(self.call('audit')['done'],1)
        data=self.call('list','--all-days')
        self.assertEqual(data['total'],2)
        self.assertTrue(set('day rows more coverage stats counts problems issues problemCount unpaired total audit conflicts lastReceipt'.split())<=set(data))
        for entry in data['rows']:
            for key in 'id device label kind app when body path flags origin source received'.split():
                self.assertIsInstance(entry[key],str)
    def test_build_bundle_contract(self):
        import plistlib
        script=(ROOT/'Start.command').read_text()
        plist=plistlib.loads(script.split("<<'PLIST'\n")[1].split("\nPLIST")[0].encode())
        self.assertEqual(plist['CFBundleExecutable'],'LifeLog')
        self.assertLess(script.index('--smoke-test'),script.index('mv "$APP"'))
        self.assertTrue(os.access(ROOT/'Start.command',os.X_OK))
    def test_reserve_and_retry(self):
        from types import SimpleNamespace
        self.add(T)
        with patch.object(L.shutil,'disk_usage',return_value=SimpleNamespace(free=512<<20)):
            self.assertEqual(self.scan(reserve_mib=512)['added'],0)
        self.assertIn('磁盘',L.report(self.db,self.home,DAY)['problems'][0]['detail'])
        self.assertEqual(L.receipts(self.db),[])
        with patch.object(L.shutil,'disk_usage',return_value=SimpleNamespace(free=1<<30)):
            self.assertEqual(self.scan(automatic=True,reserve_mib=512)['added'],1)
        self.assertEqual(L.report(self.db,self.home,DAY)['problemCount'],0)
    def test_noop_cli(self):
        self.add(T)
        self.assertTrue(self.call('scan','--inbox',str(self.inbox),'--auto')['changed'])
        self.assertFalse(self.call('scan','--inbox',str(self.inbox),'--auto')['changed'])
    def test_placeholder_no_repeated_writes(self):
        self.put('.IMG_x.png.icloud','x')
        self.scan(automatic=True)
        before=self.db.total_changes
        self.scan(automatic=True)
        self.assertEqual(before,self.db.total_changes)
        self.assertEqual(L.report(self.db,self.home,DAY)['problemCount'],1)
    def test_large_queue_bounds(self):
        for i in range(40): self.add(T+i)
        self.scan(limit=2,automatic=True)
        original=Path.lstat
        visits=[]
        def counter(path):
            if path.parent==self.inbox.resolve():visits.append(path.name)
            return original(path)
        with patch.object(Path,'lstat',counter):
            self.assertEqual(self.scan(limit=3,automatic=True),dict(added=3,remaining=35))
        self.assertEqual(len(set(visits)),3)
