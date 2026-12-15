#!/usr/bin/env python3
"""Read-only proof for an isolated, explicitly synthetic LifeLog recovery exercise."""
import argparse
import contextlib
import datetime as dt
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import stat
import sys

MARKER = "LIFELOG-SYNTHETIC-RESTORE-ONLY"
DB = "LifeLog.sqlite3"
MAX_FILE = 64 << 20
HEX = re.compile(r"[0-9a-f]{64}\Z")
EXT = re.compile(r"\.[a-z0-9]{1,6}\Z")


def need(condition, message):
    if not condition:
        raise ValueError(message)


def stamp(s):
    return s.st_dev, s.st_ino, s.st_mode, s.st_size, s.st_ctime_ns, s.st_mtime_ns


def read(path, cap=MAX_FILE, keep=False):
    # No real vault discovery and no following directory or file symlinks.
    need(path.resolve(strict=True) == path, "synthetic fixture contains a path alias")
    sha = hashlib.sha256()
    buf = bytearray() if keep else None
    size = 0
    initial = path.lstat()
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as f:
        live = os.fstat(f.fileno())
        need(stat.S_ISREG(live.st_mode) and live.st_nlink == 1 and live.st_uid == os.getuid()
             and live.st_size <= cap and stamp(initial) == stamp(live),
             "fixture file is not a stable, independent regular file")
        for chunk in iter(lambda: f.read(1 << 20), b""):
            size += len(chunk)
            need(size <= cap, "fixture file exceeds validation limit")
            sha.update(chunk)
            if buf is not None:
                buf.extend(chunk)
        need(stamp(live) == stamp(os.fstat(f.fileno())) == stamp(path.lstat()) and size == live.st_size,
             "fixture file changed while being verified")
    return sha.hexdigest(), size, bytes(buf) if buf is not None else None


def scoped_db(root):
    db = root / DB
    need(not any(os.path.lexists(root / name) for name in ("INCOMPLETE", DB+"-wal", DB+"-journal", DB+"-shm")),
         "snapshot or restore is incomplete or active")
    prior = read(db)
    with contextlib.closing(sqlite3.connect(db.as_uri()+"?mode=ro&immutable=1", uri=True)) as con:
        con.execute("PRAGMA query_only=ON")
        con.execute("PRAGMA trusted_schema=OFF")
        need(con.execute("PRAGMA quick_check").fetchone() == ("ok",), "fixture database integrity check failed")
        need(con.execute("PRAGMA user_version").fetchone() == (3,), "unsupported fixture database")
        tables = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        need({"items", "object_bytes", "journal_index"} <= tables, "missing fixture database tables")
        items = con.execute("SELECT id,digest,ext FROM items ORDER BY id LIMIT 4097").fetchall()
        need(0 < len(items) <= 4096, "empty or oversized fixture")
        objects = con.execute("""SELECT DISTINCT i.digest,i.ext,b.size FROM items i
            LEFT JOIN object_bytes b ON b.digest=i.digest AND b.ext=i.ext
            WHERE i.digest IS NOT NULL ORDER BY i.digest,i.ext LIMIT 4097""").fetchall()
        indices = con.execute("SELECT d,version,signature FROM journal_index ORDER BY d LIMIT 257").fetchall()
        need(0 < len(objects) <= 4096 and 0 < len(indices) <= 256, "missing or oversized fixture manifest rows")
    need(prior == read(db), "fixture database changed across immutable read")
    return prior[0], items, objects, indices


