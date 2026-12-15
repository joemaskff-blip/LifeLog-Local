"""Durable, metadata-only Notion queue tests. Transport is always fake."""
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch
import test193_notion as n


class MetadataQueue(unittest.TestCase):
    def setUp(self):
        work=tempfile.TemporaryDirectory();self.addCleanup(work.cleanup)
        self.path=Path(work.name)/'notion-queue.sqlite3'
        self.grant=dict(enabled=True,revoked=False,expires_ms=2000,transport='notion-blocks',
                        dedicated_private_parent=True,approvals=[],kinds=['daily_index'],
                        start=n.DAY,end=n.DAY,parent=n.PARENT,scope_id=n.SCOPE)
        self.api=n.FakeNotion()
        self.packet=self.approve('合成队列摘录')
        self.c=None
        self.reopen()
        self.addCleanup(lambda:self.c.close())

    def reopen(self):
        if self.c is not None:self.c.close()
        self.c=sqlite3.connect(self.path)
        self.sync=n.ns.AppendOnly(self.c,self.api,lambda:self.grant,lambda:1)

    def approve(self,text):
        sha=n.ns.hash_text(text)
        fields=dict(kind='daily_index',day=n.DAY,selection_id=n.REF)
        self.grant['approvals'].append(dict(fields,sha256=sha))
        return dict(fields,text=text,approved_sha256=sha)

    def state(self):
        return self.sync.queue_status(n.SCOPE)['items'][0]['state']

    def test_queue_reopen_uncertain_delivery_and_no_duplicate_write(self):
        item=self.sync.enqueue(self.packet)
        ref=item['export_id']
        self.assertEqual(self.sync.enqueue(self.packet),item)
        self.assertEqual(self.api.log,[])
        self.reopen()
        self.assertEqual(self.state(),'queued')
        another=self.approve('独立批准但不同的内容')
        with self.assertRaises(n.ns.SyncError):self.sync.dispatch_queued(ref,another)
        self.assertEqual(self.api.log,[])
        self.api.lose_response=True
        self.assertEqual(self.sync.dispatch_queued(ref,self.packet)['state'],'needs_reconciliation')
        self.reopen()
        self.assertEqual(self.state(),'needs_reconciliation')
        self.assertEqual(self.sync.dispatch_queued(ref,self.packet)['state'],'reconciled')
        self.assertEqual(self.state(),'delivered')
        self.assertEqual(self.sync.dispatch_queued(ref,self.packet)['state'],'already_delivered')
        self.assertEqual([x[0] for x in self.api.log].count('PATCH'),1)
        self.assertNotIn(self.packet['text'],json.dumps(self.sync.queue_status(n.SCOPE),ensure_ascii=False))
        self.assertNotIn(self.packet['text'],'\n'.join(self.c.iterdump()))

    def test_parent_rebind_between_claim_and_dispatch_is_denied(self):
        item=self.sync.enqueue(self.packet)
        real=self.sync.delivery
        def change(*args,**kwargs):
            self.grant['parent']='00000000-0000-4000-8000-000000001333'
            return real(*args,**kwargs)
        with patch.object(self.sync,'delivery',side_effect=change):
            with self.assertRaises(n.ns.SyncError):self.sync.dispatch_queued(item['export_id'],self.packet)
        self.assertEqual(self.api.log,[])

    def test_revocation_persists_without_remote_edit_or_content_copy(self):
        item=self.sync.enqueue(self.packet)
        self.sync.revoke_local(n.SCOPE)
        self.reopen()
        self.assertEqual(self.state(),'revoked')
        with self.assertRaises(n.ns.SyncError):self.sync.dispatch_queued(item['export_id'],self.packet)
        self.assertEqual(self.api.log,[])


if __name__=='__main__':unittest.main(verbosity=2)
