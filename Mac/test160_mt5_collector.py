"""Wire/receiver and CP06 integration using only synthetic local files."""
import json
import contextlib
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from WorkerSource import mt5_collector as collector, trade_lifecycle

SOURCE, SYMBOL, EPOCH = "fixture", "SYNTH", "abcdef1234560001"
OPEN = collector.mt5_history.parse_time("2026-12-15T10:00:00.010Z")[0]
LATE = OPEN + 20_000
BROKER_OFFSET = 120


def seen(t):
    return t // 1000 * 1000 + 999


def deal(price="100", at=OPEN, observed=None, d="101"):
    clock = seen(at if observed is None else observed)
    return f"D\t{d}\t11\t301\t{SYMBOL}\t{at+BROKER_OFFSET*60000}\t{clock}\tbuy\tin\t1.0\t{price}\t"


def bar(frame, opened, observed, price="100", high="101"):
    return f"B\t{frame}\t{SYMBOL}\t{opened+BROKER_OFFSET*60000}\t{seen(observed)}\t100\t{high}\t99\t{price}"


def packet(inc, records):
    body="\r\n".join([f"LIFELOG-MT5-1\t{SOURCE}\t{SYMBOL}\t{EPOCH}\t{inc}\t{len(records)}",
                       *records,f"END\t{len(records)}",""]).encode()
    return f"{SOURCE}-{EPOCH}-{inc:010d}.llmt5",body


