"""R2: exercise the real fd operations in disposable directories only."""
import os
import plistlib
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).parent / "WorkerSource"))
import install_inventory as inv


class InstallLifecycle(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name).resolve()
        self.keep = self.base / "Applications/LifeLog.app"
        self.apps = self.base / "Home/Applications"
        self.support = self.base / "Home/Library/Application Support"
        self.support.mkdir(parents=True)
        self.apps.mkdir(parents=True)
        self.bundle(self.keep, "0.35.0", "35004")
        self.old = self.apps / "LifeLog-0.9.0/LifeLog.app"
        self.bundle(self.old)
        sig = patch.object(inv, "signature", return_value=True)
        self.mock_sign = sig.start()
        self.addCleanup(sig.stop)

    def bundle(self, app, v="0.9.0", b="9", bundle_id=inv.BUNDLE):
        contents = app / "Contents"
        for folder in ("MacOS", "Resources", "_CodeSignature"):
            (contents / folder).mkdir(parents=True)
        (contents / "MacOS/LifeLog").write_bytes(b"synthetic executable")
        (contents / "MacOS/LifeLog").chmod(0o755)
        (contents / "Resources/lifelog.py").write_bytes(b"# synthetic")
        (contents / "_CodeSignature/CodeResources").write_bytes(b"synthetic")
        (contents / "Info.plist").write_bytes(plistlib.dumps(dict(
            CFBundleIdentifier=bundle_id, CFBundleName="LifeLog", CFBundleExecutable="LifeLog",
            CFBundlePackageType="APPL", CFBundleShortVersionString=v, CFBundleVersion=b)))

    def rows(self, current=None, running=()):
        return inv.inspect(self.keep, self.apps, current or str(self.keep), running)[0]

    def ticket(self, **kwargs):
        return next((r["ticket"] for r in self.rows(**kwargs) if r["id"] == str(self.old)), None)

    def move(self, ticket, running=(), idle=True):
        return inv.move(self.keep, self.apps, self.support, str(self.keep), running, ticket, lambda: idle)

    def test_finder_copy_and_voice_are_read_only(self):
        voice=self.apps/'LifeLogVoice-1.0/LifeLogVoice.app'
        voice.mkdir(parents=True)
        copy=self.apps/'LifeLog 2.app'
        self.bundle(copy)
        rows,warnings=inv.inspect(self.keep,self.apps,str(self.keep),())
        self.assertIsNone(next(x for x in rows if x['id']==str(copy))['ticket'])
        self.assertTrue(any(str(voice) in w for w in warnings))
        self.assertFalse(any(str(voice)==r['id'] for r in rows))

    def test_prior_versions_parent_and_private_data_survive(self):
        for v in ["0.5.1", "0.5.2", "0.6.0", "0.6.1", "0.7.0", "0.8.0", "0.10.0", "0.12.0"]:
            self.bundle(self.apps / ("LifeLog-" + v) / inv.NAME, v)
        self.assertEqual(len(self.rows()), 10)
        keep = next(r for r in self.rows() if r["id"] == str(self.keep))
        self.assertTrue(keep["running"])
        self.assertIsNone(keep["ticket"])
        private = [self.old.parent / "family.png", self.support / "model.onnx",
                   self.support / "archive.sparsebundle", self.old.parent / "record.m4a"]
        for path in private:
            path.write_bytes(b"sentinel")
        target = Path(self.move(self.ticket()))
        self.assertEqual(target.parent, self.support / "LifeLog Rollback")
        self.assertNotEqual(target.suffix, ".app")
        self.assertEqual((target / "Contents/MacOS/LifeLog").read_bytes(), b"synthetic executable")
        self.assertFalse(self.old.exists())
        self.assertEqual(len(self.rows()), 9)
        self.assertTrue(self.keep.is_dir())
        for path in private:
            self.assertEqual(path.read_bytes(), b"sentinel")

    def test_non_lifelog_relabelled_same_or_later_denied(self):
        self.bundle(self.apps / "LifeLog-0.6.0/LifeLog.app", "0.6.0", "1", "not.this.bundle")
        self.bundle(self.apps / "LifeLog-0.7.0/LifeLog.app", "0.5.1")
        self.bundle(self.apps / inv.NAME, "0.35.0", "35004")
        self.bundle(self.apps / "LifeLog-0.38.0.app", "0.38.0", "38000")
        self.assertEqual(len(self.rows()), 5)
        self.assertEqual([r["id"] for r in self.rows() if r["ticket"]], [str(self.old)])
        self.assertIsNone(self.ticket(current=str(self.old)))
        self.assertIsNone(self.ticket(running=[str(self.old)]))
        self.mock_sign.return_value = False
        self.assertIsNone(self.ticket())

    def test_cancel_malformed_or_stale_running_and_worker(self):
        ticket = self.ticket()
        for bad in (None, "", "../Library", "0" * 64):
            with self.assertRaises(inv.Refused):
                self.move(bad)
        self.assertFalse((self.support / "LifeLog Rollback").exists())
        with self.assertRaises(inv.Refused):
            self.move(ticket, running=[str(self.old)])
        with self.assertRaises(inv.Refused):
            self.move(ticket, idle=False)
        self.old.rename(self.apps / "old-detached")
        self.bundle(self.old)
        with self.assertRaises(inv.Refused):
            self.move(ticket)
        self.assertTrue(self.old.is_dir())

    def test_links_and_foreign_data_never_moved(self):
        resource = self.old / "Contents/Resources"
        (resource / "private.sqlite").write_bytes(b"sentinel")
        self.assertIsNone(self.ticket())
        outside = self.base / "External"
        self.old.parent.rename(outside)
        self.old.parent.symlink_to(outside)
        self.assertIsNone(self.ticket())
        self.assertTrue((outside / "LifeLog.app/Contents/Resources/private.sqlite").exists())
        self.apps.rename(self.base / "Other")
        self.apps.symlink_to(self.base / "Other")
        self.assertIsNone(self.ticket())

    def test_current_resources_match_build_without_widening_old_move(self):
        mac = Path(__file__).resolve().parent
        # Mirrors Mac/Start.command. Stage every actual tracked production
        # resource, not just the smallest synthetic bundle used by other tests.
        built = (*sorted((mac / "WorkerSource").glob("*.py")),
                  *sorted((mac / "WorkerSource").glob("*.applescript")),
                  (mac / "WorkerSource/timeline.html"),
                  *sorted((mac / "Assets").glob("*")),
                  mac.parent / "Tools/local_vault_read.py",
                  mac.parent / "Tools/local_typed_views.py")
        resources = self.keep / "Contents/Resources"
        for f in built:
            shutil.copyfile(f, resources / f.name)
        (resources / "BuildProvenance.txt").write_text("a" * 40)
        self.assertTrue(inv.canonical(self.keep, verified_current=True)[1])
        added = resources / "arbitrary_payload.py"
        added.write_text("# not part of the manifest")
        with self.assertRaises(inv.Refused):
            inv.canonical(self.keep, verified_current=True)
        added.unlink()
        # New code in the currently running bundle does not authorize moving
        # an old bundle that happens to contain a file with that same name.
        for name in ("meaning.py", "related_evidence.py", "recap.py"):
            fixture = self.old / "Contents/Resources" / name
            fixture.write_text("# foreign data")
            self.assertIsNone(self.ticket())
            fixture.unlink()

    def test_current_bundled_runtime_never_extends_old_move_allowlist(self):
        stem = "Contents/Resources/Python/bin"
        current = self.keep / stem
        current.mkdir(parents=True)
        (current / "python3.11").write_bytes(b"synthetic bundled executable")
        (current / "python3.11").chmod(0o755)
        self.assertIsNotNone(self.ticket())
        old = self.old / stem
        old.mkdir(parents=True)
        (old / "python3.11").write_bytes(b"unknown data")
        (old / "python3.11").chmod(0o755)
        self.assertIsNone(self.ticket())
        self.assertEqual((old / "python3.11").read_bytes(), b"unknown data")

    def test_interior_symlink_and_hardlink_denied(self):
        original = self.old / "Contents/Resources/lifelog.py"
        outside = self.base / "saved.py"
        original.rename(outside)
        original.symlink_to(outside)
        self.assertIsNone(self.ticket())
        original.rename(self.base / "detached-symlink")
        os.link(outside, original)
        self.assertIsNone(self.ticket())

    def test_failure_and_rollback_link(self):
        ticket = self.ticket()
        with patch.object(inv, "exclusive_rename", side_effect=PermissionError):
            with self.assertRaises(PermissionError):
                self.move(ticket)
        self.assertTrue(self.old.is_dir())
        dst = self.support / "LifeLog Rollback"
        dst.rename(self.base / "real")
        dst.symlink_to(self.base / "real")
        with self.assertRaises(OSError):
            self.move(ticket)
        self.assertTrue(self.old.is_dir())

    def test_no_overwrite(self):
        (self.apps / "a").write_bytes(b"one")
        (self.apps / "b").write_bytes(b"two")
        with inv.directory(self.apps) as fd:
            with self.assertRaises(OSError):
                inv.exclusive_rename(fd, "a", fd, "b")
        self.assertEqual((self.apps / "a").read_bytes(), b"one")
        self.assertEqual((self.apps / "b").read_bytes(), b"two")

    def test_race_restores_original_name(self):
        original = inv.exclusive_rename
        def interfere(src, name, dst, target):
            original(src, name, dst, target)
            if name == "LifeLog.app":
                (self.support / "LifeLog Rollback" / target / "extra.txt").write_bytes(b"intervening")
        with patch.object(inv, "exclusive_rename", side_effect=interfere):
            with self.assertRaises(inv.Refused):
                self.move(self.ticket())
        self.assertEqual((self.old / "extra.txt").read_bytes(), b"intervening")


