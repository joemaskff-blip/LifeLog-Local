"""Fixed safe diagnostics for both compatibility and current vault gates."""
from importlib import util
from pathlib import Path
import plistlib
import subprocess
import tempfile
import unittest
from unittest.mock import Mock, patch

from test_worker import L, ROOT

_spec=util.spec_from_file_location("_current_vault_diagnostics",ROOT/"Mac"/"WorkerSource"/"vault.py")
_current=util.module_from_spec(_spec)
_spec.loader.exec_module(_current)
GATES=(L.vault,_current)


class VaultDiagnostics(unittest.TestCase):
    def test_coarse_fixed_mapping_and_strict_pass_for_both_workers(self):
        secret="synthetic fixture private path and stderr"
        path=Path("/tmp")/secret
        cases=[
            (OSError(secret),"无法启动系统加密检查"),
            (subprocess.CompletedProcess([],8,plistlib.dumps({"encrypted":True}),secret.encode()),
             "系统加密检查未成功"),
            (subprocess.CompletedProcess([],0,b'<?xml version="1.0"?><plist><dict>',secret.encode()),
             "系统加密检查返回无效数据"),
            (subprocess.CompletedProcess([],0,plistlib.dumps({"encrypted":1}),secret.encode()),
             "系统未返回有效的加密状态"),
            (subprocess.CompletedProcess([],0,plistlib.dumps({"encrypted":False}),secret.encode()),
             "系统报告镜像未加密"),
        ]
        for gate in GATES:
            for response,reason in cases:
                with self.subTest(gate=gate.__name__,reason=reason):
                    result={"side_effect":response} if isinstance(response,Exception) else {"return_value":response}
                    with patch.object(gate.subprocess,'run',**result) as process:
                        with self.assertRaises(ValueError) as denied:
                            gate.require_encrypted(path)
                        self.assertIn("重新打开前："+reason,str(denied.exception))
                        self.assertNotIn(secret,str(denied.exception))
                        process.assert_called_once()
                        self.assertIs(process.call_args.kwargs["stderr"],subprocess.DEVNULL)
            with patch.object(gate.subprocess,'run',return_value=subprocess.CompletedProcess(
                    [],0,plistlib.dumps({"encrypted":True}))) as process:
                gate.require_encrypted(path)
                process.assert_called_once()

    def test_create_and_reopen_failure_identify_phase_without_mounting(self):
        for gate in GATES:
            for create,phase in ((True,"创建后"),(False,"重新打开前")):
                with self.subTest(gate=gate.__name__,phase=phase), tempfile.TemporaryDirectory() as d:
                    root=Path(d).resolve()
                    if not create:(root/gate.IMAGE).mkdir()
                    def create_fixture(args,_key):
                        self.assertEqual(args[0],"create") # attach is forbidden
                        (root/gate.IMAGE).mkdir()
                    disk=Mock(side_effect=create_fixture)
                    status=subprocess.CompletedProcess([],0,plistlib.dumps({"encrypted":False}))
                    with patch.object(gate.sys,"platform","darwin"), \
                         patch.object(gate.shutil,"disk_usage",return_value=Mock(free=2<<30)), \
                         patch.object(gate.subprocess,"run",return_value=status):
                        with self.assertRaisesRegex(ValueError,phase+"：系统报告镜像未加密"):
                            gate.unlock(root,create,b"synthetic-only",disk)
                    self.assertEqual(disk.call_count,int(create))
                    self.assertFalse((root/gate.MOUNT).exists())
