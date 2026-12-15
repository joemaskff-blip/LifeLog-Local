"""No real vault, restore, sync state, or raw data. Pure 0.17 gate tests."""
import hashlib
import json
import unittest
from dataclasses import replace
from unittest.mock import patch

from WorkerSource.retention_evidence import Archive, Asset, Restore, Snapshot, evaluate


def raw(data):
    return json.dumps(data, ensure_ascii=False, sort_keys=True).encode()


def checksum(data):
    return hashlib.sha256(data).hexdigest()


class RetentionEvidenceTest(unittest.TestCase):
    def setUp(self):
        synthetic_bytes = b"synthetic image bytes"
        self.obj = Asset(checksum(synthetic_bytes), ".png", len(synthetic_bytes))
        self.event = "event-fixture-only"
        self.key = "image:" + self.obj.sha256
        self.md = b"# synthetic archive"
        self.state = Snapshot("snapshot-1", "live-store", self.event, True, True, True,
                              (self.event,), "verified_clean", "clear", "confirmed_synced", "snapshot-1")
        self.doc = {
            "schema": "lifelog.daily.v1", "markdown_sha256": checksum(self.md),
            "events": [{"id": self.event, "kind": "image", "ext": ".png",
                        "digest": self.obj.sha256, "flags": "", "media_ref": self.key}],
            "media": {self.key: {"status": "done", "text": "这只是一条合成测试"}},
            "media_evidence": {"schema": "lifelog.media-evidence.v1", "records": {
                self.event: {"record": "/events/0",
                             "original": {"event_id": self.event, "sha256": self.obj.sha256, "extension": ".png"},
                             "extraction": {"native_payload": f"/media/{self.key}", "status": "done",
                                            "complete_text": f"/media/{self.key}/text"}}}},
        }
        self.archive = self.make_archive()
        self.receipt = {"schema": "lifelog.independent-restore.v1",
                        "success": True, "original_bytes_verified": True, "backup_id": "backup-approved",
                        "restored_store_id": "restored-isolated", "live_store_id": self.state.live_store_id,
                        "source_snapshot_id": self.state.snapshot_id,
                        "original_sha256": self.obj.sha256, "extension": self.obj.extension,
                        "size": self.obj.size, "archive_json_sha256": self.archive.committed_json_sha256}

    def make_archive(self):
        rep = raw(self.doc)
        return Archive(rep, self.md, checksum(rep))

    def signed_receipt(self, **changes):
        rep = raw(dict(self.receipt, **changes))
        return Restore(rep, checksum(rep))

    def assert_preview(self, data, reason):
        self.assertEqual(data["state"], "preview_only")
        self.assertIn(reason, data["reasons"])
        self.assertEqual(data["verified_candidate_bytes"], 0)
        self.assertIs(data["deleteAllowed"], False)

    def test_verified_candidate_is_not_permission(self):
        candidate = evaluate(self.obj, self.state, self.archive, self.signed_receipt())
        self.assertEqual(candidate, {"state": "verified_candidate", "estimated_bytes": self.obj.size,
                                     "verified_candidate_bytes": self.obj.size, "deleteAllowed": False, "reasons": []})
        with patch("builtins.open", side_effect=AssertionError("pure gate opened a path")):
            self.assertEqual(evaluate(self.obj, self.state, self.archive, self.signed_receipt()), candidate)
        unavailable = evaluate(self.obj)
        self.assert_preview(unavailable, "archive_unverified")
        self.assertEqual(unavailable["estimated_bytes"], self.obj.size)

    def test_ref_sync_holds_and_every_boolean_requires_affirmative_evidence(self):
        vectors = [
            ("live_references_unresolved", {"references_complete": False}),
            ("live_references_unresolved", {"live_event_ids": (self.event, "alias")}),
            ("live_references_unresolved", {"live_event_ids": ()}),
            ("processing_not_verified_clean", {"processing_state": "pending_errors"}),
            ("holds_not_clear", {"holds_state": "unknown"}),
            ("holds_not_clear", {"holds_state": "legal_hold"}),
            ("holds_not_clear", {"holds_state": "important_retention_hold"}),
            ("sync_unverified", {"sync_state": "local_only"}),
            ("sync_unverified", {"sync_snapshot_id": "stale"}),
            ("retention_not_confirmed", {"retention_elapsed": False}),
            ("raw_or_snapshot_unverified", {"raw_verified": 1}),
            ("raw_or_snapshot_unverified", {"snapshot_id": ""}),
        ]
        for reason, bits in vectors:
            with self.subTest(bits=bits):
                score = evaluate(self.obj, replace(self.state, **bits), self.archive, self.signed_receipt())
                self.assert_preview(score, reason)

    def test_torn_daily_uncommitted_manifest_and_duplicate_keys(self):
        corrupted = [
            replace(self.archive, daily_markdown=b"# wrong version"),
            replace(self.archive, daily_json=self.archive.daily_json + b"\n"),
            replace(self.archive, daily_json=b"[]", committed_json_sha256=checksum(b"[]")),
            replace(self.archive, daily_json=b'{"schema":"overridden","schema":"lifelog.daily.v1"}',
                    committed_json_sha256=checksum(b'{"schema":"overridden","schema":"lifelog.daily.v1"}')),
        ]
        for token in (b"NaN", b"Infinity", b"-Infinity", b"1e999"):
            body = self.archive.daily_json[:-1] + b', "numeric": ' + token + b'}'
            corrupted.append(replace(self.archive, daily_json=body, committed_json_sha256=checksum(body)))
        for proof in corrupted:
            with self.subTest(proof=proof):
                self.assert_preview(evaluate(self.obj, self.state, proof, self.signed_receipt()), "archive_unverified")

    def test_ref_and_extracted_original_never_inferred(self):
        record = self.doc["media_evidence"]["records"][self.event]
        record["original"]["sha256"] = "f" * 64
        self.assert_preview(evaluate(self.obj, self.state, self.make_archive(), self.signed_receipt()), "archive_unverified")
        record["original"]["sha256"] = self.obj.sha256
        record["extraction"]["complete_text"] = "/events/0/arbitrary-summary"
        self.doc["events"][0]["arbitrary-summary"] = "summary is not full extraction"
        self.assert_preview(evaluate(self.obj, self.state, self.make_archive(), self.signed_receipt()), "archive_unverified")
        record["extraction"]["complete_text"] = f"/media/{self.key}/text"
        self.doc["media"][self.key]["text"] = ""
        self.assert_preview(evaluate(self.obj, self.state, self.make_archive(), self.signed_receipt()), "archive_unverified")
        self.doc["media"][self.key]["text"] = "原始识别全文"
        self.doc["events"].append(dict(self.doc["events"][0], id="another-alias"))
        self.assert_preview(evaluate(self.obj, self.state, self.make_archive(), self.signed_receipt()), "archive_unverified")

    def test_restore_requires_independent_approved_receipt_exact_asset_and_snapshot(self):
        vectors = [
            {"restored_store_id": "live-store"}, {"backup_id": "restored-isolated"},
            {"source_snapshot_id": "stale"}, {"archive_json_sha256": "wrong"},
            {"size": self.obj.size + 1}, {"extension": ".jpg"}, {"original_sha256": "f" * 64},
            {"success": False}, {"original_bytes_verified": False}, {"original_bytes_verified": "true"},
        ]
        for changes in vectors:
            with self.subTest(changes=changes):
                self.assert_preview(evaluate(self.obj, self.state, self.archive, self.signed_receipt(**changes)),
                                    "independent_restore_unverified")
        other = self.signed_receipt(original_sha256="f"*64)
        self.assert_preview(evaluate(self.obj, self.state, self.archive,
                                     replace(other, receipt_json=self.signed_receipt().receipt_json)),
                            "independent_restore_unverified")

    def test_invalid_identity_has_no_estimate(self):
        for bad in (replace(self.obj, size=True), replace(self.obj, size=-1),
                    replace(self.obj, extension=".png/../../other"), replace(self.obj, sha256="bad")):
            value = evaluate(bad, self.state, self.archive, self.signed_receipt())
            self.assert_preview(value, "invalid_identity")
            self.assertEqual(value["estimated_bytes"], 0)


if __name__ == "__main__":
    unittest.main()
