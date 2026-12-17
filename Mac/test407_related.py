"""CP40-R2 isolated regressions; never use the user's vault or a model directory."""
import hashlib
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
import uuid
from unittest.mock import patch
from WorkerSource import analysis as a, lifelog as api, period_reports as p, statistics as stats

DAY="2026-12-16"
T=api.bounds(DAY)[0]+100000
# The label is shared topic, NOT shared intent or a claim that this is one event.
# Freeze before implementing the selection policy. No production words or labels.
CASES=[
 (True,"青岭植物园冬季兰花展下周开放","不去青岭植物园冬季兰花展了，另选时间。"),
 (True,"旧码头修复预算说明等待审核","同事说旧码头修复预算说明已通过。"),
 (True,"准备前往西湖观鸟讲座登记","西湖观鸟讲座登记入口今天更新"),
 (True,"石桥社区游泳馆设备维修，下周关闭","计划取消石桥社区游泳馆设备维修会议"),
 (True,"龙湾公园志愿者招募通知","龙湾公园志愿者招募已结束"),
 (True,"北坡徒步路线明天开放","北坡徒步路线改道了，先别出发"),
 (False,"请登录账户查看完整内容","请登录账户查看完整内容，点击下载"),
 (False,"https://example.invalid/forest","https://example.invalid/flower"),
 (False,"今天下午准备整理窗台上的旧书","今天下午准备整理冷柜里的菜"),
 (False,"明天去南山参加古筝音乐会","明天去南山参加越野比赛"),
 (False,"同事说野营区需要照明","同事说湖边餐厅已关门"),
 (False,"新建标签页 搜索或输入网址","搜索或输入网址 新建标签页"),
]
def fixture(i,kind,text,at=None):
    return dict(id=str(uuid.UUID(int=i)),kind=kind,app='sample.invalid',body=text,at=at or T+i*10)