def verify(snapshot, restored, expected_manifest_sha256):
    snapshot, restored = Path(snapshot).absolute(), Path(restored).absolute()
    need(isinstance(expected_manifest_sha256, str) and HEX.fullmatch(expected_manifest_sha256),
         "a pinned synthetic snapshot manifest SHA-256 is required")
    lab = restored.parent
    exports = lab / "Exports"
    need(snapshot.parent == exports and snapshot.name.startswith("Backup-")
         and restored.name.startswith("Restored-Synthetic-"), "expected independent directories in one synthetic lab")
    for folder in (lab, exports, snapshot, restored):
        need(folder.resolve(strict=True) == folder, "fixture directory alias refused")
        s = folder.lstat()
        need(stat.S_ISDIR(s.st_mode) and s.st_uid == os.getuid() and s.st_mode & 0o077 == 0,
             "fixture directory must be private")
        need(not os.path.lexists(folder / ".lifelog-id"), "live vault directories are not accepted")
    need(not snapshot.samefile(restored), "snapshot and restored copy must not alias")
    marker = read(lab / ("." + MARKER), cap=64, keep=True)[2]
    need(marker == (MARKER+"\n").encode("ascii"), "explicit synthetic marker required")
    manifest_path = snapshot / "snapshot.json"
    manifest_sha, _, raw_manifest = read(manifest_path, cap=4096, keep=True)
    need(manifest_sha == expected_manifest_sha256, "snapshot identity does not match pinned manifest")
    manifest = json.loads(raw_manifest)
    need(isinstance(manifest, dict) and manifest.get("format") == 1, "unsupported fixture snapshot")
    sdb, sitems, sobjs, sindex = scoped_db(snapshot)
    rdb, ritems, robjs, rindex = scoped_db(restored)
    need((sdb, len(sitems), len(sobjs)) == (manifest.get("database"), manifest.get("items"), manifest.get("objects")),
         "snapshot database or manifest counts do not match")
    need((sitems, sobjs, sindex) == (ritems, robjs, rindex), "restored identity, sizes or archive index diverged")
    need(not (snapshot/DB).samefile(restored/DB), "restored database aliases source")
    need(all(dig is None and ext is None or
             isinstance(dig,str) and HEX.fullmatch(dig) and isinstance(ext,str) and EXT.fullmatch(ext)
             for _,dig,ext in sitems), "invalid source object identity")

    for digest, ext, size in robjs:
        need(type(size) is int and 0 < size <= MAX_FILE, "invalid fixture object size")
        suffix = Path("Objects") / digest[:2] / (digest + ext)
        s_obj,r_obj = snapshot/suffix,restored/suffix
        need(not s_obj.samefile(r_obj), "restored object aliases source")
        need(read(s_obj)[:2] == read(r_obj)[:2] == (digest,size), "object SHA-256 or size mismatch")

    for day, _version, signature in rindex:
        iso = (dt.date(1970,1,1) + dt.timedelta(days=day)).isoformat()
        jpath = restored/"Daily"/(iso+".json")
        mpath = restored/"Daily"/(iso+".md")
        js, _, details = read(jpath, keep=True)
        md = read(mpath)[0]
        need(js == signature, "restored JSON does not match its committed index")
        doc = json.loads(details)
        need(isinstance(doc, dict) and doc.get("date") == iso and doc.get("markdown_sha256") == md,
             "restored Markdown does not match its committed JSON")

    # The token contains only hashes and counts; no filesystem paths or data.
    need((read(manifest_path,cap=4096)[0],read(snapshot/DB)[0],read(restored/DB)[0]) == (manifest_sha,sdb,rdb),
         "fixture changed before proof completion")
    return dict(schema="lifelog.synthetic-restore-proof.v1", synthetic=True, read_only=True,
                snapshot_manifest_sha256=manifest_sha, restored_database_sha256=rdb,
                verified_items=len(sitems), verified_objects=len(robjs), verified_archives=len(rindex))


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--synthetic",action="store_true",required=True)
    p.add_argument("--snapshot",required=True)
    p.add_argument("--restored",required=True)
    p.add_argument("--manifest-sha256",required=True)
    args=p.parse_args()
    try:
        proof=verify(args.snapshot,args.restored,args.manifest_sha256)
    except (OSError, ValueError, TypeError, sqlite3.Error, RecursionError, OverflowError) as error:
        # Never echo an unexpected filesystem path or an underlying DB error.
        print(str(error) if type(error) is ValueError else "synthetic restore proof unavailable", file=sys.stderr)
        return 1
    print(json.dumps(proof,sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
