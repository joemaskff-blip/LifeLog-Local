import hashlib
import importlib.util
from pathlib import Path
import sys
import tempfile
import unittest

location=Path(__file__).resolve().parents[1]/"Review"/"check.py"
spec=importlib.util.spec_from_file_location("lifelog_review",location)
R=importlib.util.module_from_spec(spec)
spec.loader.exec_module(R)

class ReviewCheck(unittest.TestCase):
    def test_tamper_symlinks_and_parent_paths_rejected_before_tests(self):
        for path in ("Start.command","../Start.command","alias"):
            with self.subTest(path=path), tempfile.TemporaryDirectory() as folder:
                base=Path(folder).resolve()
                root=base/"src"; root.mkdir()
                dest=base/"staged"; dest.mkdir()
                (root/"Start.command").write_bytes(b"modified")
                (root/"alias").symlink_to(root/"Start.command")
                digest=hashlib.sha256(b"claimed").hexdigest()
                (root/"SHA256SUMS").write_text(f"{digest}  {path}\n")
                with self.assertRaises(ValueError):R.stage(root,dest)
                self.assertFalse(list(dest.iterdir()))

    def test_stage_copies_only_manifest_and_child_environment_is_explicit(self):
        with tempfile.TemporaryDirectory() as folder:
            base=Path(folder).resolve()
            work=base/"source"; work.mkdir()
            src=base/"root"; src.mkdir()
            payload=b"engineering source"
            files=("Core/lifelog.py","Start.command","Review/check.py","VERSION")
            for name in files:
                f=src/name; f.parent.mkdir(exist_ok=True,parents=True); f.write_bytes(payload)
            (src/"private-file").touch()
            (src/"SHA256SUMS").write_text("".join(f"{hashlib.sha256(payload).hexdigest()}  {n}\n" for n in files))
            self.assertEqual(R.stage(src,work)["files"],4)
            self.assertFalse((work/"private-file").exists())
            result=R.call("env",[sys.executable,"-IB","-c",
                "import os; print(os.environ['HOME']); assert 'OPENAI_API_KEY' not in os.environ"],
                work,{"HOME":str(work.parent/"isolated")})
            self.assertEqual(result["status"],"pass")
            self.assertIn("<isolated>",result["log"])
