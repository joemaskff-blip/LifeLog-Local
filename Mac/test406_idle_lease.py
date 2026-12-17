"""Host revocation during real subprocess execution; no GUI, model or store."""
from pathlib import Path
import os, subprocess, sys, time, unittest

WORKER=Path(__file__).resolve().with_name("WorkerSource")
PROGRAM="""
import sys,subprocess
sys.path.insert(0,sys.argv[1])
import memory

count=0
def guard():
    global count
    memory.check_idle_channel()
    count+=1
    if count==2:print("live",flush=True)
try:
    memory.idle_run([sys.executable,'-I','-B','-c','import time;time.sleep(12)'],
                    guard=guard,timeout=8,stdin=subprocess.DEVNULL)
except InterruptedError:
    print('revoked',flush=True)
    try:memory.check_idle_channel()
    except InterruptedError:sys.exit(0)
sys.exit(8)
"""

class IdleLease(unittest.TestCase):
    def test_recheck_before_returning_short_child_output(self):
        from WorkerSource import memory
        checks=[]
        def guard():
            if checks:raise InterruptedError()
            checks.append(True)
        with self.assertRaises(InterruptedError):
            memory.idle_run([sys.executable,"-I","-B","-c","print(42)"],
                            guard=guard,timeout=5,stdout=subprocess.PIPE)

    def test_revoke_is_terminal_even_after_idle_resumes(self):
        for mode in ("eof","unexpected-input"):
            with self.subTest(mode=mode),subprocess.Popen(
                    [sys.executable,"-I","-B","-c",PROGRAM,str(WORKER)],
                    stdin=subprocess.PIPE,stdout=subprocess.PIPE,
                    env=dict(os.environ,LIFELOG_IDLE_CHANNEL="1")) as p:
                self.assertEqual(p.stdout.readline(),b"live\n")
                began=time.monotonic()
                if mode=="eof":p.stdin.close()
                else:p.stdin.write(b'!');p.stdin.flush()
                self.assertEqual(p.wait(timeout=2),0)
                self.assertLess(time.monotonic()-began,2)
                self.assertEqual(p.stdout.read(),b"revoked\n")
