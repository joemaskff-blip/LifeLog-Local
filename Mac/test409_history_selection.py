"""Offline protocol tests. No inference scores used as accuracy measurements."""
import unittest
from WorkerSource import related_evidence as r

def pic(i, name='KiwiDesk', detail=None, day='2026-12-10'):
    body=detail or ('报告格式校对' if i%2 else '自定义导出目录')
    return dict(id=str(i),day=day,kind='image',at=i*200000,excerpt='\n'.join([
        name,body,'如果目录已存在则跳过','询问输出位置','选择文件','默认设置']))

class History(unittest.TestCase):
    def test_named_options_need_independent_appearance_and_score(self):
        x,y=pic(1),pic(2)
        for z in [pic(2,'CedarDesk'),pic(2,'OneDrive'),pic(2,''),
                  dict(y,at=x['at']+8000),dict(y,excerpt=x['excerpt']+'\n20:11')]:
            self.assertFalse(r.pairs([x,z],[[0,1,98]]))
        self.assertFalse(r.pairs([x,y],[]))
        self.assertFalse(r.pairs([x,y],[[1,0,54]]))
        out=r.pairs([x,y],[[0,1,79]])
        self.assertEqual(len(out),1)
        self.assertIn('KiwiDesk',out[0]['reason'])
        self.assertIn('不能确定',out[0]['reason'])

    def test_chinese_names_and_revocation(self):
        rows=[pic(i,'工作区：星辰研发文档') for i in range(1,4)]
        pairs=r.pairs(rows,[[0,1,70],[1,2,80]])
        self.assertEqual(len(pairs),1)
        self.assertIn('星辰研发文档',pairs[0]['reason'])
        self.assertFalse(r.pairs(rows[:1],[]))

    def test_old_pair_not_buried_and_stable(self):
        recent='2026-12-16'
        rows=[pic(1),pic(2)]+[pic(i,'',day=recent,detail='近期拍摄景观不同位置'+str(i)) for i in range(3,10)]
        chosen,m=r.choose(rows,{recent})
        self.assertTrue({'1','2'}<={v['id'] for v in chosen})
        self.assertEqual((chosen,m),r.choose(rows[::-1],{recent}))
        self.assertLessEqual(len(chosen),32)
        self.assertLessEqual(m['selected_sources']['image'],16)

    def test_same_dialog_is_not_a_project(self):
        a,b=pic(1,'ChatGPT'),pic(2,'ChatGPT')
        self.assertFalse(r.pairs([a,b],[[1,0,99]]))
        self.assertFalse(r.shared_config(pic(1,'KiwiDesk\nNorthRiver'),pic(2,'KiwiDesk\nNorthRiver')))

    def test_repeated_trigger_and_minute_burst_not_new_observations(self):
        a,b=pic(1,''),pic(2,'')
        a['excerpt']='城市资讯客户端 已打开\n未命名'
        b['excerpt']='城市资讯客户端 已打开\n快捷方式'
        self.assertFalse(r.pairs([a,b],[[0,1,92]]))
        a.update(kind='voice',at=0,excerpt='我这会儿正在收拾背包')
        b.update(kind='voice',at=3000,excerpt='这会儿正在收拾背包呀')
        self.assertFalse(r.pairs([a,b],[[0,1,98]]))

    def test_reserved_nonweb_counterpart_does_not_require_spare_recent_quota(self):
        recent='2026-12-16'
        rows=[pic(i,'',day=recent,detail='独立的城市观察材料'+str(i)) for i in range(3,10)]
        rows.extend([dict(pic(1),excerpt='北岭自然教育课程表'),dict(pic(2),kind='web',day=recent,excerpt='北岭自然教育课程报名')])
        sel,_=r.choose(rows,{recent})
        self.assertTrue({'1','2'}<={x['id'] for x in sel})
