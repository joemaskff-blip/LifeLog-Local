import json,subprocess,sys,uuid,unittest,os
import test060 as base
class CenterTest(unittest.TestCase):
 setUp=base.ArchiveTest.setUp
 day=base.ArchiveTest.day
 def call(self,*args):
  return json.loads(subprocess.check_output([sys.executable,'-IB',base.api.__file__,*args,'--home',str(self.home)]))
 def event(self,kind,body,offset=0):
  return dict(kind=kind,id=str(uuid.uuid4()),app='news.example.org' if kind=='web' else 'Dia',body=body,at=base.api.bounds('2026-12-14')[0]+offset)
 def test_web(self):
  events=[self.event('open',''),self.event('web','示例标题\n前台采样 6000 ms',1),self.event('web','\n前台采样 3000 ms',6001),self.event('close','',12000)]
  self.assertEqual(base.api.maclog(self.c,events),4)
  self.assertEqual(base.api.maclog(self.c,events),0)
  self.call('analyze')
  d=self.day('2026-12-14')
  self.assertEqual(d['foreground_ms'],12000)
  self.assertEqual(d['websites'],[dict(host='news.example.org',ms=9000)])
  status=self.call('center','--day','2026-12-14')
  self.assertEqual(status['web'],d['websites'])
  self.assertEqual(status['dirty'],0)
  self.assertFalse(self.call('center','--day','2026-12-15')['web'])
  self.assertEqual(len(base.api.events(self.c,self.home,'2026-12-14','示例标题')),1)
  self.assertIn('news.example.org',(self.home/'Daily/2026-12-14.md').read_text())
 def test_empty(self):
  self.assertEqual(self.call('center')['records'],0)
  self.assertFalse((self.home/'Daily/Related.json').exists())
 def test_model(self):
  sentences=['今天下午去图书馆阅读一本书','今天下午去图书馆看书','明天出门买水果和蔬菜']
  base.api.maclog(self.c,[self.event('note',v,i) for i,v in enumerate(sentences)])
  self.call('analyze')
  self.assertIsNone(self.call('center')['related'])
  self.call('analyze','--similar')
  report=self.call('center')
  self.assertFalse(report['modelError'])
  pairs=report['related']['pairs']
  self.assertEqual(len(pairs),1)
  self.assertEqual({pairs[0][k]['excerpt'] for k in ('first','second')},set(sentences[:2]))
  f=self.home/'Daily/Related.json';before=f.stat().st_mtime_ns
  self.call('analyze','--similar')
  self.assertEqual(before,f.stat().st_mtime_ns)
if __name__=='__main__':unittest.main()
