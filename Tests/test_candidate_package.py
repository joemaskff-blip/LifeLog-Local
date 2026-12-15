"""Portable preflight. The actual attach/strict-codesign test runs only on macOS 26."""
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
import importlib.util
import plistlib

spec = importlib.util.spec_from_file_location("r2pack", Path(__file__).resolve().parents[1] /
                                             "Tools/package_candidate.py")
pack = importlib.util.module_from_spec(spec)
spec.loader.exec_module(pack)


class PackageTests(TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.app = Path(temp.name) / "LifeLog.app"
        self.c = self.app / "Contents"
        (self.c / "MacOS").mkdir(parents=True)
        (self.c / "Resources").mkdir()
        exe = self.c / "MacOS/LifeLog"
        exe.write_bytes(b"synthetic")
        exe.chmod(0o700)
        self.meta = dict(commit="a" * 40, version="0.35.0", build="35004")
        (self.c / "Resources/BuildProvenance.txt").write_text(self.meta["commit"])
        self.info = self.c / "Info.plist"
        self.info.write_bytes(plistlib.dumps(dict(CFBundlePackageType="APPL",
                              CFBundleIdentifier="local.personal.LifeLog", CFBundleExecutable="LifeLog",
                              CFBundleShortVersionString=self.meta["version"], CFBundleVersion="35004")))

    def test_commit_build_and_app_id(self):
        self.assertEqual(len(pack.manifest(self.app, self.meta)), 3)
        for key in self.meta:
            with self.assertRaises(ValueError):
                pack.manifest(self.app, {**self.meta, key: "unexpected"})
        self.info.write_bytes(self.info.read_bytes().replace(b"local.personal", b"other.publisher"))
        with self.assertRaises(ValueError):
            pack.manifest(self.app, self.meta)

    def test_changed_content_and_embedded_links(self):
        expected = pack.manifest(self.app, self.meta)
        (self.c / "MacOS/LifeLog").write_bytes(b"changed")
        self.assertNotEqual(pack.manifest(self.app, self.meta), expected)
        (self.c / "Resources/unexpected").symlink_to(self.app.parent)
        with self.assertRaises(ValueError):
            pack.manifest(self.app, self.meta)

    def test_mount_selection(self):
        entry = {"dev-entry": "/dev/disk7s1", "mount-point": "/Volumes/Test"}
        def mount(*objects):
            return pack.mount_entry(plistlib.dumps({"system-entities": objects}))
        self.assertEqual(mount({"dev-entry": "/dev/disk7"}, entry),
                         ("/dev/disk7s1", Path("/Volumes/Test")))
        for entries in [[], [entry, entry], [{**entry, "dev-entry": "not-a-device"}]]:
            with self.assertRaises(ValueError):
                mount(*entries)
