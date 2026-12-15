"""CP12 read-only bridge policy, lifecycle and privacy tests on synthetic disposable data."""
import contextlib
import fcntl
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import unittest
import uuid
from unittest.mock import patch
import test060 as base

PATH=Path(__file__).resolve().parents[1]/'Tools'/'local_vault_read.py'
spec=importlib.util.spec_from_file_location('local_vault_read',PATH)
mod=importlib.util.module_from_spec(spec);spec.loader.exec_module(mod)
api,worker=base.api,base.proc
DAY='2026-12-14'
TOKEN='z'*43
WRONG='f'*43


class LocalReadTest(unittest.TestCase):
    setUp=base.ArchiveTest.setUp
    add=base.ArchiveTest.add

    def fixture(self):
        lab=self.home.parent.resolve(strict=True)
        self.vault=lab/'TestVault';self.vault.mkdir(mode=0o700)
        mount=self.vault/'Unlocked';mount.mkdir(mode=0o700)
        self.store=mount/'Records';self.store.mkdir(mode=0o700)
        self.control=lab/'Control';self.control.mkdir(mode=0o700)
        ident=uuid.uuid4().hex.encode()
        self.put(self.vault/'Identity',ident)
        self.put(self.store/'.lifelog-id',ident)
        self.put(self.vault/'.synthetic-local-read',mod.SYNTHETIC)
        self.put(self.vault/'.synthetic-session',uuid.uuid4().hex.encode())
        self.add('note_20261214_100000_000.txt','SYNTHETIC-SECRETS-DO-NOT-EXPORT')
        self.add('note_20261214_120000_000.txt','Hidden synthetic text')
        self.add('note_20261214_123000_000.txt','Excluded synthetic text')
        self.add('note_20261214_130000_000.txt','Pending synthetic text')
        with api.database(self.store) as con:
            self.assertEqual(api.ingest(con,self.store,self.inbox)['added'],4)
            con.executescript('create table ll_review(id text primary key,state text,correction text)')
            con.execute("insert into ll_review select id,'隐藏','' from items where body='Hidden synthetic text'")
            con.execute("insert into ll_review select id,'排除','' from items where body='Excluded synthetic text'")
            con.execute("update items set flags='待审核' where body='Pending synthetic text'")
            con.commit()
            worker.run(con,self.store,api,base.argparse.Namespace(day=None,restart=False,reserve_mib=0))
        (self.store/'LifeLog.sqlite3').chmod(0o600)
        self.now=[1000.0]
        self.gate=mod.Gate(self.control,mod.VaultGuard(self.vault,'synthetic'),lambda:self.now[0])

    def put(self,f,b):
        f.write_bytes(b);f.chmod(0o600)

    def grant(self):
        self.gate.grant(TOKEN,mod.date(DAY),mod.date(DAY),{'note','voice'},120)

    def query(self,request=None,tick=True):
        if tick:self.now[0]+=2
        return self.gate.query(request if request is not None else dict(day=DAY,token=TOKEN))

    def fingerprint(self,root):
        return sorted((str(f.relative_to(root)),hashlib.sha256(f.read_bytes()).hexdigest(),f.stat().st_mtime_ns)
                      for f in root.rglob('*') if f.is_file())

    def test_default_off_and_scope_privacy(self):
        self.fixture()
        with self.assertRaises(mod.GateDenied):self.query()
        self.grant()
        before=self.fingerprint(self.vault)
        out=self.query()
        self.assertEqual(out,dict(schema=mod.OUT,day=DAY,records=[dict(kind='note',count=1),dict(kind='voice',count=0)],total=1))
        for req in (dict(day=DAY,token=WRONG),dict(day='2026-12-15',token=TOKEN),
                    dict(day=DAY,token=TOKEN,path='/not-permitted'),dict(day=DAY,token=TOKEN,kinds=['image']),
                    dict(day=DAY,token=TOKEN,sql='SELECT 1'),dict(day=DAY,token=TOKEN,kinds=['note','note'])):
            with self.assertRaises(mod.GateDenied):self.query(req)
        self.assertEqual(before,self.fingerprint(self.vault))
        audit=(self.control/'audit.ndjson').read_text()
        for line in audit.splitlines():
            self.assertEqual(set(json.loads(line)),{'at','operation','result'})
        for value in (TOKEN,WRONG,'SYNTHETIC-SECRETS',str(self.vault),DAY):
            self.assertNotIn(value,audit)
            self.assertNotIn(value,json.dumps(out) if value!=DAY else '')

    def test_expiry_revocation_and_session(self):
        self.fixture();self.grant()
        self.assertEqual(self.query()['total'],1)
        self.now[0]+=121
        with self.assertRaises(mod.GateDenied):self.query()
        self.grant();self.gate.revoke()
        with self.assertRaises(mod.GateDenied):self.query()
        self.grant()
        self.put(self.vault/'.synthetic-session',uuid.uuid4().hex.encode())
        with self.assertRaises(mod.GateDenied):self.query()
        self.grant()
        (self.vault/'Unlocked').rename(self.vault/'Locked')
        with self.assertRaises(mod.GateDenied):self.query()

    def test_inflight_revoke_and_audit_failure(self):
        self.fixture();self.grant()
        real=self.gate.count
        def revoke(*args):
            result=real(*args);self.gate.revoke()
            return result
        with patch.object(self.gate,'count',side_effect=revoke),self.assertRaises(mod.GateDenied):self.query()
        self.grant()
        with patch.object(self.gate,'audit',side_effect=OSError()),self.assertRaises(mod.GateDenied):self.query()

    def test_lock_and_review_changes_after_audit_suppress_stale_counts(self):
        self.fixture();self.grant()
        audit=self.gate.audit
        def hide(*args):
            audit(*args)
            if args[0]=='allowed':
                with api.database(self.store) as db:
                    db.execute("UPDATE items SET flags='待审核' WHERE body='SYNTHETIC-SECRETS-DO-NOT-EXPORT'")
                    db.commit()
        with patch.object(self.gate,'audit',side_effect=hide),self.assertRaises(mod.GateDenied):
            self.query()

        self.grant()
        def lock(*args):
            audit(*args)
            if args[0]=='allowed':(self.vault/'Unlocked').rename(self.vault/'Locked')
        with patch.object(self.gate,'audit',side_effect=lock),self.assertRaises(mod.GateDenied):
            self.query()

    def test_correction_after_audit_withholds_stale_archive_count(self):
        self.fixture();self.grant()
        self.assertEqual(self.query()['total'],1)
        audit=self.gate.audit
        def correct(result,*args):
            audit(result,*args)
            if result=='allowed':
                with api.database(self.store) as db:
                    db.execute("""INSERT OR REPLACE INTO ll_review
                        SELECT id,'纠正','合成修订内容' FROM items
                        WHERE body='SYNTHETIC-SECRETS-DO-NOT-EXPORT'""")
        with patch.object(self.gate,'audit',side_effect=correct), self.assertRaises(mod.GateDenied):
            self.query()
        self.assertEqual(self.query()['total'],0)
        for term in ('合成修订内容','SYNTHETIC-SECRETS',TOKEN):
            self.assertNotIn(term,(self.control/'audit.ndjson').read_text())

    def test_rate_lock_and_corrupt_archive(self):
        self.fixture();self.grant()
        self.query()
        with self.assertRaises(mod.GateDenied):self.query(tick=False)
        with contextlib.closing(os.fdopen(mod.private_fd(self.control/'query.lock',os.O_RDWR),'r+b')) as competing:
            fcntl.flock(competing,fcntl.LOCK_EX|fcntl.LOCK_NB)
            with self.assertRaises(mod.GateDenied):self.query()
        (self.store/'Daily'/(DAY+'.md')).write_text('fault-injected derived archive only')
        with self.assertRaises(mod.GateDenied):self.query()

    def test_stdio_schema_and_generic_denial(self):
        self.fixture()
        cmd=[sys.executable,'-IB',str(PATH)]
        options=['--control',str(self.control.resolve()),'--vault-root',str(self.vault.resolve()),'--synthetic']
        def call(action,raw='',extra=()):
            return subprocess.run(cmd+[action,*options,*extra],input=raw,text=True,capture_output=True,timeout=5)
        denied=call('query','{"token":"not-logged","token":"also-not-logged"}\n')
        self.assertEqual((denied.returncode,json.loads(denied.stdout),denied.stderr),(1,{'error':'local_read_denied'},''))
        grant=call('grant',TOKEN+'\n',('--from-day',DAY,'--through-day',DAY,'--kind','note'))
        self.assertEqual((grant.returncode,json.loads(grant.stdout)),(0,{'enabled':True}))
        query=call('query',json.dumps(dict(token=TOKEN,day=DAY,kinds=['note']))+'\n')
        self.assertEqual(query.returncode,0,query.stdout)
        self.assertEqual(json.loads(query.stdout)['records'],[dict(kind='note',count=1)])
        self.assertNotIn(TOKEN,grant.stdout+query.stdout)
        self.assertEqual(call('revoke').returncode,0)

    def test_root_alias_policy(self):
        self.fixture()
        alias=self.vault.parent/'Alternate'
        alias.symlink_to(self.vault,target_is_directory=True)
        self.assertEqual(mod.fixed_dir(self.vault),self.vault)
        with self.assertRaises(mod.GateDenied):mod.VaultGuard(alias,'synthetic')
        cabinet=self.vault/'Unlocked'
        cabinet.rename(self.vault/'Other')
        cabinet.symlink_to(self.vault/'Other',target_is_directory=True)
        with self.assertRaises(mod.GateDenied):self.gate.guard.check()

    @unittest.skipUnless(sys.platform=='darwin','requires a macOS system path alias')
    def test_native_tmp_alias_is_narrow(self):
        import tempfile
        with tempfile.TemporaryDirectory(dir='/tmp') as temp:
            canonical=Path(temp).resolve(strict=True)
            self.assertEqual(mod.fixed_dir(temp),canonical)
            child=canonical/'Another'; child.mkdir(mode=0o700)
            alias=canonical/'Link'; alias.symlink_to(child,target_is_directory=True)
            with self.assertRaises(mod.GateDenied):mod.fixed_dir(Path(temp)/'Link')

    def test_replaced_vault_or_control_directory_fails_closed(self):
        self.fixture();self.grant()
        prior=self.control.with_name('PriorControl')
        self.control.rename(prior);self.control.mkdir(mode=0o700)
        with self.assertRaises(mod.GateDenied):self.gate.check_control()
        self.control.rmdir();prior.rename(self.control)
        prior=self.vault.with_name('PriorVault')
        self.vault.rename(prior);self.vault.mkdir(mode=0o700)
        for child in prior.iterdir():child.rename(self.vault/child.name)
        with self.assertRaises(mod.GateDenied):self.gate.guard.check()

    def test_live_requires_macos_and_active_real_mount(self):
        self.fixture()
        guard=mod.VaultGuard(self.vault,'live',os.getpid())
        with self.assertRaises(mod.GateDenied):guard.check()


if __name__=='__main__':unittest.main(verbosity=2)
