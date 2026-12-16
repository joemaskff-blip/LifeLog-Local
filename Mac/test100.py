import unittest,argparse,json,datetime,hashlib
from unittest.mock import patch
from test080 import api,make,DAY,base,p
m=base.load('memory')
class MemoryTest(unittest.TestCase):
 setUp=base.ArchiveTest.setUp
 def search(self,q='',source='全部',item=None,auto=False):
    return m.run(self.c,self.home,api,argparse.Namespace(day=DAY,item=item,reserve_mib=0,auto=auto),dict(q=q,source=source))
 def test_time(self):
    today=datetime.date(2026,12,15)
    q,src,a,b,h,_=m.intent('昨天上午我看过的关于人工智能的网页','全部',today)
    self.assertEqual((q,src,str(a),b,h),('人工智能','网页',DAY,today,(6,12)))
    self.assertEqual(m.intent('上周的录音','全部',today)[2],today-datetime.timedelta(days=8))
    self.assertEqual(m.intent('上个月','全部',today)[2],datetime.date(2026,11,1))
 def test_semantic(self):
    api.maclog(self.c,[make('note','预约了周三的口腔科，医生建议拔掉智齿。'),make('note','傍晚沿江走了三公里。'),make('web','预约了周三的口腔科')])
    data=self.search('12月14日关于看牙的随记')
    self.assertEqual(data['rows'][0]['reason'],'语义相近')
    self.assertIn('智齿',data['rows'][0]['text'])
    self.assertEqual(self.search('12月13日的随记')['count'],0)
    buf=(self.home/'Memory-BGE1.sqlite3').read_bytes()
    for word in ['看牙','智齿']:self.assertNotIn(word.encode(),buf)
 def test_article(self):
    t='长文内容'*180+'长江三峡'
    api.maclog(self.c,[make('article',t)])
    with patch.object(m,'embed',side_effect=OSError()):
        data=self.search('长江三峡')
        self.assertTrue(data['warning'])
        self.assertIn('长江三峡',data['rows'][0]['text'])
        self.assertEqual(self.search(item=data['rows'][0]['id'])['text'],t)
 def test_media(self):
    p.schema(self.c)
    for kind,text in [('image','熊猫基地'),('voice','海边度假')]:
        e=make('note','');api.maclog(self.c,[e])
        digest=hashlib.sha256(text.encode()).hexdigest()
        ext='.png' if kind=='image' else '.m4a'
        self.c.execute('update items set kind=?,digest=?,ext=? where id=?',(kind,digest,ext,e['id']))
        self.c.execute("insert into local_media values(?,?,'done',?,1,0)",(digest,kind,json.dumps(dict(text=text))))
        self.assertEqual(self.search(text)['rows'][0]['id'],e['id'])
        f=api.raw_path(self.home,digest,ext);f.parent.mkdir(parents=True,exist_ok=True);f.write_bytes(text.encode())
        self.assertEqual(self.search(item=e['id'])['path'],str(f))
        f.write_bytes(b'wrong')
        self.assertFalse(self.search(item=e['id'])['path'])
 def test_increment(self):
    api.maclog(self.c,[make('note','片段编号%d'%i,i) for i in range(31)])
    self.assertEqual(self.search(auto=True)['ready'],24)
    self.assertEqual(self.search(auto=True)['ready'],31)
    with patch.object(m,'embed',wraps=m.embed) as call:
        self.assertEqual(self.search(auto=True)["ready"],31);call.assert_not_called()
    self.c.execute("UPDATE items SET body='新内容'")
    self.assertEqual(self.search('片段编号')['count'],0)
 def test_literal(self):
    api.maclog(self.c,[make('note','昨天看过的网页，版本 10-30')])
    self.assertEqual(self.search('“昨天看过的网页”')['count'],1)
    self.assertEqual(self.search('10-30')['rows'][0]['reason'],'原词匹配')
    self.assertEqual(m.intent('我之前看过哪些网站','全部',datetime.date.today())[:2],('','网页'))
