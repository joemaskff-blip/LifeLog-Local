"""CP35-R2. Only disposable roots; no disk image, account or real end-user data."""
import fcntl
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest

from test060 import api


class UpgradeGate(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.session = self.root / "Session.lock"
        self.fd = os.open(self.session, os.O_RDWR|os.O_CREAT|os.O_EXCL, 0o600)
        self.addCleanup(os.close, self.fd)
        self.inode = str(os.fstat(self.fd).st_ino)
        fcntl.flock(self.fd, fcntl.LOCK_EX|fcntl.LOCK_NB)

    def worker(self, *args):
        return subprocess.run([sys.executable, "-I", "-B", api.__file__, *args],
                              input="", text=True, capture_output=True, timeout=10)

    def detach(self, pid=None, ino=None):
        # Against a deliberately unmounted test root, the real vault-lock
        # entry point cannot call hdiutil. It must still take the exclusive gate.
        return self.worker("vault-lock", "--home", str(self.root),
                           "--session-parent", str(pid or os.getpid()),
                           "--session-inode", ino or self.inode)

    def test_existing_session_and_expired_parent(self):
        self.assertEqual(self.detach().returncode, 0)
        self.assertNotEqual(self.detach(os.getpid()+1).returncode, 0)
        self.assertNotEqual(self.detach(ino="wrong").returncode, 0)
        fcntl.flock(self.fd, fcntl.LOCK_UN)
        self.assertNotEqual(self.detach().returncode, 0)

    def test_second_start_and_tasks_during_switch_are_refused(self):
        script="""
import os,sys,fcntl
from test060 import api,Path
root=Path(sys.argv[1])
with (root/"Session.lock").open("rb+") as lock:
    try:fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
    except BlockingIOError:pass
    else:raise AssertionError("second application entered")
try:
    with api.session_gate(root,False,os.getppid(),sys.argv[2]):pass
except ValueError as exc:
    if "后台任务" not in str(exc):raise
else:raise AssertionError("worker entered during control operation")
"""
        with (self.root/"Worker.lock").open("xb+") as switch:
            os.fchmod(switch.fileno(),0o600)
            fcntl.flock(switch,fcntl.LOCK_EX|fcntl.LOCK_NB)
            subprocess.run([sys.executable,"-B","-c",script,str(self.root),self.inode],
                           check=True,timeout=10)

    def test_untrusted_lock_paths(self):
        preserved = self.root/"backup"
        preserved.write_bytes(b"keep")
        gate = self.root/"Worker.lock"
        gate.symlink_to(preserved)
        self.assertNotEqual(self.detach().returncode, 0)
        gate.unlink()
        os.link(preserved,gate)
        self.assertNotEqual(self.detach().returncode, 0)
        self.assertEqual(preserved.read_bytes(),b"keep")
        self.session.rename(self.root/"old-session")
        self.session.touch(mode=0o600)
        self.assertNotEqual(self.detach().returncode, 0)

    def test_worker_survives_session_transition(self):
        # Simulated GUI lifetime transition while a *real child process* still
        # owns the shared worker gate: no detach or unlock until it finishes.
        src = """
import os,sys
from test060 import api,Path
with api.session_gate(Path(sys.argv[1]),False,os.getppid(),sys.argv[2]):
    print('ready',flush=True)
    sys.stdin.readline()
"""
        with subprocess.Popen([sys.executable,"-B","-c",src,str(self.root),self.inode],
                              text=True,stdout=subprocess.PIPE,stdin=subprocess.PIPE) as child:
            try:
                self.assertEqual(child.stdout.readline().strip(),"ready")
                fcntl.flock(self.fd,fcntl.LOCK_UN)
                fcntl.flock(self.fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
                self.assertIn("后台任务",self.detach().stderr)
                for cmd in ("vault-create","vault-open"):
                    reply = self.worker(cmd,"--home",str(self.root),"--session-parent",
                                        str(os.getpid()),"--session-inode",self.inode)
                    self.assertIn("后台任务",reply.stderr)
            finally:
                child.communicate("\n",timeout=10)
        self.assertEqual(child.returncode,0)
        self.assertEqual(self.detach().returncode,0)

    def test_plain_cli_will_not_initialize_mounted_records(self):
        store=self.root/"Unlocked"/"Records"
        store.mkdir(parents=True)
        alias=self.root/"alias"
        alias.symlink_to(store)
        for path in (store,alias,store/"Restored-test"):
            for flag in ([],["--vault-id",""],["--vault-id","unverified"]):
                self.assertNotEqual(self.worker("list","--home",str(path),*flag).returncode,0)
        self.assertEqual(list(store.iterdir()),[])

    def test_schema_downgrade_refusal_without_writes(self):
        db = self.root/"LifeLog.sqlite3"
        with sqlite3.connect(db) as c:
            c.execute("CREATE TABLE sentinel(v TEXT)")
            c.execute("INSERT INTO sentinel VALUES('preserve')")
            c.execute("PRAGMA user_version=4")
        c.close()
        before=db.read_bytes()
        self.assertNotEqual(self.worker("list","--home",str(self.root)).returncode,0)
        self.assertEqual(db.read_bytes(),before)

    def test_crash_during_v2_to_v3_is_retryable(self):
        db = self.root/"LifeLog.sqlite3"
        with sqlite3.connect(db) as c:
            api.migrate(c)
            c.execute("INSERT INTO objects VALUES(?,?,?,?,?)",("a"*64,".png","unknown","待核",None))
        c.close()
        src = """
import os,sys
from test060 import api,Path
api.raw_path=lambda *_:os._exit(47)
with api.database(Path(sys.argv[1])):pass
"""
        r = subprocess.run([sys.executable,"-B","-c",src,str(self.root)],timeout=10)
        self.assertEqual(r.returncode,47)
        with sqlite3.connect(db) as c:
            self.assertEqual(c.execute("PRAGMA user_version").fetchone()[0],2)
            self.assertIsNone(c.execute("SELECT 1 FROM sqlite_master WHERE name='decisions'").fetchone())
        c.close()
        for _ in range(5):
            self.assertEqual(self.worker("list","--home",str(self.root)).returncode,0)
        with sqlite3.connect(db) as c:
            self.assertEqual(c.execute("PRAGMA user_version").fetchone()[0],3)
            self.assertEqual(c.execute("PRAGMA integrity_check").fetchone()[0],"ok")
            self.assertEqual(c.execute("SELECT digest FROM objects").fetchall(),[("a"*64,)])
        c.close()