@unittest.skipUnless(sys.platform == "darwin", "real codesign requires macOS")
class NativeIntegrity(unittest.TestCase):
    def test_real_ad_hoc_signature_and_tamper(self):
        with tempfile.TemporaryDirectory() as lab:
            app = Path(lab).resolve() / "LifeLog.app"
            contents = app / "Contents"
            (contents / "MacOS").mkdir(parents=True)
            (contents / "Resources").mkdir()
            # Make fresh code; copying Apple system metadata also copies
            # restricted file flags, which a non-root CI runner cannot set.
            stub = Path(lab) / "fixture.c"
            stub.write_text("int main(void) { return 0; }\n")
            subprocess.run(["/usr/bin/cc", str(stub), "-o", str(contents / "MacOS/LifeLog")],
                           check=True, timeout=45)
            (contents / "Info.plist").write_bytes(plistlib.dumps(dict(
                CFBundleIdentifier=inv.BUNDLE, CFBundleName="LifeLog", CFBundleExecutable="LifeLog",
                CFBundlePackageType="APPL", CFBundleShortVersionString="0.10.0", CFBundleVersion="10")))
            resource = contents / "Resources/lifelog.py"
            resource.write_bytes(b"# signed")
            subprocess.run(["/usr/bin/codesign", "--force", "--sign", "-", "--identifier", inv.BUNDLE, str(app)], check=True)
            self.assertEqual(inv.canonical(app)[0], (0, 10, 0, 10))
            resource.write_bytes(b"# tampered")
            with self.assertRaises(inv.Refused):
                inv.canonical(app)
