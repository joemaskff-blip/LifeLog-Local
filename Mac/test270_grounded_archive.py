"""CP27 deterministic gates: isolated fictional data; no model needed."""
import argparse
import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from test140_memory import api, atlas, memory

DAY = '2026-12-15'


class GroundedEvidence(unittest.TestCase):
    def test_fallback_keeps_whole_relevant_qualification(self):
        body='早晨写了排班手册。'+'不相干前文内容繁多，'*22+'。实际已经换过浮球杆，但并未更换水位传感器。'
        row=atlas.block('随记',body,['raw:1'])
        with patch.object(atlas.daily,'model_ready',return_value=False):
            result=atlas.reply(Path('.'),'更换的是哪一种器件？',[row])
        self.assertIn('但并未更换水位传感器',result)
        self.assertNotIn('排班手册',result)
        quote=result.splitlines()[-1]
        self.assertIn(quote,body)

    def test_no_support_and_identifier_explicitly_absent(self):
        with patch.object(atlas.daily,'model_ready',return_value=False):
            def answer(q,t):return atlas.reply(Path('.'),q,[atlas.block('随记',t,['raw'])])
            self.assertTrue(answer('学生证编号是什么？','未提供学生证编号。').startswith('资料不足'))
            self.assertTrue(answer('生日蛋糕订在哪家？','显微镜寄到了学校。').startswith('资料不足'))

    def test_preserve_temporal_contrast_not_just_one_model_quote(self):
        newer='更正：白露馆取消星期三闭馆，改为星期四。'
        older='白露馆旧计划在星期三闭馆。'
        sources=[atlas.block('2026-08-10 · 新随记',newer,['new']),
                 atlas.block('2026-08-06 · 旧随记',older,['old'])]
        with (patch.object(atlas.daily,'model_ready',return_value=True),
              patch.object(atlas.daily,'infer',return_value='[2] '+older)):
            result=atlas.reply(Path('.'),'白露馆闭馆时间变了吗？',sources)
        self.assertIn(newer,result)
        self.assertLess(result.index(older),result.index(newer))
        self.assertIn('不判断最终事实',result)
        self.assertFalse(atlas.competing_quotes(sources,'红杉的繁育方案改变了吗？'))
        self.assertFalse(atlas.competing_quotes([sources[0],atlas.block(sources[0]['title'],older,['old'])],'白露馆哪天闭馆？'))

    def test_evidenced_leader_filters_unanchored_tail_not_comparison(self):
        top={'id':'top','similarity':.87,'match_reason':'语义相近'}
        related={'id':'related','similarity':.73,'match_reason':'语义相近'}
        tail={'id':'tail','similarity':.54,'match_reason':'语义相近'}
        exact={'id':'exact','similarity':.55,'match_reason':'原词匹配'}
        hits=[(.8,top),(.73,related),(.54,tail),(.4,exact)]
        self.assertEqual([r['id'] for _,r in memory.relevant_tail('水泵停机是因为漏电吗',hits)],['top','related','exact'])
        self.assertEqual(memory.relevant_tail('水泵停机新旧说法对比',hits),hits)
        self.assertEqual(memory.relevant_tail('水泵 '+ ' + '+'停机漏电',hits),hits)

    def test_archive_index_keeps_raw_json_and_no_attention_inference(self):
        with tempfile.TemporaryDirectory() as tmp:
            home=Path(tmp); start=api.bounds(DAY)[0]+3600000
            with api.database(home) as con:
                atlas.daily.schema(con)
                api.maclog(con,[dict(id='00000000-0000-4000-8000-000000000276',at=start,kind='note',
                                     body='我打算先复核水样，不调整排班。'+'正文保留，'*111)])
                atlas.daily.run(con,home,api,argparse.Namespace(day=DAY,restart=False,reserve_mib=0))
                doc=atlas.daily.read_day(home/'Daily',DAY)
            event=doc['events'][0]; eid=event['id']
            self.assertTrue(event['body'].endswith('正文保留，'*111))
            behavior=doc['behavior_evidence']['records'][eid]
            self.assertEqual(behavior['possible_purpose']['state'],'unknown')
            self.assertFalse(behavior['stated_intent']['verified'])
            span=behavior['stated_intent']['first_person_source_quotes'][0]['span']
            self.assertEqual(event['body'][slice(*span)],'我打算先复核水样，不调整排班。')
            example=dict(events=[dict(id='browser',kind='open',app='Safari',at=start)],trading={'sources':[]})
            record=atlas.daily.behavior_evidence.build(example,{'records':{}})['records']['browser']
            self.assertEqual(record['application_function']['candidate'],'browser')
            self.assertIsNone(record['content']['text'])
            self.assertEqual(record['possible_purpose'],{'state':'unknown','candidates':[]})
            self.assertEqual(record['ai_inference']['state'],'not_run')
            self.assertEqual(atlas.daily.behavior_evidence.build(
                dict(events=[],trading={'sources':[{'deals':[{'deal_id':'1'}]}]}),{'records':{}})['trading_sources'][0]['purpose'],'unknown')

    def test_reanalysis_generation_and_archive_checksum(self):
        with tempfile.TemporaryDirectory() as tmp:
            home=Path(tmp); day=home/'Daily'
            with api.database(home) as con:
                atlas.daily.schema(con)
                api.maclog(con,[dict(id='00000000-0000-4000-8000-000000000278',
                                    at=api.bounds(DAY)[0]+3600000,kind='note',body='原始样本纯文字，先记录不做结论。')])
                atlas.daily.run(con,home,api,argparse.Namespace(day=DAY,restart=False,reserve_mib=0))
            review=day/f'Review-{DAY}.json'
            for index,m in enumerate(('g1','g2'),1):
                with (patch.object(atlas.daily,'model_ready',return_value=True),
                      patch.object(atlas.daily,'model_generation',return_value=m),
                      patch.object(atlas.daily,'infer',return_value='合成模型的派生小结。') as call):
                    atlas.daily.generate(day,DAY,api,False)
                    atlas.daily.generate(day,DAY,api,False)
                    self.assertEqual(call.call_count,1)
                    payload=json.loads(review.read_text())
                    self.assertFalse(atlas.daily.brief_status(day,DAY)['stale'])
                archive=atlas.daily.read_day(day,DAY)
                self.assertEqual(payload['source_archive_sha256'],hashlib.sha256((atlas.daily.encode(archive)+'\n').encode()).hexdigest())
                self.assertEqual(payload['model_generation'],m)
                self.assertTrue(payload['provenance']['summary_is_model_inference'])
                self.assertEqual(payload['previous_review_key'],prior if index==2 else None)
                prior=payload['key']


if __name__=='__main__':
    unittest.main()
