"""CP35-R1 mixed usage; real CLI; entirely fictional clocks/source records."""
import datetime as dt
import os
import sqlite3
import tempfile
import unittest
import uuid
from contextlib import closing
from pathlib import Path

import test310_chat_query as production
from test140_memory import api

DAY=dt.date(2026,12,10);S=1000;M=60*S
OBS='抖音 · 可核对的已观测区间'


class MixedProduct(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp=tempfile.TemporaryDirectory(prefix='cp35-r1-mixed-');cls.addClassCleanup(tmp.cleanup)
        cls.root=Path(tmp.name);cls.home=cls.root/'vault'
        cls.env=dict(os.environ,HOME=str(cls.root/'no-models'))
        cls.env.pop('PYTHONPATH',None);cls.env.pop('PYTHONHOME',None)
        cls.script=api.__file__
        cls.clock=api.bounds(str(DAY))[0]+20*60*M
        cls.proof_ids=[]
        with api.database(cls.home) as c:
            def add(i,kind,app,device,when,body=''):
                ident=str(uuid.uuid4())
                at=api.bounds(str(DAY-dt.timedelta(days=10-i)))[0]+9*60*M+when
                api.maclog(c,[dict(id=ident,kind=kind,at=at,app=app,body=body)])
                if device!='Mac':
                    with c:c.execute('UPDATE items SET device=? WHERE id=?',(device,ident))
                return ident
            def span(i,app,device,a,b):
                for k,t in [('open',a),('close',b)]:add(i,k,app,device,t)
            def web(i,host,t,ms,device='Mac',valid=True):
                return add(i,'web',host,device,t,('示例站点\n前台采样 '+str(ms)+' ms') if valid else '曾保存地址，未记录采样')
            span(1,'Dia','Mac',0,60*M);web(1,'www.douyin.com',0,45*S)
            span(2,'抖音','iPhone',0,2*M)
            span(3,'抖音','iPhone',0,2*M);web(3,'douyin.com',3*M,45*S)
            span(4,'抖音','iPhone',0,2*M);web(4,'douyin.com',90*S,60*S)
            span(5,'Dia','Mac',0,13*M);web(5,'douyin.com',0,20*S);web(5,'www.douyin.com',30*S,10*S)
            web(5,'example.invalid',60*S,60*S);web(5,'not-douyin.com',121*S,50*S);web(5,'douyin.com.example.invalid',180*S,45*S)
            span(6,'Dia','Mac',0,5*M);web(6,'www.douyin.com',0,60*S,valid=False)
            bad=web(6,'douyin.com',M,60*S)
            with c:c.execute("UPDATE items SET flags='待审核' WHERE id=?",(bad,))
            span(7,'Douyin Lite','iPhone',0,M);web(7,'v.douyin.com',2*M,15*S)
            span(8,'抖音','iPhone',0,2*M);span(8,'抖音','iPad',0,12*M);web(8,'www.douyin.com',3*M,40*S)
            span(9,'抖音','iPhone',0,M);web(9,'www.douyin.com',2*M,60*S)
            span(10,'Dia','Mac',0,60*M)
            for i in range(25):cls.proof_ids.append(web(10,'www.douyin.com',i*10*S,5*S))

    worker=production.ProductionChat.worker

    def check(self,q,observed,app,site,overlap=None):
        r=self.worker('memory',dict(atlas='1',mode='ask',q=q))
        t=r['turns'][-1];x=t['sources'][0]
        self.assertEqual(x['title'],OBS)
        m=x['metric']
        self.assertEqual((m['observed_ms'],m['app_ms'],m['site_ms'],m['overlap_removed_ms']),(observed,app,site,overlap))
        self.assertFalse(m['full_coverage'])
        return r,t,m

    def test_dia_only(self):self.check('12月1日电脑上刷了多久抖音？',45000,None,45000)
    def test_iphone_only(self):self.check('12月2日使用抖音多久？',120000,120000,None)
    def test_two_instruments_disjoint(self):self.check('12月3日抖音使用了多长时间？',165000,120000,45000,0)
    def test_cross_device_overlap(self):self.check('12月4日手机和电脑加起来刷了多久抖音？',150000,120000,60000,30000)

    def test_other_and_fake_lookalike_hosts_not_counted(self):
        self.check('12月5日电脑使用抖音多久？',30000,None,30000)
        t=self.worker('memory',dict(atlas='1',mode='ask',q='12月5日主要浏览哪些网站？'))['turns'][-1]
        results={b['title']:b['metric']['observed_ms'] for b in t['sources']}
        self.assertEqual(results['douyin.com'],30000)
        self.assertIn('example.invalid',results)
        self.assertIn('不重复相加',t['answer'])

    def test_missing_or_reviewed_site_samples_never_fill_dia_duration(self):
        _,turn,_=self.check('12月6日电脑上抖音时长？',None,None,None)
        self.assertIn('没有可信采样',turn['answer'])

    def test_platform_and_domain_aliases_are_different_scopes(self):
        self.check('12月7日 Douyin 使用多久？',75000,60000,15000,0)
        web=self.worker('memory',dict(atlas='1',mode='ask',q='12月7日 v.douyin.com 网站时长？'))['turns'][-1]
        self.assertEqual(web['sources'][0]['metric']['observed_ms'],15000)

    def test_filters_and_follow_up(self):
        r,_,_=self.check('12月8日手机和电脑加起来使用抖音多久？',160000,120000,40000,0)
        t=self.worker('memory',dict(atlas='1',mode='ask',q='电脑上看多久？',key=r['key']))['turns'][-1]
        self.assertEqual(t['sources'][0]['metric']['observed_ms'],40000)
        self.check('12月8日手机刷抖音用了多久？',120000,120000,None)

    def test_explicit_two_dates_followup_and_unknown_delta(self):
        r,_,_=self.check('今天使用抖音多久？',125000,None,125000)
        t=self.worker('memory',dict(atlas='1',mode='ask',q='昨天和今天有什么区别？',key=r['key']))['turns'][-1]
        self.assertEqual(t['sources'][0]['metric']['prior_ms'],120000)
        self.assertIsNone(t['sources'][0]['metric']['delta_ms'])
        _,t,m=self.check('12月10日和12月1日使用抖音多久，分别对比',125000,None,125000)
        self.assertEqual(m['prior_ms'],45000)
        self.assertIn('2026-12-01',t['answer'])

    def test_dia_overlap_never_adds_browser_session_and_proof_can_page_all(self):
        r,t,_=self.check('今天电脑上使用抖音多久？',125000,None,125000)
        self.assertEqual(t['sources'][0]['proof']['total'],25)
        self.assertEqual(len(t['sources'][0]['refs']),12)
        with closing(sqlite3.connect(self.home/'LifeLog.sqlite3')) as c:
            rowid=c.execute('SELECT max(seq) FROM ll_turns WHERE name=?',(r['key'],)).fetchone()[0]
        attrs=dict(atlas='1',mode='chat_proof',key=r['key'],turn=t.get('turn_id',rowid),claim=0,limit=11)
        db=self.home/'LifeLog.sqlite3';original=db.read_bytes()
        seen=[]
        for k in (0,11,22):
            page=self.worker('memory',dict(attrs,offset=k))
            self.assertEqual((page['status'],page['total'],page['has_more']),('available',25,k<22))
            self.assertTrue(all(x['role']=='site_sample' for x in page['refs']))
            seen.extend(ref['id'] for ref in page['refs'])
        self.assertEqual(seen,self.proof_ids)
        self.assertEqual(db.read_bytes(),original)
        with closing(sqlite3.connect(db)) as c,c:
            c.execute("UPDATE items SET flags='待审核' WHERE id=?",(seen[-1],))
        try:
            revoked=self.worker('memory',dict(attrs,offset=22))
            self.assertEqual(revoked['status'],'stale')
            self.assertFalse(revoked['refs'])
        finally:
            with closing(sqlite3.connect(db)) as c,c:
                c.execute("UPDATE items SET flags='' WHERE id=?",(seen[-1],))

    def test_unsupported_filter_and_video_counts_fail_closed(self):
        for q in ('只看没有定义的应用分类','今天抖音刷了几个视频？','今天看语音时长'):
            result=self.worker('memory',dict(atlas='1',mode='ask',q=q))['turns'][-1]
            self.assertFalse(result['sources'])
            self.assertIn('没有执行统计',result['answer'])


if __name__=='__main__':unittest.main()
