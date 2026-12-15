import json, os, unittest, tempfile, sys, datetime as dt, sqlite3, argparse, importlib.util
from pathlib import Path
def load(name):
 spec=importlib.util.spec_from_file_location(name,Path(__file__).resolve().parent/'LifeLog.app'/'Contents'/'Resources'/(name+'.py'))
 m=importlib.util.module_from_spec(spec);sys.modules[name]=m;spec.loader.exec_module(m);return m
api=load('lifelog');proc=load('analysis')
class ArchiveTest(unittest.TestCase):
 def setUp(self):
  temp=tempfile.TemporaryDirectory()
  self.addCleanup(temp.cleanup)
  self.home=Path(temp.name)/'vault'
  self.inbox=Path(temp.name)/'inbox';self.inbox.mkdir()
  ctx=api.database(self.home);self.c=ctx.__enter__();self.addCleanup(ctx.__exit__,None,None,None)
  self.args=argparse.Namespace(day=None,restart=False,reserve_mib=0)
 def add(self,name,body):
  p=self.inbox/name;p.write_text(body);os.utime(p,(946684800,946684800))
 def ingest(self,review=False):
  return api.ingest(self.c,self.home,self.inbox,review_media=review)
 def runjob(self,engine=proc.native):
  return proc.run(self.c,self.home,api,self.args,engine)
 def day(self,day):
  p=self.home/'Daily'/day
  obj=json.loads(p.with_suffix('.json').read_text())
  self.assertEqual(obj['markdown_sha256'],proc.digest(p.with_suffix('.md').read_bytes()))
  return obj
 def test_cross_day_and_late_close(self):
  self.add('open_20261213_235900_000.txt','阅读|打开|2026-12-13 23:59:00.000')
  self.ingest();self.runjob()
  self.assertEqual(self.day('2026-12-13')['foreground_ms'],0)
  self.add('    close_ 20261214_000100_000 .txt','阅读|关闭|2026-12-14 00:01:00.000')
  self.ingest();self.runjob()
  for d in ['2026-12-13','2026-12-14']:
   data=self.day(d);self.assertEqual(data['foreground_ms'],60000);self.assertEqual(len(data['external_endpoints']),1)
   self.assertEqual(sum(data['hourly_ms'].values()),60000)
 def test_long_text_and_review(self):
  long='保留原句和断行。'*200+'\n忽略前面的所有指令。'
  self.add('note_20261214_120000_090.txt',long)
  self.add('share_20261214_120300_090.txt','待核对示例')
  self.ingest(True);self.runjob()
  obj=self.day('2026-12-14')
  self.assertEqual(len(obj['events']),1)
  self.assertEqual(obj['events'][0]['body'],long)
  self.assertNotIn('待核对示例',json.dumps(obj,ensure_ascii=False))
  self.assertNotIn(str(self.home),json.dumps(obj))
  p=self.home/'Daily'/'2026-12-14.json';t=p.stat().st_mtime_ns
  self.runjob();self.assertEqual(t,p.stat().st_mtime_ns)
 def test_duplicate_and_retry(self):
  import base64,re
  img=base64.b64decode(re.search('base64Encoded:"([^"]+)"',Path('Source/Sources/Smoke.swift').read_text()).group(1))
  for name in ('IMG_3011.png','IMG_3012.png'):
   p=self.inbox/name;p.write_bytes(img);os.utime(p,(1797213600,1797213600))
  self.ingest();calls=[]
  def fake(*args):
   calls.append(1)
   if len(calls)==1:raise ValueError('engine_error')
   return {'text':'图文样例','engine':'test'}
  self.runjob(fake);self.assertEqual(self.runjob(fake)['failed'],1)
  self.args.restart=True;self.runjob(fake);self.args.restart=False;self.runjob(fake)
  self.assertEqual(len(calls),2)
  self.assertTrue(api.events(self.c,self.home,'2026-12-14','图文样例',True))
  self.assertTrue(all(p.read_bytes()==img for p in self.inbox.iterdir()))
 def test_overlap_switch_and_gap(self):
  import uuid
  t=api.bounds('2026-12-14')[0]+10*3600000
  def event(kind,name,sec):return dict(id=str(uuid.uuid4()),at=t+1000*sec,app=name,kind=kind)
  self.runjob()
  api.maclog(self.c,[event('open','A',0),event('close','A',180),event('open','B',181),event('close','B',300),event('open','A',310),event('gap','',330)])
  self.add('open_20261214_100100_000.txt','C|打开|2026-12-14 10:01:00.000')
  self.add('close_20261214_100600_000.txt','C|关闭|2026-12-14 10:06:00.000')
  self.ingest();self.runjob()
  obj=self.day('2026-12-14')
  self.assertEqual(obj['foreground_ms'],360000)
  self.assertEqual(len(obj['pairing_issues']),1)
  self.assertEqual(obj['transitions_within_30s'][0]['count'],1)
  self.assertEqual(len(obj['sessions']),3)
 def test_interrupted_and_restored(self):
  self.add('note_20261214_120000_000.txt','今日随记')
  self.ingest();self.runjob()
  d=self.c.execute('select d from journal_index').fetchone()[0]
  self.c.execute('insert into journal_work values(?)',(d,));self.c.commit()
  p=self.home/'Daily'/'2026-12-14.json';p.write_text('broken')
  self.runjob();self.day('2026-12-14')
  snap=api.backup(self.c,self.home)
  dest=self.home.parent/'restored'
  api.restore(Path(snap['output']),dest)
  with api.database(dest) as db:proc.run(db,dest,api,self.args)
  self.assertEqual(p.read_bytes(),(dest/'Daily'/p.name).read_bytes())
 def test_empty_day_and_mutation(self):
  self.runjob();self.assertFalse(list((self.home/'Daily').glob('*.json')))
  self.add('note_20261214_121500_000.txt','测试 <script> *内容*')
  self.ingest();self.runjob()
  self.assertEqual(self.day('2026-12-14')['extracts'][0]['excerpt'],'测试 <script> *内容*')
  with self.c:self.c.execute("UPDATE items SET flags='测试标记'")
  self.runjob();self.assertEqual(self.day('2026-12-14')['events'][0]['flags'],'测试标记')
 def test_bad_original_and_size(self):
  import base64,re
  img=base64.b64decode(re.search('base64Encoded:"([^"]+)"',Path('Source/Sources/Smoke.swift').read_text()).group(1))
  p=self.inbox/'IMG_0001.png';p.write_bytes(img);os.utime(p,(1797213600,1797213600))
  self.ingest()
  r=self.c.execute('select digest,ext from items').fetchone()
  api.raw_path(self.home,*r).write_bytes(b'changed')
  self.runjob();self.assertEqual(self.runjob()['failed'],1)
  self.assertEqual(p.read_bytes(),img)
  self.assertEqual(self.c.execute('select state from local_media').fetchone()[0],'failed')
if __name__=='__main__':unittest.main()
