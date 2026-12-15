"""Batch A, isolated Linux worker acceptance for LifeLog. Copy next to test060.py.
Run with python3 -B test013_archive.py from Mac/ after populating bundle resources
with WorkerSource/*.py, WorkerSource/timeline.html and Assets/Check.png.
No real data. Native OCR and speech replaced by instrumented fixture adapters;
not a test of recognition quality, OS-level networking, or Swift idle scheduling.
"""
import sys, os, uuid, hashlib, json, unittest, struct, zlib
from pathlib import Path
from collections import Counter
from unittest.mock import patch
import test060 as base
api, proc = base.api,base.proc
DAY="2026-12-14"
T=api.bounds(DAY)[0]+10*3600_000
signals=[]
def net_guard(event,args):
    if event.startswith("socket.") or event in {"os.system","subprocess.Popen"}:
        signals.append(event)
        raise PermissionError("test forbids worker network/external commands: "+event)
def sha(data):return hashlib.sha256(data).hexdigest()
def png(color):
    def chunk(key,buf):return struct.pack(">I",len(buf))+key+buf+struct.pack(">I",zlib.crc32(key+buf))
    return b"\x89PNG\r\n\x1a\n"+chunk(b'IHDR',struct.pack(">IIBBBBB",2,2,8,0,0,0,0))+chunk(b"IDAT",zlib.compress((b"\x00"+bytes([color])*2)*2))+chunk(b"IEND",b'')
