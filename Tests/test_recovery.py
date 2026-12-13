import hashlib, json, sqlite3, unittest
from pathlib import Path
from unittest.mock import patch
from test_queue import Case, L, PNG, point, T

class Recovery(Case):
    def test_legacy_media_read_only_check_and_restore(self):
        # Reproduce a legacy receipt without changing a production database.
        self.put("IMG_old.png",PNG[:8])
        with patch.object(L,'check_media_structure'):
            self.assertEqual(self.scan()['added'],1)
        path=next((self.home/'Objects').rglob('*.png'))
        self.assertEqual(L.audit(self.db,self.home)['faults'],1)
        self.assertEqual(self.rows()['problems'][0]['state'],'format')
        self.assertEqual(path.read_bytes(),PNG[:8])
        saved=self.call('backup')
        copy=self.root/'copy'
        L.restore(Path(saved['output']),copy)
        with L.database(copy) as db:self.assertEqual(L.audit_status(db)['faults'],1)

    def test_hold_survives_interruption_and_backup(self):
        broken=[{'kind':'broken','note':'synthetic-only'}]
        self.stage(broken)
        self.stage([point('note',T,text='正常')])
        with patch.object(L,'ack_batch',side_effect=RuntimeError('interrupted')):
            with self.assertRaises(RuntimeError):L.drain(self.db,self.home,quarantine=True)
        self.assertEqual(L.held_count(self.db),1)
        self.assertEqual(self.call('hold-batches')['held'],1)
        self.assertEqual(self.call('drain')['blocked'],0)
        self.assertEqual(self.rows()['total'],1)
        self.assertEqual(self.call('retry-held'),{'recovered':0,'held':1})
        saved=self.call('backup')
        copy=self.root/'new'
        L.restore(Path(saved['output']),copy)
        with L.database(copy) as db:
            self.assertEqual(json.loads(db.execute("SELECT payload FROM held_batches").fetchone()[0]),broken)

    def test_hold_failure_does_not_ack(self):
        self.stage([{}])
        with patch.object(L,'hold_batch',side_effect=sqlite3.OperationalError("disk full")):
            with self.assertRaises(sqlite3.OperationalError):L.drain(self.db,self.home,quarantine=True)
        self.assertEqual(self.call('drain')['blocked'],1)

    def test_valid_retry_once(self):
        payload=json.dumps([point('note',T,text='recoverable')]).encode()
        L.hold_batch(self.db,1,payload)
        self.assertEqual(self.call('retry-held'),{'held':0,'recovered':1})
        self.assertEqual(self.call('retry-held')['recovered'],0)
        self.assertEqual(self.rows()['total'],1)

    def test_changed_payload_not_replayed(self):
        L.hold_batch(self.db,1,b'{}')
        with self.db:
            self.db.execute('UPDATE held_batches SET payload=?',(json.dumps([point('note',T)]).encode(),))
        self.assertEqual(self.call('retry-held'),{'held':1,'recovered':0})
        self.assertEqual(self.rows()['total'],0)

    def test_disconnected_worker_refuses_plaintext_creation(self):
        db=self.root/'unmounted'/'Unlocked'/'Records'
        import subprocess,sys
        script=Path(__file__).resolve().parents[1]/'Core/lifelog.py'
        result=subprocess.run([sys.executable,'-I','-B',str(script),'list','--home',str(db),'--vault-id','stale'],capture_output=True)
        self.assertNotEqual(result.returncode,0)
        self.assertFalse(db.exists())
