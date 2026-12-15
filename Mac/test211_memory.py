"""CP11 relevance and citation-path regression, no installed model needed."""
import unittest
from unittest.mock import patch
import test140_memory as fixture

api, memory, atlas=fixture.api, fixture.memory, fixture.atlas


class Relevance(unittest.TestCase):
    setUp=fixture.MemoryQuality.setUp

    def test_disjoint_project_anchor_blocks_high_score(self):
        self.assertFalse(memory.semantic_allowed('银河项目 文本','星河项目 文本',.99,.9,True))
        self.assertTrue(memory.semantic_allowed('星河项目 文本','星河项目 日报',.69,.8,True))
        self.assertFalse(memory.semantic_allowed('星河项目 签证号','星河项目 日报',.89,.13,True))

    def test_exact_still_wins_with_model_unavailable(self):
        result=fixture.search(self.c,self.home,'星河项目')
        self.assertEqual(result['count'],5)
        self.assertTrue(all(row['match_reason']=='原词匹配' for row in result['rows']))

    def test_extract_keeps_negation_and_never_relabels_as_fact(self):
        row=atlas.block("随记","本周决定不启用自动同步。等待再确认。",["synthetic-ref"])
        with (patch.object(atlas.daily,"model_ready",return_value=True),
              patch.object(atlas.daily,"infer",return_value="[1] 启用自动同步")):
            result=atlas.reply(self.home,"是否启用自动同步？",[row])
        self.assertIn("本周决定不启用自动同步。",result)
        self.assertNotIn("\n启用自动同步",result)
        self.assertIsNone(atlas.evidence_sentence("测试保留。测试保留。","测试保留"))

    def test_reported_similarity_belongs_to_eligible_excerpt(self):
        original=memory.index
        def scores(home,parts,q,batch,reserve,available,candidates=None,guard=None,topic='',topic_scores=None):
            if not q or topic_scores is None:return original(home,parts,q,batch,reserve,available,candidates,guard)
            self.assertEqual(topic,'替代主题查询')
            dense={}
            for k in candidates:
                part=parts[k]
                # The competing chunk is very similar to the full query only
                # due to title anchoring; it lacks sufficient topical evidence.
                high='障碍定位' not in part and '星河项目' in part
                dense[k]=.93 if high else .59
                topic_scores[k]=.15 if high else .66
            return dense,len(parts),''
        item=fixture.uid('launch_old')
        text='星河项目：'+('甲乙丙丁'*55)+'。障碍定位：恢复流程记录。'
        with self.c:
            self.c.execute('update items set body=? where id=?',(text,item))
            self.c.execute("delete from items where id!=?",(item,))
        with patch.object(memory,'index',side_effect=scores):
            h=fixture.search(self.c,self.home,'星河项目 替代主题查询')['rows'][0]
        self.assertEqual(h['id'],item)
        self.assertIn('障碍定位',h['text'])
        self.assertEqual(h['similarity'],.59)
        self.assertEqual(h['match_reason'],'语义相近')


if __name__=='__main__':
    unittest.main()