class CollectorFixture(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder=Path(tmp.name)/"source"
        self.folder.mkdir()
        self.state=self.folder.parent/"state.sqlite3"
        self.db=sqlite3.connect(self.state)
        self.addCleanup(self.db.close)

    def place(self, seq, records):
        name, data=packet(seq,records)
        path=self.folder/name
        path.write_bytes(data)
        return path

    def take(self):
        return collector.receive(self.db,self.folder,SOURCE,SYMBOL)

    def normalized(self,horizon=LATE+10_000, **kwargs):
        request=dict(valid_from_ms=OPEN-60_000,valid_until_ms=OPEN+3_600_000,
                     broker_offset_minutes=BROKER_OFFSET,clock_proof="synthetic-offset-evidence",
                     review_before_ms=horizon)
        request.update(kwargs)
        return collector.normalized(self.db,SOURCE,SYMBOL,**request)

    def card(self, payload):
        return trade_lifecycle.build(dict(payload,position_id="301",entry_order_id="11",
            decision_ms=OPEN+10_000,review_before_ms=LATE+10_000))

    def test_exact_dedup_restart_and_late_revision_do_not_rewrite_decision(self):
        early=seen(OPEN)
        f=self.place(1,[f"G\tcollector_started_history_unverified\t{early}",deal()])
        before=f.read_bytes()
        self.assertEqual(self.take()["accepted"],1)
        self.assertEqual(self.take()["duplicates"],1)
        # Restart from the on-disk ledger, not in-memory UUID or terminal state.
        with contextlib.closing(sqlite3.connect(self.state)) as restored, restored:
            with patch.object(collector,"parse_chunk",side_effect=AssertionError("unchanged body re-read")):
                self.assertEqual(collector.receive(restored,self.folder,SOURCE,SYMBOL)["accepted"],0)
        first=self.normalized()
        self.assertIn("2026-12-15T12:00:00.010+02:00",first["deals_csv"])
        earlier=self.card(first)["decision"]
        self.assertEqual(earlier["facts"][0]["observed_terms"]["price"],"100")
        self.place(2,[deal(price="123",observed=LATE)])
        self.assertEqual(self.take()["accepted"],1)
        combined=self.card(self.normalized())
        self.assertEqual(json.dumps(earlier,sort_keys=True),json.dumps(combined["decision"],sort_keys=True))
        self.assertEqual(combined["outcome"]["facts"][0]["deal"]["price"],"123")
        self.assertIsNone(combined["outcome"]["analysis"]["gross_price_R"])
        self.assertEqual(f.read_bytes(),before)

    def test_early_horizon_and_clock_scope_do_not_create_fills(self):
        self.place(1,[deal()])
        self.take()
        payload=self.normalized(horizon=seen(OPEN))
        self.assertNotIn("101",payload["deals_csv"])
        outside=self.normalized(broker_offset_minutes=0)
        self.assertNotIn("101",outside["deals_csv"])
        self.assertEqual(outside["gaps"]["outside_attested_clock_window"],1)
        with self.assertRaises(ValueError):
            self.normalized(clock_proof=None)

    def test_filter_and_atomic_rejection_keep_other_chunks(self):
        valid=self.place(1,[deal()])
        name, bad=packet(2,[deal().replace(SYMBOL,"OTHER")])
        (self.folder/name).write_bytes(bad)
        name, good=packet(3,[deal(d="103")])
        path=self.folder/name
        path.write_bytes(good[:-4])  # torn
        self.place(4,[deal(d="104")])
        pending=self.folder/f"{SOURCE}-{EPOCH}-0000000005.pending"
        pending.write_bytes(good)
        self.assertEqual(self.take(),dict(accepted=2,duplicates=0,rejected=2,input_modified=False))
        self.assertEqual(self.normalized()["gaps"]["missing_chunk_slots"],2)
        # Change an already committed same inode; a conflict never replaces it.
        _, revised=packet(1,[deal(price="500")])
        valid.write_bytes(revised)
        self.assertEqual(self.take()["rejected"],3)
        self.assertIn(",100\n",self.normalized()["deals_csv"])
        self.assertNotIn(",500\n",self.normalized()["deals_csv"])

    def test_symlinks_and_ambiguous_versions_are_rejected_or_unknown(self):
        src=self.place(1,[deal(),deal(price="110")])
        name,_=packet(2,[deal()])
        (self.folder/name).symlink_to(src)
        self.assertEqual(self.take()["rejected"],1)
        got=self.normalized()
        self.assertEqual(got["gaps"]["conflicting_observation"],1)
        self.assertNotIn("101",got["deals_csv"])
        card=self.card(got)
        self.assertEqual(card["decision"]["conflicts"],["deal:101"])
        self.assertIsNone(card["outcome"]["analysis"]["closed"])

    def test_closed_frame_market_context_is_ready_and_late_bar_cannot_repaint(self):
        last_close=OPEN//1000*1000
        rows=[]
        for frame, step in collector.FRAMES.items():
            rows.extend(bar(frame,last_close-n*step,last_close-(n-1)*step)
                        for n in range(1,22))
        self.place(1,rows)
        self.assertEqual(self.take()["accepted"],1)
        before=self.normalized(valid_from_ms=OPEN-24*3600_000)
        context=self.card(before)["decision"]["market"]
        self.assertEqual(set(context["frames"]),{"M5","M15","H1"})
        for data in context["frames"].values():
            self.assertEqual(data["status"],"as_of")
            self.assertEqual(data["ema20"],100)
            self.assertEqual(data["bars"][-1]["close_ms"],last_close)
        # Same market bar, new value obtained after the decision. Another
        # packet claims the still-current broker interval, which never qualifies.
        newest=collector.FRAMES["M5"]
        self.place(2,[bar("M5",last_close-newest,LATE,price="120",high="121"),
                      bar("M5",last_close,LATE,price="130",high="131"),
                      bar("M15",last_close-collector.FRAMES["M15"],OPEN+10_001,price="111",high="120")])
        self.assertEqual(self.take()["accepted"],1)
        later=self.normalized(valid_from_ms=OPEN-24*3600_000)
        self.assertEqual(later["gaps"]["unclosed_or_unattested_bar"],1)
        self.assertNotIn(130,[b["close"] for b in later["bars"]])
        self.assertIn(120,[b["close"] for b in later["bars"]])
        self.assertEqual(context,self.card(later)["decision"]["market"])

    def test_duplicate_bars_are_not_multiple_quotes_or_early_data(self):
        close=OPEN//1000*1000
        one=bar("M5",close-300_000,close)
        self.place(1,[one])
        self.place(2,[one])
        self.assertEqual(self.take()["accepted"],2)
        self.assertEqual(len(self.normalized(valid_from_ms=OPEN-600_000)["bars"]),1)
        self.assertEqual(self.normalized(horizon=seen(close),valid_from_ms=OPEN-600_000)["bars"],[])
        bad=bar("H1",close-3_600_000,close,price="102",high="101")
        self.place(3,[bad])
        self.assertEqual(self.take()["rejected"],1)

    def test_native_snapshot_never_becomes_a_history_change(self):
        stamp=seen(OPEN)
        self.place(1,[f"S\tposition\t{SYMBOL}\t11\t601\t{stamp}\t95.0000000000\t105.0000000000",
                      f"G\tbroker_removed_history\t{stamp}",deal()])
        self.take()
        normalized=self.normalized()
        self.assertFalse(normalized["covered"])
        self.assertIsNone(normalized["coverage"])
        self.assertEqual(normalized["snapshots_only"],1)
        self.assertNotIn("position\t",normalized["lifecycle_csv"])
        self.assertEqual(normalized["gaps"]["broker_removed_history"],1)
        self.assertEqual(self.card(normalized)["decision"]["protection"]["sl"]["state"],"unknown")


if __name__=="__main__":
    unittest.main()
