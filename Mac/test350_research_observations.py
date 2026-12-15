"""Production worker proof, only isolated local synthetic sources."""
import argparse
import io
import json
import subprocess
import sys
import unittest
import uuid
from unittest.mock import patch

import test060 as fixture
import test225_research as prior

api=fixture.api
DAY="2025-12-14"
NEXT="2025-12-15"
M=60000


class ResearchObservations(unittest.TestCase):
    setUp=fixture.ArchiveTest.setUp

    def item(self,kind,at,body="",app="",device="Mac"):
        ident=str(uuid.uuid4())
        api.maclog(self.c,[dict(id=ident,kind=kind,at=at,app=app,body=body)])
        if device!="Mac":
            with self.c:self.c.execute("UPDATE items SET device=? WHERE id=?",(device,ident))
        return ident

    def request(self,payload,expected=0):
        self.c.commit()
        db=self.home/"LifeLog.sqlite3"
        before=(db.read_bytes(),db.stat().st_mtime_ns)
        raw=subprocess.run([sys.executable,'-IB',api.__file__,'research-study','--home',str(self.home)],
                           input=json.dumps(payload),capture_output=True,text=True,timeout=8)
        self.assertEqual(raw.returncode,expected,raw.stderr)
        self.assertEqual((db.read_bytes(),db.stat().st_mtime_ns),before)
        return json.loads(raw.stdout) if not expected else raw.stderr

    def theme(self,topic="自我研究"):
        return self.request(dict(mode="theme_timeline",topic=topic,**{"from":DAY,"through":NEXT}))["theme_timeline"]

    def test_exact_theme_evidence_order_author_limits_no_hidden_or_cut_quote(self):
        start=api.bounds(DAY)[0]
        first=self.item("note",start+M,body="自我研究：我不认为刷短视频是学习。")
        other=self.item("article",start+M*2,body="作者关于自我研究的原文")
        cap=self.item("note",start+M*3,body="自我研究"+("很长"*5000))
        hidden=self.item("note",start+M*4,body="私密 自我研究")
        corrected=self.item("note",start+M*5,body="旧说法 自我研究")
        self.item("note",start-M,body="范围外 自我研究")
        with self.c:
            self.c.execute("CREATE TABLE ll_review(id TEXT PRIMARY KEY,state TEXT,correction TEXT)")
            self.c.executemany("INSERT INTO ll_review VALUES(?,?,?)",
                               [(hidden,"隐藏",""),(corrected,"纠正","新说法")])
        data=self.theme()
        self.assertEqual([x["ref"] for x in data["records"]],[first,other,cap])
        self.assertEqual(data["records"][0]["excerpt"],"自我研究：我不认为刷短视频是学习。")
        self.assertIsNone(data["records"][2]["excerpt"])
        self.assertEqual(data["records"][1]["source"],"captured_external_source")
        self.assertTrue(data["long_source_prefix_only"])
        self.assertFalse(data["authors_verified"])
        self.assertFalse(data["mental_state_inferred"])
        self.assertNotIn("私密",json.dumps(data,ensure_ascii=False))
        self.assertNotIn("旧说法",json.dumps(data,ensure_ascii=False))
        self.assertEqual(self.theme("缺失主题")["status"],"unknown_incomplete")

    def test_cross_midnight_windows_real_union_single_device_and_closed_bounds(self):
        left=api.bounds(NEXT)[0]
        a=self.item("open",left-10*M,app="Pages")
        b=self.item("close",left+5*M,app="Pages")
        self.item("open",left-20*M,device="iPhone",app="Safari")
        self.item("close",left+20*M,device="iPhone",app="Safari")
        anchor=self.item("note",left,"自我研究：记下一个问题")
        outside=self.item("open",left+30*M,app="Notes")
        self.item("close",left+31*M,app="Notes")
        result=self.request(dict(mode="event_windows",ref=anchor,minutes=30))["event_windows"]
        self.assertFalse(result["causal_claim"])
        self.assertFalse(result["coverage_proven"])
        self.assertEqual(result["device"],"Mac")
        before,after=result["windows"]
        self.assertEqual([before["observed_foreground_ms"],after["observed_foreground_ms"]],[10*M,5*M])
        self.assertTrue(all({a,b}<=set(v["refs"]) for v in (before,after)))
        self.assertNotIn(outside,after["refs"])
        self.assertNotIn(anchor,before["refs"])
        with self.c:
            self.c.execute("update items set flags='待核' where id=?",(anchor,))
        self.assertIn("没有可核对",self.request(dict(mode="event_windows",ref=anchor,minutes=30),expected=1))

    def test_absence_gap_and_future_are_not_zero(self):
        left=api.bounds(DAY)[0]+100*M
        anchor=self.item("note",left,"自我研究")
        gap=self.item("gap",left+M)
        result=self.request(dict(mode="event_windows",ref=anchor,minutes=15))["event_windows"]
        self.assertEqual([x["quality"] for x in result["windows"]],["unknown","partial"])
        self.assertTrue(all(x["observed_foreground_ms"] is None for x in result["windows"]))
        self.assertIn(gap,result["windows"][1]["refs"])
        future=self.item("note",api.now()+3600*M,"自我研究")
        early=self.request(dict(mode="event_windows",ref=future,minutes=15))["event_windows"]
        self.assertEqual((early["status"],early["windows"]),("window_not_closed",[]))

    def test_today_scope_stops_at_current_record_clock(self):
        cut=api.bounds(DAY)[0]+100*M
        will_happen=self.item("note",cut+M,"自我研究：异常的未来时间")
        happened=self.item("note",cut-M,"自我研究：已经记录")
        obs=prior.r.observation_module()
        payload=dict(mode="theme_timeline",topic="自我研究",**{"from":DAY,"through":DAY})
        with patch.object(api,"now",return_value=cut):
            rows=obs.timeline(self.c,api,prior.r.stats_module(),payload)["records"]
        self.assertEqual([x["ref"] for x in rows],[happened])
        self.assertNotIn(will_happen,[x["ref"] for x in rows])

    def test_fenced_cli_discards_literal_evidence_if_visibility_is_changed(self):
        self.item("note",api.bounds(DAY)[0]+M,"自我研究：只在合成库里")
        self.c.commit()
        request=argparse.Namespace(cmd="research-study",vault_id=None)
        payload=dict(mode="theme_timeline",topic="自我研究",**{"from":DAY,"through":NEXT})
        fake=argparse.Namespace(current=lambda _:"before",content=lambda _:"content",
                               fresh=lambda _:"now changed")
        with patch.object(sys,"stdin",io.TextIOWrapper(io.BytesIO(json.dumps(payload).encode()))), \
             patch.object(api,"visibility_module",return_value=fake),self.assertRaisesRegex(ValueError,"可见性已变化"):
            api.research_request(self.home,request)

    def test_pair_audit_has_support_neutral_counterexample_and_unknown(self):
        r=prior.r
        plan=prior.plan(research_question="前台时长可观察吗？", counterexample_condition="出现反向差异",
                        competing_explanation="记录间断解释差异")
        study,pairs=r.commit(self.c,plan,prior.ms(prior.REGISTER),confirmed=True)
        self.assertEqual(r.by_id(self.c,study["study_id"])[0],study)
        values=[60]*10+[80,65,40,None,80,80,80,80,80,80]
        def read(*_):return prior.dataset(values)
        result=r.statistic(study,pairs,prior.ms(prior.CLOSED),read)
        self.assertEqual([x["verdict"] for x in result["pair_audit"][:4]],
                         ["supports","below_threshold","counterexample","outcome_missing"])
        self.assertIsNone(result["pair_audit"][3]["comparison_value"])
        self.assertEqual(result["pair_audit"][2]["difference"],-20)
        early=r.statistic(study,pairs,prior.ms(prior.REGISTER),lambda *_:self.fail("peek"))
        self.assertEqual(early["pair_audit"],[])
        clipped=r.statistic(study,pairs,prior.ms(prior.CLOSED),lambda *_:dict(read(),truncated=True))
        self.assertEqual(clipped["pair_audit"],[])
