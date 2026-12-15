import unittest,datetime,sqlite3
from unittest.mock import patch
import test110 as prev
from test110 import api,a,make
class ChatTest(unittest.TestCase):
 setUp=prev.AtlasTest.setUp
 request=prev.AtlasTest.request
 def test_grounding(self):
    api.maclog(self.c,[make('note','星河项目计划周三提交。')])
    with patch.object(a.daily,'model_ready',return_value=True),patch.object(a.daily,'infer',return_value='[1] 星河项目已完成。') as call:
        r=self.request('ask',q='星河项目')['turns'][0]
        self.assertNotIn('已完成',r['answer']);self.assertIn('检索摘录',r['answer']);call.assert_called_once()
        self.assertIn('资料不足',self.request('ask',q='2001年1月1日的语音')['turns'][0]['answer'])
        call.assert_called_once()
 def test_follow(self):
    date=datetime.date(2026,12,15)
    self.assertIn('星河',a.follow('那昨天呢？','上周星河项目',date))
    self.assertIn('2026-12-07',a.follow('只看随记','上周星河项目',date))
    self.assertEqual(a.follow('投资网站','星河项目',date),'投资网站')
 def test_history(self):
    e=make('note','星河项目计划周三提交。');api.maclog(self.c,[e])
    with patch.object(a.daily,'model_ready',return_value=True),patch.object(a.daily,'infer',return_value='[1] 星河项目计划周三提交。') as call:
        name=self.request('ask',q='星河项目')['key']
        self.request('ask',q='星河项目',key=name);call.assert_called_once()
        self.assertEqual(len(self.request('chat')['turns']),2)
        self.assertFalse(self.request('archive',key=name)['options'])
        self.assertEqual(self.request('chat',state='归档')['key'],name)
        self.request('archive',key=name,state='归档')
        self.request('review',state='排除',key=e['id'])
        self.assertFalse(self.request('ask',q='星河项目',key=name)['turns'][-1]['sources'])
    backup=api.backup(self.c,self.home)
    target=self.home.parent/'restored'
    api.restore(a.Path(backup['output']),target)
    with api.database(target) as c:
        self.assertEqual(c.execute('select count(*) from ll_turns').fetchone()[0],3)
        self.assertEqual(c.execute('select state from ll_review').fetchone()[0],'排除')
 def test_intents(self):
    api.maclog(self.c,[make('note','我打算学习绘画'),make('note','我觉得星河项目很重要'),make('article','星河项目很重要'),make('open','',20),make('close','',90020)])
    with patch.object(a.daily,'model_ready',return_value=False),patch.object(api,'now',return_value=api.bounds(prev.DAY)[0]+8*3600_000):
        for q,word in [('有哪些未完成的事情','绘画'),('我之前对星河项目是怎么想的','我觉得'),('我的时间花在哪里','1 分钟 30 秒')]:
            data=self.request('ask',q=q)['turns'][0]
            self.assertIn(word,data['answer']);self.assertEqual(len(data['sources']),1)
            if q=='我的时间花在哪里':self.assertEqual(data['sources'][0]['metric']['observed_ms'],90000)
 def test_malformed(self):
    source=a.block('随记','测试项目本周提交。',['1'])
    with patch.object(a.daily,'model_ready',return_value=True):
        for value in ['无法解析的输出','[8] 测试项目本周提交。','[1] 已完成虚构任务']:
            with patch.object(a.daily,'infer',return_value=value):
                self.assertIn('检索摘录',a.reply(self.home,'项目',[source]))
        with patch.object(a.daily,'infer',return_value='1. 随记 · 测试项目本周提交。\\n[2] 测试项目本周提交。'.replace('\\n','\n')):
            self.assertIn('[1]',a.reply(self.home,'项目',[source,source]))
 def test_chinese_project(self):
    api.maclog(self.c,[make('note','我想周五完成星河项目的语义搜索测试。'),make('article','星河项目支持离线检索与多来源归档。')])
    topic=next(x for x in self.request('topics')['blocks'] if x['title']=='项目 · 星河')
    self.assertEqual(len(topic['refs']),2)
    self.assertEqual(self.request('search',q='星河并且测试')['count'],1)
 def test_clipped(self):
    api.maclog(self.c,[make('open','',11*3600000),make('close','',13*3600000)])
    with patch.object(a.daily,'model_ready',return_value=False),patch.object(api,'now',return_value=api.bounds(prev.DAY)[0]+8*3600_000):
        r=self.request('ask',q='上午的时间花在哪里')
        self.assertIn('1 小时',r['turns'][0]['answer'])
    self.assertEqual(r['turns'][0]['sources'][0]['metric']['observed_ms'],3600000)
 def test_no_ocr(self):
    prev.p.schema(self.c)
    e=make('note','');api.maclog(self.c,[e])
    self.c.execute("update items set kind='image',digest=?,ext='.png'",('b'*64,))
    self.c.execute("insert into local_media values(?,'image','no_text',?,1,0)",('b'*64,prev.json.dumps(dict(text='',visual_hypotheses=[dict(label='dog',confidence=.89)]))))
    self.assertIn('视觉推测',str(self.request('search',q='“狗”')))
 def test_reference_followup(self):
    e=make('note','星河项目的第一版已归档。');api.maclog(self.c,[e])
    with patch.object(a.daily,'model_ready',return_value=False):
        key=self.request('ask',q='星河项目')['key']
        r=self.request('ask',q='第一条的原文',key=key)
        self.assertEqual(r['turns'][-1]['sources'][0]['refs'],[e['id']])
        self.request('review',key=e['id'],state='隐藏')
        self.assertFalse(self.request('ask',q='第一条的原文',key=key)['turns'][-1]['sources'])
 @unittest.skipUnless((a.memory.MODEL/'Embed').is_file(), 'native BGE is optional in portable tests')
 def test_resume_index(self):
    parts=dict(x for n in range(17) for x in a.memory.chunks('测试资料编号%d'%n))
    guard=unittest.mock.Mock(side_effect=[None,InterruptedError()])
    result=a.memory.index(self.home,parts,'',24,0,api.available,guard=guard)
    self.assertEqual(result[1],6)
    self.assertEqual(a.memory.index(self.home,parts,'',24,0,api.available)[1],17)
