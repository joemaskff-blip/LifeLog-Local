"""CP40-R2 idle work limits, sparse history and actual child cancellation."""
import sqlite3,subprocess,sys,time,unittest
from WorkerSource import memory,understanding_queue as q

class Offscreen(unittest.TestCase):
    def test_sparse_then_dense(self):
        c=sqlite3.connect(':memory:')
        c.executescript(f"""CREATE TABLE items(id TEXT PRIMARY KEY,kind TEXT);
          CREATE TABLE {q.MODEL_META}(id INTEGER PRIMARY KEY,cursor TEXT,seeded INTEGER);
          INSERT INTO {q.MODEL_META} VALUES(1,'',0);
          CREATE TABLE {q.MODEL_TABLE}(ref TEXT PRIMARY KEY,kind TEXT,first_seq,last_seq,
          offset,pages,missing,due,attempts,state DEFAULT 'pending',reason,owner);""")
        c.executemany('INSERT INTO items VALUES(?,?)',[(str(10000+i),'open' if i<450 else 'note') for i in range(519)])
        for done,total in [(False,32),(False,64),(True,69),(True,69)]:
            self.assertEqual(q.model_seed(c),done)
            self.assertEqual(c.execute(f'SELECT count(*) FROM {q.MODEL_TABLE}').fetchone()[0],total)
        c.close()

    def test_interrupt_child(self):
        start=time.monotonic()
        def guard():
            if time.monotonic()-start>.15:raise InterruptedError()
        with self.assertRaises(InterruptedError):
            memory.idle_run([sys.executable,'-I','-B','-c','import time;time.sleep(15)'],
                            guard=guard,timeout=4,stdout=subprocess.PIPE)
        self.assertLess(time.monotonic()-start,2)

    def test_pipe_retry(self):
        data=b'x'*200000
        result=memory.idle_run([sys.executable,'-I','-B','-c','import time,sys;time.sleep(.35);sys.stdout.buffer.write(sys.stdin.buffer.read())'],
                               guard=lambda:None,input=data,timeout=5,stdout=subprocess.PIPE,check=True)
        self.assertEqual(result.stdout,data)
