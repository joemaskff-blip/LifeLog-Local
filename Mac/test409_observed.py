import unittest
from WorkerSource import layers, recap, related_evidence


class Guard(unittest.TestCase):
    def test_single_and_multiple_passive_batches_ignore_free_prose(self):
        row=dict(time='12:00',source='截图',tag='截图',excerpt='保存文件 加入购物车',ids=['a'])
        voice=dict(row,source='录音',excerpt='麦克风有没有声音？',ids=['b'])
        for count in (1,9):
            doc=dict(outline=dict(bands=[dict(entries=[row]*count+[voice],title='午后')]),
                     date='2026-01-01',apps=[],counts={})
            text,parts,_=layers.compile_day(doc,{},lambda _:self.fail(),lambda _:self.fail())
            self.assertIn('麦克风有没有声音？',text)
            self.assertIn('无法确认操作结果',text)
            self.assertIn('「加入购物车」',text)
            self.assertNotIn('购买成功',str(parts))
            self.assertEqual(len(parts),0 if count==1 else 2)

    def test_gap_or_absent_edges_block_remote(self):
        seq=[(0,'Mac','Reader','x'),(80000,'iPhone','RustDesk','a'),(81000,'Mac','Writer','b'),
             (260000,'iPhone','RustDesk','e'),(270000,'Mac','Writer','f'),(310000,'Mac','Reader','g')]
        def render(events,gaps):
            return ''.join(recap.activity(events,[],lambda _: '2026-01-01 00:00:00',related_evidence,gaps)['lines'])
        self.assertIn('远程工具',render(seq,[]))
        for x,gaps in [(seq,[80001]),(seq[1:],[]),(seq[:-1],[])]:
            self.assertNotIn('远程工具',render(x,gaps))

    def test_repo_identity_order_and_device(self):
        days={'2026-01-01':dict(configured={'Fjord':['a','b']},apps={'fjord':'c'}),
              '2026-01-02':dict(apps={'fjord':'d'})}
        def entry(i,title):
            return dict(id=str(i),day='2026-01-02',device='Mac',kind='web',at=i*1000,excerpt=title)
        rows=[entry(3,'Release Fjord 2.0 · org/Fjord'),entry(1,'Release Fjord 1.0 · org/Fjord'),
              entry(2,'GitHub - org/Fjord: example'),entry(4,'Release Fjord 3.0 · other/Fjord'),
              entry(5,'GitHub - org/Fjord-Suffix')]
        obj=recap.project_topic(days,rows)[0]
        self.assertIn('约 1 秒',obj['lines'][0])
        self.assertEqual(obj['refs'][-3:],['1','3','2'])
        rows[2]['device']='iPhone'
        self.assertNotIn('主页',str(recap.project_topic(days,rows)))
