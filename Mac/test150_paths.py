"""Portable phase 0.15 evidence-path/IPC checks with synthetic inputs only."""
import argparse
import contextlib
import hashlib
import importlib.util
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
import uuid

W=Path(__file__).resolve().parent/'WorkerSource'


def load(name):
    spec=importlib.util.spec_from_file_location(name,W/(name+'.py'))
    result=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(result)
    return result


api,atlas=load('lifelog'),load('atlas')
DAY='2026-12-15'
D=api.bounds(DAY)[0]


class PathEvidence(unittest.TestCase):
    def setUp(self):
        dest=tempfile.TemporaryDirectory()
        self.addCleanup(dest.cleanup)
        self.home=Path(dest.name)/'vault'
        ctx=api.database(self.home)
        self.c=ctx.__enter__()
        self.addCleanup(ctx.__exit__,None,None,None)
        atlas.daily.schema(self.c)

    def item(self,tag,kind='article',when=-360000,*,text='星河项目 · 本地验收',
             precision='ms',origin='Mac',flags='',device=None):
        ident=str(uuid.uuid5(uuid.NAMESPACE_URL,'lifelog-015-fixture/'+tag))
        image=kind=='image'
        media=image or kind=='voice'
        api.maclog(self.c,[dict(id=ident,kind='note' if media else kind,at=D+when,
                               app='synthetic.invalid' if kind in ('article','web') else '',
                               body='' if media else text)])
        dev=device or ('iPhone' if media else 'Mac')
        with self.c:
            self.c.execute('update items set device=?,kind=?,precision=?,origin=?,flags=? where id=?',
                           (dev,kind,precision,origin,flags,ident))
            if media:
                digest=hashlib.sha256(tag.encode()).hexdigest()
                self.c.execute('update items set digest=?,ext=? where id=?',(digest,'.png' if image else '.m4a',ident))
                self.c.execute('insert into local_media values(?,?,"done",?,1,0)',
                               (digest,kind,json.dumps(dict(text=text))))
        return ident

    def path(self):
        self.c.commit()
        before=list(self.c.iterdump())
        self.c.execute('PRAGMA query_only=ON')
        try:
            args=argparse.Namespace(day=DAY,reserve_mib=0,auto=False)
            # Disk-space telemetry is intentionally live and can change while
            # another CI test/process runs. Pin just this external input;
            # compare the complete report and the untouched database.
            with patch.object(api,'available',return_value=4096<<20):
                output=atlas.run(self.c,self.home,api,args,dict(mode='paths',key=DAY))
                self.assertEqual(output,atlas.run(self.c,self.home,api,args,dict(mode='paths',key=DAY)))
            self.assertEqual(output['free'],4096)
            self.assertEqual(before,list(self.c.iterdump()))
            self.assertIsNone(self.c.execute("select 1 from sqlite_master where name='ll_cards'").fetchone())
        finally:
            self.c.execute('PRAGMA query_only=OFF')
        return output

    def test_cross_midnight_cross_device_sequence(self):
        article=self.item('read',when=-360000)
        image=self.item('copy',kind='image',when=-60000,origin='正文')
        voice=self.item('say',kind='voice',when=300000,origin='文件名')
        out=self.path()
        self.assertEqual(out['path_summary']['window'],['2026-12-14',DAY])
        self.assertEqual(out['count'],2)
        self.assertEqual(out['path_summary']['chains'],
                         [dict(anchor='星河',relation='ordered',refs=[article,image,voice])])
        self.item('pastA',when=-7200000,text='绿芒项目 · 旧材料')
        self.item('pastI',kind='image',when=-3600000,origin='正文',text='绿芒项目 · 旧材料')
        self.assertEqual(self.path()['count'],2)  # Unconnected previous-day path stays out.
        # Across midnight with the first downstream event in the selected date.
        with self.c:
            self.c.execute('update items set at=? where id=?',(D+60000,image))
        out=self.path()
        self.assertEqual({tuple(e['refs']) for e in out['path_summary']['edges']},
                         {(article,image),(image,voice)})
        self.assertTrue(all(e['relation']=='ordered' for e in out['path_summary']['edges']))
        self.assertEqual(out['path_summary']['cross_device_clock_sync'],'unknown')
        self.assertTrue(any('跨设备时钟未核' in b['label'] for b in out['blocks']))
        self.assertIn('非因果',out['blocks'][1]['label'])
        self.assertIn('缺少记录不等于未发生',out['blocks'][0]['text'])

    def test_named_project_tracks_learning_note_without_claiming_cause(self):
        article=self.item('learn-source',when=-120000,text='沙洲项目：本地学习材料')
        note=self.item('learn-note',kind='note',when=20000,text='沙洲项目：学习笔记')
        alien=self.item('same-topic',kind='note',when=50000,text='星河项目：学习材料')
        result=self.path()['path_summary']
        self.assertEqual([e['refs'] for e in result['edges']],[[article,note]])
        self.assertEqual(result['projects'],
                         [dict(anchor='沙洲',source_kinds=['article','note'],
                               observed_days=['2026-12-14',DAY],refs=[article,note],
                               basis='matching_name_in_observed_content',causal_relation='unknown')])
        self.assertNotIn(alien,str(result))

    def test_unknown_and_conflicting_clocks_never_imply_order(self):
        a=self.item('dateA',when=-2000)
        i=self.item('dateI',kind='image',when=1000,precision='unknown',origin='文件修改时间',
                    flags='拍摄时间待核实')
        v=self.item('dateV',kind='voice',when=2000,origin='文件名')
        out=self.path()
        self.assertEqual({tuple(e['refs']) for e in out['path_summary']['edges']},{(a,i),(i,v)})
        self.assertTrue(all(e['relation']=='related' for e in out['path_summary']['edges']))
        self.assertEqual(out['path_summary']['chains'][0]['relation'],'related')
        self.assertIn('时间未核',out['blocks'][1]['text'])
        with self.c:
            # Same recorded second has overlapping possible time; not ordered.
            self.c.execute("update items set at=?,precision='sec',origin='正文',flags='' where id=?",(D+2000,i))
            self.c.execute("update items set at=?,precision='sec',origin='正文' where id=?",(D+2500,v))
        edges=self.path()['path_summary']['edges']
        by_ref={tuple(e['refs']):e['relation'] for e in edges}
        self.assertEqual(by_ref[(a,i)],'ordered')
        self.assertEqual(by_ref[(i,v)],'related')
        with self.c:
            self.c.execute("update items set at=?,precision='ms',origin='正文' where id=?",(D+1000,v))
        edges=self.path()['path_summary']['edges']
        self.assertEqual(next(e['relation'] for e in edges if e['refs']==[i,v]),'related')

    def test_generic_unrelated_and_hidden_excluded(self):
        self.item('looseA',text='工作项目：讨论人工智能')
        self.item('looseI',kind='image',text='工作项目：人工智能',when=100)
        self.item('otherA',text='琥珀项目 · 原始材料')
        self.item('otherI',kind='image',text='绿芽项目 · 原始材料',when=100)
        self.item('longA',text='青山项目 · 原始材料',when=-7*3600000)
        self.item('longI',kind='image',text='青山项目 · 原始材料',when=100)
        a=self.item('validA')
        i=self.item('validI',kind='image',when=2000)
        v=self.item('validV',kind='voice',when=4000)
        self.assertEqual(self.path()['count'],2)
        with self.c:
            self.c.execute('create table ll_review(id text primary key,state text,correction text)')
            self.c.executemany('insert into ll_review values(?,?,"")',[(a,'隐藏'),(v,'排除')])
        self.assertEqual(self.path()['count'],0)

    def test_bounded_and_signalled(self):
        self.item('upperA')
        for n in range(230):
            self.item(str(n),when=1000+n,text='中性素材，没有共同项目名称。')
        out=self.path()
        self.assertTrue(out['path_summary']['truncated'])
        self.assertEqual(out['path_summary']['scanned'],201)
        self.assertEqual(out['count'],0)

    def request(self,home=None):
        payload=json.dumps(dict(atlas=True,mode='paths',key=DAY))
        return subprocess.run([sys.executable,'-IB',str(W/'lifelog.py'),'memory','--home',str(home or self.home)],
                              input=payload,capture_output=True,text=True)

    def test_ipc_does_not_build_or_write_sqlite(self):
        self.item('cliA')
        self.item('cliI',kind='image',when=1000)
        path=self.home/'LifeLog.sqlite3'
        self.c.commit()
        before=(path.read_bytes(),path.stat().st_mtime_ns,sorted(p.name for p in self.home.iterdir()))
        result=self.request()
        self.assertEqual(result.returncode,0,result.stderr)
        self.assertEqual(json.loads(result.stdout)['count'],1)
        self.assertEqual(before,(path.read_bytes(),path.stat().st_mtime_ns,sorted(p.name for p in self.home.iterdir())))
        missing=self.home.parent/'no-vault'
        self.assertNotEqual(self.request(missing).returncode,0)
        self.assertFalse(missing.exists())
        (self.home/'INCOMPLETE').touch()
        self.assertNotEqual(self.request().returncode,0)


if __name__=='__main__':
    unittest.main()
