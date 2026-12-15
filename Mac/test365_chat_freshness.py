"""R1 live ingestion, scoped age and privacy through the packaged worker."""
import datetime as dt
import json
import os
import sqlite3
import tempfile
import unittest
import uuid
from contextlib import closing
from pathlib import Path

import test310_chat_query as fixture

api=fixture.api
DAY=dt.date(2026,11,21)
PRE=DAY-dt.timedelta(days=4)
M=60000
H=3600000
D=86400000


class Freshness(unittest.TestCase):
    worker=fixture.ProductionChat.worker
    ask=fixture.ProductionChat.ask
    observed=staticmethod(fixture.ProductionChat.observed)

    def setUp(self):
        temp=tempfile.TemporaryDirectory(prefix="r1-freshness-")
        self.addCleanup(temp.cleanup)
        root=Path(temp.name)
        self.home=root/"vault"
        self.env=dict(os.environ,HOME=str(root/"offline"))
        self.env.pop("PYTHONPATH",None)
        self.env.pop("PYTHONHOME",None)
        self.script=api.__file__
        self.clock=api.bounds(str(DAY))[0]+21*H
        with api.database(self.home):pass

    def event(self,kind,day=DAY,offset=700*M,app="",body=""):
        ident=str(uuid.uuid4())
        self.worker("log",[dict(id=ident,kind=kind,at=api.bounds(str(day))[0]+offset,app=app,body=body)])
        return ident

    def session(self,day=DAY,offset=9*H,minutes=10):
        self.event("open",day,offset,"抖音")
        self.event("close",day,offset+minutes*M,"抖音")

    def history(self,chat):
        return self.worker("memory",dict(atlas="1",mode="chat",key=chat))

    def recheck(self,chat,turn,allow=False):
        return self.worker("memory",dict(atlas="1",mode="revalidate",key=chat,turn_id=str(turn)),allow=allow)

    def test_live_ingestion_keeps_unrelated_snapshot_and_fixed_date_revalidation(self):
        self.session()
        old=self.ask("今天用了多久抖音？")
        turn=old["turns"][-1]
        self.assertEqual(self.observed(turn),10*M)
        self.assertEqual(turn["status"],"available")
        for offset in range(1,10):
            self.event("note",DAY+dt.timedelta(days=offset),body="正常追加的无关日期")
        result=self.history(old["key"])
        self.assertGreater(result["_content"],old["_content"])
        self.assertEqual(result["turns"][-1],turn)
        self.session(offset=11*H,minutes=8)
        stale=self.history(old["key"])["turns"][-1]
        self.assertEqual((stale["status"],stale["freshness_reason"]),("needs_refresh","scope_changed"))
        self.assertEqual(stale["answer"],turn["answer"])
        self.assertTrue(stale["can_revalidate"])
        self.clock+=7*D   # "今天" is now a different date; original fixed plan must win.
        again=self.recheck(old["key"],turn["turn_id"])
        self.assertEqual(len(again["turns"]),2)
        self.assertEqual(self.observed(again["turns"][-1]),18*M)
        self.assertEqual(again["turns"][0],stale)
        self.assertNotIn("_scope_v1",json.dumps(again))
        self.assertEqual(again["chat_titles"],old["chat_titles"])

    def test_comparison_prior_and_cross_day_endpoints_are_dependencies(self):
        self.session(DAY,minutes=10)
        self.session(PRE,minutes=15)
        old=self.ask("11月21日与11月17日的活动时间对比")
        self.assertEqual(old["turns"][-1]["sources"][0]["metric"]["prior_ms"],15*M)
        self.session(PRE,offset=10*H,minutes=7)
        self.assertEqual(self.history(old["key"])["turns"][-1]["freshness_reason"],"scope_changed")
        # An endpoint on the previous civil date can be needed to pair across midnight.
        near=self.ask("11月21日用了多久抖音？")
        self.event("open",DAY-dt.timedelta(days=1),offset=23*H+50*M,app="抖音")
        t=self.history(near["key"])["turns"][-1]
        self.assertEqual((t["status"],t["freshness_reason"]),("needs_refresh","scope_changed"))

    def test_revoked_or_corrected_source_hides_old_text_and_blocks_revalidation(self):
        source=self.event("note",body="合成私密词松枝：原本认为无法核对。")
        first=self.ask("今天我做了什么？")
        t=first["turns"][-1]
        self.assertIn("合成私密词松枝",t["answer"])
        self.worker("memory",dict(atlas="1",mode="review",state="纠正",key=source,q="只记录一个修改后的事实。"))
        h=self.history(first["key"])
        self.assertEqual(h["chat_titles"],first["chat_titles"])
        self.assertEqual(h["turns"][-1]["freshness_reason"],"privacy_changed")
        self.assertEqual(h["turns"][-1]["sources"],[])
        self.assertNotIn("松枝",json.dumps(h,ensure_ascii=False))
        denied=self.recheck(first["key"],t["turn_id"],allow=True)
        self.assertNotEqual(denied.returncode,0)
        self.assertNotIn("松枝",denied.stdout.decode())
        new=self.ask("今天我做了什么？",first["key"])
        self.assertIn("修改后的事实",new["turns"][-1]["answer"])
        self.worker("memory",dict(atlas="1",mode="review",state="排除",key=source,q=""))
        self.assertNotIn("修改后的事实",json.dumps(self.history(first["key"]),ensure_ascii=False))

    def test_versions_mark_old_result_but_do_not_expose_private_title_or_receipt(self):
        a=self.ask("今天活动花了多少时间？")
        b=self.ask("私有对话名和密字")
        self.assertNotEqual(a["chat_titles"][a["key"]],b["chat_titles"][b["key"]])
        self.assertNotIn("密字",json.dumps(b["chat_titles"],ensure_ascii=False))
        with closing(sqlite3.connect(self.home/"LifeLog.sqlite3")) as c,c:
            for item,key in ((a,"statistics"),(b,"model")):
                seq=item["turns"][-1]["turn_id"]
                v=json.loads(c.execute("SELECT payload FROM ll_turns WHERE seq=?",(seq,)).fetchone()[0])
                if key=="statistics":v["_scope_v1"]["statistics"]="previous-statistics"
                else:v["_model_v1"]="previous-model"
                c.execute("UPDATE ll_turns SET payload=? WHERE seq=?",(json.dumps(v),seq))
            c.execute("INSERT INTO ll_chats VALUES('对话 · 裸露私有内容标题',100,0)")
        for result,reason in ((a,"statistics_revised"),(b,"model_revised")):
            read=self.history(result["key"])
            self.assertEqual(read["turns"][-1]["freshness_reason"],reason)
            self.assertEqual(read["turns"][-1]["status"],"needs_refresh")
            self.assertNotIn("裸露私有",json.dumps(read["chat_titles"],ensure_ascii=False))
            self.assertNotIn("previous-",json.dumps(read,ensure_ascii=False))

    def test_incomplete_store_fails_closed(self):
        a=self.ask("今天我做了什么？")
        (self.home/"INCOMPLETE").touch()
        proc=self.worker("memory",dict(atlas="1",mode="chat",key=a["key"]),allow=True)
        self.assertNotEqual(proc.returncode,0)
        self.assertEqual(proc.stdout,b"")
