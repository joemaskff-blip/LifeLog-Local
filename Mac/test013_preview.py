"""Synthetic, read-only policy tests. No system library, iCloud or model access."""
import hashlib
import importlib.util
from pathlib import Path
import sqlite3
import unittest

root = Path(__file__).parent
worker = root / 'LifeLog.app/Contents/Resources/layers.py'
if not worker.exists():
    worker = root / 'WorkerSource/layers.py'
spec = importlib.util.spec_from_file_location('preview_layers', worker)
layers = importlib.util.module_from_spec(spec)
spec.loader.exec_module(layers)

NOW = 1_800_000_000_000
DAY = 86_400_000

class PreviewPolicy(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(':memory:')
        self.addCleanup(self.db.close)
        self.db.executescript("""
            CREATE TABLE items(kind TEXT, digest TEXT, ext TEXT, at INTEGER,
                               first_seen INTEGER, flags TEXT);
            CREATE TABLE local_media(hash TEXT, kind TEXT, state TEXT,
                                     PRIMARY KEY(hash,kind));
            CREATE TABLE object_bytes(digest TEXT, ext TEXT, size INTEGER,
                                      PRIMARY KEY(digest,ext));
            CREATE TABLE objects(digest TEXT, ext TEXT, status TEXT,
                                 UNIQUE(digest,ext));
        """)

    def seed(self, kind, tag, age=1000, first=None, refs=1, flags='',
             state='done', health='ok', length=100):
        # Positive age = milliseconds beyond a fixed retention limit.
        cutoff = NOW - (30 if kind == 'image' else 90)*DAY
        digest = hashlib.sha256((kind + tag).encode()).hexdigest()
        ext = 'png' if kind == 'image' else 'm4a'
        for _ in range(refs):
            self.db.execute('INSERT INTO items VALUES (?,?,?,?,?,?)',
                            (kind,digest,ext,cutoff-age,
                             cutoff-(age if first is None else first),flags))
        if state is not None:
            self.db.execute('INSERT INTO local_media VALUES(?,?,?)',(digest,kind,state))
        if length is not None:
            self.db.execute('INSERT INTO object_bytes VALUES(?,?,?)',(digest,ext,length))
        if health is not None:
            self.db.execute('INSERT INTO objects VALUES(?,?,?)',(digest,ext,health))

    def preview(self):
        self.db.commit()
        self.db.execute('PRAGMA query_only=ON')
        before = list(self.db.iterdump())
        try:
            result = layers.storage(self.db, NOW)
            self.assertEqual(result, layers.storage(self.db, NOW))
            self.assertEqual(result, layers.storage(self.db, NOW))
            self.assertEqual(before, list(self.db.iterdump()))
        finally:
            self.db.execute('PRAGMA query_only=OFF')
        return result

    def test_boundary_and_first_seen(self):
        for kind in ('image','voice'):
            self.seed(kind,'exact',age=0)
            self.seed(kind,'younger',age=-1000)
            self.seed(kind,'old',age=1000,length=501)
            self.seed(kind,'newlyImported',first=-1000)
            self.seed(kind,'newEvent',age=-1000,first=1000)
        self.seed('open','notMedia')
        self.seed('close','notMedia')
        result = self.preview()
        self.assertEqual([(r['kind'],r['days']) for r in result],[('截图',30),('录音',90)])
        for r in result:
            self.assertEqual((r['count'],r['size'],r['eligible'],r['bytes']),(5,901,1,501))

    def test_held_objects_and_shared_refs(self):
        for kind in ('image','voice'):
            self.seed(kind,'shared',refs=2)
            self.seed(kind,'flag',flags='待审核')
            self.seed(kind,'error',state='failed')
            self.seed(kind,'blank',state='no_text')
            self.seed(kind,'pending',state=None)
        for r in self.preview():
            self.assertEqual((r['count'],r['size'],r['eligible'],r['bytes']),(5,500,0,0))

    def test_same_object_linked_by_another_kind_still_blocks(self):
        self.seed('image', 'old')
        self.db.execute("""INSERT INTO items
            SELECT 'share',digest,ext,at,first_seen,flags FROM items WHERE kind='image'""")
        row = self.preview()[0]
        self.assertEqual(row['count'], 1)
        self.assertEqual(row['eligible'], 0)
        self.assertEqual(row['exclusions'], [dict(reason='多次引用',count=1)])

    def test_stale_recognition_never_overrides_damage(self):
        for kind in ('image','voice'):
            for status in ('unknown','missing','damaged','error','format',None):
                self.seed(kind,'health'+str(status),health=status)
            self.seed(kind,'missingSize',length=None)
            self.seed(kind,'zero',length=0)
        for r in self.preview():
            self.assertEqual((r['count'],r['size'],r['eligible'],r['bytes']),(8,600,0,0))

    def test_reason_balance_and_fail_closed_gate(self):
        for kind in ('image','voice'):
            self.seed(kind,'ordinary')
            self.seed(kind,'hold',flags='待审核')
            self.seed(kind,'edge',age=0)
            self.seed(kind,'damaged',health='damaged')
            self.seed(kind,'shared',refs=2)
            self.seed(kind,'unreadable',state='no_text')
            self.seed(kind,'fault',state='failed')
            self.seed(kind,'waiting',state=None)
        for r in self.preview():
            self.assertFalse(r['deleteAllowed'])
            self.assertEqual(r['blocked'],r['count'])
            self.assertIn('独立备份恢复',r['gate'])
            self.assertEqual((r['expired'],r['eligible'],r['bytes']),(7,1,100))
            self.assertEqual({x['reason']:x['count'] for x in r['exclusions']},
                            {k:1 for k in ['有审核标记','未超过保留期','原件状态异常或未校验',
                                            '多次引用','未取得文字','识别失败','识别未完成']})
            self.assertEqual(sum(x['count'] for x in r['exclusions'])+r['eligible'],r['count'])

if __name__ == '__main__':
    unittest.main()
