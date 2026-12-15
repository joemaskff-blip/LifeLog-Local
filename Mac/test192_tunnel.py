"""Mock tunnel/Mac bridge tests without OpenAI, account or true vault access."""
import importlib.util
import json
from pathlib import Path
import shlex
import subprocess
import sys
import unittest

tools=Path(__file__).resolve().parents[1]/"Tools"
sys.path.insert(0,str(tools))
spec=importlib.util.spec_from_file_location("cp13_tunnel_bridge",tools/"cp13_tunnel_bridge.py")
tb=importlib.util.module_from_spec(spec);spec.loader.exec_module(tb)
TOKEN="S"*43
DAY="2026-01-02"


def successful(**kw):
    result=dict(schema="lifelog.local-read.v1",day=DAY,records=[dict(kind="note",count=2)],total=2)
    result.update(kw)
    return subprocess.CompletedProcess([],0,json.dumps(result).encode())


class TunnelBridge(unittest.TestCase):
    def call(self, run, *, enabled=True):
        return tb.LocalGate("/tmp/fixture scope","/tmp/fixture vault",TOKEN,
                            enabled=enabled,synthetic=True,run=run)

    def test_plan_only_uses_official_outbound_client_and_no_secrets(self):
        option=tb.plan("tunnel_0123456789abcdef0123456789abcdef",
                       "lifelog-local","/tmp/folder with space","/tmp/fixture",synthetic=True)
        self.assertEqual(option["initialize"][:4],
                         ["tunnel-client","init","--sample","sample_mcp_stdio_local"])
        command=shlex.split(option["initialize"][-1])
        self.assertIn("/tmp/folder with space",command)
        self.assertFalse(option["uses_public_listener"])
        self.assertNotIn(TOKEN,str(option))
        with self.assertRaises(ValueError):
            tb.plan("tunnel_invalid;cmd","lifelog","/tmp/a","/tmp/b")
        with self.assertRaises(ValueError):
            tb.plan("tunnel_0123456789abcdef","lifelog","/tmp/../a","/tmp/b")

    def test_counts_only_and_token_never_in_command(self):
        def run(argv,**options):
            self.assertNotIn(TOKEN,str(argv))
            self.assertNotIn(TOKEN,str(options["env"]))
            self.assertFalse(options["shell"])
            self.assertEqual(json.loads(options["input"]),dict(token=TOKEN,day=DAY,kinds=["note"]))
            self.assertEqual(argv[-1],"--synthetic")
            return successful(records=[dict(kind="note",count=2,body="must not leak",
                                            path="/private/labels")],trace=TOKEN)
        out=self.call(run).query(dict(day=DAY,kinds=["note"]))
        self.assertEqual(out,dict(schema="lifelog.tunnel-counts.v1",status="available",day=DAY,
                                  counts=[dict(kind="note",count=2)],total=2))

    def test_offline_locked_and_unauthorized_are_not_empty_diaries(self):
        def timeout(*_a,**_kw):raise subprocess.TimeoutExpired("fake",8)
        self.assertEqual(self.call(timeout).query(dict(day=DAY,kinds=["note"])),
                         dict(status="local_service_unavailable"))
        def blocked(*_a,**_kw):
            return subprocess.CompletedProcess([],1,b'{"error":"local_read_denied","details":"private"}')
        self.assertEqual(self.call(blocked).query(dict(day=DAY,kinds=["note"])),
                         dict(status="locked_or_not_authorized"))

    def test_mcp_discovery_read_only_and_no_unrequested_queries(self):
        def run(*_a,**_kw):return successful()
        b=tb.TunnelServer(self.call(run))
        def rpc(method,params=None,uid=1):
            r=dict(jsonrpc="2.0",method=method,params=params or {})
            if uid is not None:r["id"]=uid
            return b.handle(r)
        rpc("initialize",{"protocolVersion":"2025-11-25"})
        rpc("notifications/initialized",uid=None)
        tool=rpc("tools/list")["result"]["tools"][0]
        self.assertTrue(tool["annotations"]["readOnlyHint"])
        result=rpc("tools/call",dict(name="query_day",arguments=dict(day=DAY,kinds=["note"])))
        self.assertEqual(result["result"]["structuredContent"]["total"],2)
        denied=rpc("tools/call",dict(name="query_day",arguments=dict(day=DAY,kinds=["note"],path="/private")))
        self.assertTrue(denied["result"]["isError"])
        self.assertEqual(rpc("tools/call",dict(name="delete"))["error"]["code"],-32602)

    def test_actual_cp12_subprocess_with_synthetic_archive(self):
        from test200_local_read import LocalReadTest, PATH, TOKEN as key, DAY as target
        lab=LocalReadTest()
        lab.setUp()
        self.addCleanup(lab.doCleanups)
        lab.fixture()
        opts=["--control",str(lab.control),"--vault-root",str(lab.vault),"--synthetic"]
        cli=[sys.executable,"-IB",str(PATH)]
        granted=subprocess.run(cli+["grant",*opts,"--from-day",target,"--through-day",target,
                                   "--kind","note"],input=key+"\n",text=True,capture_output=True,timeout=5)
        self.assertEqual(granted.returncode,0,granted.stdout)
        worker=tb.LocalGate(str(lab.control),str(lab.vault),key,enabled=True,synthetic=True)
        out=worker.query(dict(day=target,kinds=["note"]))
        self.assertEqual(out["counts"],[dict(kind="note",count=1)])
        self.assertNotIn("SYNTHETIC-SECRETS",str(out))
        revoked=subprocess.run(cli+["revoke",*opts],capture_output=True,text=True,timeout=5)
        self.assertEqual(revoked.returncode,0,revoked.stdout)
        self.assertEqual(worker.query(dict(day=target,kinds=["note"])),
                         dict(status="locked_or_not_authorized"))

    def test_partial_response_cannot_look_like_a_zero_count(self):
        with self.assertRaises(tb.GateDenied):
            self.call(lambda *_a,**_kw:successful()).query(dict(day=DAY,kinds=["note","image"]))

    def test_default_off_and_policy_violation_fail_closed(self):
        def forbidden(*_a,**_kw):self.fail("must not start local worker")
        with self.assertRaises(tb.GateDenied):
            self.call(forbidden,enabled=False).query(dict(day=DAY,kinds=["note"]))
        with self.assertRaises(tb.GateDenied):
            self.call(lambda *_a,**_kw:successful(records=[dict(kind="voice",count=2)]))                .query(dict(day=DAY,kinds=["note"]))


if __name__=="__main__":
    unittest.main()
