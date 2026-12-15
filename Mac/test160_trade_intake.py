"""CP19: synthetic protocol v2 -> vault-only intake -> context and stats."""
import argparse
import datetime as dt
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from WorkerSource import mt5_collector as wire, trade_intake as intake, trade_observed as view

A="work-1"
S="SYNTH"
BIND="a"*32
OTHER="b"*32
EPOCH="abcdefab12340000"
DAY=dt.datetime(2026,12,15,10,tzinfo=dt.timezone.utc)
BASE=int(DAY.timestamp()*1000)
CUT=BASE+120_111
NOW=BASE+199_000
OFFSET=120*60*1000


def upper(t):
    return t//1000*1000+999


def packet(sequenced, records, source=A, sym=S, binding=BIND):
    raw="\r\n".join([f"LIFELOG-MT5-2\t{source}\t{sym}\t{EPOCH}\t{sequenced}\t{len(records)}\t{binding}",
                      *records,f"END\t{len(records)}",""]).encode()
    return f"{source}-{EPOCH}-{sequenced:010d}.llmt5",raw


def bars(kind,frame,at,seen,price="100"):
    return f"{kind}\t{frame}\t{S}\t{at+OFFSET}\t{upper(seen)}\t100\t150\t90\t{price}"


def quote(at,seen,bid="100"):
    return f"Q\t{S}\t{at+OFFSET}\t{upper(seen)}\t{bid}\t101\t"


def deal(d,at,seen,price="100"):
    return f"D\t{d}\t201\t301\t{S}\t{at+OFFSET}\t{upper(seen)}\tbuy\tin\t1\t{price}\t"


