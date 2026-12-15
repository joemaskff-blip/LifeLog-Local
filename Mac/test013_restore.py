"""CP07 integration: sealed macOS mounts are not exercised; every byte is synthetic."""
import argparse
import errno
import json
import os
import shutil
import select
import signal
import subprocess
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

import test060 as base

api, proc = base.api, base.proc
DAY = '2026-12-14'
STAMP = (api.bounds(DAY)[0] + 36000000) / 1000


class RestoreIntegration(unittest.TestCase):
    setUp, add, ingest, runjob = (base.ArchiveTest.setUp, base.ArchiveTest.add,
                                   base.ArchiveTest.ingest, base.ArchiveTest.runjob)

    @staticmethod
    def fingerprint(root):
        return sorted((str(f.relative_to(root)), proc.digest(f.read_bytes())) for f in root.rglob('*') if f.is_file())

    def sample(self):
        assets = {'IMG_2020.png': Path('Assets/Check.png').read_bytes(),
                  'voice_20261214_100010_000.m4a': Path('../examples/Phone-synthetic-tone.m4a').read_bytes()}
        for name, contents in assets.items():
            path = self.inbox / name
            path.write_bytes(contents)
            os.utime(path,(STAMP,STAMP))
        self.add('note_20261214_110000_000.txt','合成随记，不含个人信息。')
        source = self.fingerprint(self.inbox)
        self.assertEqual(self.ingest()['added'],3)
        self.runjob()
        for _ in range(3):
            if not self.runjob(lambda *_: {'text':'合成识别，周三回顾。','engine':'mock'})['pending']:break
        pairs=proc.read_pair(self.home/'Daily',DAY)
        self.assertIsNotNone(pairs)
        self.assertEqual(len(pairs[1]['events']),3)
        self.assertEqual(pairs[1]['media_status'],{'done':2})
        return source, pairs

    def runcli(self, target, *args, check=True):
        return subprocess.run([sys.executable, '-IB', api.__file__, *args, '--home', str(target)],
                              check=check,capture_output=True,text=True,timeout=10)

    def test_two_separate_replays_and_refuse_existing_target(self):
        originals, expected = self.sample()
        backup = Path(api.backup(self.c,self.home)['output'])
        self.assertFalse((backup/'Daily').exists(),'derived Markdown should be rebuilt')
        manifest = json.loads((backup/'snapshot.json').read_bytes())
        self.assertEqual(manifest['database'],proc.digest((backup/'LifeLog.sqlite3').read_bytes()))
        backup_before = self.fingerprint(backup)

        for i in range(2):
            target = self.home.parent / f'Restored-Synthetic-{i}'
            r = json.loads(self.runcli(target, 'restore', '--snapshot', str(backup)).stdout)
            self.assertEqual((r['items'],r['objects']),(3,3))
            self.assertFalse((target/'INCOMPLETE').exists())
            self.assertFalse((target/'Daily').exists())
            for _ in range(3):
                r = json.loads(self.runcli(target, 'analyze').stdout)
                self.assertEqual((r['remaining'],r['ready'],r['days']),(0,2,1))
                self.assertEqual(proc.read_pair(target/'Daily',DAY),expected)
            for e in expected[1]['events']:
                self.assertEqual(proc.digest(api.raw_path(target,e['digest'],e['ext']).read_bytes()),e['digest'])
            before = self.fingerprint(target)
            again = self.runcli(target,'restore','--snapshot',str(backup),check=False)
            self.assertEqual(again.returncode,1)
            self.assertIn('全新的目录',again.stderr)
            self.assertEqual(before,self.fingerprint(target))

        self.assertEqual(originals,self.fingerprint(self.inbox))
        self.assertEqual(backup_before,self.fingerprint(backup))
        self.assertEqual(proc.read_pair(self.home/'Daily',DAY),expected)

    def test_immutable_restore_proof_fails_closed(self):
        originals, expected=self.sample()
        backup=Path(api.backup(self.c,self.home,self.home.parent)['output'])
        backup.parent.chmod(0o700)
        target=self.home.parent/'Restored-Synthetic-Proof'
        self.runcli(target,'restore','--snapshot',str(backup))
        self.runcli(target,'analyze')
        marker=self.home.parent/'.LIFELOG-SYNTHETIC-RESTORE-ONLY'
        marker.write_text('LIFELOG-SYNTHETIC-RESTORE-ONLY\n')
        manifest=proc.digest((backup/'snapshot.json').read_bytes())
        cmd=[sys.executable,'-IB',str(Path('../Tools/verify_synthetic_restore.py').resolve()),
             '--synthetic','--snapshot',str(backup.resolve()),'--restored',str(target.resolve()),'--manifest-sha256',manifest]
        before=(self.fingerprint(backup),self.fingerprint(target))
        success=subprocess.run(cmd,capture_output=True,text=True,timeout=10)
        self.assertEqual(success.returncode,0,success.stderr)
        proof=json.loads(success.stdout)
        self.assertEqual((proof['verified_items'],proof['verified_objects'],proof['verified_archives']),(3,3,1))
        self.assertEqual(proof['snapshot_manifest_sha256'],manifest)
        self.assertNotIn(str(self.home.parent),success.stdout)
        self.assertEqual(before,(self.fingerprint(backup),self.fingerprint(target)))
        alternate=cmd[:-1]+['0'*64]
        self.assertNotEqual(subprocess.run(alternate,capture_output=True,timeout=10).returncode,0)
        alias=self.home.parent/'Restored-Synthetic-Alias'
        alias.symlink_to(target,target_is_directory=True)
        aliascmd=[str(alias.parent.resolve()/alias.name) if x==str(target.resolve()) else x for x in cmd]
        self.assertNotEqual(subprocess.run(aliascmd,capture_output=True,timeout=10).returncode,0)

        # Alter only already-generated files in the disposable challenge target.
        md=target/'Daily'/(DAY+'.md')
        md.write_text('damaged derived test output')
        bad=subprocess.run(cmd,capture_output=True,text=True,timeout=10)
        self.assertNotEqual(bad.returncode,0)
        self.assertIn('committed JSON',bad.stderr)
        self.assertFalse(json.loads(self.runcli(target,'archive-read','--day',DAY).stdout)['available'])
        self.assertEqual(originals,self.fingerprint(self.inbox))
        self.assertEqual(proc.read_pair(self.home/'Daily',DAY),expected)

    def test_corrupt_backup_object_never_opens_partial_target(self):
        originals, expected = self.sample()
        verified = Path(api.backup(self.c,self.home)['output'])
        verified_before = self.fingerprint(verified)
        bad = self.home.parent/'Corrupt-Synthetic-Backup'
        shutil.copytree(verified,bad)
        media = next(x for x in expected[1]['events'] if x['kind']=='image')
        fixture = api.raw_path(bad,media['digest'],media['ext'])
        raw = fixture.read_bytes()
        fixture.write_bytes(bytes([raw[0]^1])+raw[1:])
        target = self.home.parent/'Restored-Failed-Synthetic'
        fail = self.runcli(target,'restore','--snapshot',str(bad),check=False)
        self.assertNotEqual(fail.returncode,0)
        self.assertFalse(target.exists(),"partial restore was published")
        self.assertFalse(list(target.parent.glob(api.RESTORE_STAGING_PREFIX+'*')))
        good = self.home.parent/'Restored-Good-Synthetic'
        self.runcli(good,'restore','--snapshot',str(verified))
        self.runcli(good,'analyze')
        self.assertEqual(proc.read_pair(good/'Daily',DAY),expected)
        self.assertEqual(originals,self.fingerprint(self.inbox))
        self.assertEqual(verified_before,self.fingerprint(verified))
        self.assertEqual(proc.read_pair(self.home/'Daily',DAY),expected)


    def test_full_disk_and_recovery_do_not_publish_or_rewrite_source(self):
        originals,_=self.sample()
        saved=Path(api.backup(self.c,self.home)['output'])
        baseline=self.fingerprint(saved)
        target=self.home.parent/'Restored-Synthetic-Space'
        def full(source,output,_length):
            output.write(source.read(128))
            raise OSError(errno.ENOSPC,'synthetic destination volume full')
        with patch.object(api.shutil,'copyfileobj',side_effect=full):
            with self.assertRaises(OSError) as error:
                api.restore(saved,target)
        self.assertEqual(error.exception.errno,errno.ENOSPC)
        self.assertFalse(target.exists())
        self.assertFalse(list(target.parent.glob(api.RESTORE_STAGING_PREFIX+'*')))
        data=json.loads(self.runcli(target,'restore','--snapshot',str(saved)).stdout)
        self.assertEqual((data['items'],data['objects']),(3,3))
        self.assertEqual((baseline,originals),(self.fingerprint(saved),self.fingerprint(self.inbox)))

    def test_final_publication_never_replaces_an_independent_empty_directory(self):
        self.sample()
        saved=Path(api.backup(self.c,self.home)['output'])
        target=self.home.parent/'Restored-Synthetic-Concurrent'
        publish=api.publish_directory
        existing=[]
        def concurrent(fd,stage,name):
            self.assertFalse(target.exists())
            target.mkdir()
            existing.append(target.stat().st_ino)
            return publish(fd,stage,name)
        with patch.object(api,'publish_directory',side_effect=concurrent), self.assertRaisesRegex(ValueError,'全新的目录'):
            api.restore(saved,target)
        self.assertEqual(target.stat().st_ino,existing[0])
        self.assertEqual(list(target.iterdir()),[])
        self.assertFalse(list(target.parent.glob(api.RESTORE_STAGING_PREFIX+'*')))

    def test_process_kill_before_publish_and_repeat_restore(self):
        self.sample()
        saved=Path(api.backup(self.c,self.home)['output'])
        fingerprint=self.fingerprint(saved)
        target=self.home.parent/'Restored-Synthetic-Kill'
        work = """
import os,sys,signal
from test060 import api,Path
def pause(*unused):
    print('before-publish',flush=True)
    os.kill(os.getpid(),signal.SIGSTOP)
api.publish_directory=pause
api.restore(*map(Path,sys.argv[1:]))
"""
        with subprocess.Popen([sys.executable,'-B','-c',work,str(saved),str(target)],
                              stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True) as child:
            try:
                self.assertTrue(select.select([child.stdout],[],[],10)[0])
                self.assertEqual(child.stdout.readline().strip(),'before-publish')
                self.assertFalse(target.exists())
                abandoned=list(target.parent.glob(api.RESTORE_STAGING_PREFIX+'*'))
                self.assertEqual(len(abandoned),1)
                child.kill()
                child.communicate(timeout=10)
                self.assertEqual(child.returncode,-signal.SIGKILL)
            finally:
                if child.poll() is None:child.kill();child.communicate()
        # Markers alone do not protect the handoff: the process was killed
        # after removing INCOMPLETE on the authenticated staging copy.
        with self.assertRaisesRegex(ValueError,'恢复未完成'):
            with api.database(abandoned[0]):self.fail('staged recovery was opened')
        self.assertNotEqual(self.runcli(abandoned[0],'archive-read','--day',DAY,check=False).returncode,0)
        self.assertFalse(target.exists())
        self.runcli(target,'restore','--snapshot',str(saved))
        self.assertEqual(fingerprint,self.fingerprint(saved))

    def test_corrupt_database_incomplete_manifest_and_mount_change_preserve_outputs(self):
        self.sample()
        saved=Path(api.backup(self.c,self.home)['output'])
        original=self.fingerprint(saved)
        target=self.home.parent/'Restored-Synthetic-BadDB'
        fake=self.home.parent/'Backup-Synthetic-BadDB'
        shutil.copytree(saved,fake)
        db=fake/'LifeLog.sqlite3'
        db.write_bytes(b'synthetic incomplete database')
        with self.assertRaisesRegex(ValueError,'SHA-256'):
            api.restore(fake,target)
        self.assertFalse(target.exists())
        (fake/'INCOMPLETE').touch()
        with self.assertRaisesRegex(ValueError,'备份未完成'):
            api.restore(fake,target)
        self.assertFalse(target.exists())
        calls=[]
        def lose_mount():
            calls.append(None)
            if len(calls)==4:raise ValueError('synthetic encryption session locked')
        with self.assertRaisesRegex(ValueError,'session locked'):
            api.restore(saved,target,confirm=lose_mount)
        self.assertFalse(target.exists())
        self.assertEqual(original,self.fingerprint(saved))
        self.assertFalse(list(target.parent.glob(api.RESTORE_STAGING_PREFIX+'*')))

    def test_restore_preserves_non_archive_durable_database_records(self):
        self.sample()
        # Real storage contracts for local-media and stats; verify unrelated
        # durable tables (research/config/report-like fixtures) aren't pruned.
        stats=api.research_worker('statistics')
        stats.run(self.c,self.home,api,dict(mode='refresh',**{'from':DAY,'through':DAY}))
        with self.c:
            for table in ('backup_fixture_report','backup_fixture_research','backup_fixture_config'):
                self.c.execute(f'create table {table}(version integer,payload text)')
                self.c.executemany(f'insert into {table} values(?,?)',[(1,'合成旧版本'),(2,'合成新版本')])
        db_tables=('local_media','ll_stats_days','backup_fixture_report','backup_fixture_research','backup_fixture_config')
        before={k:[tuple(row) for row in self.c.execute(f'select * from {k}')] for k in db_tables}
        saved=Path(api.backup(self.c,self.home)['output'])
        target=self.home.parent/'Restored-Synthetic-Durable'
        self.runcli(target,'restore','--snapshot',str(saved))
        with api.database(target) as con:
            after={k:[tuple(row) for row in con.execute(f'select * from {k}')] for k in db_tables}
        self.assertEqual(before,after)
        self.assertFalse((target/'Memory-BGE1.sqlite3').exists())  # Derived and rebuildable, not promised byte-for-byte.


if __name__=='__main__':unittest.main(verbosity=2)
