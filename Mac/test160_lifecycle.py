"""Synthetic read-only order lifecycle; no connector, real account or model."""
import csv
import datetime as dt
import io
import json
import subprocess
import sys
import unittest
from pathlib import Path

from WorkerSource import mt5_history, trade_lifecycle as life

DAY = "2026-12-15T"


def clock(hms):
    return life.clock(DAY+hms+"Z")


def csv_text(columns, values):
    stream = io.StringIO(newline="")
    writer = csv.writer(stream, lineterminator="\n")
    writer.writerow(columns)
    writer.writerows(values)
    return stream.getvalue()


def time(hms):
    return DAY+hms+"Z"


def event(name, order, at, seen, kind, deal="", sl="", tp="", reason="", terms=("", "", "", "")):
    return [name, order, "301", "SYNTH", time(at), time(seen), kind, deal, sl, tp, reason, *terms]


def fixture():
    order = "51"
    open_terms = ("buy", "in", "1.0", "100")
    partial = ("sell", "out", "0.4", "107")
    final = ("sell", "out", "0.6", "110")
    tape = [
        event("submit",order,"09:50:00","09:50:01","submitted",sl="94",tp="110"),
        event("before",order,"09:58:00","09:58:01","protection",sl="95",tp="unchanged"),
        event("opening",order,"10:00:01","10:00:02","fill","101",terms=open_terms),
        event("shift",order,"10:10:00","10:10:01","protection",sl="97",tp="unchanged"),
        event("slice","52","10:15:00","10:15:01","fill","102",reason="manual",terms=partial),
        event("final","53","10:20:00","10:20:01","fill","103",reason="take_profit",terms=final),
    ]
    deals = [[deal, oid, "301", time(when), "SYNTH", *terms] for deal, oid, when, terms in [
        ("101","51","10:00:01",open_terms),("102","52","10:15:00",partial),("103","53","10:20:00",final)]]
    decision = clock("10:00:00")
    bars = []
    for frame, step in life.trade_replay.INTERVALS.items():
        for n in range(22,0,-1):
            close = decision - n*step
            bars.append(dict(symbol="SYNTH",source_id="fixture",frame=frame,close_ms=close,observed_ms=close,
                             open=100,high=101,low=99,close=100,evidence_id=f"bar-{frame}-{n}"))
    req = dict(deals_from=time("00:00:00"),deals_until=time("23:00:00"), source_id="fixture", symbol="SYNTH",
               position_id="301", entry_order_id="51",decision_ms=decision,review_before_ms=clock("11:05:00"),
               bars=bars,coverage=dict(complete_position=True,evidence_id="coverage-fixture",
                                      start_ms=clock("09:40:00"),end_ms=clock("11:00:00"),observed_ms=clock("11:01:00")))
    return req,tape,deals


def rebuilt(req,tape,deals):
    return dict(req, lifecycle_csv=csv_text(life.COLUMNS,tape),deals_csv=csv_text(mt5_history.COLUMNS,deals))


