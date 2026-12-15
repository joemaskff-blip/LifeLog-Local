"""Cloud-only concurrent ingest, media indexing and process pause/resume tests."""
import concurrent.futures
import hashlib
import json
import os
import select
import signal
import struct
import subprocess
import sys
import threading
import time
import unittest
import uuid
import zlib
from unittest.mock import patch
import test060 as base

api,proc=base.api,base.proc
DAY="2026-12-14"


def png(number):
    def chunk(tag, body):
        return struct.pack(">I",len(body))+tag+body+struct.pack(">I",zlib.crc32(tag+body))
    return (b"\x89PNG\r\n\x1a\n"+
            chunk(b"IHDR",struct.pack(">IIBBBBB",1,1,8,2,0,0,0))+
            chunk(b"IDAT",zlib.compress(b"\0"+number.to_bytes(3,"big")))+chunk(b"IEND",b""))


class Stress(unittest.TestCase):
    setUp=base.ArchiveTest.setUp

    def test_two_connections_replay_same_batch_without_skipping_or_conflict(self):
        point=api.bounds(DAY)[0]
        rows=[dict(kind="note",id=str(uuid.uuid5(uuid.NAMESPACE_OID,f"cloud-{i}")),
                   at=point+i,app="SyntheticStress",body="synthetic row") for i in range(100)]
        # Before the fix both processes can observe no row, then race to insert.
        # Hold the first insert briefly to make the overlap observable.
        enter=threading.Barrier(2)
        active=threading.Event()
        calls=[]
        original=api.insert
        guard=threading.Lock()
        def slow_first(con, fields):
            with guard:
                calls.append(fields["id"])
                delay=len(calls)==1
            if delay:
                active.set()
                time.sleep(0.15)
            return original(con,fields)
        def write(batch):
            with api.database(self.home) as c:
                enter.wait(timeout=3)
                return api.maclog(c,batch)
        with patch.object(api,"insert",side_effect=slow_first):
            with concurrent.futures.ThreadPoolExecutor(max_workers=2) as ex:
                one,two=(ex.submit(write,rows),ex.submit(write,rows))
                self.assertTrue(active.wait(3))
                self.assertEqual(sorted([one.result(timeout=5),two.result(timeout=5)]),[0,100])
        self.assertEqual(self.c.execute("select count(*) from items").fetchone()[0],100)
        with self.assertRaises(ValueError):
            api.maclog(self.c,[dict(rows[0],body="conflicting replay")])
        self.assertEqual(self.c.execute("select count(*) from items").fetchone()[0],100)

    def test_media_index_without_original_mutation_or_repeat_work(self):
        before={}
        point=api.bounds(DAY)[0]/1000
        for i in range(256):
            p=self.inbox/f"IMG_{i:04d}.png"
            payload=png(i)
            p.write_bytes(payload)
            os.utime(p,(point+i,point+i))
            before[p.name]=(hashlib.sha256(payload).hexdigest(),p.stat().st_mtime_ns)
        self.assertEqual(api.ingest(self.c,self.home,self.inbox,review_media=False)["added"],256)
        proc.run(self.c,self.home,api,self.args)
        invoked=[]
        def fake_engine(_,__,row):
            invoked.append(row["digest"])
            return {"text":"合成适配器结果，不代表 OCR 真机运行。"}
        for _ in range(258):
            proc.extract(self.c,self.home,api,fake_engine)
        self.assertEqual(len(set(invoked)),256)
        self.assertEqual(self.c.execute("select count(*) from local_media where state='done'").fetchone()[0],256)
        self.assertEqual(api.ingest(self.c,self.home,self.inbox,review_media=False)["added"],0)
        proc.run(self.c,self.home,api,self.args,fake_engine)
        self.assertEqual(len(invoked),256)
        self.assertEqual(before,{p.name:(hashlib.sha256(p.read_bytes()).hexdigest(),p.stat().st_mtime_ns)
                                 for p in self.inbox.iterdir()})

    def test_paused_process_resumes_without_publishing_partial_archive(self):
        t=api.bounds(DAY)[0]
        note=dict(id=str(uuid.uuid5(uuid.NAMESPACE_URL,"lifelog-resume-first")),
                  at=t,kind="note",body="synthetic first")
        api.maclog(self.c,[note])
        proc.run(self.c,self.home,api,self.args)
        before=(self.home/"Daily"/(DAY+".md")).read_bytes()
        second=dict(note,id=str(uuid.uuid5(uuid.NAMESPACE_URL,"lifelog-resume-second")),at=t+1,body="synthetic second")
        api.maclog(self.c,[second])
        script = """
import sys,signal,os
from test060 import api,proc,Path,argparse
real=proc.publish_day
def pause(*args):
    print('pause',flush=True)
    os.kill(os.getpid(),signal.SIGSTOP)
    return real(*args)
proc.publish_day=pause
with api.database(Path(sys.argv[1])) as c:
    proc.run(c,Path(sys.argv[1]),api,argparse.Namespace(day='2026-12-14',restart=False,reserve_mib=0))
"""
        with subprocess.Popen([sys.executable,"-B","-c",script,str(self.home)],
                              stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True) as p:
            try:
                self.assertTrue(select.select([p.stdout],[],[],8)[0],"worker pause was not reached")
                self.assertEqual(p.stdout.readline().strip(),"pause")
                pid,state=os.waitpid(p.pid,os.WUNTRACED)
                self.assertEqual(pid,p.pid)
                self.assertTrue(os.WIFSTOPPED(state))
                self.assertEqual((self.home/"Daily"/(DAY+".md")).read_bytes(),before)
                os.kill(p.pid,signal.SIGCONT)
                _,err=p.communicate(timeout=8)
                self.assertEqual(p.returncode,0,err)
            finally:
                if p.poll() is None:
                    p.kill();p.communicate()
        snap=json.loads((self.home/"Daily"/(DAY+".json")).read_bytes())
        self.assertEqual({e["id"] for e in snap["events"]},{note["id"],second["id"]})
        self.assertEqual(snap["markdown_sha256"],proc.digest((self.home/"Daily"/(DAY+".md")).read_bytes()))


if __name__=="__main__":
    unittest.main()
