from pathlib import Path
import json
import subprocess
import sys
import unittest
from test_worker import Tests as Fixture, L, ROOT

DAY="2025-01-14"
START=DAY+"T00:00:00+08:00"
END="2025-01-15T00:00:00+08:00"
MID=DAY+"T12:00:00+08:00"
FIXTURE=ROOT/"examples"/"MT5"/"Deals.csv"
HEADER=",".join(L.mt5_history.COLUMNS)+"\n"

class MT5(unittest.TestCase):
    setUp=Fixture.setUp
    def call(self,*args):
        p=subprocess.run([sys.executable,"-I","-B",str(ROOT/"Core/lifelog.py"),*args,"--home",str(self.home)],capture_output=True)
        self.assertEqual(p.returncode,0,p.stderr.decode())
        return json.loads(p.stdout)

    def add(self,text=None,source="demo_a",start=START,end=END,complete=False):
        csv=self.root/"mt5.csv"
        csv.write_text(FIXTURE.read_text() if text is None else text,encoding="utf-8")
        return L.mt5_history.ingest(self.db,csv,source,start,end,"broker_statement",complete,L.now())
    def day(self,**kwargs):
        return L.trading_day(self.db,DAY,include_deals=True,**kwargs)
    def test_isolated_cli_exact_decimals_time_provenance_and_replay(self):
        args=["mt5-import","--csv",str(FIXTURE),"--source","demo_a","--start",START,"--end",END,
              "--offset-basis","broker_statement","--complete-history"]
        self.assertEqual(self.call(*args)["added"],2)
        second=self.call(*args)
        self.assertEqual((second["added"],second["deduplicated"],second["new_receipt"]),(0,2,False))
        row=self.call("mt5-day","--day",DAY,"--limit","1")["sources"][0]
        self.assertEqual(row["total_deals"],2)
        a=row["deals"][0]
        self.assertEqual((a["source_time"],a["offset_minutes"],a["price"],a["volume"]),
                         ("2025-01-14T13:00:00.120+02:00",120,"1.12345","0.01"))
        self.assertEqual(row["evidence"][0]["sha256"],second["sha256"])
        self.assertEqual(self.call("mt5-day","--day",DAY,"--offset","1")["sources"][0]["deals"][0]["deal_id"],"1002")
    def test_coverage_states_zero_and_app_observation(self):
        self.assertEqual(self.day(),{"source_mode":"offline_import","observed_app":False,"sources":[]})
        a,b=L.bounds(DAY)
        L.maclog(self.db,[dict(id="00000000-0000-0000-0000-000000000071",kind="open",app="MT5",body="",at=a+3000)])
        self.db.commit()
        self.assertTrue(self.day()["observed_app"])
        self.add(HEADER,end=MID,complete=True)
        self.assertIsNone(self.day()["sources"][0]["total_deals"])
        self.add(HEADER,start=MID,complete=True)
        self.add(HEADER,source="demo_partial",complete=False)
        x,y=self.day()["sources"]
        self.assertEqual((x["total_deals"],y["total_deals"]),(0,None))
        self.assertFalse(L.trading_day(self.db,"2025-01-13")["observed_app"])
        self.assertIsNone(L.trading_day(self.db,"2025-01-13")["sources"][0]["total_deals"])
        out=Path(self.call("daily","--day",DAY)["output"])
        self.assertIn("共 0 笔",(out/"Daily.md").read_text())
        self.assertIn("总数未知",(out/"Daily.md").read_text())
        self.assertEqual(json.loads((out/"sessions.json").read_text())["trading"]["sources"][0]["total_deals"],0)
    def test_known_deals_partial_and_snapshot_restore(self):
        self.add()
        source=self.day()["sources"][0]
        self.assertEqual(source["imported_deals"],2)
        self.assertIsNone(source["total_deals"])
        backup=L.backup(self.db,self.home)["output"]
        target=self.root/"recover"
        L.restore(Path(backup),target)
        with L.database(target) as copy:
            self.assertEqual(L.trading_day(copy,DAY,include_deals=True),self.day())
    def test_same_ticket_conflict_rolls_back_earlier_new_rows(self):
        self.add()
        text=FIXTURE.read_text().replace("1001,501","1099,501").replace("1.12456","1.12455")
        with self.assertRaisesRegex(ValueError,"内容不同"):
            self.add(text,complete=False)
        row=self.day()["sources"][0]
        self.assertEqual(row["imported_deals"],2)
        self.assertIsNone(row["total_deals"])
        self.assertEqual(len(row["evidence"]),1)
        self.assertEqual(self.add(source="demo_b")["added"],2)
    def test_missing_known_deal_and_complete_claim_cannot_conflict(self):
        self.add()
        with self.assertRaisesRegex(ValueError,"遗漏"):
            self.add(HEADER,complete=True)
        self.add(HEADER,source="empty_a",complete=True)
        with self.assertRaisesRegex(ValueError,"矛盾"):
            self.add(source="empty_a")
        self.assertEqual(self.day(source="empty_a")["sources"][0]["total_deals"],0)
    def test_strict_inputs_unknown_zones_and_outside_interval(self):
        fixture=FIXTURE.read_text()
        for data in [fixture.replace("+02:00","+02:60"),fixture.replace("+02:00","-00:00"),
                     fixture.replace("+02:00",""),fixture.replace("1.12345","NaN"),
                     fixture.replace(DAY+"T13:00","2025-01-13T13:00"), "bad,header\n"]:
            with self.subTest(data=data),self.assertRaises(ValueError):
                self.add(data)
        with self.assertRaises(ValueError):
            self.add(HEADER,end="2099-01-01T00:00:00Z")
        self.assertEqual(self.day()["sources"],[])
    def test_nonregular_origin_rejected(self):
        link=self.root/"indirect.csv"
        link.symlink_to(FIXTURE)
        with self.assertRaises(OSError):
            L.mt5_history.ingest(self.db,link,"demo_a",START,END,"verified_manual",False,L.now())
        a=subprocess.run([sys.executable,"-I","-B",str(ROOT/"Core/lifelog.py"),"mt5-import",
                          "--home",str(self.home)],capture_output=True)
        self.assertEqual(a.returncode,1)

del Fixture
