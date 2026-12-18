import unittest,uuid,time,os,sys,datetime,sqlite3,json,subprocess
from pathlib import Path
from unittest.mock import patch
import test060 as base,test070 as older
p=base.proc
api=base.api
DAY='2026-12-14'
def make(kind,body,offset=0):
 return dict(kind=kind,app='news.example.org',body=body,id=str(uuid.uuid4()),at=api.bounds(DAY)[0]+offset)
class FeatureTest(unittest.TestCase):
 setUp=base.ArchiveTest.setUp
 call=older.CenterTest.call
 day=base.ArchiveTest.day
 def seed(self):
  body='社区图书馆周末将举行古籍修复公开课，参与者可以了解传统装帧工艺。'*8
  events=[make('article',body),make('web','图书馆古籍修复公开课\n前台采样 12000 ms',100),make('note','我想报名参加周末的古籍修复公开课。',45000)]
  api.maclog(self.c,events)
  self.call('analyze')
  return self.day(DAY)
 def test_article(self):
  data=self.seed()
  self.assertTrue(data['connections'])
  self.assertEqual(len(api.events(self.c,self.home,DAY,'传统装帧')),1)
  self.assertEqual(data['websites'][0]['ms'],12000)
  self.assertEqual(self.call('center','--day',DAY)['brief']['articles'],1)
  with self.c:self.c.execute('update journal_index set version=1')
  self.call('analyze')
  self.assertEqual(self.c.execute('select version from journal_index').fetchone()[0],p.VERSION)
 def test_cross(self):
  records=[dict(id=str(i),at=10000+60000*i,kind=k,excerpt='图书馆古籍修复公开课') for i,k in enumerate(['article','image','voice','web'])]
  records.append(dict(id='far',at=9999999,kind='image',excerpt='图书馆古籍修复公开课'))
  records.append(dict(id='other',at=10000,kind='image',excerpt='体育比赛时间'))
  result=p.connections(records,api)
  self.assertEqual(set(sum([x['ids'] for x in result],[])),{'0','1','2','3'})
  self.assertTrue(all(x['delta_ms']<=900000 for x in result))
 def test_missing_model(self):
  self.seed()
  with patch.object(p,'model_ready',return_value=False):p.generate(self.home/'Daily',DAY,api,False)
  self.assertIn('未安装',p.brief_status(self.home/'Daily',DAY)['status'])
 def test_cache_stale_preserves(self):
  api.maclog(self.c,[make('note','我想报名参加周末的古籍修复公开课。',45000)]);self.call('analyze');root=self.home/'Daily'
  with patch.object(p,'model_ready',return_value=True),patch.object(p,'infer',return_value='摘要') as model:
   p.generate(root,DAY,api,False);p.generate(root,DAY,api,False)
   self.assertEqual(model.call_count,1)
   api.maclog(self.c,[make('note','补充一条新的随记',99000)])
   self.call('analyze')
   self.assertTrue(p.brief_status(root,DAY)['stale'])
   model.side_effect=InterruptedError()
   p.generate(root,DAY,api,True)
   self.assertEqual(p.brief_status(root,DAY)['text'],'摘要')
   self.assertIn('空闲',p.brief_status(root,DAY)['status'])
 def test_empty(self):
  self.call('analyze','--day',DAY,'--summary-day',DAY)
  self.assertFalse(self.call('center','--day',DAY)['brief']['text'])
 @unittest.skipUnless(p.model_ready(),'模型未就绪')
 def test_inference(self):
  self.seed()
  self.call('analyze','--summary-day',DAY,'--day',DAY)
  result=self.call('center','--day',DAY)['brief']
  self.assertTrue(result['text'],result['status'])
  self.assertIn('古籍',result['text'])
  self.assertNotIn('<|',result['text'])
  self.assertFalse(result['stale'])
  self.assertFalse(any(x.name.startswith('tmp') for x in (self.home/'Daily').iterdir()))
if __name__=='__main__':unittest.main()
