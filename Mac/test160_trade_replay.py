"""Synthetic time-cut tests; no terminal, exchange, brokerage account or models."""
import importlib.util
import json
import random
import subprocess
import sys
import unittest
from pathlib import Path

spec = importlib.util.spec_from_file_location(
    'trade_replay', Path(__file__).parent/'WorkerSource'/'trade_replay.py')
trade = importlib.util.module_from_spec(spec)
spec.loader.exec_module(trade)
T = 1_800_000_000_000
M5 = trade.INTERVALS["M5"]


def bar(close, observed, value=10, frame="M5", ref=None):
    return dict(symbol="GBPCHF", source_id="fixture-feed", frame=frame, close_ms=close, observed_ms=observed,
                open=value, high=value+1, low=value-1, close=value,
                evidence_id=ref or f"fixture:{close}:{observed}")


def run(rows, cut=T):
    return trade.market_at("GBPCHF", cut, rows, source_id="fixture-feed")


class TradeTimeCut(unittest.TestCase):
    def test_future_or_at_decision_never_changes_any_serialized_output(self):
        prefix = [bar(T-M5*i, T-M5*i+5, 10+i) for i in range(1,25)]
        old = json.dumps(run(prefix),sort_keys=True)
        shifted = prefix + [bar(T,T,9_000_000),bar(T+M5,T+M5,9_000_000),
                            bar(T-M5,T+1,9_000_000),
                            dict(prefix[1], observed_ms=T, close='bad')]
        random.Random(7).shuffle(shifted)
        self.assertEqual(old,json.dumps(run(shifted),sort_keys=True))

    def test_old_broker_revision_is_used_only_after_its_first_observation(self):
        t = T-M5
        rows = [bar(t,t+1,20,ref="observed-before"),
                bar(t,T+10,30,ref="observed-after")]
        self.assertEqual(run(rows)["frames"]["M5"]["bars"][-1]["refs"],["observed-before"])
        self.assertEqual(run(rows,T+11)["frames"]["M5"]["bars"][-1]["refs"],["observed-after"])

    def test_gap_or_conflict_does_not_manufacture_ema(self):
        rows = [bar(T-i*M5,T-i*M5+5,10) for i in range(1,25)]
        row = run(rows)["frames"]["M5"]
        self.assertEqual((row["ema20"],row["status"]),(10,"as_of"))
        row = run(rows+[bar(T-M5,T-M5+5,30)])["frames"]["M5"]
        self.assertIsNone(row["ema20"])
        self.assertEqual(row["status"],"gap_or_stale")
        row = run([v for v in rows if v["close_ms"]!=T-2*M5])["frames"]["M5"]
        self.assertEqual((row["ema20"],row["contiguous_closes"]),(None,1))

    def test_other_provider_and_unknown_provider_cannot_overwrite_bar(self):
        one = bar(T-M5,T-M5+1,10)
        two = dict(bar(T-M5,T-M5+2,99),source_id="other-feed")
        three = dict(bar(T-M5,T-M5+3,88),source_id=None)
        self.assertEqual(run([one,two,three]),run([one]))
        with self.assertRaises(ValueError):
            trade.market_at("GBPCHF",T,[one],source_id=None)

    def test_read_only_stdin_entry_point(self):
        good = subprocess.run([sys.executable,'-IB',trade.__file__],check=True,text=True,capture_output=True,
                              input=json.dumps(dict(symbol="GBPCHF",source_id="fixture-feed",decision_ms=T,
                                                     bars=[bar(T-M5,T-M5+1)])))
        self.assertEqual(json.loads(good.stdout)["frames"]["M5"]["status"],"warmup")
        invalid = subprocess.run([sys.executable,'-IB',trade.__file__],text=True,capture_output=True,
                                 input='{"symbol":"sensitive fixture","decision_ms":true,"bars":[]}')
        self.assertEqual(invalid.returncode,2)
        self.assertNotIn('sensitive fixture',invalid.stderr)

    def test_unknown_clock_missing_refs_and_current_bar_are_excluded(self):
        data = run([dict(bar(T-M5,T-M5+5), observed_ms=None),
                    dict(bar(T-M5,T-M5+5), evidence_id=''),bar(T+1,T-1)])
        self.assertEqual(data["frames"]["M5"]["bars"],[])
        self.assertEqual(data["frames"]["M5"]["status"],"unknown")
        self.assertEqual(data["motive"],"unknown")
        with self.assertRaises(ValueError):
            run([],True)

if __name__=="__main__":
    unittest.main()
