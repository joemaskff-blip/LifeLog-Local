from pathlib import Path
import importlib.util
import io
import tarfile
import tempfile
import unittest
from unittest.mock import patch

spec = importlib.util.spec_from_file_location("bundle", Path(__file__).resolve().parents[1] /
                                             "Tools/bundle_python.py")
bundle = importlib.util.module_from_spec(spec)
spec.loader.exec_module(bundle)


class BundledPythonTests(unittest.TestCase):
    def archive(self, temp, entries):
        archive = Path(temp) / "test.tar.gz"
        with tarfile.open(archive, "w:gz") as f:
            for name, data, link in entries:
                item = tarfile.TarInfo(name)
                if link:
                    item.type, item.linkname = tarfile.SYMTYPE, link
                    f.addfile(item)
                else:
                    item.size, item.mode = len(data), 0o755
                    f.addfile(item, io.BytesIO(data))
        return archive

    def test_minimal_runtime_and_no_aliases_or_installers(self):
        with tempfile.TemporaryDirectory() as d:
            archive = self.archive(d, [
                ("python/bin/python3.11", b"regular executable fixture", None),
                ("python/bin/python3", None, "../../elsewhere"),
                ("python/bin/pip", b"not bundled", None),
                ("python/lib/python3.11/LICENSE.txt", b"license fixture", None),
                ("python/lib/python3.11/ensurepip/extra.whl", b"not bundled", None),
                ("python/lib/python3.11/site-packages/foo.py", b"not bundled", None),
            ])
            destination = Path(d) / "Python"
            bundle.extract(archive, destination)
            self.assertEqual(sorted(p.relative_to(destination).as_posix() for p in destination.rglob("*") if p.is_file()),
                             ["bin/python3.11", "lib/python3.11/LICENSE.txt"])

    def test_fails_on_traversal_duplicate_and_expansion_bound(self):
        for names in (
            ["python/../outside"],
            ["python/lib/Example", "python/lib/example"],
        ):
            with tempfile.TemporaryDirectory() as d:
                with self.assertRaisesRegex(ValueError, "unexpected archive path|duplicate archive path"):
                    bundle.extract(self.archive(d, [(name, b"x", None) for name in names]), Path(d) / "Python")
        with tempfile.TemporaryDirectory() as d, patch.object(bundle, "MAX_RUNTIME", 4):
            with self.assertRaisesRegex(ValueError, "expanded runtime"):
                bundle.extract(self.archive(d, [("python/lib/thing", b"12345", None)]), Path(d) / "Python")