class R2(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home=Path(tmp.name)/'vault'
        ctx=api.database(self.home)
        self.c=ctx.__enter__();self.addCleanup(ctx.__exit__,None,None,None)
        self.root=self.home/'Daily'
        self.c.execute("CREATE TABLE ll_review(id TEXT PRIMARY KEY,state TEXT,correction TEXT)")
        self.c.commit()
        a.schema(self.c,api.visibility_module())

    def publish(self):
        return p.publish(self.c,stats,api,dict(period='day',anchor=DAY))

    def test_report_three_rounds_then_material_edit(self):
        item=fixture(1,'note','初始事实。'*90)
        api.maclog(self.c,[item])
        prior=self.publish()
        ident=prior['report_id']
        for i in range(21):
            api.maclog(self.c,[fixture(i+2,'web','样本',T+86400000+i)])
            self.assertEqual(p.fetch(self.c,stats,ident)[1],'stale')
            current=self.publish()
            self.assertFalse(current['rebuilt'])
            self.assertEqual(current['report_id'],ident)
            self.assertEqual(p.fetch(self.c,stats,ident)[1],'available')
        self.assertEqual(self.c.execute('select count(*) from ll_period_reports_v2').fetchone()[0],1)
        with self.c:self.c.execute("UPDATE items SET body=body||'改变' WHERE id=?",(item['id'],))
        edited=self.publish()
        self.assertNotEqual(ident,edited['report_id'])
        self.assertEqual(p.fetch(self.c,stats,ident)[1],'stale')
        self.assertEqual(self.publish()['report_id'],edited['report_id'])
        with self.c:self.c.execute("INSERT INTO ll_review VALUES(?,'隐藏','')",(item['id'],))
        self.assertNotEqual(edited['report_id'],self.publish()['report_id'])

    def test_missing_fence_and_stale_proof_not_revived(self):
        api.maclog(self.c,[fixture(1,'note','合成测试文本')])
        original=self.publish()['report_id']
        with self.c:self.c.execute("DROP TRIGGER ll_period_items_update_v2")
        newer=self.publish()['report_id']
        self.assertNotEqual(original,newer)
        self.assertEqual(p.fetch(self.c,stats,original)[1],'stale')
        with self.c:self.c.execute("DELETE FROM ll_period_report_refs_v2 WHERE report_id=?",(newer,))
        api.maclog(self.c,[fixture(2,'note','相邻日',T+86400000)])
        self.assertNotEqual(newer,self.publish()['report_id'])

    def test_three_day_fixture_and_source_diversity(self):
        r=a.related_evidence
        rows=[]
        for i in range(1404):
            if i==1403:
                kind,text='web','另一个真实标题样本记录'
            elif i>=8:
                kind,text='web','网页持续重复标题合成样本'
            else:
                kind=('note','voice','image','article')[i%4]
                text=('云台植物园展览变更日期','云台植物园展览取消了','海港翻修建筑方案初稿','海港翻修建筑方案文字说明')[i%4]+str(i//4)
            rows.append(dict(fixture(i,kind,text,at=T+i*1000-(2-i//4)*86400000 if i<8 else T+i*1000),excerpt=text))
        self.assertEqual(sum(x['excerpt']==rows[-2]['excerpt'] for x in rows[-32:]),31)
        picked,m=r.choose(rows)
        self.assertEqual(m['eligible'],1404)
        self.assertEqual(set(m['selected_sources']),{'web','article','image','voice','note'})
        self.assertEqual(len(picked),10)
        repeated=next(x for x in picked if x['excerpt']==rows[-2]['excerpt'])
        self.assertEqual((len(repeated['origins']),repeated['occurrences']),(1395,1))
        self.assertEqual((repeated['first_at'],repeated['last_at']),(rows[8]['at'],rows[-2]['at']))
        self.assertEqual((picked,m),r.choose(reversed(rows)))
        self.assertTrue(r.pairs(picked,[]))

    def test_distinct_decisions_chrome_object_duplicates_and_revisits(self):
        r=a.related_evidence
        cases=[('web','(3) 画室调色课程报名申请流程',0),
               ('web','(4) 画室调色课程报名申请流程',3000),
               ('web','画室调色课程报名申请流程',300000),
               ('image','第一次看到海港修复的方案',100),
               ('image','第二次识别修订后的方案',200),
               ('note','参加北坡考察方案的决定：同意。',350000),
               ('note','参加北坡考察方案的决定：不同意。',360000)]
        rows=[dict(fixture(i,k,t,T+n),excerpt=t,digest='x' if k=='image' else None)
              for i,(k,t,n) in enumerate(cases)]
        picked,m=r.choose(rows)
        self.assertEqual(len(picked),4)
        self.assertEqual(next(x['occurrences'] for x in picked if x['kind']=='web'),2)
        self.assertEqual(next(x['occurrences'] for x in picked if x['kind']=='image'),1)
        self.assertEqual(len([x for x in picked if x['kind']=='note']),2)

    def test_frozen_small_labeled_lexical_cases(self):
        r=a.related_evidence
        for label,left,right in CASES:
            with self.subTest(left=left):
                rows=[dict(fixture(i,k,t),excerpt=t) for i,(k,t) in enumerate((('note',left),('voice',right)))]
                selected,m=r.choose(rows)
                self.assertEqual(bool(r.pairs(selected,[])),label)
                if len(selected)==2:
                    self.assertEqual(bool(r.pairs(selected,[[1,0,98]])),label)

    def material(self):
        title='青岭植物园冬季兰花展'
        api.maclog(self.c,[fixture(1,'note',title+'周六正式开放。'),
                           fixture(2,'article',title+'周末暂停开放。'),
                           fixture(3,'web','多余的同日记录被隐藏。')])
        with self.c:
            self.c.execute("INSERT INTO ll_review VALUES(?,'隐藏','')",(fixture(3,'','')['id'],))
            for i,kind,ext in ((4,'image','.png'),(5,'voice','.m4a')):
                ref=fixture(i,'','')['id']
                digest=hashlib.sha256(str(i).encode()).hexdigest()
                api.insert(self.c,dict(id=ref,device='iPhone',kind=kind,app='',at=T+i*10,
                           first_seen=T,precision='sec',origin='fixture',body='',digest=digest,ext=ext,
                           flags='',source='synthetic:'+ref,original_time=''))
                self.c.execute("INSERT INTO local_media VALUES(?,?,'done',?,1,0)",
                               (digest,kind,json.dumps(dict(text=title+'本周问询结果'+str(i)))))
        self.root.mkdir()
        a.build(self.c,self.home,api,self.root,a.day_number(DAY))

    def test_current_media_privacy_cache_restart_and_rollback(self):
        self.material()
        calls=[]
        def runner(*args,**kwargs):
            texts=json.loads(kwargs['input'])
            calls.append(texts)
            self.assertFalse(any('被隐藏' in txt for txt in texts))
            return subprocess.CompletedProcess([],0,stdout=b'[]')
        def work():a.similar(self.home,api,self.root,runner,self.c)
        def read():return a.center(self.c,self.home,api,DAY)['related']
        work();before=read()
        self.assertTrue(before['pairs'])
        self.assertEqual(set(before['metrics']['selected_sources']),{'note','article','voice','image'})
        for _ in range(3):work();self.assertEqual(before,read())
        self.assertEqual(len(calls),1)
        with self.c:self.c.execute("INSERT INTO ll_review VALUES(?,'隐藏','')",(fixture(4,'','')['id'],))
        self.assertIsNone(read())
        with patch.object(a,'save',side_effect=InterruptedError):
            with self.assertRaises(InterruptedError):work()
        self.assertIsNone(read())
        work();self.assertNotIn('image',read()['metrics']['selected_sources'])
        with self.c:self.c.execute("DELETE FROM local_media WHERE kind='voice'")
        self.assertIsNone(read())
        work();self.assertEqual(set(read()['metrics']['selected_sources']),{'note','article'})
        with self.c:self.c.execute("UPDATE items SET body='新资料另行核对事实。' WHERE kind='note'")
        self.assertIsNone(read())
        work();self.assertFalse(read()['pairs'])
        (self.root/'Related.json').write_bytes(b'{"pairs":[{"score":98}]}')
        self.assertIsNone(read())
        work();self.assertFalse(read()['pairs'])

    def test_seven_committed_days_do_not_bury_older_sources_or_leak_day_eight(self):
        self.material()
        for i in range(1,7):
            at=T+i*86400000
            api.maclog(self.c,[fixture(i+10,'web','重复出现的网页标题样本',at)])
            a.build(self.c,self.home,api,self.root,a.day_number(DAY)+i)
        def runner(*args,**kwargs):return subprocess.CompletedProcess([],0,stdout=b'[]')
        def refresh():
            a.similar(self.home,api,self.root,runner,self.c)
            return a.center(self.c,self.home,api,DAY)['related']['metrics']
        stats=refresh()
        self.assertEqual(stats['historical_sources'],dict(image=1,voice=1,note=1,article=1))
        self.assertEqual(stats['selected_sources']['web'],1)
        with self.c:self.c.execute("INSERT INTO ll_review VALUES(?,'排除','')",(fixture(4,'','')['id'],))
        self.assertNotIn('image',refresh()['selected_sources'])
        at=T+7*86400000
        api.maclog(self.c,[fixture(23,'web','重复出现的网页标题样本',at)])
        a.build(self.c,self.home,api,self.root,a.day_number(DAY)+7)
        with patch.object(a,'related_rows',wraps=a.related_rows) as rebuilt:
            self.assertEqual(refresh()['selected_sources'],{'web':1})
            self.assertEqual(rebuilt.call_count,1)
        self.assertEqual(self.c.execute("SELECT count(*) FROM ll_related_cache_r2 WHERE slot>=0").fetchone()[0],7)

    def test_history_cap_recent_priority_and_no_duplicate_anchors(self):
        r=a.related_evidence
        rows=[]
        for j in range(8):
            for i,kind in enumerate(('note','image','voice','web')):
                text='不同时间重复观察的合成素材'+kind+str(j)
                rows.append(dict(fixture(i+4*j,kind,text),day='2026-12-13',excerpt=text))
        for j in range(4):
            text='最近几天保留的随记题目'+str(j)
            rows.append(dict(fixture(99+j,'note',text),day=DAY,excerpt=text))
        rows.append(dict(fixture(115,'note',''),day=DAY,excerpt=rows[2]['excerpt']))
        selected,m=r.choose(rows,{DAY})
        self.assertEqual(m['historical_sources'],{'image':2,'voice':2})
        self.assertEqual(m['selected_sources'],{'note':5,'image':2,'voice':2})
        self.assertEqual(len({v['cluster'] for v in selected}),len(selected))
        self.assertTrue(any(v['id']==rows[-1]['id'] for v in selected))

    def test_concurrent_revocation_blocks_result(self):
        self.material()
        def revoke(*args,**kwargs):
            with self.c:self.c.execute("DELETE FROM items WHERE kind='voice'")
            return subprocess.CompletedProcess([],0,stdout=b'[]')
        with self.assertRaises(ValueError):a.similar(self.home,api,self.root,revoke,self.c)
        self.assertFalse((self.root/'Related.json').exists())


def native_evaluation(binary):
    """Explicit native synthetic replay, not run by isolated Linux discovery."""
    r=a.related_evidence
    stats=dict(tp=0,fn=0,fp=0,tn=0,admitted_pairs=0,native_proposals=0,total=len(CASES))
    for label,left,right in CASES:
        rows=[dict(fixture(i,k,t),excerpt=t) for i,(k,t) in enumerate((('note',left),('voice',right)))]
        selected,_=r.choose(rows)
        stats['admitted_pairs']+=int(len(selected)==2)
        data=json.dumps([item['excerpt'] for item in selected]).encode()
        native=json.loads(subprocess.check_output([str(binary),'--similar'],input=data,timeout=15))
        stats['native_proposals']+=len(native)
        answer=bool(r.pairs(selected,native))
        stats['tp' if label and answer else 'fn' if label else 'fp' if answer else 'tn']+=1
    return stats


if __name__=='__main__':
    import sys
    if sys.argv[1:]==['--native']:
        print(json.dumps(native_evaluation(Path(__file__).resolve().parent/'LifeLog.app/Contents/MacOS/LifeLog')))
    else:unittest.main()
