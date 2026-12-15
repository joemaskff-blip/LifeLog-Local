"""Test the synthetic local gateway without network, credentials or real vault."""
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

root=Path(__file__).parent
spec=importlib.util.spec_from_file_location("external_read",root.parent/"Tools"/"external_read.py")
gateway=importlib.util.module_from_spec(spec);spec.loader.exec_module(gateway)
DAY="2026-01-02"
TOKEN="synthetic-only-token-for-unit-tests-example"


class SyntheticGateway(unittest.TestCase):
    def setUp(self):
        work=tempfile.TemporaryDirectory();self.addCleanup(work.cleanup)
        p=Path(work.name)
        self.policy=p/"policy.json";self.projection=p/"projection.json";self.audit=p/"audit.ndjson"
        self.entries=[self.entry(i) for i in range(1,9)]
        self.entries[1]["excerpt"]="联系 nobody@example.invalid"
        self.entries[2]["hidden"]=True
        self.entries[3]["kind"]="voice";self.entries[4]["privacy"]="unknown"
        self.entries[5]["day"]="2026-01-03"
        self.entries[6]["excerpt"]="[not a link](placeholder)"
        self.entries[7]["excerpt"]="本地 file:///private/personal-not-data"
        self.write_projection()
        self.grant=dict(schema="lifelog.synthetic-policy.v1",enabled=True,
                        token_sha256=gateway.digest(TOKEN.encode()),expires_ms=2_000,
                        kinds=["note"],through=DAY,excerpts=True,
                        projection_sha256=gateway.digest(self.projection.read_bytes()))
        self.grant["from"]=DAY
        self.write_policy()
        self.gate=gateway.ReadGate(self.policy,self.projection,self.audit,TOKEN,lambda:1)

    def entry(self,i):
        return dict(id="00000000-0000-4000-8000-"+str(i).zfill(12),kind="note",day=DAY,
                    approved=True,hidden=False,privacy="clear",excerpt_approved=True,
                    excerpt="合成笔记",path="/private/raw-file",raw="not permitted",token=TOKEN)

    def write_projection(self,**kw):
        self.projection.write_text(json.dumps(dict(schema="lifelog.synthetic-projection.v1",
                                     synthetic=True,records=self.entries)|kw))
        self.projection.chmod(0o600)

    def write_policy(self,**kw):
        self.policy.write_text(json.dumps(self.grant|kw))
        self.policy.chmod(0o600)

    def test_scope_redaction_and_formats(self):
        before=[x.read_bytes() for x in (self.policy,self.projection)]
        data=self.gate.query({"day":DAY})
        self.assertEqual([r["ref"] for r in data["records"]],
                         [e["id"] for e in (self.entries[0],self.entries[1],self.entries[6],self.entries[7])])
        self.assertEqual(data["records"][0]["excerpt"],"合成笔记")
        self.assertNotIn("excerpt",data["records"][1])
        serialized=json.dumps(data)
        for banned in ("example.invalid","private","personal-not-data","not permitted",TOKEN):
            self.assertNotIn(banned,serialized)
        md=self.gate.query({"day":DAY,"format":"markdown"})["markdown"]
        self.assertIn(r"\[not a link\]\(",md)
        self.assertNotIn("[not a link](",md)
        self.assertEqual(before,[x.read_bytes() for x in (self.policy,self.projection)])

    def test_unsupported_requests_and_revocation_fail_closed(self):
        for args in ({"day":"2026-01-03"},{"day":DAY,"kinds":["voice"]},
                     {"day":DAY,"path":"/hidden"},{"day":DAY,"format":"raw"}):
            with self.assertRaises(gateway.GateDenied):
                self.gate.query(args)
        self.gate.query({"day":DAY})
        self.write_policy(enabled=False)
        with self.assertRaises(gateway.GateDenied):
            self.gate.query({"day":DAY})
        for line in self.audit.read_text().splitlines():
            self.assertEqual(set(json.loads(line)),{"at","operation","result","count"})
            self.assertNotIn(TOKEN,line)

    def test_mid_request_revocation_prevents_return(self):
        normal=gateway.projection_rows
        def revoked(*args):
            result=normal(*args)
            self.write_policy(enabled=False)
            return result
        with patch.object(gateway,"projection_rows",side_effect=revoked):
            with self.assertRaises(gateway.GateDenied):
                self.gate.query({"day":DAY})
        self.assertEqual(json.loads(self.audit.read_text())["result"],"denied")

    def test_expired_wrong_token_and_changed_projection_are_denied(self):
        other=gateway.ReadGate(self.policy,self.projection,self.audit,"wrong"*12,lambda:1)
        with self.assertRaises(gateway.GateDenied):
            other.query({"day":DAY})
        self.write_policy(expires_ms=1_000)
        with self.assertRaises(gateway.GateDenied):
            self.gate.query({"day":DAY})
        self.write_policy()
        self.write_projection(synthetic=False)
        with self.assertRaises(gateway.GateDenied):
            self.gate.query({"day":DAY})

    def test_nonprivate_input_and_invalid_audit_are_not_usable(self):
        self.policy.chmod(0o644)
        with self.assertRaises(gateway.GateDenied):
            self.gate.query({"day":DAY})
        self.policy.chmod(0o600)
        self.audit.unlink()
        decoy=self.audit.with_name("decoy.txt");decoy.write_bytes(b"unchanged")
        self.audit.symlink_to(decoy)
        with self.assertRaises(OSError):
            self.gate.query({"day":DAY})
        self.assertEqual(decoy.read_bytes(),b"unchanged")

    def test_mcp_stdio_handshake_and_no_write_tool(self):
        def rpc(method,params=None,uid=1):
            msg=dict(jsonrpc="2.0",method=method,params=params or {})
            if uid is not None:msg["id"]=uid
            return json.dumps(msg)
        self.write_policy(expires_ms=4_000_000_000_000)
        p=subprocess.run([sys.executable,"-IB",gateway.__file__,"--synthetic-stdio",
                          str(self.policy),str(self.projection),str(self.audit)],
                         env={**os.environ,"LIFELOG_FIXTURE_TOKEN":TOKEN},
                         input="\n".join([rpc("initialize",{"protocolVersion":gateway.PROTOCOL}),
                                     rpc("notifications/initialized",uid=None),
                                     rpc("tools/list",uid=2),
                                     rpc("tools/call",{"name":"query_day","arguments":{"day":DAY}},3),
                                     rpc("tools/call",{"name":"delete"},4)])+"\n",
                         text=True,capture_output=True,check=True,timeout=5)
        one,two,three,four=map(json.loads,p.stdout.splitlines())
        self.assertEqual(one["result"]["protocolVersion"],gateway.PROTOCOL)
        self.assertEqual([x["name"] for x in two["result"]["tools"]],["query_day"])
        self.assertEqual(len(three["result"]["structuredContent"]["records"]),4)
        self.assertEqual(four["error"]["code"],-32602)
        self.assertNotIn(TOKEN,p.stdout)


if __name__=="__main__":
    unittest.main()
