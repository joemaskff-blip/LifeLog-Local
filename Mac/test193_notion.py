"""Notion block protocol tests using a deterministic fake connection."""
import importlib.util
import json
from pathlib import Path
import sqlite3
import unittest
import uuid

spec=importlib.util.spec_from_file_location("notion_projection_sync",
          Path(__file__).resolve().parents[1]/"Tools"/"notion_projection_sync.py")
ns=importlib.util.module_from_spec(spec)
spec.loader.exec_module(ns)

PARENT="00000000-0000-4000-8000-000000001234"
SCOPE="00000000-0000-4000-8000-000000001235"
REF="00000000-0000-4000-8000-000000001236"
DAY="2026-01-02"


class FakeNotion:
    def __init__(self):
        self.rows=[]
        self.log=[]
        self.lose_response=False
        self.before_append=None

    def __call__(self,method,path,*,params,body,headers):
        self.log.append((method,path,params))
        assert path==f"/v1/blocks/{PARENT}/children"
        assert headers["Notion-Version"]=="2026-03-11"
        if method=="GET":
            offset=int(params.get("start_cursor","0"))
            more=len(self.rows)>offset+1
            return dict(results=self.rows[offset:offset+1],has_more=more,
                        next_cursor=str(offset+1) if more else None)
        assert method=="PATCH"
        assert len(body["children"])==1
        block=dict(body["children"][0],id=str(uuid.uuid4()),has_children=False,in_trash=False)
        self.rows.append(block)
        if self.before_append:self.before_append()
        if self.lose_response:raise TimeoutError("synthetic transport failure after append")
        return {"results":[block]}


