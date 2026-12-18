"""Synthetic title provenance and rejection cases, without fake model scores."""
import unittest
from WorkerSource import related_evidence as r


def web(i, text, day='2026-12-10'):
    return dict(id=str(i), at=i*120000, kind='web', excerpt=text, day=day)


first='【音频】《Hidden Riverstone》｜Clara Hart 著 第1章'
second='Riverstone in Winter | Clara Hart [Hart, Clara] | Book Catalog'


class Works(unittest.TestCase):
    def test_visible_days_and_caps(self):
        rows=[web(1,first),web(2,first),web(3,first,'2026-12-11'),web(4,second)]
        rows.extend(web(i,'首页 天气预报热门城市公告 '+str(i),'2026-12-12') for i in range(5,95))
        def calc(items):
            chosen,m=r.choose(items,{'2026-12-12'})
            self.assertLessEqual(m['selected_sources']['web'],8)
            return r.pairs(chosen,[])
        pairs=calc(rows)
        self.assertEqual(pairs,calc(rows[::-1]))
        self.assertEqual(len(pairs),1)
        self.assertIn('2 个归档日',pairs[0]['reason'])
        self.assertIsNone(pairs[0]['score'])
        self.assertNotIn('2 个归档日',calc(rows[:2]+rows[3:])[0]['reason'])
        self.assertFalse(calc(rows[:3]+rows[4:]))

    def test_exclusions(self):
        for title in (first,second.replace('Hart','Barr'),second.replace('Riverstone','Treetops'),
                      second.replace('Hart, Clara','Barr, Clara'),
                      second.replace('Riverstone in Winter','Hidden Riverstone Revised'),
                      'Riverstone in Summer | Clara Hart 著 第2章',
                      'Riverstone in Winter | Clara Hart | Search results',
                      'Riverstone in Winter | Clara Hart'):
            with self.subTest(title=title):
                self.assertFalse(r.pairs([web(1,first),web(2,title)],[]))
        self.assertFalse(r.pairs([web(1,first),dict(web(2,second),at=120001)],[]))

    def test_chinese(self):
        x='《海岸观测：春季》｜李小林 著'
        y='海岸观测：冬季 | 李小林 | 出版社'
        self.assertEqual(len(r.pairs([web(1,x),web(2,y)],[])),1)
        self.assertFalse(r.pairs([web(1,x),web(2,y.replace('李小林','李小青'))],[]))
