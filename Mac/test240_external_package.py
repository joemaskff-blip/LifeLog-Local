"""CP24 independent synthetic parser/authorization regressions; no connector or upload."""
import csv
import hashlib
import importlib.util
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import unittest
import uuid
import zipfile
from unittest.mock import patch

import test200_local_read as fixture

TOOL=Path(__file__).resolve().parents[1]/'Tools'/'external_analysis_package.py'
spec=importlib.util.spec_from_file_location('external_analysis_package',TOOL)
mod=importlib.util.module_from_spec(spec);spec.loader.exec_module(mod)
DAY=fixture.DAY
NEXT='2026-12-15'
TOKEN=fixture.TOKEN


class ExternalPackage(unittest.TestCase):
    def setUp(self):
        self.lab=fixture.LocalReadTest();self.lab.setUp();self.addCleanup(self.lab.doCleanups)
        self.lab.fixture()
        self.access=self.lab.gate
        self.export=mod.PackageGate(self.access)
        self.access.grant(TOKEN,mod.gate.date(DAY),mod.gate.date(NEXT),{'note','voice'},120)
        self.output_dir=self.lab.home.parent/'PackageOutputs'
        self.output_dir.mkdir(mode=0o700)
        self.plan=dict(schema=mod.PLAN_SCHEMA,from_day=DAY,through_day=NEXT,
                       categories=['voice','note'],purpose=mod.AUDIENCE)
        self.plan_sha=self.write_plan()

    def write_plan(self):
        raw=json.dumps(self.plan).encode()
        self.lab.put(self.lab.control/mod.PLAN,raw)
        return hashlib.sha256(raw).hexdigest()

    def auth(self):
        self.export.authorize(TOKEN,self.plan_sha,120)

    def build(self,name='approved.zip',token=TOKEN):
        self.lab.now[0]+=2
        return self.export.build(token,self.output_dir/name)

    def test_fixed_scope_independent_parser_and_reproducibility(self):
        before=self.lab.fingerprint(self.lab.vault)
        self.auth()
        result=self.build()
        raw=(self.output_dir/'approved.zip').read_bytes()
        self.assertEqual(hashlib.sha256(raw).hexdigest(),result['sha256'])
        self.assertEqual(self.build('test-again.zip'),result)
        self.assertEqual(raw,(self.output_dir/'test-again.zip').read_bytes())
        with zipfile.ZipFile(io.BytesIO(raw)) as z:
            files={name:z.read(name) for name in z.namelist()}
        json_obs=json.loads(files['observations.json']);rows=json_obs['observations']
        self.assertEqual(rows,[dict(day=DAY,category='note',record_count=1,archive_status='committed'),
                               dict(day=DAY,category='voice',record_count=0,archive_status='committed'),
                               dict(day=NEXT,category='note',record_count=None,archive_status='unavailable'),
                               dict(day=NEXT,category='voice',record_count=None,archive_status='unavailable')])
        self.assertEqual(json_obs['coverage']['status'],'partial')
        self.assertIsNone(json_obs['coverage']['observed_minutes'])
        self.assertEqual([json.loads(x) for x in files['observations.jsonl'].splitlines()],rows)
        csv_rows=list(csv.DictReader(io.StringIO(files['observations.csv'].decode())))
        self.assertEqual([i['record_count'] for i in csv_rows],['1','0','',''])
        self.assertIn('| 2026-12-15 | note | — | unavailable |',files['observations.md'].decode())
        index=json.loads(files['manifest.json'])
        self.assertEqual(index['transfer'],'none')
        for f in index['files']:
            self.assertEqual(f['bytes'],len(files[f['name']]))
            self.assertEqual(f['sha256'],hashlib.sha256(files[f['name']]).hexdigest())
        self.assertNotIn(TOKEN.encode(),raw)
        self.assertNotIn(str(self.lab.vault).encode(),raw)
        self.assertNotIn(b'SYNTHETIC-SECRETS',raw)
        self.assertEqual(self.lab.fingerprint(self.lab.vault),before)
        self.assertEqual((self.output_dir/'approved.zip').stat().st_mode&0o777,0o600)
        self.assertEqual(mod.verify_bytes(raw),result)

    def test_default_off_wrong_token_pinned_plan_and_no_overwrite(self):
        with self.assertRaises(ValueError):self.build()
        self.auth()
        with self.assertRaises(ValueError):self.build(token='x'*43)
        out=self.output_dir/'approved.zip';out.write_bytes(b'preserve this file')
        with self.assertRaises(ValueError):self.build()
        self.assertEqual(out.read_bytes(),b'preserve this file')
        self.plan['categories']=['image']
        self.write_plan()
        with self.assertRaises(ValueError):self.build('outside-scope.zip')
        self.assertFalse((self.output_dir/'outside-scope.zip').exists())

    def test_in_flight_revocation_and_visibility_cancel_publication(self):
        self.auth()
        real=self.export.audit
        def revoked(result):
            real(result)
            if result=='staged_for_review':self.export.revoke()
        with patch.object(self.export,'audit',side_effect=revoked):
            with self.assertRaises(ValueError):self.build()
        self.assertEqual(list(self.output_dir.iterdir()),[])
        self.auth()
        def exclude(result):
            real(result)
            if result=='staged_for_review':
                with fixture.api.database(self.lab.store) as con:
                    con.execute("insert into ll_review select id,'排除','' from items where body='SYNTHETIC-SECRETS-DO-NOT-EXPORT'")
        with patch.object(self.export,'audit',side_effect=exclude):
            with self.assertRaises(ValueError):self.build()
        self.assertEqual(list(self.output_dir.iterdir()),[])
        self.build()
        with zipfile.ZipFile(self.output_dir/'approved.zip') as z:
            self.assertEqual(json.loads(z.read('observations.json'))['observations'][0]['record_count'],0)

    def test_tampering_alias_lock_and_base_revocation(self):
        self.auth()
        self.build()
        raw=(self.output_dir/'approved.zip').read_bytes()
        bad=io.BytesIO()
        with zipfile.ZipFile(io.BytesIO(raw)) as src, zipfile.ZipFile(bad,'w') as dst:
            for entry in src.infolist():
                value=src.read(entry)
                if entry.filename=='observations.csv':value=value.replace(b',1,',b',99,')
                dst.writestr(entry,value)
        with self.assertRaises(ValueError):mod.verify_bytes(bad.getvalue())
        p=self.lab.home.parent/'Alias'
        p.symlink_to(self.output_dir,target_is_directory=True)
        self.lab.now[0]+=2
        with self.assertRaises(ValueError):self.export.build(TOKEN,p/'alias.zip')
        self.access.revoke()
        with self.assertRaises(ValueError):self.build('revoked.zip')
        self.access.grant(TOKEN,mod.gate.date(DAY),mod.gate.date(NEXT),{'note','voice'},120)
        self.auth()
        (self.lab.vault/'Unlocked').rename(self.lab.vault/'Locked')
        with self.assertRaises(ValueError):self.build('locked.zip')
        self.assertEqual(sorted(x.name for x in self.output_dir.iterdir()),['approved.zip'])

    def time_inputs(self):
        third='2026-12-16'
        self.access.grant(TOKEN,mod.gate.date(DAY),mod.gate.date(third),{'activity'},120)
        first=fixture.api.bounds(DAY)[0]+10*3600000
        second=fixture.api.bounds(NEXT)[0]+10*3600000
        actions=[dict(id=str(uuid.uuid4()),kind=k,at=t,app=a)
                 for k,t,a in [('open',first,'Synthetic-Mac-App'),('close',first+300000,'Synthetic-Mac-App'),
                               ('open',second,'Synthetic-Mac-App'),('gap',second+60000,'')]]
        self.lab.add('open_20261214_100200_000.txt','Synthetic-Phone-App|打开|2026-12-14 10:02:00.000')
        self.lab.add('close_20261214_100600_000.txt','Synthetic-Phone-App|关闭|2026-12-14 10:06:00.000')
        with fixture.api.database(self.lab.store) as con:
            fixture.api.maclog(con,actions)
            fixture.api.ingest(con,self.lab.store,self.lab.inbox)
        self.plan.update(categories=['activity'],through_day=third,metric=mod.FOREGROUND)
        self.plan_sha=self.write_plan()
        return actions,third

    def test_separately_approved_daily_time_matches_dashboard_with_coverage_gap(self):
        actions,third=self.time_inputs()
        with self.assertRaises(ValueError):self.build()
        self.auth()
        cp21=mod.gate.load_worker('statistics')
        with fixture.api.database(self.lab.store) as con:
            con.execute('PRAGMA query_only=ON')
            con.execute('BEGIN')
            internal=cp21.run(con,self.lab.store,fixture.api,dict(mode='dashboard',
                                                                  **{'from':DAY,'through':third},limit=0))
        result=self.build()
        raw=(self.output_dir/'approved.zip').read_bytes()
        self.assertEqual(result,self.build('duration-repeat.zip'))
        self.assertEqual(result,mod.verify_bytes(raw))
        with zipfile.ZipFile(io.BytesIO(raw)) as z:
            rows=json.loads(z.read('observations.json'))['observations']
            render_csv=list(csv.DictReader(io.StringIO(z.read('observations.csv').decode())))
            self.assertEqual([r['observed_foreground_ms'] for r in render_csv],['360000','',''])
            self.assertIn('Observed foreground (ms)',z.read('observations.md').decode())
        self.assertEqual([(r['day'],r['observed_foreground_ms'],r['coverage_status']) for r in rows],
                         [(r['day'],r['observed_ms'],r['status']) for r in internal['days']])
        self.assertEqual([(r['observed_foreground_ms'],r['coverage_status']) for r in rows],
                         [(360000,'observed'),(None,'partial'),(None,'unknown')])
        self.assertNotIn(b'Synthetic-Mac-App',raw)
        self.assertNotIn(b'Synthetic-Phone-App',raw)
        self.assertNotIn(actions[0]['id'].encode(),raw)

        # A count-only plan/old grant cannot silently turn into time.
        self.plan.pop('metric')
        self.write_plan()
        with self.assertRaises(ValueError):self.build('changed-plan.zip')

    def test_time_post_audit_visibility_change_refuses_publication(self):
        actions,_=self.time_inputs();self.auth()
        audited=self.export.audit
        def exclude(result):
            audited(result)
            if result=='staged_for_review':
                with fixture.api.database(self.lab.store) as con:
                    con.execute("UPDATE items SET flags='待审核' WHERE id=?",(actions[0]['id'],))
        with patch.object(self.export,'audit',side_effect=exclude):
            with self.assertRaises(ValueError):self.build()
        self.assertEqual(list(self.output_dir.iterdir()),[])
        self.build()
        with zipfile.ZipFile(self.output_dir/'approved.zip') as z:
            self.assertEqual(json.loads(z.read('observations.json'))['observations'][0]['observed_foreground_ms'],240000)

    def test_locks_during_final_sql_read_and_never_publishes_staged_zip(self):
        self.auth()
        real=self.export.read
        calls=[]
        def late_lock(*args):
            out=real(*args);calls.append(1)
            if len(calls)==2:
                (self.lab.vault/'Unlocked').rename(self.lab.vault/'Locked')
            return out
        with patch.object(self.export,'read',side_effect=late_lock):
            with self.assertRaises(ValueError):self.build()
        self.assertEqual(len(calls),2)
        self.assertEqual(list(self.output_dir.iterdir()),[])

    def test_real_cli_stdio_verify_and_no_external_call(self):
        self.lab.now[0]=__import__('time').time()
        self.access.grant(TOKEN,mod.gate.date(DAY),mod.gate.date(NEXT),{'note','voice'},120)
        args=[sys.executable,'-IB',str(TOOL)]
        controls=['--control',str(self.lab.control.resolve()),'--vault-root',str(self.lab.vault.resolve()),'--synthetic']
        def go(*x,secret=None):
            r=subprocess.run([*args,*x],input=secret,capture_output=True,text=True,cwd='/',timeout=10)
            self.assertEqual(r.returncode,0,r.stdout+r.stderr)
            self.assertNotIn(TOKEN,r.stdout+r.stderr)
            return json.loads(r.stdout)
        self.assertEqual(go('authorize',*controls,'--plan-sha256',self.plan_sha,secret=TOKEN+'\n'),{'enabled':True})
        dest=['--output',str(self.output_dir/'approved.zip')]
        self.assertEqual(go('build',*controls,*dest,secret=TOKEN+'\n'),go('verify',*dest))
        self.assertEqual(go('revoke',*controls),{'enabled':False})


if __name__=='__main__':unittest.main(verbosity=2)
