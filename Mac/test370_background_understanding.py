"""CP37 synthetic dispatch/model protocol tests. No genuine Qwen or mounted vault."""
import argparse
import contextlib
import fcntl
import json
import os
import sqlite3
import time
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch
import uuid

import test320_understandings as base
from WorkerSource import (background_understanding as bg, statistics, understanding_model as model,
                          understanding_queue as q, understandings)

api=base.api


class BackgroundUnderstanding(TestCase):
    setUp=base.Understanding.setUp
    worker=base.Understanding.worker
    item=base.Understanding.item

    def issue(self,*,token=None,kinds=None,execute=None,gate=None,fn=None,max_pages=1,**changes):
        token=token or uuid.uuid4().hex
        p=self.home/('.understanding-lease-'+token)
        p.touch(mode=0o600,exist_ok=True)
        golden=SimpleNamespace(**{k:getattr(model,k) for k in ('VERSION','WEIGHT_SHA','RUNTIME_SHA','Cancelled')})

        def fake(c,h,a,s,args,payload):
            # No pretend macOS mount. Actual selector parser, cache, source
            # re-validation and rollback run, with just inference mocked.
            def select(h,rows,check):
                args.background_checkpoint()
                if execute:return execute(h,rows,args.background_checkpoint)
                return b'{"pick":[{"id":1,"tags":["event"]}]}'
            args.vault_id=None
            try:return model.run(c,h,a,s,args,payload,execute=select)
            finally:args.vault_id='isolated-ci-fixture'

        golden.run=fn or fake
        def dispatch(c,h,a,m,args,payload):
            return bg.run(c,h,a,m,args,payload,modules=(q,golden,understandings),
                          clock_check=gate or bg.check_lease,max_pages=max_pages)
        allow=api.research_worker
        def load(name):
            if name=='background_understanding':return SimpleNamespace(run=dispatch)
            return allow(name)
        options=dict(mode='understand_auto_tick',kinds=kinds or ['note','voice','image'],lease=token)
        options.update(changes)
        try:
            with patch.object(api,'research_worker',side_effect=load),api.database(self.home) as c:
                # Parent value is our actual test runner's parent; encrypted
                # dispatch is injected in-process, never via external CLI.
                return api.statistics_value(c,statistics,self.home,api,
                                            argparse.Namespace(vault_id='isolated-ci-fixture',session_parent=os.getppid()),options)
        finally:p.unlink(missing_ok=True)

    def test_detached_worker_refuses_background_write(self):
        with self.assertRaises(Exception):
            self.worker(dict(mode='understand_auto_tick',kinds=['note'],lease='a'*32))
        with self.assertRaisesRegex(ValueError,'invoked|无效'):
            self.issue(kinds=['note'],include_private=True)

    def test_allowed_media_tracking_high_fidelity_and_recovery_through_dispatch(self):
        with self.c:
            self.c.execute("""CREATE TABLE IF NOT EXISTS local_media(
                hash TEXT,kind TEXT,state TEXT,payload TEXT,PRIMARY KEY(hash,kind))""")
        art=self.item('article','https://test.example/report\n秘密合成网页','test.example')
        img=self.item('image','')
        voice=self.item('voice','')
        note=self.item('note','我决定先保留这个合成笔记。')
        refs={img:'截图清晰中文内容',voice:'转写完整原片段'}
        for _ in range(4):self.issue()
        self.assertEqual(self.issue()['counts']['extraction'],2)
        for ref in refs:
            digest,kind=self.c.execute("SELECT digest,kind FROM items WHERE id=?",(ref,)).fetchone()
            with self.c:
                self.c.execute("INSERT INTO local_media VALUES(?,?,'done',?)",(digest,kind,json.dumps({'text':refs[ref]})))
        for _ in range(4):self.issue()
        out=self.issue()
        self.assertEqual(out['counts']['ready'],3)
        self.assertNotIn(art,{x[0] for x in self.c.execute("SELECT ref FROM ll_qwen_spans_v1")})
        for ref in refs:
            v=self.worker(dict(mode='understand_model_read',ref=ref))
            self.assertEqual(v['evidence'][0]['quote'],refs[ref])
        self.assertEqual(self.issue(kinds=['article'])['counts']['ready'],1)
        self.assertEqual(self.c.execute("SELECT count(*) FROM ll_qwen_spans_v1 WHERE ref=?",(note,)).fetchone()[0],1)

    def test_revoke_during_inference_no_old_output(self):
        ref=self.item('note','我的合成私密原文。')
        def hide(h,rows,check):
            with contextlib.closing(sqlite3.connect(self.home/'LifeLog.sqlite3')) as db,db:
                db.execute("UPDATE items SET flags='待审核' WHERE id=?",(ref,))
            check()
            self.fail('checkpoint did not revoke source')
        self.assertEqual(self.issue(execute=hide)['state'],'cancelled')
        self.assertIsNone(self.c.execute("SELECT 1 FROM sqlite_schema WHERE name='ll_qwen_spans_v1'").fetchone())
        nxt=self.issue()
        self.assertEqual(nxt['state'],'retired')
        self.assertNotIn(ref,json.dumps(nxt))

    def test_expired_lease_and_scheduler_contention(self):
        token='e'*32
        def expire(h,key,parent):
            path=h/('.understanding-lease-'+key)
            now=time.time()
            os.utime(path,(now-60,now-60))
            bg.check_lease(h,key,parent)
        self.item('note','等待新活动')
        self.assertEqual(self.issue(token=token,gate=expire)['state'],'paused')
        self.assertIsNone(self.c.execute('SELECT 1 FROM sqlite_schema WHERE name=?',(q.MODEL_TABLE,)).fetchone())
        fd=os.open(self.home/'.understanding-scheduler.lock',os.O_CREAT|os.O_RDWR,0o600)
        try:
            fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
            self.assertEqual(self.issue()['state'],'working')
        finally:os.close(fd)
        self.assertEqual(self.issue()['state'],'ready')

    def test_checkpoint_recovers_offset_after_worker_death_or_model_unavailability(self):
        ref=self.item('note','短行。\n尾段决定。')
        offsets=[]
        def scripted(c,h,a,s,args,p):
            offsets.append(p['offset'])
            return {'status':'ready','next_offset':4 if p['offset']==0 else None}
        self.issue(fn=scripted)
        with self.c:
            # Crash between claim and inference; a new process can re-enter at
            # the persisted offset (its own fresh lease/new owner).
            self.c.execute(f"UPDATE {q.MODEL_TABLE} SET state='working',owner='dead-worker' WHERE ref=?",(ref,))
        result=self.issue(fn=scripted)
        self.assertEqual(offsets,[0,4])
        self.assertEqual(result['counts']['ready'],1)

    def test_two_pages_share_lease_but_persist_independent_recovery(self):
        ref=self.item('note','短行。\n尾段决定。')
        offsets=[]
        def scripted(c,h,a,s,args,p):
            offsets.append(p['offset'])
            if len(offsets)==2:raise model.Cancelled('private batch changed')
            return {'status':'ready','next_offset':4 if p['offset']==0 else None}
        r=self.issue(fn=scripted,max_pages=2)
        self.assertEqual(offsets,[0,4])
        self.assertEqual(r['state'],'cancelled')
        row=self.c.execute(f'SELECT offset,pages,state FROM {q.MODEL_TABLE} WHERE ref=?',(ref,)).fetchone()
        self.assertEqual(tuple(row),(4,1,'pending'))

    def test_partial_and_model_unavailable_are_not_success(self):
        ref=self.item('note','第一段合成原文。\n最后一段仍需理解。')
        self.assertEqual(self.issue(fn=lambda *_:dict(status='model_unavailable'))['state'],'model_unavailable')
        self.assertEqual(self.issue(fn=lambda *_:self.fail('backoff bypassed'))['counts']['deferred'],1)
        with self.c:
            self.c.execute(f'UPDATE {q.MODEL_META} SET model_blocked_until=0')
            self.c.execute(f'UPDATE {q.MODEL_TABLE} SET due=0 WHERE ref=?',(ref,))
        out=self.issue(fn=lambda *_:dict(status='source_window_too_long',next_offset=10))
        self.assertEqual(out['counts']['pending'],1)
        out=self.issue(fn=lambda *_:dict(status='ready'))
        self.assertEqual(out['counts']['partial'],1)
        self.assertEqual(out['counts']['ready'],0)
