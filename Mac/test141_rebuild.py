"""Synthetic test of staging/rollback for the derived vector index only."""
import array
import contextlib
import importlib.util
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

spec=importlib.util.spec_from_file_location('test141_worker',Path(__file__).parent/'WorkerSource'/'memory.py')
memory=importlib.util.module_from_spec(spec)
spec.loader.exec_module(memory)


def packed(n=1):
    return array.array('f',[float(n)]+[0.0]*511).tobytes()


class RebuildSafety(unittest.TestCase):
    def setUp(self):
        t=tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.home=Path(t.name)
        root=self.home/'model'
        root.mkdir()
        for name in ('Embed','model.onnx','vocab.txt'):
            (root/name).write_text('synthetic test only')
        use=patch.object(memory,'MODEL',root)
        use.start()
        self.addCleanup(use.stop)
        self.index=self.home/'Memory-BGE1.sqlite3'
        self.old={b'old':packed(9)}
        with contextlib.closing(sqlite3.connect(self.index)) as c, c:
            c.execute('create table vectors(k blob primary key,v blob not null) without rowid')
            c.executemany('insert into vectors values (?,?)',self.old.items())
        self.parts={b'one':'first',b'two':'second',b'three':'third'}

    def live(self):
        with contextlib.closing(sqlite3.connect(self.index)) as c:
            return dict(c.execute('select k,v from vectors'))

    def run_step(self,batch=2,start=False,guard=None,available=lambda _:1<<30):
        return memory.rebuild_step(self.home,self.parts,batch,0,available,guard,start)

    def test_failure_retry_publishes_only_complete(self):
        data=[packed(),packed(2),packed(3)]
        with patch.object(memory,'embed',side_effect=[OSError('mock failed engine'),data[:2],data[2:]]) as calls:
            self.assertIn('继续',self.run_step(start=True))
            self.assertEqual(self.live(),self.old)
            self.assertIn('2/3',self.run_step())
            self.assertEqual(self.live(),self.old)
            self.assertIn('完成',self.run_step())
            self.assertEqual(self.live(),dict(zip(self.parts,data)))
        self.assertEqual([len(c.args[0]) for c in calls.call_args_list],[2,2,1])
        self.assertIsNone(self.run_step())

    def test_low_space_bad_vector_and_yield_do_not_replace(self):
        with patch.object(memory,'embed',side_effect=AssertionError('must not invoke model')):
            self.assertIn('可用空间',self.run_step(start=True,available=lambda _:0))
        self.assertEqual(self.live(),self.old)
        with patch.object(memory,'embed',return_value=[packed(float('nan')),packed()]):
            self.assertIn('保留现有索引',self.run_step(start=True))
        self.assertEqual(self.live(),self.old)
        self.parts={bytes([i]):str(i) for i in range(11)}
        checkpoint=[0]
        def guard():
            checkpoint[0]+=1
            if checkpoint[0]>1:raise InterruptedError('mock user activity')
        with patch.object(memory,'embed',side_effect=lambda ts:[packed() for _ in ts]) as embed:
            self.assertIn('保留现有索引',self.run_step(start=True,batch=11,guard=guard))
            self.assertEqual(self.live(),self.old)
            self.assertIn('完成',self.run_step(batch=11))
            self.assertEqual(set(self.live()),set(self.parts))
            self.assertEqual([len(c.args[0]) for c in embed.call_args_list],[6,5])

    def test_new_model_discards_staged_vectors_not_live(self):
        with patch.object(memory,'embed',return_value=[packed(2),packed(3)]):
            self.assertIn('2/3',self.run_step(start=True))
        (memory.MODEL/'model.onnx').write_text('replace synthetic test model')
        with patch.object(memory,'embed',return_value=[packed(4)]):
            self.assertIn('1/3',self.run_step(batch=1))
        self.assertEqual(self.live(),self.old)
        with patch.object(memory,'embed',return_value=[packed(5),packed(6)]):
            self.assertIn('完成',self.run_step())
        self.assertEqual(self.live(),dict(zip(self.parts,[packed(4),packed(5),packed(6)])))

    def test_correction_or_exclusion_reuses_only_retained_chunks(self):
        with patch.object(memory,'embed',return_value=[packed(2),packed(3)]):
            self.assertIn('2/3',self.run_step(start=True))
        del self.parts[b'two']
        self.parts[b'corrected']='changed evidence'
        with patch.object(memory,'embed',return_value=[packed(4),packed(5)]) as embed:
            self.assertIn('完成',self.run_step())
            embed.assert_called_once_with(['third','changed evidence'])
        self.assertEqual(self.live(),{b'one':packed(2),b'three':packed(4),b'corrected':packed(5)})


if __name__=='__main__':
    unittest.main()
