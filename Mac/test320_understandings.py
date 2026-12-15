"""CP32–33 independent synthetic checks; no engine, user records or native mount."""
import hashlib
import unittest
import uuid
from pathlib import Path

import test250_product_research as prod
from WorkerSource import statistics, understandings

api=prod.api
DAY='2026-12-14'
T=api.bounds(DAY)[0]+60_000


class Understanding(unittest.TestCase):
    setUp=prod.ProductResearch.setUp
    worker=prod.ProductResearch.worker

    def item(self,kind,body,app='合成',when=T,**params):
        ref=str(uuid.uuid4())
        if kind in ('image','voice'):
            api.insert(self.c,dict(id=ref,device='iPhone',kind=kind,app=app,at=when,first_seen=T,
                precision='sec',origin='synthetic_fixture',body='',digest=hashlib.sha256(b'fake distinct bytes').hexdigest(),
                ext='.png' if kind=='image' else '.m4a',flags='',source='synthetic:'+ref,original_time=''))
        else:
            api.maclog(self.c,[dict(id=ref,at=when,kind=kind,app=app,body=body)])
        self.c.commit()
        return ref

    def write(self,mode,**kwargs):
        # Same production dispatch and active database; do not counterfeit a
        # native encrypted mount. Detached writes are tested separately.
        with api.database(self.home) as c:
            class Args: pass
            return api.statistics_value(c,statistics,self.home,api,Args(),dict(mode=mode,**kwargs))

    def read(self,ref,**kwargs):
        return self.worker(dict(mode='understand_source',ref=ref,**kwargs))

    def test_full_multilingual_text_and_condition_negation_bound_together(self):
        # Distinct long language fixture, challenge held apart from CP27 BGE.
        lines=['主题：合成工坊',
               '我不打算签字，除非周五看到经周澄确认的合同；因为退款条件现在并不清楚。',
               '我现在认为可以先试一周，但我此前并不同意按月承诺。',
               '同事说：“我打算删改方案。”我不确定自己怎样想。','为什么对方先同意、第二周又取消？',
               '这是一段长材料，保留时间和人名。'*500,
               '尾段：时间二〇二六年十二月十三日，最后仍未确定，并不是已经取消。']
        body='\n'.join(lines);ref=self.item('note',body)
        first=self.read(ref,limit=1024)
        blocks=[first['extraction']['text']];nextpos=first['extraction']['next_offset']
        while nextpos is not None:
            page=self.read(ref,offset=nextpos,limit=1024)['extraction']
            blocks.append(page['text']);nextpos=page['next_offset']
        self.assertEqual(''.join(blocks),body)
        self.assertEqual(first['extraction']['complete_sha256'],hashlib.sha256(body.encode()).hexdigest())
        evidence=first['understanding']['evidence']
        self.assertEqual([body[a:b] for a,b in (e['span'] for e in evidence)],lines[1:5]+lines[-1:])
        self.assertTrue({'plan','condition','negation','reason','exception'}<=set(evidence[0]['cues']))
        self.assertEqual(evidence[2]['attribution'],'quoted_or_mixed_author_unknown')
        self.assertIsNone(first['understanding']['generated_ms'])
        self.assertEqual(first['understanding']['generation_status'],'indexed_partial')
        self.assertEqual(first['understanding']['ai_inference'],'not_run')

    def test_article_text_is_not_user_belief_and_ocr_asr_unknown(self):
        ref=self.item('article','https://reader.example/entry\n我认为影响不一定来自休息，因为因素不全。','reader.example')
        art=self.read(ref)
        self.assertEqual(art['understanding']['evidence'][0]['attribution'],'source_document_not_user')
        self.assertEqual(art['understanding']['topics'][0]['kind'],'domain')
        with self.c:
            self.c.execute("""CREATE TABLE IF NOT EXISTS local_media(
                    hash TEXT,kind TEXT,state TEXT,payload TEXT, PRIMARY KEY(hash,kind))""")
        for kind,attribution in [('image','visible_text_author_unknown'),('voice','speaker_unknown')]:
            ref=self.item(kind,'')
            before=self.read(ref)
            self.assertEqual(before['extraction']['status'],'not_available')
            self.assertEqual(before['raw']['object_integrity'],'not_checked')
            with self.c:
                self.c.execute("INSERT INTO local_media VALUES(?,?,'done',?)",
                    (before['raw']['object_sha256'],kind,'{"text":"我决定先观察，事实仍不确定。"}'))
            after=self.read(ref)
            self.assertEqual(after['extraction']['text'],'我决定先观察，事实仍不确定。')
            self.assertEqual(after['understanding']['evidence'][0]['attribution'],attribution)
            self.assertNotEqual(before['understanding']['input_sha256'],after['understanding']['input_sha256'])

    def test_distinct_alias_scopes_reversible_and_never_remove_sources(self):
        a=self.item('note','书籍：思移力\n我认为此前的观点不准确。')
        b=self.item('note','书籍：Transurfing\n我现在认为仍缺证据。',when=T+30)
        c=self.item('note','项目：Transurfing\n我决定保留旧修订。',when=T+40)
        for ref in (a,b,c):
            self.assertEqual(self.write('knowledge_refresh',ref=ref)['revision'],1)
        self.assertFalse(self.write('knowledge_refresh',ref=a)['changed'])
        before=self.worker(dict(mode='knowledge_timeline'))
        self.assertEqual(len(before['topics']),3)
        params=dict(kind='book',alias='Transurfing',canonical='思移力',reason='合成用户明确确认两者指同一本书',confirmed=True)
        merge=self.write('knowledge_alias',action='merge',**params)
        page=self.worker(dict(mode='knowledge_timeline',topic=merge['canonical']['key']))
        self.assertEqual([row['ref'] for row in page['items']],[b,a])
        group=page['topics'][0]
        self.assertEqual(set(group['original_names']),{'思移力','Transurfing'})
        self.assertEqual(self.c.execute('SELECT count(*) FROM items').fetchone()[0],3)
        self.write('knowledge_alias',action='undo',**params)
        self.assertEqual(len(self.worker(dict(mode='knowledge_timeline'))['topics']),3)

    def test_persisted_knowledge_survives_independent_restore(self):
        a=self.item('note','主题：合成资料恢复\n我打算保留独立原件。')
        self.write('knowledge_refresh',ref=a)
        expected=self.read(a)
        timeline=self.worker(dict(mode='knowledge_timeline'))
        snap=Path(api.backup(self.c,self.home)['output'])
        before=hashlib.sha256((self.home/'LifeLog.sqlite3').read_bytes()).hexdigest()
        dest=self.home.parent/'independent-knowledge-fixture'
        api.restore(snap,dest)
        self.assertEqual(hashlib.sha256((self.home/'LifeLog.sqlite3').read_bytes()).hexdigest(),before)
        self.home=dest
        self.assertEqual(self.read(a)['understanding'],expected['understanding'])
        self.assertEqual(self.worker(dict(mode='knowledge_timeline'))['items'],timeline['items'])

    def test_revision_hides_stale_projection_and_persists_history_without_leaks(self):
        ref=self.item('note','主题：合成研究\n我决定今天复盘。')
        self.write('knowledge_refresh',ref=ref)
        self.assertEqual(self.read(ref)['understanding']['revision'],1)
        with self.c:
            self.c.execute("CREATE TABLE ll_review(id TEXT PRIMARY KEY,state TEXT NOT NULL,correction TEXT NOT NULL)")
            self.c.execute("INSERT INTO ll_review VALUES(?,'纠正','主题：合成研究\n我不打算今天复盘。')",(ref,))
        self.assertEqual(self.worker(dict(mode='knowledge_timeline'))['items'],[])
        self.assertNotIn('我决定今天',self.read(ref)['extraction']['text'])
        self.assertEqual(self.write('knowledge_refresh',ref=ref)['revision'],2)
        l2=self.read(ref)['understanding']
        self.assertEqual(l2['previous_revision'],1)
        self.assertEqual(self.c.execute('SELECT count(*) FROM ll_understanding_revisions_v1').fetchone()[0],2)
        with self.c:self.c.execute("UPDATE ll_review SET state='隐藏' WHERE id=?",(ref,))
        self.assertEqual(self.worker(dict(mode='knowledge_timeline'))['items'],[])
        self.worker(dict(mode='understand_source',ref=ref),allowed=False)
        self.worker(dict(mode='knowledge_refresh',ref=ref),allowed=False)

    def test_exact_duplicate_content_keeps_distinct_visible_occurrences(self):
        body='https://read.example/cp32\n'+'公开合成文章内容需要保留条件和否定。'*10
        a=self.item('article',body,'read.example',when=T)
        b=self.item('article',body,'read.example',when=T+5)
        c=self.item('article',body+'相近但并非同一条。','read.example',when=T+6)
        for ref in (a,b,c):self.write('knowledge_refresh',ref=ref)
        page=self.worker(dict(mode='knowledge_timeline'))
        self.assertEqual({x['ref'] for x in page['items']},{a,b,c})
        self.assertEqual(len(page['duplicates']),1)
        d=page['duplicates'][0]
        self.assertEqual(d['source_refs'],[b,a])
        self.assertEqual(d['same_event'],'unknown')
        with self.c:
            self.c.execute("UPDATE items SET flags='待审核' WHERE id=?",(a,))
        blocked=self.worker(dict(mode='knowledge_timeline'))
        self.assertEqual(blocked['duplicates'],[])
        self.assertEqual({x['ref'] for x in blocked['items']},{b,c})

    def test_many_dia_samples_are_not_distinct_videos_or_time_and_gap_breaks(self):
        rows=[]
        for i in range(241):
            rows.append(dict(id=str(uuid.uuid4()),at=T+i*5000,app='video.example',kind='web',
                             body='同一个页面标题\n前台采样 5000 ms'))
        rows.append(dict(id=str(uuid.uuid4()),at=T+1202500,app='采集中断',kind='gap',body=''))
        rows.append(dict(id=str(uuid.uuid4()),at=T+1205000,app='video.example',kind='web',body='同一个页面标题\n前台采样 5000 ms'))
        api.maclog(self.c,rows);self.c.commit()
        out=self.worker(dict(mode='knowledge_episode',day=DAY))
        self.assertEqual(out['website_groups'],2)
        self.assertEqual(out['raw_samples'],242)
        self.assertIsNone(out['distinct_content'])
        self.assertIsNone(out['foreground_ms'])
        self.assertEqual(len(out['episodes'][0]['source_refs']),241)
        self.assertEqual(out['episodes'][0]['purpose'],'unknown')

    def test_bounded_idle_sweep_resumes_deduplicates_and_detached_does_not_write(self):
        refs=[self.item('note','主题：合成\n我不打算立即确认。',when=T+i) for i in range(5)]
        self.worker(dict(mode='knowledge_refresh',limit=2),allowed=False)
        self.assertEqual(self.write('knowledge_refresh',limit=2),dict(scanned=2,changed=2,cycle_complete=False))
        self.assertEqual(self.write('knowledge_refresh',limit=2),dict(scanned=2,changed=2,cycle_complete=False))
        self.assertEqual(self.write('knowledge_refresh',limit=2),dict(scanned=1,changed=1,cycle_complete=True))
        self.assertEqual(self.write('knowledge_refresh',limit=2)['changed'],0)
        page=self.worker(dict(mode='knowledge_timeline',limit=2))
        nextpage=self.worker(dict(mode='knowledge_timeline',limit=3,before=page['next_cursor']))
        self.assertEqual({r['ref'] for r in page['items']+nextpage['items']},set(refs))
        self.assertIsNone(nextpage['next_cursor'])


if __name__=='__main__':unittest.main()
