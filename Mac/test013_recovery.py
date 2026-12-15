"""Fault injection on disposable app-storage fixtures only. Requires staged workers as in test060."""
import errno, json, os, subprocess, sys, unittest
from pathlib import Path
from unittest.mock import patch
import test060 as base

api, proc = base.api, base.proc
DAY = '2026-12-14'

class RecoveryTest(unittest.TestCase):
    setUp = base.ArchiveTest.setUp
    add = base.ArchiveTest.add
    ingest = base.ArchiveTest.ingest
    runjob = base.ArchiveTest.runjob

    def seed(self):
        self.root = self.home/'Daily'
        self.md, self.js = [self.root/(DAY+'.'+ext) for ext in ('md','json')]
        self.add('note_20261214_100000_000.txt','回归：原有条目')
        self.ingest()
        self.runjob()
        self.old = self.read_pair(1)
        self.add('note_20261214_110000_000.txt','合成样本：新增条目')
        self.ingest()
        self.originals = self.snapshot()

    def snapshot(self):
        return [(f.name, f.stat().st_mtime_ns, proc.digest(f.read_bytes())) for f in sorted(self.inbox.iterdir())]

    def read_pair(self, count):
        m, j = self.md.read_bytes(), self.js.read_bytes()
        data = json.loads(j)
        self.assertEqual(len(data['events']), count)
        self.assertEqual(data['markdown_sha256'], proc.digest(m))
        self.assertEqual(self.c.execute('SELECT signature FROM journal_index').fetchone()[0], proc.digest(j))
        return m,j

    def replay(self):
        for _ in range(3):
            self.ingest()
            out = json.loads(subprocess.check_output([sys.executable,'-IB',api.__file__,'analyze','--home',str(self.home)]))
            self.assertEqual(out['remaining'],0)
            self.assertEqual(out['days'],1)
            self.assertEqual(self.c.execute('SELECT count(*) FROM items').fetchone()[0], 2)
            self.read_pair(2)
            self.assertEqual(self.snapshot(),self.originals)
        self.assertFalse(list(self.root.glob('.*.publish')))
        self.assertFalse(list(self.root.glob('.*.pending')))

    def test_low_space_pause_replay(self):
        self.seed()
        with patch.object(api,'available',return_value=(256<<20)-1):
            with self.assertRaisesRegex(ValueError,'空间不足'):self.runjob()
        self.assertEqual(self.old,self.read_pair(1))
        self.replay()

    def test_partial_publish_enospc(self):
        self.seed()
        replace = os.replace
        writes = []
        def fault(src,dst,*a,**kw):
            if Path(dst) in (self.md,self.js):
                writes.append(dst)
                if len(writes)==2:raise OSError(errno.ENOSPC,'synthetic disk full')
            return replace(src,dst,*a,**kw)
        with patch.object(proc.os,'replace',side_effect=fault):
            with self.assertRaises(OSError):self.runjob()
        self.assertEqual(self.old,self.read_pair(1))
        self.replay()

    def test_process_death(self):
        self.seed()
        # Terminate a real child between the first and second final renames.
        script = """
from test060 import api,proc,Path
import os,sys,argparse
home=Path(sys.argv[1])
real=os.replace
def cut(src,dst,*a,**kw):
    real(src,dst,*a,**kw)
    if Path(dst).parent==home/'Daily' and Path(dst).name in ('2026-12-14.md','2026-12-14.json'):
        os._exit(93)
os.replace=cut
with api.database(home) as c:proc.run(c,home,api,argparse.Namespace(day=None,restart=False,reserve_mib=0))
"""
        self.assertEqual(subprocess.run([sys.executable,'-B','-c',script,str(self.home)]).returncode,93)
        self.assertEqual(self.c.execute('SELECT count(*) FROM journal_work').fetchone()[0],1)
        self.assertEqual(self.md.read_bytes(),self.old[0], 'uncommitted Markdown exposed after death')
        self.assertEqual(proc.read_day(self.root,DAY), json.loads(self.old[1]))
        self.replay()

    def test_process_death_after_both_renames_before_index_commit(self):
        self.seed()
        script = """
from test060 import api,proc,Path
import argparse,os,sys
home=Path(sys.argv[1])
real=os.replace
def cut(src,dst,*a,**kw):
    real(src,dst,*a,**kw)
    if Path(dst) == home/'Daily'/'2026-12-14.md': os._exit(94)
os.replace=cut
with api.database(home) as c:proc.run(c,home,api,argparse.Namespace(day=None,restart=False,reserve_mib=0))
"""
        self.assertEqual(subprocess.run([sys.executable,'-B','-c',script,str(self.home)],timeout=10).returncode,94)
        self.assertEqual(self.c.execute('SELECT count(*) FROM journal_work').fetchone()[0],1)
        self.assertNotEqual(self.js.read_bytes(), self.old[1], 'fault must land after both live replacements')
        self.assertEqual(self.c.execute('SELECT signature FROM journal_index').fetchone()[0],proc.digest(self.old[1]))
        self.assertEqual(proc.read_day(self.root,DAY), json.loads(self.old[1]))
        response=json.loads(subprocess.check_output([sys.executable,'-IB',api.__file__,'archive-read','--day',DAY,'--home',str(self.home)],timeout=10))
        self.assertEqual(response['text'].encode(), self.old[0])
        self.replay()

    def test_stage_fails_preserves_previous(self):
        self.seed()
        with patch.object(proc.os,'fsync',side_effect=OSError(errno.ENOSPC,'synthetic fsync failure')):
            with self.assertRaises(OSError):self.runjob()
        self.assertEqual(self.old,self.read_pair(1))
        self.replay()

    def test_bad_pair_not_read(self):
        self.seed()
        self.md.write_text('torn derived markdown')
        self.assertFalse(proc.brief_status(self.root,DAY)['outline'])
        self.replay()

    def test_failed_engine_retries_capped(self):
        p=self.inbox/'IMG_001.png'
        p.write_bytes(Path(api.__file__).with_name('Check.png').read_bytes())
        os.utime(p,(1797213600,1797213600))
        self.ingest()
        self.runjob()
        before=self.snapshot()
        with patch.object(api,'now',return_value=1797300000000) as now:
            calls=[]
            def fail(*_):
                calls.append(1)
                raise ValueError('model_unavailable')
            for _ in range(5):
                self.runjob(fail)
                now.return_value += 1000000
            self.assertEqual(len(calls),3)
            state, attempt, payload=self.c.execute('select state, attempt, payload from local_media').fetchone()
            self.assertEqual((state,attempt,json.loads(payload)['problem']),('failed',3,'model_unavailable'))
            self.args.restart=True
            self.assertEqual(self.runjob(lambda *_:dict(text='合成识别结果'))['ready'],1)
        self.assertEqual(before,self.snapshot())

    def test_second_worker_cannot_steal_live_claim(self):
        import select
        self.seed()
        script = """
from test060 import api,proc,Path
import argparse,sys
home=Path(sys.argv[1]); publish=proc.publish_day
def barrier(*args):
    print('snapshot ready',flush=True)
    if sys.stdin.readline().strip()!='go': raise RuntimeError('barrier not released')
    return publish(*args)
proc.publish_day=barrier
with api.database(home) as con:
    proc.run(con,home,api,argparse.Namespace(day='2026-12-14',restart=False,reserve_mib=0))
"""
        command=[sys.executable,'-IB',api.__file__,'analyze','--home',str(self.home),'--day',DAY]
        with subprocess.Popen([sys.executable,'-B','-c',script,str(self.home)],stdin=subprocess.PIPE,
                              stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True) as worker:
            try:
                self.assertTrue(select.select([worker.stdout],[],[],10)[0], 'snapshot barrier not reached')
                self.assertEqual(worker.stdout.readline().strip(),'snapshot ready')
                self.assertEqual(self.c.execute('SELECT count(*) FROM journal_work').fetchone()[0],1)
                self.add('note_20261214_120000_000.txt','合成样本：另一个进程期间写入')
                self.ingest()
                self.originals=self.snapshot()
                blocked=subprocess.run(command,capture_output=True,text=True,timeout=10)
                self.assertEqual(blocked.returncode,1,blocked.stdout)
                self.assertIn('本地整理正在运行',blocked.stderr)
                self.assertEqual(self.c.execute('SELECT count(*) FROM journal_work').fetchone()[0],1)
                self.assertEqual(self.old,self.read_pair(1))
                _,err=worker.communicate(input='go\n',timeout=10)
                self.assertEqual(worker.returncode,0,err)
            finally:
                if worker.poll() is None:
                    worker.kill();worker.communicate()
        self.read_pair(2)
        for _ in range(3):
            subprocess.run(command,check=True,capture_output=True,timeout=10)
            self.read_pair(3)
            self.assertEqual(self.snapshot(),self.originals)
        self.assertFalse(self.c.execute('SELECT 1 FROM journal_work').fetchone())

if __name__ == '__main__':unittest.main()
