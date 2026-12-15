import test060 as base
import json, subprocess, sys, os, unittest
class CommandTest(unittest.TestCase):
 setUp=base.ArchiveTest.setUp
 add=base.ArchiveTest.add
 ingest=base.ArchiveTest.ingest
 day=base.ArchiveTest.day
 def analyze(self,*args):
  return json.loads(subprocess.check_output([sys.executable,'-I','-B',base.api.__file__,'analyze','--home',str(self.home),*args]))
 def test_backfill(self):
  self.add('note_20261213_121212_123.txt','第一天')
  self.add('note_20261214_121212_123.txt','第二天')
  self.ingest()
  self.analyze('--day','2026-12-14')
  self.assertFalse((self.home/'Daily/2026-12-13.json').exists())
  self.assertEqual(self.analyze()['remaining'],0)
  self.assertEqual(self.day('2026-12-13')['events'][0]['body'],'第一天')
 def test_media(self):
  p=self.inbox/'IMG_3030.png'
  p.write_bytes((base.Path(base.api.__file__).parent/'Check.png').read_bytes())
  os.utime(p,(1797213600,1797213600))
  self.ingest()
  self.assertTrue(self.analyze()['pending'])
  self.assertFalse(self.analyze()['pending'])
  self.assertEqual(self.c.execute('SELECT count(*) FROM local_media').fetchone()[0],1)
 def test_shortcut(self):
  for name in ('note_.txt','note_-2.txt','note_20261214_152200_001.txt','note_20261214_152200_001-2.txt'):
   self.add(name,'不同口述' if '001-2' in name else '相同口述')
  self.ingest();self.ingest()
  self.assertEqual(self.c.execute("SELECT COUNT(*) FROM items WHERE kind='note'").fetchone()[0],4)
if __name__=='__main__':unittest.main()
