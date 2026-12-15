"""CP25 prereg/no-peeking, missingness, reversal, neutral and temporal regressions."""
import argparse
import datetime as dt
import json
import sqlite3
import tempfile
import uuid
from pathlib import Path
import unittest
from unittest.mock import patch

from WorkerSource import research as r

REGISTER=dt.datetime(2026,12,15,17,15,tzinfo=r.ZONE)
FIRST=REGISTER.date()+dt.timedelta(days=1)
LAST=FIRST+dt.timedelta(days=19)
CLOSED=dt.datetime.combine(LAST+dt.timedelta(days=1),dt.time.min,tzinfo=r.ZONE)


def ms(t):
    return int(t.timestamp()*1000)


def plan(**fields):
    return dict(dict(title="仅合成样本",metric="foreground_minutes",axis="time_series",
                     design="observational",start_day=FIRST.isoformat(),end_day=LAST.isoformat(),
                     direction="increase",min_effect=10),**fields)


def dataset(values,partial=()):
    return dict(days=[dict(day=(FIRST+dt.timedelta(days=i)).isoformat(),
        status="unknown" if value is None else "partial" if i in partial else "observed",
        observed_ms=60000*value if value is not None else None,events=2 if value is not None else 0)
        for i,value in enumerate(values)])


class ResearchTests(unittest.TestCase):
    def setUp(self):
        self.con=sqlite3.connect(":memory:")
        self.addCleanup(self.con.close)
        self.clock=ms(REGISTER)

    def invoke(self,msg):
        return r.run(self.con,None,argparse.Namespace(),msg,argparse.Namespace(now=lambda:self.clock))

    def test_prereg_fixed_and_only_written_after_explicit_consent(self):
        self.assertEqual(self.invoke({"mode":"list"}),{"studies":[]})
        self.assertFalse(r.exists(self.con))
        for edits in (dict(start_day=REGISTER.date().isoformat()),dict(min_effect=True),
                      dict(design=[]),dict(end_day=(LAST-dt.timedelta(days=1)).isoformat())):
            with self.subTest(edits=edits),self.assertRaises(ValueError):
                self.invoke(dict(mode="commit",plan=plan(**edits),confirmed=True))
        with self.assertRaises(ValueError):
            self.invoke(dict(mode="commit",plan=plan(),confirmed=False))
        self.assertFalse(r.exists(self.con))
        study=self.invoke(dict(mode="commit",plan=plan(),confirmed=True))["study"]
        self.assertEqual(self.invoke({"mode":"list"})["studies"],[study])
        self.assertEqual(len(study["prereg_sha256"]),64)
        self.con.execute("PRAGMA query_only=ON")
        self.assertEqual(self.invoke({"mode":"list"})["studies"],[study])
        self.assertEqual(self.con.total_changes,1)

    def test_before_final_day_closed_outcomes_are_not_read(self):
        study=self.invoke(dict(mode="commit",plan=plan(),confirmed=True))["study"]
        self.con.execute("PRAGMA query_only=ON")
        with patch.object(r,"dashboard_loader",return_value=lambda *x: self.fail("early metric read")):
            for clock in (REGISTER,dt.datetime.combine(LAST,dt.time(23,59,59),tzinfo=r.ZONE)):
                self.clock=ms(clock)
                info=self.invoke(dict(mode="analyze",study_id=study["study_id"]))["analysis"]
                self.assertIsNone(info["effect"])
                self.assertIsNone(info["observed_pairs"])
                self.assertTrue(info["history_locked"])
        self.assertEqual(self.con.total_changes,1)

    def test_four_synthetic_controls_and_association_only(self):
        study,pairs=r.commit(self.con,plan(),ms(REGISTER),confirmed=True)
        cases=[([25]*10,"supports_direction",25.0),([-25]*10,"opposite_direction",-25.0),
               ([4,-2,9,4,1,-7,11,3,4,0],"inconclusive",3.5),([None]*8+[25,25],"insufficient_evidence",None)]
        for effects,status,median in cases:
            fixture=dataset([60]*10+[60+d if d is not None else None for d in effects])
            result=r.statistic(study,pairs,ms(CLOSED),lambda a,b,*_:fixture)
            self.assertEqual(result["status"],status)
            self.assertEqual(result["effect"],median)
            self.assertFalse(result["causal_claim"])
            self.assertIsNone(result["verified_adherence"])
            self.assertEqual(len(result["refs"]),result["observed_pairs"])
        self.assertEqual([x["status"] for x in self.invoke({"mode":"example"})["examples"]],
                         [entry[1] for entry in (cases[0],cases[2],cases[1],cases[3])])
        self.assertEqual(self.con.total_changes,1)

    def test_seven_or_more_available_days_never_backfill_partial_or_biased(self):
        study,pairs=r.commit(self.con,plan(),ms(REGISTER),confirmed=True)
        noisy=dataset([40]*10+[99]*10,partial=(10,11,12))
        result=r.statistic(study,pairs,ms(CLOSED),lambda *_:noisy)
        self.assertEqual(result["observed_pairs"],7)
        self.assertEqual(result["status"],"insufficient_evidence")
        self.assertEqual(result["coverage_imbalance"],0.3)
        self.assertIsNone(result["effect"])
        # A genuine observed zero is valid; an observed placeholder with null is not.
        zeros=dataset([0]*10+[10]*10)
        zeros["days"][0]["observed_ms"]=None
        result=r.statistic(study,pairs,ms(CLOSED),lambda *_:zeros)
        self.assertEqual(result["observed_pairs"],9)
        self.assertEqual(result["effect"],10)

    def test_randomized_schedule_opt_in_and_not_adherence(self):
        p=plan(axis="paired",design="voluntary_randomized")
        with self.assertRaises(ValueError):
            r.commit(self.con,p,ms(REGISTER),confirmed=True,randomize=False)
        seq=iter([0,1]*5)
        study,pairs=r.commit(self.con,p,ms(REGISTER),confirmed=True,randomize=True,random_bit=lambda:next(seq))
        self.assertEqual(study["schedule"],[dict(baseline_day=a,comparison_day=b) for a,b in pairs])
        self.assertEqual(len({d for pair in pairs for d in pair}),20)
        self.assertTrue(all(abs((r.day(a)-r.day(b)).days)==1 for a,b in pairs))
        self.assertEqual(pairs[1][0],(FIRST+dt.timedelta(days=3)).isoformat())
        self.assertEqual(r.list_studies(self.con)[0]["schedule"],study["schedule"])
        outcomes={d:val for a,b in pairs for d,val in ((a,20),(b,40))}
        result=r.statistic(study,pairs,ms(CLOSED),
            lambda *_:dataset([outcomes[(FIRST+dt.timedelta(days=i)).isoformat()] for i in range(20)]))
        self.assertEqual(result["status"],"supports_direction")
        self.assertEqual(result["effect"],20)
        self.assertIsNone(result["verified_adherence"])
        self.assertFalse(result["causal_claim"])

    def test_paired_observational_exposure_is_lagged_not_same_day(self):
        exposure=[0 if i%2==0 else 45 for i in range(20)]
        # Effect alternates opposite same-day exposure. Only prior-day exposure
        # is allowed under the preregistered temporal rule.
        outcome=[60 if i%2==0 else 35 for i in range(20)]
        study,pairs=r.commit(self.con,plan(axis="paired",exposure_metric="foreground_minutes",
                            exposure_threshold=20,exposure_category="学习"),ms(REGISTER),confirmed=True)
        reads=[]
        def load(first,last,category,device):
            reads.append((first,last,category))
            return dataset(exposure if category else outcome)
        result=r.statistic(study,pairs,ms(CLOSED),load)
        self.assertEqual(reads,[(FIRST,LAST,None),(FIRST,LAST,"学习")])
        self.assertEqual(result["status"],"supports_direction")
        self.assertEqual(result["effect"],25)
        for row in result["refs"]:
            self.assertEqual(row["exposure_days"],[(r.day(row[k])-dt.timedelta(days=1)).isoformat()
                                                   for k in ("baseline_day","comparison_day")])
            self.assertGreaterEqual(r.day(row["exposure_days"][0]),FIRST)

    def test_scan_truncation_is_not_treated_as_ordinary_missingness(self):
        study,pairs=r.commit(self.con,plan(),ms(REGISTER),confirmed=True)
        data=dict(dataset([20]*10+[40]*10),truncated=True)
        result=r.statistic(study,pairs,ms(CLOSED),lambda *_:data)
        self.assertEqual(result["observed_pairs"],10)
        self.assertEqual(result["status"],"insufficient_evidence")
        self.assertTrue(result["input_truncated"])

    def test_join_actual_cp21_from_synthetic_mac_events(self):
        import test060 as fixtures
        api=fixtures.api
        with tempfile.TemporaryDirectory() as tmp:
            home=Path(tmp)/"synthetic-vault"
            with api.database(home) as db:
                fake_api=argparse.Namespace(now=lambda:ms(REGISTER),bounds=api.bounds,sessions=api.sessions,
                    merge_ms=api.merge_ms,MAX_INTERVAL=api.MAX_INTERVAL,CONFLICT=api.CONFLICT)
                asset=r.run(db,home,None,dict(mode="commit",confirmed=True,plan=plan(category="文档",device="Mac")),fake_api)
                with self.assertRaises(ValueError):
                    r.run(db,home,None,dict(mode="commit",confirmed=True,plan=plan(category="看出来的真实意图")),fake_api)
                events=[]
                for i,d in enumerate(r.days(FIRST,LAST)):
                    a,b=api.bounds(d.isoformat())
                    at=a+3600000
                    for app,minutes in (("Pages",45 if i<10 else 65),("Safari",80 if i<10 else 10)):
                        events.extend([dict(kind="open",id=str(uuid.uuid4()),app=app,at=at),
                                       dict(kind="close",id=str(uuid.uuid4()),app=app,at=at+60000*minutes)])
                        at+=3*3600000
                api.maclog(db,events)
                fake_api.now=lambda:ms(CLOSED)
                db.execute("PRAGMA query_only=ON")
                out=r.run(db,home,None,dict(mode="analyze",study_id=asset["study"]["study_id"]),fake_api)
                self.assertEqual(out["analysis"]["status"],"supports_direction")
                self.assertEqual(out["analysis"]["effect"],20)
                self.assertEqual(out["analysis"]["observed_pairs"],10)
                self.assertIsNotNone(out["analysis"]["evidence_sha256"])
                self.assertIsNone(db.execute("SELECT 1 FROM sqlite_master WHERE name='ll_stats_days'").fetchone())

    def test_lookahead_invalid_rows_and_corrupt_registration_denied(self):
        study,pairs=r.commit(self.con,plan(),ms(REGISTER),confirmed=True)
        source=dataset([55]*20)
        source["days"][-1]["day"]=(LAST+dt.timedelta(days=1)).isoformat()
        with self.assertRaises(ValueError):
            r.statistic(study,pairs,ms(CLOSED),lambda *_:source)
        self.con.execute("UPDATE behavioral_studies SET prereg_sha256=?",("0"*64,))
        with self.assertRaises(ValueError):
            self.invoke({"mode":"list"})

    def test_complete_dispatch_only_reads_current_metric_scope(self):
        study=self.invoke(dict(mode="commit",plan=plan(category="文档",device="Mac"),confirmed=True))["study"]
        self.clock=ms(CLOSED)
        self.con.execute("PRAGMA query_only=ON")
        def load(a,b,category,device):
            self.assertEqual((a,b,category,device),(FIRST,LAST,"文档","Mac"))
            self.assertTrue(self.con.in_transaction)
            return dataset([30]*10+[48]*10)
        with patch.object(r,"dashboard_loader",return_value=load):
            out=self.invoke({"mode":"analyze","study_id":study["study_id"]})
            self.assertEqual(out["analysis"]["effect"],18)
            self.assertEqual(out["study"]["prereg_sha256"],study["prereg_sha256"])
            self.assertNotIn("SYNTHETIC",json.dumps(out,ensure_ascii=False))
        self.assertEqual(self.con.total_changes,1)


if __name__=="__main__":
    unittest.main()
