"""Product acceptance: verify the shipped worker IPC on disposable records only."""
import json
from pathlib import Path
import subprocess
import sys
import unittest

import test013_restore as fixtures

api, daily = fixtures.api, fixtures.proc
DAY='2026-12-14'
DEX='星河项目'
WORDS='星河项目的离线索引验收仅在周五开始，尚未完成。'


class ProductFlows(unittest.TestCase):
    setUp=fixtures.RestoreIntegration.setUp
    add=fixtures.RestoreIntegration.add
    fingerprint=staticmethod(fixtures.RestoreIntegration.fingerprint)

    def worker(self, home, action, *args, data=None, success=True):
        command=[sys.executable,'-IB',api.__file__,action,'--home',str(home),'--day',DAY,*args]
        result=subprocess.run(command,input=json.dumps(data,ensure_ascii=False) if data is not None else '',
                              text=True,capture_output=True,timeout=10)
        if not success:
            self.assertNotEqual(result.returncode,0)
            return None
        self.assertEqual(result.returncode,0,result.stderr)
        return json.loads(result.stdout)

    def search(self, home):
        r=self.worker(home,'memory',data=dict(atlas=True,mode='ask',q=DEX))
        self.assertTrue(r['turns'])
        return r['turns'][-1]

    def test_passive_inbox_to_archive_query_and_provenance_through_fresh_restore(self):
        self.add('note_20261214_100001_000.txt',WORDS)
        recorded=self.fingerprint(self.inbox)
        self.assertEqual(self.worker(self.home,'scan','--inbox',str(self.inbox),'--auto')['added'],1)
        self.assertEqual(self.worker(self.home,'scan','--inbox',str(self.inbox),'--auto')['added'],0)
        self.worker(self.home,'analyze')
        accepted=self.worker(self.home,'archive-read')
        self.assertTrue(accepted['available'])
        self.assertIn(WORDS,accepted['text'])
        committed=daily.read_pair(self.home/'Daily',DAY)[1]
        self.assertEqual(len(committed['events']),1)
        entry=committed['events'][0]
        self.assertEqual(entry['body'],WORDS)
        raw=api.raw_path(self.home,entry['digest'],entry['ext'])
        self.assertEqual(daily.digest(raw.read_bytes()),entry['digest'])
        before=self.search(self.home)
        self.assertTrue(any(entry['id'] in s['refs'] for s in before['sources']))
        self.assertEqual(self.worker(self.home,'center','--item',entry['id'])['text'],WORDS)

        backup=Path(self.worker(self.home,'backup')['output'])
        preserved=self.fingerprint(backup)
        target=self.home.parent/'Restored-Synthetic-Product'
        out=self.worker(target,'restore','--snapshot',str(backup))
        self.assertEqual((out['items'],out['objects']),(1,1))
        self.assertFalse((target/'Daily').exists(),'fresh restore must rebuild derived archive')
        cache=target/'index'
        self.assertFalse(cache.exists())
        self.worker(target,'analyze')
        self.assertEqual(self.worker(target,'archive-read'),accepted)
        after=self.search(target)
        self.assertEqual(after['sources'],before['sources'])
        self.assertEqual(self.worker(target,'center','--item',entry['id'])['text'],WORDS)
        self.assertEqual(daily.digest(api.raw_path(target,entry['digest'],entry['ext']).read_bytes()),entry['digest'])
        self.assertEqual(self.fingerprint(backup),preserved)
        self.assertEqual(self.fingerprint(self.inbox),recorded)

        (target/'INCOMPLETE').touch()
        self.worker(target,'memory',data=dict(atlas=True,mode='ask',q=DEX),success=False)


if __name__=='__main__':
    unittest.main()
