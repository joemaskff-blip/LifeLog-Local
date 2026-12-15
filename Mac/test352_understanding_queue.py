"""Durable incremental work for new/late evidence, old corrections and OCR."""
import unittest
from WorkerSource import understanding_queue as p
import test320_understandings as base

api=base.api
TABLE=p.TABLE


class DirtyQueue(unittest.TestCase):
    setUp=base.Understanding.setUp
    item=base.Understanding.item
    worker=base.Understanding.worker
    write=base.Understanding.write

    def test_new_old_late_and_ocr_are_reindexed_without_full_sweep(self):
        original=self.item('note','我认为最早的记录尚未核。',when=5000)
        old_image=self.item('image','',when=6000)
        self.assertTrue(self.write('knowledge_refresh',limit=16)['cycle_complete'])
        payload=self.worker(dict(mode='understand_source',ref=old_image))
        with api.database(self.home) as con:
            con.execute("""CREATE TABLE local_media(hash TEXT,kind TEXT,state TEXT,payload TEXT,
                            PRIMARY KEY(hash,kind))""")
            con.execute("CREATE TABLE ll_review(id TEXT PRIMARY KEY,state TEXT,correction TEXT)")
        # Discover late-created source producers and rearm them, retaining originals.
        self.assertTrue(self.write('knowledge_refresh',limit=16)['cycle_complete'])
        with api.database(self.home) as con:
            con.execute("INSERT INTO local_media VALUES(?, 'image','done',?)",
                        (payload['raw']['object_sha256'],'{"text":"我不认为样本值是真的。"}'))
            con.execute("INSERT INTO ll_review VALUES(?,'纠正','我现在不打算采用最早的记录。')",(original,))
        near=self.item('note','我打算先注意最近的材料。',when=1800000000000)
        late=self.item('note','我不确认这是一条后来导入的旧材料。',when=1_000)
        self.assertEqual(self.c.execute(f'SELECT count(*) FROM {TABLE}').fetchone()[0],4)
        self.assertEqual(self.write('knowledge_refresh',limit=1)['changed'],1)
        self.assertEqual(self.worker(dict(mode='understand_source',ref=late))['understanding']['revision'],1)
        out=self.write('knowledge_refresh',limit=16)
        self.assertEqual(out,dict(scanned=3,changed=3,cycle_complete=True))
        for ref in (old_image,original):
            self.assertEqual(self.worker(dict(mode='understand_source',ref=ref))['understanding']['revision'],2)
        self.assertEqual(self.worker(dict(mode='understand_source',ref=near))['understanding']['revision'],1)
        self.assertEqual(self.c.execute("SELECT count(*) FROM items").fetchone()[0],4)

    def test_retry_backoff_preserves_next_valid_record_and_restarts(self):
        good=self.item('note','我计划核对合成资料。')
        bad=self.item('note','我计划制造一条合成错误。')
        now=[0];seen=[]
        def callback(ref):
            seen.append(ref)
            if ref==bad:raise ValueError('a bad synthetic record')
            return dict(changed=True)
        for tick in range(4):
            with api.database(self.home) as c:
                result=p.sweep(c,16,now[0],callback)
                if tick==0:
                    self.assertEqual(result['deferred'],1)
                    self.assertEqual(set(seen),{good,bad})
                    self.assertEqual(p.sweep(c,16,1,callback)['scanned'],0)
                row=c.execute(f"SELECT attempts,failed,due FROM {TABLE} WHERE ref=?",(bad,)).fetchone()
                self.assertEqual(row[0],tick+1)
                now[0]=row[2]
        self.assertEqual(row[1],1)
        with api.database(self.home) as c:c.execute("UPDATE items SET body='修复了合成材料' WHERE id=?",(bad,))
        with api.database(self.home) as c:
            self.assertEqual(p.sweep(c,16,now[0],lambda _:dict(changed=True))['changed'],1)

    def test_hook_absence_refuses_old_projection_and_repairs_incrementally(self):
        ref=self.item('note','我计划星期一开始。')
        self.write('knowledge_refresh',limit=2)
        with api.database(self.home) as c:
            c.execute("DROP TRIGGER ll_understanding_dirty_hook_items_update_v2")
            c.execute("UPDATE items SET body='我不打算星期一开始。' WHERE id=?",(ref,))
        self.assertEqual(self.worker(dict(mode='knowledge_timeline'))['items'],[])
        self.assertEqual(self.write('knowledge_refresh',limit=2)['changed'],1)
        self.assertEqual(self.worker(dict(mode='understand_source',ref=ref))['understanding']['revision'],2)


if __name__=='__main__':unittest.main()
