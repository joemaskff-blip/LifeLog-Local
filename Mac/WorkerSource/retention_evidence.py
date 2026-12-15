"""0.17 checkpoint: fail-closed candidate evidence, not a cleanup mechanism.

This pure evaluator consumes observations from a trusted local verifier. It
cannot make a caller's claims about sync, legal holds, or independent restore
truthful. Use only with a complete inventory at the same snapshot; do not infer
these observations from filename age, OCR success or an imported manifest.
There is intentionally no integration with the 0.13 preview or any mutator.
"""
import hashlib
import json
import math
import re
from dataclasses import dataclass

IMAGES = frozenset((".png", ".jpg", ".jpeg", ".heic", ".heif", ".webp"))
_HEX = re.compile(r"[a-f0-9]{64}\Z")


@dataclass(frozen=True)
class Asset:
    sha256: str
    extension: str
    size: int


@dataclass(frozen=True)
class Snapshot:
    """Atomic observations from the authorized live vault and import source."""
    snapshot_id: str
    live_store_id: str
    event_id: str
    raw_verified: bool
    retention_elapsed: bool
    references_complete: bool
    live_event_ids: tuple
    processing_state: str        # must positively equal "verified_clean"
    holds_state: str             # must positively equal "clear"
    sync_state: str              # must positively equal "confirmed_synced"
    sync_snapshot_id: str


@dataclass(frozen=True)
class Archive:
    daily_json: bytes
    daily_markdown: bytes
    committed_json_sha256: str   # from the trusted live journal index


@dataclass(frozen=True)
class Restore:
    receipt_json: bytes
    verified_receipt_sha256: str  # from an independent trusted restore ledger


def _hash(data):
    return hashlib.sha256(data).hexdigest()


def _json(blob, limit):
    if type(blob) is not bytes or len(blob) > limit:
        raise ValueError("invalid evidence size")
    def unique(pairs):
        obj = {}
        for key, value in pairs:
            if key in obj:
                raise ValueError("duplicate evidence key")
            obj[key] = value
        return obj
    def bad_constant(token):
        raise ValueError("invalid evidence number")
    def finite(token):
        value = float(token)
        if not math.isfinite(value):
            raise ValueError("invalid evidence number")
        return value
    value = json.loads(blob, object_pairs_hook=unique, parse_constant=bad_constant, parse_float=finite)
    if not isinstance(value, dict):
        raise ValueError("invalid evidence object")
    return value


def _source_archived(asset, proof, event_id):
    if (type(proof.daily_markdown) is not bytes or len(proof.daily_markdown) > 48 << 20
            or type(proof.daily_json) is not bytes or len(proof.daily_json) > 48 << 20
            or _hash(proof.daily_json) != proof.committed_json_sha256):
        return False
    doc = _json(proof.daily_json, 48 << 20)
    if (doc["schema"] != "lifelog.daily.v1"
            or _hash(proof.daily_markdown) != doc["markdown_sha256"]):
        return False
    block = doc["media_evidence"]
    if block["schema"] != "lifelog.media-evidence.v1":
        return False
    # Detect an additional eligible or ineligible alias within the daily archive
    # even if the external live reference inventory missed it.
    named = [(i, row) for i, row in enumerate(doc["events"])
             if row["id"] == event_id or (row.get("digest"), row.get("ext")) == (asset.sha256, asset.extension)]
    if len(named) != 1:
        return False
    i, event = named[0]
    kind = "image" if asset.extension in IMAGES else "voice"
    if (event["id"], event["kind"], event.get("digest"), event.get("ext")) != (
            event_id, kind, asset.sha256, asset.extension) or event.get("flags") != "":
        return False
    record = block["records"][event_id]
    if record["record"] != f"/events/{i}" or record["original"] != {
            "event_id": event_id, "sha256": asset.sha256, "extension": asset.extension}:
        return False
    field = "recognized" if kind == "image" else "transcript"
    key = kind + ":" + asset.sha256
    extraction = record["extraction"]
    media = doc["media"][key]
    if (event["media_ref"] != key or extraction["native_payload"] != f"/media/{key}"
            or extraction["status"] != "done" or media["status"] != "done"):
        return False
    pointer = extraction["complete_text"]
    if pointer == f"/events/{i}/{field}":
        text = event[field]
    elif pointer == f"/media/{key}/text":
        text = media["text"]
    else:
        return False
    return isinstance(text, str) and bool(text.strip())


def _restored(asset, snapshot, archive, proof):
    receipt = _json(proof.receipt_json, 4096)
    if _hash(proof.receipt_json) != proof.verified_receipt_sha256:
        return False
    different = (receipt["backup_id"], receipt["restored_store_id"], receipt["live_store_id"])
    return (receipt["schema"] == "lifelog.independent-restore.v1"
            and receipt["success"] is True and receipt["original_bytes_verified"] is True
            and all(type(v) is str and v for v in different) and len(set(different)) == 3
            and receipt["live_store_id"] == snapshot.live_store_id
            and receipt["source_snapshot_id"] == snapshot.snapshot_id
            and receipt["original_sha256"] == asset.sha256 and receipt["extension"] == asset.extension
            and type(receipt["size"]) is int and receipt["size"] == asset.size
            and receipt["archive_json_sha256"] == archive.committed_json_sha256)


def evaluate(asset, snapshot=None, archive=None, restore=None):
    identity = (isinstance(asset, Asset) and type(asset.sha256) is str and _HEX.fullmatch(asset.sha256)
                and type(asset.extension) is str and asset.extension in IMAGES | {".m4a"}
                and type(asset.size) is int and asset.size > 0)
    reasons = []
    if not identity:
        reasons.append("invalid_identity")
    has_snapshot = isinstance(snapshot, Snapshot)
    if (not has_snapshot or not all(type(v) is str and v for v in
                                   (snapshot.snapshot_id, snapshot.event_id, snapshot.live_store_id))
            or snapshot.raw_verified is not True):
        reasons.append("raw_or_snapshot_unverified")
    if not has_snapshot or snapshot.retention_elapsed is not True:
        reasons.append("retention_not_confirmed")
    if not has_snapshot or snapshot.references_complete is not True or snapshot.live_event_ids != (snapshot.event_id,):
        reasons.append("live_references_unresolved")
    if not has_snapshot or snapshot.processing_state != "verified_clean":
        reasons.append("processing_not_verified_clean")
    if not has_snapshot or snapshot.holds_state != "clear":
        reasons.append("holds_not_clear")
    if (not has_snapshot or snapshot.sync_state != "confirmed_synced"
            or snapshot.sync_snapshot_id != snapshot.snapshot_id):
        reasons.append("sync_unverified")
    try:
        archived = bool(identity and has_snapshot and isinstance(archive, Archive)
                        and _source_archived(asset, archive, snapshot.event_id))
    except (ValueError, TypeError, AttributeError, KeyError, IndexError, RecursionError):
        archived = False
    if not archived:
        reasons.append("archive_unverified")
    try:
        restored = bool(archived and isinstance(restore, Restore) and _restored(asset, snapshot, archive, restore))
    except (ValueError, TypeError, AttributeError, KeyError, RecursionError):
        restored = False
    if not restored:
        reasons.append("independent_restore_unverified")
    return {"state": "preview_only" if reasons else "verified_candidate",
            "estimated_bytes": asset.size if identity else 0,
            "verified_candidate_bytes": 0 if reasons else asset.size,
            "deleteAllowed": False, "reasons": reasons}
