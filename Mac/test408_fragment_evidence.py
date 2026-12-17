"""Protocol regression cases, independent of model accuracy."""
import unittest
from WorkerSource import understanding_model as m, understandings as rules


class FragmentEvidence(unittest.TestCase):
    def test_clock_only_ocr(self):
        source = '09:48\n5G\n75%\n12\n详情\n账单明天需要支付128元。'
        rows, _, _ = m.selection_window(source, 0, {'record_kind':'image'}, 'ocr')
        self.assertEqual([s for a,b,s in rows], ['账单明天需要支付128元。'])
        a,b,value = rows[0]
        self.assertEqual(value, source[a:b])

    def test_short_question_rechecked(self):
        root = {'record_kind':'note'}
        text = '下周能不能调整会议时间？'
        rows, _, _ = m.selection_window(text, 0, root, 'captured_text')
        answers = iter(['{"pick":[]}', '{"pick":[1]}'])
        result, audit = m.infer_page(lambda _: next(answers), rows, 'x', root, 'captured_text', rules)
        self.assertEqual(audit['recheck_state'], 'validated')
        self.assertEqual(result[0]['quote'], text)
        self.assertIn('question_text', result[0]['cues'])
        self.assertNotIn('status_text', result[0]['cues'])
        self.assertFalse(audit['complete_meaning_claimed'])

    def test_no_forced_picks(self):
        root = {'record_kind':'voice'}
        rows, _, _ = m.selection_window('请先确认订单号123。', 0, root, 'asr')
        result, audit = m.infer_page(lambda _: '{"pick":[]}', rows, 'x', root, 'asr', rules)
        self.assertEqual(result, [])
        self.assertEqual(audit['recheck_state'], 'validated')
