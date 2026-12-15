"""Exercise the operator's exact bundled resource layout, not a Swift UI or real mount."""
import json
from pathlib import Path
import shutil
import subprocess
import sys
import unittest
import test200_local_read as fixture


class BundleControl(unittest.TestCase):
    def test_bundled_helpers_manage_grant_without_checkout_or_path_injection(self):
        lab=fixture.LocalReadTest()
        lab.setUp()
        self.addCleanup(lab.doCleanups)
        lab.fixture()
        work=lab.home.parent
        resources=work/'Fixture.app'/'Contents'/'Resources'
        resources.mkdir(parents=True)
        tools=Path(__file__).resolve().parents[1]/'Tools'
        workers=Path(fixture.api.__file__).parent
        for item in workers.iterdir():
            if item.suffix=='.py':shutil.copyfile(item,resources/item.name)
        for name in ('local_vault_read.py','local_typed_views.py'):
            shutil.copyfile(tools/name,resources/name)
        before=lab.fingerprint(lab.vault)
        base=[sys.executable,'-IB',str(resources/'local_vault_read.py'),
              '--control',str(lab.control.resolve()),'--vault-root',str(lab.vault.resolve()),'--synthetic']
        def call(*args,raw=None):
            r=subprocess.run([*base,*args],cwd='/',input=raw,text=True,capture_output=True,timeout=10)
            self.assertNotIn(fixture.TOKEN,r.stdout+r.stderr)
            return r.returncode,json.loads(r.stdout)

        self.assertEqual(call('status'),(0,dict(status='not_configured')))
        self.assertEqual(call('grant','--from-day',fixture.DAY,'--through-day',fixture.DAY,'--kind','note',
                              raw=fixture.TOKEN+'\n'),(0,dict(enabled=True)))
        status=call('status')[1]
        self.assertEqual((status['status'],status['kinds'],status['typed_views']),('configured',['note'],[]))
        request=json.dumps(dict(day=fixture.DAY,kinds=['note'],token=fixture.TOKEN))+'\n'
        self.assertEqual(call('query',raw=request)[1]['records'],[dict(kind='note',count=1)])
        self.assertEqual(call('history')[1]['events'][-1]['result'],'allowed')
        self.assertEqual(call('revoke'),(0,dict(enabled=False)))
        self.assertEqual(call('status'),(0,dict(status='disabled')))
        denied=call('query',raw=request)
        self.assertEqual(denied,(1,dict(error='local_read_denied')))
        self.assertEqual(before,lab.fingerprint(lab.vault))


if __name__=='__main__':unittest.main(verbosity=2)