class AcceptanceA(unittest.TestCase):
    setUp=base.ArchiveTest.setUp
    runjob=base.ArchiveTest.runjob
    day=base.ArchiveTest.day
    def put(self,name,data,at=T):
        p=self.inbox/name
        p.write_bytes(data.encode() if isinstance(data,str) else data)
        os.utime(p,(at/1000,at/1000));p.chmod(0o400)
    def scan(self):
        return api.ingest(self.c,self.home,self.inbox,automatic=True,review_media=False)
    def snapshot(self):
        return {p.name:(sha(p.read_bytes()),p.stat().st_mtime_ns) for p in self.inbox.iterdir()}
    def test_union_no_close(self):
        rows=[dict(id=str(uuid.uuid5(uuid.NAMESPACE_DNS,kind+name)),kind=kind,app=name,at=T+n*1000)
            for name,kind,n in [('A','open',0),('A','close',300),('NoClose','open',4000)]]
        api.maclog(self.c,rows)
        self.put('open_20261214_100200_000.txt','B|打开|2026-12-14 10:02:00.000')
        self.put('close_20261214_100600_000.txt','B|关闭|2026-12-14 10:06:00.000')
        self.scan();self.runjob()
        data=self.day(DAY)
        self.assertEqual(data['foreground_ms'],360000)
        self.assertEqual({a['app']:a['foreground_ms'] for a in data['apps']},{'A':300000,'B':240000})
        self.assertEqual([a['app'] for a in data['pairing_issues']],['NoClose'])
        self.assertEqual(len(data['events']),5)
        print('A1 union_ms=%d missing=%s'%(data['foreground_ms'],data['pairing_issues']),flush=True)
    def test_midnight_late_arrival(self):
        self.put('open_20261213_235900_000.txt','星河|打开|2026-12-13 23:59:00.000')
        self.scan();self.runjob()
        prev='2026-12-13'
        self.assertEqual(self.day(prev)['foreground_ms'],0)
        self.assertEqual(len(self.day(prev)['pairing_issues']),1)
        self.put('close_20261214_000100_000.txt','星河|关闭|2026-12-14 00:01:00.000')
        self.scan();self.runjob()
        for d in (prev,DAY):
            report=self.day(d)
            self.assertEqual(report['foreground_ms'],60000)
            self.assertEqual(report['pairing_issues'],[])
            self.assertEqual(len(report['external_endpoints']),1)
        print('A2 late closure repaired to 60000 + 60000 ms',flush=True)
    def test_media_provenance_and_states(self):
        src=Path('Assets/Check.png').read_bytes()
        tone=Path('../examples/Phone-synthetic-tone.m4a').read_bytes()
        self.put('IMG_101.png',src,T+1000);self.put('IMG_102.png',src,T+2000)
        self.put('IMG_103.png',png(255),T+3000);self.put('IMG_104.png',png(0),T+4000)
        self.put('voice_20261214_100500_000.m4a',tone)
        self.put('IMG_105.png',b'truncated data');self.put('voice_20261214_101500_000.wav',b'unsupported')
        self.put('note_20261214_101100_000.txt','仅为合成样本：先看记录，不推断动机。')
        before=self.snapshot();self.assertEqual(self.scan()['added'],6)
        states={r[0]:r[1] for r in self.c.execute('SELECT path,state FROM files')}
        self.assertEqual(states['IMG_105.png'],'invalid');self.assertEqual(states['voice_20261214_101500_000.wav'],'invalid')
        calls=Counter()
        def adapter(a,h,x):
            digest=x['digest']
            self.assertEqual(sha(a.raw_path(h,digest,x['ext']).read_bytes()),digest)
            calls[digest]+=1
            if digest==sha(png(0)):raise ValueError('model_unavailable')
            return {'engine':'synthetic-adapter-not-OCR-or-ASR','text':{sha(src):'星河项目，周三整理截图。',sha(tone):'周三回看测试语音。',sha(png(255)):''}[digest]}
        self.runjob(adapter)
        self.assertEqual(self.day(DAY)['media_status'],{'pending':5})
        for _ in range(8):
            if not self.runjob(adapter)['pending']:break
        report=self.day(DAY)
        self.assertEqual(report['media_status'],{'done':3,'no_text':1,'failed':1})
        self.assertEqual(len(report['media']),4);self.assertEqual(len(report['events']),6)
        self.assertEqual(report['media']['image:'+sha(png(0))]['problem'],'model_unavailable')
        self.assertEqual(set(calls.values()),{1})
        self.assertEqual(len(api.events(self.c,self.home,DAY,'周三')),3)
        self.assertEqual(len(api.events(self.c,self.home,DAY,'星河项目')),2)
        lives={e['id']:e for e in report['events']}
        for e in report['extracts']:
            event=lives[e['id']]
            evidence=report['media'].get(event.get('media_ref'),{}).get('text') or event['body']
            self.assertIn(e['excerpt'],evidence)
            self.assertEqual(e['at'],event['at'])
            self.assertEqual(sha((self.inbox/event['source']).read_bytes()),event['digest'])
            self.assertEqual(sha(api.raw_path(self.home,event['digest'],event['ext']).read_bytes()),event['digest'])
        self.assertEqual(len(report['extracts']),4)
        self.assertIn("No inferred intent",report['handling'])
        root=self.home/'Daily'
        self.assertIn('未经人工校对',(root/(DAY+'.md')).read_text())
        original=sha((root/(DAY+'.json')).read_bytes())
        self.assertEqual(self.c.execute('SELECT signature FROM journal_index').fetchone()[0],original)
        for _ in range(3):
            self.assertEqual(self.scan()['added'],0);self.runjob(adapter)
            self.assertEqual(sha((root/(DAY+'.json')).read_bytes()),original)
        self.assertEqual(before,self.snapshot())
        self.assertFalse(signals)
        print('A3',json.dumps(dict(inbox=states,media=report['media_status'],extracts=len(report['extracts']),adapter_calls=sum(calls.values()),replays=3,network_or_child_attempts=signals),ensure_ascii=False),flush=True)
    def test_unrecognized_nonmatching_extension_visible(self):
        self.put('future_record.xyz',b'opaque-test')
        self.put('extra.unsupported',b'cannot be an event')
        self.put('.DS_Store',b'hidden')
        (self.inbox/'subdir').mkdir()
        (self.inbox/'link.abc').symlink_to(self.inbox/'future_record.xyz')
        with patch.object(api,'inspect_input',side_effect=AssertionError('unsupported content read')), \
             patch.object(api.os,'open',side_effect=AssertionError('unexpected content open')):
            self.assertEqual(self.scan()['added'],0)
            self.assertEqual(self.scan()['added'],0)
        self.runjob()
        diagnostics=api.report(self.c,self.home,DAY)
        self.assertEqual(diagnostics['problemCount'],2)
        self.assertEqual(proc.center(self.c,self.home,api,DAY)['storage']['unsupported'],2)
        self.assertEqual(diagnostics['problems'][0]['state'],'unsupported')
        self.assertIn('2',diagnostics['problems'][0]['detail'])
        self.assertEqual(diagnostics['total'],0)
        self.assertNotIn('future_record.xyz',str(diagnostics))
        self.assertNotIn('future_record.xyz',str([tuple(r) for r in self.c.execute('SELECT * FROM files')]))
        self.assertEqual((self.inbox/'future_record.xyz').read_bytes(),b'opaque-test')
        self.put('note_20261214_112211_000.txt','独立测试样本')
        self.assertEqual(self.scan()['added'],1)
        self.assertEqual(api.report(self.c,self.home,DAY)['problemCount'],2)
        old=self.inbox
        self.inbox=old.parent/'new_inbox';self.inbox.mkdir()
        self.put('note_20261214_112212_000.txt','新目录样本')
        self.assertEqual(self.scan()['added'],1)
        self.assertEqual(api.report(self.c,self.home,DAY)['problemCount'],0)
        print('A4 unsupported=2 anonymized, no payload reads, next valid event ingested, folder switch clears alert',flush=True)
if __name__=='__main__':
    sys.addaudithook(net_guard)
    unittest.main(verbosity=2)
