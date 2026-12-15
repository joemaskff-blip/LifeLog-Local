"""Deterministic retrieval policy regressions; the real BGE bench is separate."""
import unittest
from test140_memory import api,memory


class RecallGuards(unittest.TestCase):
    def test_separate_source_is_not_a_topic_keyword(self):
        q,src,*_=memory.intent('演出录像和录音的声道标记 网页','全部',api.local(api.now()).date())
        self.assertEqual(src,'网页')
        self.assertIn('录音',q)
        self.assertEqual(memory.intent('关于桂花的那段语音','全部',api.local(api.now()).date())[1],'语音')

    def test_identity_exact_normalized_code_not_prefix(self):
        p=memory.scoped_identity(memory.normalize('在哪儿看到检查 UT-7'))
        self.assertTrue(p(memory.normalize('标牌 UT-7 等审批')))
        self.assertFalse(p(memory.normalize('标牌 UT-70 等审批')))
        self.assertFalse(p(memory.normalize('标牌 F-UT-7 等审批')))
        self.assertFalse(p(memory.normalize('标牌 UT-7a 等审批')))
        self.assertTrue(memory.scoped_identity('《青石桥》')(memory.normalize('《青石桥》复盘')))

    def test_weak_tail_removed_only_after_supported_lead(self):
        hits=[(1.82,{'id':'lead','similarity':.72,'match_reason':'原词匹配'}),
              (.41,{'id':'weak','similarity':.54,'match_reason':'语义相近'}),
              (.43,{'id':'supported','similarity':.55,'match_reason':'语义相近'})]
        support={'lead':.9,'weak':.04,'supported':.66}
        kept=memory.relevant_tail('练习楼梯上落单脚',hits,support)
        self.assertEqual([x[1]['id'] for x in kept],['lead','supported'])
        kept=memory.relevant_tail('前提是练习楼梯上落单脚',hits,support)
        self.assertEqual(kept,hits)
        self.assertEqual(memory.relevant_tail('练习楼梯上落单脚',[hits[1]],support),[hits[1]])

if __name__=='__main__':
    unittest.main()