class NotionProjection(unittest.TestCase):
    def setUp(self):
        self.grant=dict(enabled=True,revoked=False,expires_ms=2000,transport="notion-blocks",
                        dedicated_private_parent=True,approvals=[],
                        kinds=["daily_index","selected_knowledge"],start=DAY,end=DAY,
                        parent=PARENT,scope_id=SCOPE)
        self.db=sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        self.api=FakeNotion()
        self.sync=ns.AppendOnly(self.db,self.api,lambda:self.grant,lambda:1)

    def packet(self,text="合成索引内容",kind="daily_index",day=DAY,*,approve=True):
        sha=ns.hash_text(text)
        item=dict(kind=kind,day=day,selection_id=REF,sha256=sha)
        if approve and item not in self.grant["approvals"]:self.grant["approvals"].append(item)
        return dict(kind=kind,day=day,selection_id=REF,text=text,approved_sha256=sha)

    def test_https_transport_fixed_origin_and_requests_no_redirect(self):
        seen=[]
        class Response:
            status=200
            def __enter__(self): return self
            def __exit__(self,*args): pass
            def read(self,maximum): return b'{"results":[],"has_more":false}'
            def geturl(self):return seen[-1].full_url
        class Opener:
            def open(self,request,timeout):
                seen.append(request)
                self.timeout=timeout
                return Response()
        opener=Opener()
        transport=ns.HTTPSNotionBlocks(lambda:"fixture-token-only-abcdefghijkl",enabled=True,opener=opener)
        path=f"/v1/blocks/{PARENT}/children"
        transport("GET",path,params={"start_cursor":"opaque/&q"},body=None,
                  headers={"Notion-Version":ns.VERSION})
        req=seen[0]
        self.assertEqual(req.full_url,"https://api.notion.com"+path+"?start_cursor=opaque%2F%26q")
        self.assertEqual(req.get_method(),"GET")
        self.assertIn(("Notion-version",ns.VERSION),req.header_items())
        self.assertEqual(opener.timeout,10)
        with self.assertRaises(ns.SyncError):
            transport("GET","https://example.invalid",params={},body=None,headers={"Notion-Version":ns.VERSION})
        with self.assertRaises(ns.SyncError):
            transport("DELETE",path,params={},body=None,headers={"Notion-Version":ns.VERSION})
        turned_off=ns.HTTPSNotionBlocks(lambda:"fixture-token-only-abcdefghijkl",opener=opener)
        with self.assertRaises(ns.SyncError):
            turned_off("GET",path,params={},body=None,headers={"Notion-Version":ns.VERSION})
        self.assertEqual(len(seen),1)

    def test_append_is_idempotent_and_never_overwrites_user_block(self):
        hand={"type":"paragraph","id":str(uuid.uuid4()),"paragraph":{"rich_text":[{"plain_text":"手写内容"}]}}
        self.api.rows.append(hand)
        before=json.dumps(hand,sort_keys=True)
        result=self.sync.delivery(self.packet())
        self.assertEqual(result["state"],"delivered")
        self.assertEqual(self.sync.delivery(self.packet())["state"],"already_delivered")
        self.assertEqual([r[0] for r in self.api.log].count("PATCH"),1)
        self.assertEqual(json.dumps(hand,sort_keys=True),before)
        self.assertNotIn("合成索引内容","".join(self.db.iterdump()))

    def test_lost_response_reconciles_across_pages_without_duplicate(self):
        self.api.rows.append({"type":"paragraph","id":str(uuid.uuid4()),"paragraph":{"rich_text":[]}})
        self.api.lose_response=True
        self.assertEqual(self.sync.delivery(self.packet())["state"],"needs_reconciliation")
        result=self.sync.delivery(self.packet())
        self.assertEqual(result["state"],"reconciled")
        self.assertEqual(len(self.api.rows),2)
        self.assertEqual([r[0] for r in self.api.log].count("PATCH"),1)
        self.assertTrue(any(r[2].get("start_cursor")=="1" for r in self.api.log))

    def test_uncertain_missing_or_edited_delivery_is_never_reposted(self):
        self.api.lose_response=True
        self.sync.delivery(self.packet())
        row=self.api.rows.pop()
        self.assertEqual(self.sync.delivery(self.packet())["state"],"needs_reconciliation")
        self.api.rows.append(row)
        row["paragraph"]["rich_text"][1]["text"]["content"]="用户手写改动"
        self.assertEqual(self.sync.delivery(self.packet())["state"],"manual_review")
        self.assertEqual([r[0] for r in self.api.log].count("PATCH"),1)

    def test_denied_scope_and_revocation_make_no_network_calls(self):
        for item in (self.packet("example@example.invalid"),self.packet(day="2026-01-03"),
                     dict(self.packet(),approved_sha256="x")):
            with self.assertRaises(ns.SyncError):
                self.sync.delivery(item)
        self.assertEqual(self.api.log,[])
        self.sync.delivery(self.packet())
        changes=len(self.api.log)
        self.assertTrue(self.sync.revoke_local(SCOPE)[0]["needs_review"])
        with self.assertRaises(ns.SyncError):
            self.sync.delivery(self.packet("新的合成内容",kind="selected_knowledge"))
        self.assertEqual(changes,len(self.api.log))
        self.assertEqual(len(self.api.rows),1)

    def test_caller_cannot_self_attest_an_unapproved_projection(self):
        self.packet()
        forged=self.packet("另一段能计算出正确哈希的文字",approve=False)
        with self.assertRaises(ns.SyncError):
            self.sync.delivery(forged)
        self.assertEqual(self.api.log,[])
        self.grant["dedicated_private_parent"]=False
        with self.assertRaises(ns.SyncError):
            self.sync.delivery(self.packet())
        self.assertEqual(self.api.log,[])

    def test_loader_revocation_during_response_does_not_commit_sent(self):
        self.api.before_append=lambda:self.grant.update(dict(revoked=True))
        self.assertEqual(self.sync.delivery(self.packet())["state"],"manual_review_after_revocation")
        self.assertEqual(self.db.execute("select state from notion_exports").fetchone()[0],"sending")

    def test_revocation_while_response_in_flight_never_claims_delivery(self):
        self.api.before_append=lambda:self.sync.revoke_local(SCOPE)
        self.assertEqual(self.sync.delivery(self.packet())["state"],"manual_review_after_revocation")
        self.assertTrue(self.sync.revoke_local(SCOPE)[0]["needs_review"])
        self.assertNotIn("DELETE",[r[0] for r in self.api.log])


if __name__=="__main__":
    unittest.main()