class ReadOnlyLifecycleTest(unittest.TestCase):
    def test_linked_manual_partial_and_protected_position(self):
        r,t,d=fixture()
        card=life.build(rebuilt(r,t,d))
        p=card["decision"]
        self.assertEqual([x["event_id"] for x in p["facts"]], ["submit","before"])
        self.assertEqual(p["protection"],{"sl":{"state":"set","price":"95","refs":["before"]},
                                          "tp":{"state":"set","price":"110","refs":["submit"]}})
        self.assertEqual(p["market"]["frames"]["M5"]["ema20"],100)
        post=card["outcome"]
        exit=post["analysis"]
        self.assertEqual(exit["initial_protection"],p["protection"])
        self.assertEqual(exit["initial_target_R"],"2.000000")
        self.assertEqual(exit["gross_price_R"],"1.760000")
        self.assertTrue(exit["sl_changed"])
        self.assertFalse(exit["tp_changed"])
        self.assertEqual(exit["evidence"],["coverage-fixture","opening","slice","final","shift"])
        self.assertEqual(exit["close_method"],"mixed")
        self.assertEqual([(x["reason"],x["partial"]) for x in exit["close_slices"]],[("manual",True),("take_profit",False)])
        self.assertEqual(post["facts"][-1]["deal"]["source_time"],time("10:20:00"))
        self.assertEqual(exit["motive"],"unknown")

    def test_decision_bytes_never_change_on_future_revision_fill_or_bar(self):
        r,t,d=fixture()
        # An existing fill actually observed before the chosen example clock cut.
        r["decision_ms"]=clock("10:05:00")
        before=life.build(rebuilt(r,t,d))["decision"]
        t.append(event("before","51","09:58:00","10:05:00","protection",sl="750",tp="unchanged")) # equal excluded
        t.append(event("opening","51","10:00:01","10:05:01","fill","101",terms=("buy","in","1","655")))
        d[0][-1]="655"
        r["bars"].append(dict(r["bars"][-1],close_ms=r["decision_ms"],observed_ms=r["decision_ms"],evidence_id="future"))
        after=life.build(rebuilt(r,t,d))["decision"]
        self.assertEqual(json.dumps(before,sort_keys=True),json.dumps(after,sort_keys=True))
        # The genuinely earlier observation is not silently rewritten by new price 655.
        self.assertIn('"price": "100"',json.dumps(after["facts"]))
        self.assertNotIn("655",json.dumps(after))

    def test_missing_coverage_conflicting_links_reversal_and_close_order_ambiguity(self):
        r,t,d=fixture()
        no_coverage=life.build(rebuilt(dict(r,coverage=None),t,d))
        self.assertIsNone(no_coverage["outcome"]["analysis"]["gross_price_R"])
        self.assertIsNone(no_coverage["outcome"]["analysis"]["sl_changed"])
        bad=[row.copy() for row in d]
        bad[1][1]="999" # cannot infer link from position or time alone
        result=life.build(rebuilt(r,t,bad))["outcome"]
        self.assertEqual(result["unlinked_fills"],["slice"])
        self.assertIsNone(result["analysis"]["closed"])
        self.assertFalse(any(e.get("deal_id")=="102" for e in result["facts"]))
        conflicting=t+[event("before","51","09:58:00","09:58:01","protection",sl="100",tp="unchanged")]
        result=life.build(rebuilt(r,conflicting,d))
        self.assertIsNone(result["decision"]["protection"]["sl"]["price"])
        self.assertIsNone(result["outcome"]["analysis"]["gross_price_R"])
        # A simultaneous exit fill is not arbitrarily ordered into partial/complete.
        t[-1][4:6]=[time("10:15:00"),time("10:15:02")]
        d[-1][3]=time("10:15:00")
        result=life.build(rebuilt(r,t,d))["outcome"]["analysis"]
        self.assertIsNone(result["closed"])

    def test_broker_event_time_and_first_observation_both_must_be_proven(self):
        r,t,d=fixture()
        t[0][5]="2026-12-15T09:50:01"
        with self.assertRaises(ValueError):
            life.build(rebuilt(r,t,d))
        r,t,d=fixture()
        t[0][5]=time("09:49:59")
        with self.assertRaises(ValueError):
            life.build(rebuilt(r,t,d))

    def test_explicit_no_stop_does_not_create_r_and_no_manual_guess(self):
        r,t,d=fixture()
        t[1][8]="none"
        t[-1][10]=""
        post=life.build(rebuilt(r,t,d))["outcome"]["analysis"]
        self.assertEqual(post["initial_protection"]["sl"]["state"],"absent")
        self.assertIsNone(post["gross_price_R"])
        self.assertIsNone(post["initial_target_R"])
        self.assertIsNone(post["close_method"])
        self.assertIsNone(post["close_slices"][-1]["reason"])

    def test_unrepresented_deal_invalidates_outcome_not_decision(self):
        r,t,d=fixture()
        before=life.build(rebuilt(r,t,d))
        d.append(["777","53","301",time("10:10:00"),"SYNTH","sell","out","0.1","102"])
        after=life.build(rebuilt(r,t,d))
        self.assertEqual(before["decision"],after["decision"])
        self.assertTrue(after["outcome"]["coverage_conflict"])
        self.assertNotIn("777",json.dumps(after["outcome"]))
        self.assertIsNone(after["outcome"]["analysis"]["gross_price_R"])

    def test_plan_must_predate_decision_with_exact_rule_comparison(self):
        r,t,d=fixture()
        admitted=dict(evidence_id="plan-fixture",effective_ms=clock("09:40:00"),
                      observed_ms=clock("09:50:00"),minimum_initial_target_R="2",keep_initial_sl=True)
        r["policy"]=admitted
        card=life.build(rebuilt(r,t,d))
        self.assertEqual(card["outcome"]["analysis"]["plan_checks"],dict(
            evidence_id="plan-fixture",minimum_initial_target_R="met",keep_initial_sl="not_met"))
        close=life.build(rebuilt(dict(r,policy=dict(admitted,minimum_initial_target_R="2.0000001")),t,d))
        self.assertEqual(close["outcome"]["analysis"]["initial_target_R"],"2.000000")
        self.assertEqual(close["outcome"]["analysis"]["plan_checks"]["minimum_initial_target_R"],"not_met")
        absent=life.build(rebuilt(dict(r,policy=None),t,d))
        late=life.build(rebuilt(dict(r,policy=dict(admitted,observed_ms=r["decision_ms"])),t,d))
        self.assertEqual(absent["decision"],late["decision"])
        self.assertEqual(late["outcome"]["analysis"]["plan_checks"],dict(
            evidence_id=None,minimum_initial_target_R="unknown",keep_initial_sl="unknown"))
        unknown=life.build(rebuilt(dict(r,coverage=None),t,d))
        self.assertEqual(unknown["outcome"]["analysis"]["plan_checks"]["keep_initial_sl"],"unknown")

    def test_read_only_stdin_card_never_requires_account(self):
        script=Path(life.__file__).resolve()
        payload=json.dumps(rebuilt(*fixture()))
        cmd=[sys.executable,"-IB",str(script)]
        # Import allow-list isn't bypassed in isolated mode: the standalone
        # worker follows the same trusted adjacent-module loading used by app.
        proc=subprocess.run(cmd,input=payload,text=True,capture_output=True)
        self.assertEqual(proc.returncode,0,proc.stderr)
        self.assertEqual(json.loads(proc.stdout)["schema"],"lifelog.trade_card.v1")
        bad=subprocess.run(cmd,input="{}",text=True,capture_output=True)
        self.assertEqual(bad.returncode,2)
        self.assertEqual(bad.stdout,"")


if __name__ == "__main__":
    if sys.argv[1:] == ["--synthetic-demo"]:
        print(json.dumps(rebuilt(*fixture()), ensure_ascii=False))
    else:
        unittest.main()
