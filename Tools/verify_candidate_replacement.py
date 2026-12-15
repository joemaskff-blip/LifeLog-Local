#!/usr/bin/env python3
"""Exercise replacement mechanics against a CI-mounted candidate, never real apps/data."""
from __future__ import annotations

import hashlib
import json
import os
import plistlib
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

APP_ID = "local.personal.LifeLog"
PLIST = "Contents/Info.plist"
EXE = "Contents/MacOS/LifeLog"


def run(*args: str | Path) -> subprocess.CompletedProcess:
    return subprocess.run(args, capture_output=True, check=True, timeout=90)


def info(app: Path) -> dict:
    return plistlib.loads((app / PLIST).read_bytes())


def assert_candidate(app: Path, build: str) -> None:
    meta = info(app)
    if meta["CFBundleIdentifier"] != APP_ID or meta["CFBundleVersion"] != build:
        raise ValueError("candidate identity/build mismatch")
    run("/usr/bin/codesign", "--verify", "--deep", "--strict", app)


def copy_app(source: Path, dest: Path) -> None:
    run("/usr/bin/ditto", source, dest)


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def replace(apps: Path, source: Path, build: str, *, confirmed: bool,
            fail_after_move: bool = False) -> str:
    if not confirmed:
        return "cancelled"
    assert_candidate(source, build)
    standard = apps / "LifeLog.app"
    stage = Path(tempfile.mkdtemp(prefix=".upgrade-fixture-", dir=apps))
    prepared = stage / "prepared.app"
    old = stage / "previous.app"
    preserve = False
    try:
        copy_app(source, prepared)
        assert_candidate(prepared, build)
        if standard.exists():
            standard.rename(old)
        try:
            if fail_after_move:
                raise OSError("synthetic replacement failure after preserving old app")
            prepared.rename(standard)
        except Exception:
            if old.exists():
                try:
                    old.rename(standard)
                except OSError:
                    preserve = True
                    raise
            raise
    finally:
        # A CI-owned, private stage only. Never remove a user path.
        if not preserve:
            shutil.rmtree(stage)
    return "replaced"


def main(source: Path) -> dict:
    if sys.platform != "darwin":
        raise SystemExit("requires macOS with the candidate DMG mounted")
    build = info(source)["CFBundleVersion"]
    assert_candidate(source, build)
    with tempfile.TemporaryDirectory(prefix="lifelog-install-acceptance-") as temp:
        root = Path(temp).resolve(strict=True)
        apps = root / "Applications"
        fresh = root / "FreshApplications"
        store = root / "Application Support"
        for parent in (apps, fresh, store):
            parent.mkdir(mode=0o700)
        for name in ("vault.sparsebundle.fixture", "models.fixture", "receipts.fixture", "backup.fixture"):
            (store / name).write_text("SYNTHETIC: " + name + "\n")
        before = {p.name: digest(p) for p in store.iterdir()}
        assert replace(fresh, source, build, confirmed=True) == "replaced"
        assert_candidate(fresh / "LifeLog.app", build)
        prior = root / "PriorFixture.app"
        next_app = root / "NextFixture.app"

        def make_fixture(dest: Path, number: str) -> None:
            copy_app(source, dest)
            meta = info(dest)
            meta["CFBundleVersion"] = number
            (dest / PLIST).write_bytes(plistlib.dumps(meta))
            run("/usr/bin/codesign", "--force", "--sign", "-", dest)
            assert_candidate(dest, number)

        base = int(build) - 5
        make_fixture(prior, str(base))
        assert replace(apps, prior, str(base), confirmed=True) == "replaced"
        assert replace(apps, source, build, confirmed=False) == "cancelled"

        standard = apps / "LifeLog.app"
        assert_candidate(standard, str(base))
        prior_executable = digest(standard / EXE)
        try:
            replace(apps, source, build, confirmed=True, fail_after_move=True)
            raise AssertionError("injected failure not observed")
        except OSError as problem:
            assert "synthetic replacement failure" in str(problem)
        assert_candidate(standard, str(base))
        assert digest(standard / EXE) == prior_executable

        if os.geteuid() == 0:
            raise RuntimeError("non-root macOS runner required for permissions case")
        apps.chmod(0o500)
        try:
            try:
                replace(apps, source, build, confirmed=True)
                raise AssertionError("read-only destination unexpectedly allowed writes")
            except PermissionError:
                pass
        finally:
            apps.chmod(0o700)
        assert_candidate(standard, str(base))

        copy_app(source, next_app)
        (next_app / EXE).write_bytes(b"corrupt application fixture")
        try:
            replace(apps, next_app, build, confirmed=True)
            raise AssertionError("modified app passed signing check")
        except subprocess.CalledProcessError:
            pass
        assert_candidate(standard, str(base))
        shutil.rmtree(next_app)

        sequence = []
        for step in range(1, 6):
            current = str(base + step)
            if current == build:
                candidate = source
            else:
                make_fixture(next_app, current)
                candidate = next_app
            assert replace(apps, candidate, current, confirmed=True) == "replaced"
            assert sorted(p.name for p in apps.iterdir()) == ["LifeLog.app"]
            assert_candidate(standard, current)
            sequence.append(current)
            if candidate == next_app:
                shutil.rmtree(next_app)
        assert {p.name: digest(p) for p in store.iterdir()} == before
        return {"scope":"disposable filesystem replacement fixture; not Finder or user data",
                "candidate_build":build, "fresh_install":True, "replacements":sequence,
                "only_one_active_bundle":True, "cancel_kept_old":True,
                "write_permission_refused":True, "corrupt_app_refused":True,
                "rollback_kept_old":True, "external_data_unchanged":True,
                "logged_in_relaunch_and_dock":"not_exercised"}


if __name__ == "__main__":
    if len(sys.argv) != 3:
        raise SystemExit("usage: verify_candidate_replacement.py MOUNTED_APP OUTPUT_JSON")
    source, output = map(Path, sys.argv[1:])
    with output.open("x", encoding="utf8") as f:
        json.dump(main(source), f, indent=2)
        f.write("\n")
