import unittest,json,os
from unittest.mock import patch
import test060 as base
from test080 import make,api,p,DAY
layers=p.layers
class LayersTest(unittest.TestCase):
 setUp=base.ArchiveTest.setUp
 ingest=base.ArchiveTest.ingest
 runjob=base.ArchiveTest.runjob
 day=base.ArchiveTest.day
 def seed(self,n=17):
  rows=[make('note','我想记录第%d条阅读计划'%i,i*1000) for i in range(n)]
  api.maclog(self.c,rows);self.runjob()
  return self.day(DAY)
 def test_all_and_increment(self):
  doc=self.seed(17)
  cache={};calls=[]
  def calc(v):calls.append(v);return '模拟摘要'+layers.hashed(v)[:6]
  _,parts,key=layers.compile_day(doc,cache,calc,lambda x:None)
  self.assertEqual(sum(len(r['ids']) for r in parts),17)
  self.assertEqual(len(calls),4)
  layers.compile_day(doc,cache,calc,lambda x:None)
  self.assertEqual(len(calls),4)
  doc['outline']['bands'][0]['entries'][0]['excerpt']='更正第一条'
  self.assertNotEqual(layers.compile_day(doc,cache,calc,lambda x:None)[2],key)
  self.assertEqual(len(calls),6)
 def test_recursion(self):
  doc=self.seed(82)
  calls=[]
  def calc(v):
   self.assertLessEqual(len(v.get('parts',v.get('entries',[]))),6)
   calls.append(v)
   return '分段结果'+str(len(calls))
  _,parts,_=layers.compile_day(doc,{},calc,lambda x:None)
  self.assertEqual(len(parts),14)
  self.assertEqual(len(calls),18)
 def test_resume(self):
  self.seed()
  root=self.home/'Daily'
  with patch.object(p,'model_ready',return_value=True),patch.object(p,'infer',return_value='分段保存测试') as model:
   for i in range(1,5):
    p.generate(root,DAY,api,True)
    self.assertEqual(model.call_count,i)
   self.assertEqual(p.brief_status(root,DAY)['processed'],3)
   self.assertEqual(p.brief_status(root,DAY)['text'],'分段保存测试')
   self.assertTrue((root/('Review-'+DAY+'.md')).exists())
 def test_slots_and_merge(self):
  rows=[make('web','相同网页标题',t) for t in [0,5000,14400000]]
  api.maclog(self.c,rows);self.runjob()
  o=self.day(DAY)['outline']
  self.assertEqual([o['total'],o['groups'],o['merged'],len(o['bands'])],[3,2,1,2])
 def test_missing_and_near_duplicates(self):
  text=''.join('课程项目计划%d，'%i for i in range(100))
  rows=[make('image',x,i*15000) for i,x in enumerate([text,text+'A',''])]
  o=layers.outline(dict(period=api.bounds(DAY),sessions=[],events=rows,media={}))
  self.assertEqual((o['merged'],o['missing'],o['groups']),(1,1,1))
 def test_preview_readonly(self):
  path=self.inbox/'IMG_3030.png'
  path.write_bytes((base.Path(api.__file__).parent/'Check.png').read_bytes())
  os.utime(path,(946684800,946684800))
  self.ingest();self.runjob();self.runjob(lambda *a:dict(text='识别模拟'))
  now=api.now()
  with self.c:self.c.execute("UPDATE items SET flags='',first_seen=?",(now-31*p.DAY,))
  row=self.c.execute('SELECT digest,ext FROM items').fetchone()
  obj=api.raw_path(self.home,*row)
  before=[(f.stat().st_mtime_ns,f.read_bytes()) for f in [obj,path]]
  self.c.execute('PRAGMA query_only=ON')
  result=layers.storage(self.c,now)
  self.assertEqual(result[0]['eligible'],1)
  self.assertEqual(result[0]['bytes'],obj.stat().st_size)
  self.assertEqual(layers.storage(self.c,now-2*p.DAY)[0]['eligible'],0)
  self.assertEqual(before,[(f.stat().st_mtime_ns,f.read_bytes()) for f in [obj,path]])
  self.c.execute('PRAGMA query_only=OFF')
  with self.c:self.c.execute("UPDATE items SET flags='待审核'")
  self.assertEqual(layers.storage(self.c,now)[0]['eligible'],0)
 def test_cleanup_output(self):
  self.assertEqual(p.clean_output('</think>\n今天整理了课程笔记。 [end of text]'),'今天整理了课程笔记。')
  with self.assertRaises(ValueError):p.clean_output('<think>模拟无效输出')
 def test_source(self):
  import subprocess,sys
  doc=self.seed(1)
  cmd=[sys.executable,'-IB',api.__file__,'center','--home',str(self.home),'--item',doc['events'][0]['id'],'--day']
  self.assertEqual(json.loads(subprocess.check_output(cmd+[DAY]))['text'],doc['events'][0]['body'])
  self.assertNotEqual(subprocess.run(cmd+['2026-12-15'],capture_output=True).returncode,0)
if __name__=='__main__':unittest.main()
