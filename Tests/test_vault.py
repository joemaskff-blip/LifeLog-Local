import plistlib, subprocess, sys, tempfile, unittest, uuid
from pathlib import Path
from unittest.mock import patch
from test_worker import L

V=L.vault

class Vault(unittest.TestCase):
    def test_unmounted_store_is_not_writable_even_with_copied_marker(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            base=root/V.MOUNT/V.STORE
            base.mkdir(parents=True)
            (base/V.MARK).write_text('copied')
            with self.assertRaises(ValueError):V.check(root,'copied')
            self.assertFalse((base/'LifeLog.sqlite3').exists())

    def test_reject_plain_or_unknown_image_before_mount(self):
        for data in [b"not a plist",plistlib.dumps({"encrypted":False}),plistlib.dumps({})]:
            with patch.object(V.subprocess,"run",return_value=subprocess.CompletedProcess([],0,data)):
                with self.assertRaises(ValueError):V.require_encrypted(Path("test.sparsebundle"))

    def test_recovery_readback_verifies_parent_and_does_not_redirect_writes(self):
        with tempfile.TemporaryDirectory() as d:
            store=Path(d)/V.MOUNT/V.STORE
            target=store/'Restored-test'
            target.mkdir(parents=True)
            with patch.object(V,'check',return_value=store) as checked:
                self.assertEqual(V.checked_target(target,'list','id'),store)
                checked.assert_called_once_with(Path(d),'id')
                with self.assertRaises(ValueError):V.checked_target(target,'scan','id')
                with self.assertRaises(ValueError):V.checked_target(store,'restore','id')
                target.rmdir()
                target.symlink_to(store)
                with self.assertRaises(ValueError):V.checked_target(target,'list','id')

    def test_never_replace_or_detach_unrelated_volume(self):
        with tempfile.TemporaryDirectory() as d,patch.object(V.sys,'platform','darwin'):
            root=Path(d)
            (root/V.IMAGE).mkdir()
            with self.assertRaises(ValueError):V.unlock(root,True,b'no',lambda *_:self.fail())
            with patch.object(V,'mounted_here',return_value=True),patch.object(V,'belongs',return_value=False):
                with self.assertRaises(ValueError):V.lock(root,lambda *_:self.fail())

    @unittest.skipUnless(sys.platform=="darwin","requires hdiutil")
    def test_encrypted_live_store(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d).resolve()
            secret=uuid.uuid4().hex.encode()+b'\0'
            try:
                ident=V.unlock(root,True,secret,L.disk_image)["identity"]
                base=V.check(root,ident)
                with L.database(base) as db:
                    L.maclog(db,[dict(kind="note",app="test",id=str(uuid.uuid4()),at=L.now(),body="合成解锁测试")])
                V.lock(root,L.disk_image)
                self.assertFalse(base.exists())
                with self.assertRaises(ValueError):V.unlock(root,False,b'wrong-secret-try\0',L.disk_image)
                self.assertFalse(V.mounted_here(root))
                self.assertEqual(V.unlock(root,False,secret,L.disk_image)['identity'],ident)
                with L.database(V.check(root,ident)) as db:
                    self.assertEqual(db.execute("select body from items").fetchone()[0],"合成解锁测试")
                with self.assertRaises(ValueError):V.check(root,"stale")
            finally:
                if V.mounted_here(root):V.lock(root,L.disk_image)
