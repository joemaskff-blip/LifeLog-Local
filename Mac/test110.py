import argparse,datetime,unittest,json
from test080 import api,make,DAY,base,p
a=base.load('atlas');m=a.memory
class AtlasTest(unittest.TestCase):
 setUp=base.ArchiveTest.setUp
 def request(self,mode,**kw):
    args=argparse.Namespace(day=DAY,auto=False,item=None,reserve_mib=0)
    return (m if mode=='search' else a).run(self.c,self.home,api,args,dict(mode=mode,**kw))
 def test_range(self):
    q,s,x,y,h,_=m.intent('12月12日至14日晚上随记和网页','全部',datetime.date(2026,12,15))
    self.assertEqual((q,s,str(x),str(y),h),('','随记+网页','2026-12-12','2026-12-15',(18,24)))
    self.assertRaises(ValueError,m.intent,'12月14日至12月9日','全部',datetime.date.today())
 def test_link(self):
    items=[make('note','我想和张三讨论 Atlas 项目，研究人工智能'),make('article','人工智能的发展',-7*86400000)]
    api.maclog(self.c,items)
    topic=next(b for b in self.request('topics')['blocks'] if '人工智能' in b['title'])
    self.assertEqual(len(topic['refs']),2)
    self.assertIn('张三',str(self.request('cards')))
    r=self.request('period',key='周 2026-12-14')
    self.assertIn('上期 1 条',str(r));self.assertIn('建议核对',str(r))
    self.assertIn('月 2026-12',r['options'])
    n=self.c.total_changes;self.request('period');self.assertEqual(n,self.c.total_changes)
 def test_review(self):
    e=make('note','我觉得苹果很好');api.maclog(self.c,[e])
    for state in ['隐藏','排除']:
        self.assertFalse(self.request('review',state=state,key=e['id'])['count'])
        self.assertFalse(self.request('search')['count'])
    self.request('review',state='纠正',key=e['id'],q='橙子')
    self.assertEqual(self.request('search',q='“橙子”')['count'],1)
    self.assertEqual(self.c.execute('select body from items').fetchone()[0],e['body'])
    self.request('review',state='',key=e['id'])
    self.assertIn('用户观点',str(self.request('cards')))
 def test_duplicates(self):
    es=[make('web','标题\n前台采样 %s ms'%i,i) for i in [10,20]]
    api.maclog(self.c,es)
    r=self.request('search')
    self.assertEqual((r['count'],len(r['rows'][0]['copies'])),(1,1))
    arg=argparse.Namespace(day=DAY,item=es[0]['id'])
    self.assertEqual(m.run(self.c,self.home,api,arg,{})['nearby'][0]['id'],es[1]['id'])
 def test_vision(self):
    p.schema(self.c);e=make('note','');api.maclog(self.c,[e])
    self.c.execute("update items set kind='image',digest=?,ext='.png'",('a'*64,))
    self.c.execute("insert into local_media values(?,'image','done',?,1,0)",('a'*64,json.dumps(dict(text='',visual_hypotheses=[dict(label='cat',confidence=.9)]))))
    self.assertIn('视觉推测',str(self.request('search',q='“猫”')))
 def test_session(self):
    api.maclog(self.c,[make('open',''),make('close','',60000)])
    self.assertIn('1.0 分钟',str(self.request('period')))