class TradeIntake(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        self.spool=self.root/"spool"
        self.spool.mkdir(mode=0o700)
        self.home=self.root/"vault"
        self.home.mkdir(mode=0o700)
        os.chmod(self.home,0o700)
        self.db=sqlite3.connect(self.home/"LifeLog.sqlite3")
        self.db.row_factory=sqlite3.Row
        self.addCleanup(self.db.close)
        self.api=argparse.Namespace(now=lambda:NOW,available=lambda home:1024<<20)
        self.args=argparse.Namespace(reserve_mib=256)
        self.config=dict(mode="configure",source=A,symbol=S,binding=BIND,folder=str(self.spool),
                         offset=120,clock_verified=True,clock_from=NOW-11*86400_000,clock_until=NOW+86400_000)
        self.run_request(self.config)

    def run_request(self,r):
        return intake.run(self.db,self.home,self.args,r,self.api)

    def put(self,n,rows,source=A,sym=S,binding=BIND):
        date=self.spool/source/"20261215"
        date.mkdir(parents=True,exist_ok=True)
        name,raw=packet(n,rows,source,sym,binding)
        f=date/name
        f.write_bytes(raw)
        return f

    def poll(self):
        return self.run_request({"mode":"poll"})["ingested"]

    def test_only_same_binding_and_private_local_scope_can_supply_records(self):
        correct=self.put(1,[deal("11",CUT,CUT+1000)])
        original=correct.read_bytes()
        self.put(2,[deal("12",CUT,CUT+1000)],binding=OTHER)
        self.assertEqual(self.poll(),dict(accepted=1,duplicates=0,rejected=1,waiting=0))
        self.assertEqual(correct.read_bytes(),original)
        with self.assertRaises(ValueError):
            self.run_request(dict(self.config,binding=OTHER))
        with self.assertRaises(ValueError):
            self.run_request(dict(self.config,offset=121))
        s=self.run_request({"mode":"summary"})["summaries"][0]
        self.assertEqual((s["observed_deals"],s["observed_entries"]),(1,1))
        self.assertIsNone(s["total_deals"])
        self.assertIsNone(s["profit"])
        self.assertIsNone(s["win_rate"])
        outside=[p for p in self.root.rglob("*") if p.is_file() and self.home not in p.parents]
        self.assertTrue(all(p.suffix==".llmt5" for p in outside))
        # A disabled source cannot import new packets.
        self.run_request({"mode":"disable","source":A})
        self.put(3,[deal("13",CUT,CUT+1000)])
        self.assertEqual(self.poll()["accepted"],0)

    def test_two_profiles_do_not_combine_identical_deal_tickets(self):
        self.run_request(dict(self.config,source="another-2",binding=OTHER))
        self.put(1,[deal("11",CUT,CUT+1000)])
        self.put(1,[deal("11",CUT,CUT+1000,"107")],source="another-2",binding=OTHER)
        self.assertEqual(self.poll()["accepted"],2)
        profiles=self.run_request({"mode":"summary"})["summaries"]
        self.assertEqual({x["source"]:x["entry_events"][0]["price"] for x in profiles},{"work-1":"100","another-2":"107"})
        self.assertEqual({x["observed_deals"] for x in profiles},{1})

    def test_closed_and_developing_context_is_frozen_before_entry_proxy(self):
        ticks=[quote(CUT-9000,CUT-8000)]
        initial=[]
        for frame,step in wire.FRAMES.items():
            initial+= [bars("B",frame,BASE-(i+1)*step,BASE-i*step+5) for i in range(22)]
            ticks.append(bars("U",frame,BASE,BASE+95_000,"110"))
        self.put(1,initial[:33])
        self.put(2,initial[33:])
        self.put(3,ticks+[deal("11",CUT,CUT+1000)])
        self.assertEqual(self.poll()["accepted"],3)
        request={"mode":"context","source":A,"cut_ms":CUT}
        prior=self.run_request(request)["context"]
        self.assertEqual(prior["context_kind"],"entry_time_proxy_not_user_decision")
        self.assertEqual(prior["quote"]["bid"],"100")
        for f in prior["frames"].values():
            self.assertEqual(f["closed_ema20"],100)
            self.assertEqual(f["developing"]["close"],110)
            self.assertAlmostEqual(f["developing_ema20"],100+10*(2/21))
        self.put(4,[quote(CUT-1,CUT+1000,"99"),
                    bars("U","M5",BASE,CUT+1000,"125"),bars("B","M5",BASE-300_000,CUT+1000,"140")])
        self.poll()
        self.assertEqual(json.dumps(prior,sort_keys=True),json.dumps(self.run_request(request)["context"],sort_keys=True))
        with self.assertRaises(ValueError):
            self.run_request(dict(request,cut_ms=CUT+1000))

    def test_stale_and_conflicting_quotes_and_missing_developing_are_unknown(self):
        self.put(1,[quote(CUT-60000,CUT-1000),
                    deal("11",CUT,CUT+1000), bars("U","M5",BASE,CUT+1000,"120")])
        self.poll()
        req={"mode":"context","source":A,"cut_ms":CUT}
        context=self.run_request(req)["context"]
        self.assertIsNone(context["quote"])
        self.assertIsNone(context["frames"]["M5"]["developing"])
        self.put(2,[quote(CUT-5000,CUT-2000),quote(CUT-5000,CUT-2000,"99")])
        self.poll()
        self.assertIsNone(self.run_request(req)["context"]["quote"])

    def test_reversal_is_distinct_without_inventing_two_fills(self):
        self.put(1,[deal("11",CUT,CUT+1000).replace("\tin\t","\tinout\t")])
        self.assertEqual(self.poll()["accepted"],1)
        stats=self.run_request({"mode":"summary"})["summaries"][0]
        self.assertEqual([stats[k] for k in ("observed_deals","observed_entries",
                                            "observed_exits","observed_reversals")],[1,0,0,1])
        self.assertFalse(stats["entry_events"])

    def test_late_publish_reopens_an_old_shard_without_duplicate_archive(self):
        first=self.put(1,[deal("11",CUT,CUT+1000)])
        old=first.parent.with_name('20261212')
        first.parent.rename(old)
        self.assertEqual(self.poll()['accepted'],1)
        self.assertEqual(self.poll()['duplicates'],0)
        # A delayed independently transferred immutable packet may arrive
        # after a previous scan of this same day.
        extra=self.put(2,[deal("12",CUT,CUT+1000)])
        extra.replace(old/extra.name)
        self.assertEqual(self.poll()['accepted'],1)
        self.assertEqual(self.poll()['accepted'],0)
        self.assertEqual(self.run_request({'mode':'summary'})['summaries'][0]['observed_deals'],2)

    def test_desktop_cli_cannot_create_plaintext_db_even_when_given_local_path(self):
        worker=Path(intake.__file__).with_name("lifelog.py")
        unauthorized=self.root/"not-a-vault"
        cmd=[sys.executable,"-IB",str(worker),"trade-intake","--home",str(unauthorized)]
        for extra in ([],["--vault-id","not-the-live-vault"]):
            r=subprocess.run(cmd+extra,input='{"mode":"poll"}',text=True,capture_output=True)
            self.assertNotEqual(r.returncode,0)
            self.assertFalse(unauthorized.exists())


if __name__=="__main__":
    unittest.main()
