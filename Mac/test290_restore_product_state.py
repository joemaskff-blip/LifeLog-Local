"""Cloud-only: real report/version and research storage survive a new vault restore."""
import json
import subprocess
import sys
import unittest
from pathlib import Path

import test013_restore as restore
import test225_research as study
import test226_period_reports as reports


class DurableProductRestore(unittest.TestCase):
    setUp = restore.RestoreIntegration.setUp
    add = restore.RestoreIntegration.add
    ingest = restore.RestoreIntegration.ingest
    runjob = restore.RestoreIntegration.runjob
    sample = restore.RestoreIntegration.sample
    fingerprint = staticmethod(restore.RestoreIntegration.fingerprint)
    events = reports.PeriodReports.events
    request = reports.PeriodReports.request
    publish = reports.PeriodReports.publish

    def worker(self, home, command, message=None, *options):
        proc = subprocess.run(
            [sys.executable, '-IB', restore.api.__file__, command, '--home', str(home), *options],
            input=json.dumps(message) if message is not None else None,
            capture_output=True, text=True, check=True, timeout=10)
        return json.loads(proc.stdout)

    def test_real_report_revisions_and_consent_history_survive(self):
        originals, _ = self.sample()
        self.events()
        first = self.publish()['report_id']
        self.events(offset=2)
        latest = self.publish()['report_id']
        self.assertNotEqual(first,latest)

        lab = self.home.parent
        r = study.r
        source,_ = r.commit(self.c, study.plan(), study.ms(study.REGISTER), confirmed=True)
        follow,_ = r.commit(self.c, study.plan(title='合成的后续方案'), study.ms(study.REGISTER),
                            confirmed=True, previous=source['study_id'])
        scopes = [
            ('statistics', dict(mode='report_history',period='day')),
            ('statistics', dict(mode='report_read',report_id=first)),
            ('statistics', dict(mode='report_read',report_id=latest)),
            ('statistics', dict(mode='report_proof',report_id=latest)),
            ('research-study', dict(mode='list')),
        ]
        expected = [self.worker(self.home,command,payload) for command,payload in scopes]
        versions = expected[0]['items']
        self.assertEqual({x['revision'] for x in versions},{1,2})
        self.assertEqual(expected[1]['status'],'stale')
        self.assertNotIn('report',expected[1])
        self.assertEqual(expected[2]['status'],'available')
        self.assertTrue(expected[3]['refs'])
        self.assertEqual({x['study_id'] for x in expected[4]['studies']},
                         {source['study_id'],follow['study_id']})
        self.assertEqual(follow['previous_sha256'],source['prereg_sha256'])

        snapshot = Path(restore.api.backup(self.c,self.home)['output'])
        before = self.fingerprint(snapshot)
        destination = lab/'Restored-Synthetic-Product-History'
        self.worker(destination,'restore',None,'--snapshot',str(snapshot))
        actual = [self.worker(destination,command,payload) for command,payload in scopes]
        self.assertEqual(actual,expected)
        self.assertEqual(self.fingerprint(snapshot),before)
        self.assertEqual(self.fingerprint(self.inbox),originals)


if __name__ == '__main__':
    unittest.main()
