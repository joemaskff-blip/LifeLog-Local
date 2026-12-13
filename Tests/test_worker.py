from pathlib import Path
import base64, contextlib, datetime, hashlib, json, os, shutil, sqlite3, subprocess, sys, tempfile, time, unittest, uuid
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'Core'))
import lifelog as L
DAY='2025-01-15'
T=L.bounds(DAY)[0]+19*3600000
PNG=base64.b64decode('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII=')
def point(kind,at,app='示例',text=''):
    return dict(id=str(uuid.uuid4()),at=at,app=app,kind=kind,body=text)
class Tests(unittest.TestCase):
    def setUp(self):
        self.stack=contextlib.ExitStack()
        self.addCleanup(self.stack.close)
        self.root=Path(self.stack.enter_context(tempfile.TemporaryDirectory()))
        self.home=self.root/'home'
        self.inbox=self.root/'phone'
        self.inbox.mkdir()
        self.db=self.stack.enter_context(L.database(self.home))
    def put(self,name,content):
        p=self.inbox/name
        p.write_bytes(content if isinstance(content,bytes) else content.encode())
        os.utime(p,(T/1000,)*2)  # Keep screenshot mtimes on the queried Beijing day.
        return p
    def add(self,t,kind='open',app='示例相册',suffix='',body=None):
        tag=L.local(t).strftime(L.FORMAT)[:-3]
        text=body or f'{app} |{L.TITLE[kind]}|{L.string_at(t)[:23].replace("T"," ")}'
        return self.put(kind+'_'+tag+suffix+'.txt',text)
    def scan(self,**kwargs):return L.ingest(self.db,self.home,self.inbox,**kwargs)
    def rows(self):return L.report(self.db,self.home,DAY)
    def call(self,*args,data=''):
        proc=subprocess.run([sys.executable,'-I','-B',str(ROOT/'Core/lifelog.py'),*args,'--home',str(self.home),'--day',DAY],capture_output=True,input=data,text=True,encoding='utf8')
        self.assertEqual(proc.returncode,0,proc.stderr)
        return json.loads(proc.stdout)
    def test_example_milliseconds(self):
        self.add(T+123456)
        self.scan()
        row=self.rows()['rows'][0]
        self.assertEqual((row['app'],row['when']),('示例相册','2025-01-15T19:02:03.456+08:00'))
    def test_chinese_formats(self):
        self.add(T+240830,body="示例相册 |打开|2025年1月15日 19:04")
        self.add(T+365203,body="示例相册 |打开|2025年1月15日 星期三 19:06:05 +0800")
        self.scan()
        self.assertEqual([x['at'] for x in self.rows()['rows']],[T+365203,T+240830])
        self.assertEqual(L.parse_date("2025-01-15 11:00:00 +0000")[0],T)
    def test_rescan_after_rename(self):
        a=self.add(T);self.assertEqual(self.scan()['added'],1)
        a.rename(a.with_name(a.stem+" 2.txt"))
        self.assertEqual(self.scan()['added'],0)
        self.assertEqual(self.scan(recheck=True)['added'],0)
        self.assertEqual(self.rows()['total'],1)
    def test_late(self):
        self.add(T+4884,'close');self.scan()
        self.assertEqual(self.rows()['unpaired'],1)
        self.add(T);self.scan()
        self.assertEqual((self.rows()['coverage'],self.rows()['unpaired']),(4884,0))
    def test_1ms_overlap(self):
        self.add(T);self.add(T+2000,app='聊天');self.add(T+2001,'close');self.add(T+3000,'close','聊天')
        self.scan()
        self.assertEqual((self.rows()['coverage'],self.rows()['unpaired']),(3000,0))
        self.assertEqual(len(self.rows()['stats']),2)
    def test_missing(self):
        self.add(T);self.add(T+5000,app='聊天');self.add(T+20000,'close');self.scan()
        self.assertEqual((self.rows()['coverage'],self.rows()['unpaired']),(0,3))
    def test_gap(self):
        L.maclog(self.db,[point("open",T),point("gap",T+50),point("close",T+90)])
        self.assertEqual(self.rows()['coverage'],0)
    def test_two_devices(self):
        self.add(T);self.add(T+20000,'close');self.scan()
        L.maclog(self.db,[point('open',T+5000),point('close',T+30000)])
        self.assertEqual(self.rows()['coverage'],30000)
    def test_midnight(self):
        t=L.bounds(DAY)[1]
        self.add(t-100);self.add(t+700,'close');self.scan()
        self.assertEqual(self.rows()['coverage'],100)
        self.assertEqual(L.sessions(self.db,'2025-01-16')['coverage'],700)
    def test_waiting(self):
        p=self.add(T);os.utime(p,None)
        self.put('.IMG_457.png.icloud','a')
        self.assertEqual(self.scan()['added'],0)
        self.assertEqual(self.rows()['problemCount'],2)
        os.utime(p,(time.time()-5,)*2)
        (self.inbox/'.IMG_457.png.icloud').unlink()
        self.assertEqual(self.scan()['added'],1)
        self.assertEqual(self.rows()['problemCount'],0)
    def test_invalid_and_symlink(self):
        self.add(T,body='A|关闭|2025-01-15 19:00:00')
        self.put("IMG_7654.png",b'fake')
        self.put("close_abc.txt",'x')
        (self.inbox/"IMG_004.png").symlink_to(self.put('other',PNG))
        self.assertEqual(self.scan()['added'],0)
        self.assertEqual(self.rows()['problemCount'],3)
    def test_batch_limits(self):
        for i in range(10):self.add(T+i)
        self.assertEqual(self.scan(limit=4),{"added":4,"remaining":6})
        self.assertEqual(self.scan(limit=10)['added'],6)
    def test_original_immutable(self):
        p=self.add(T);first=p.read_bytes();self.scan()
        self.add(T,app='另一应用');self.scan(recheck=True)
        self.assertEqual(self.rows()['total'],2)
        self.assertTrue(any('变更' in r['flags'] for r in self.rows()['rows']))
        self.assertTrue(any(first==Path(r['path']).read_bytes() for r in self.rows()['rows']))
    def test_backup_reopen_restore(self):
        self.add(T);img=self.put("IMG_11.png",PNG);os.utime(img,(T/1000,)*2);self.scan()
        dest=Path(L.backup(self.db,self.home)['output'])
        fresh=self.root/'restored';shutil.copytree(dest,fresh)
        with L.database(fresh) as db:
            self.assertEqual(L.report(db,fresh,DAY)['total'],2)
            self.assertEqual(db.execute('select count(*) from items').fetchone()[0],2)
            for d,e in db.execute('select digest,ext from items'):
                self.assertEqual(hashlib.sha256(L.raw_path(fresh,d,e).read_bytes()).hexdigest(),d)
    def test_corruption_and_repair(self):
        self.add(T);self.scan()
        p=Path(self.rows()['rows'][0]['path']);p.write_bytes(b'x'*p.stat().st_size)
        with self.assertRaises(ValueError):L.backup(self.db,self.home)
        self.scan(recheck=True)
        self.assertTrue(L.backup(self.db,self.home)['output'])
    def test_daily_missing(self):
        self.add(T);self.scan()
        Path(self.rows()['rows'][0]['path']).unlink()
        self.assertEqual(L.export_day(self.db,self.home,DAY)['missing'],1)
    def test_cli_and_escaping(self):
        note=point('note',T,text='今天看「原话」% <img src=x onerror="alert(1)">')
        for _ in range(2):self.call('log',data=json.dumps([note]))
        self.assertEqual(len(self.call('list','--query',data="原话")['rows']),1)
        self.assertEqual(len(self.call('list','--query',data="' OR 1=1")['rows']),0)
        self.assertEqual(self.call('list')['total'],1)
        dest=Path(self.call('daily')['output'])
        self.assertNotIn('<img src=x',(dest/'Timeline.html').read_text())
        self.assertEqual(json.loads((dest/'events.jsonl').read_text())['body'],note['body'])
        self.assertFalse((dest/'INCOMPLETE').exists())
    def test_legacy_ocr_is_still_searchable(self):
        self.put("IMG_11.png",PNG);self.put("IMG_12.png",PNG)
        self.call("scan","--inbox",str(self.inbox))
        item=self.call("list","--all-days")["rows"][0]["id"]
        self.db.execute("INSERT INTO texts VALUES(?,?,?)",(item,"合成识别结果","Apple Vision"))
        self.db.commit()
        self.call("ocr-control","--ocr-control","resume")
        rows=self.call("list","--query","--all-days",data="合成 识别")["rows"]
        self.assertEqual([(r["id"], r["recognized"]) for r in rows],[(item,"合成识别结果")])
        self.assertEqual(len(list((self.home/'Objects').rglob('*.png'))),1)
    def test_notify_voice_share(self):
        self.put('notify_20250115_190000_001.txt','示例通信|通知触发|2025-01-15 19:00:00.001')
        self.put('voice_20250115_190000_003.m4a',(ROOT/'examples/Phone-synthetic-tone.m4a').read_bytes())
        self.put('share_20250115_190000_002.txt','https://example.org/')
        self.assertEqual(self.scan()['added'],3)
        self.assertEqual(self.rows()['coverage'],0)
    def test_cannot_nest(self):
        with self.assertRaises(ValueError):L.ingest(self.db,self.home,self.root)
    def test_pages(self):
        L.maclog(self.db,[point("note",T+i) for i in range(102)])
        self.assertTrue(self.rows()['more'])
        self.assertEqual(len(L.report(self.db,self.home,DAY,offset=100)['rows']),2)
    def test_empty_day(self):
        self.assertEqual(self.rows()['total'],0)
        dest=Path(L.export_day(self.db,self.home,DAY)['output'])
        self.assertIn('成交情况未知',(dest/'Daily.md').read_text())
