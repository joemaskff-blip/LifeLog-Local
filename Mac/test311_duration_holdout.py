"""A separate exact-duration matrix through packaged Atlas HTTP-free CLI.

Ground truth is calculated from the written synthetic schedule, not from the
candidate's statistics, response text, model, or confidence. Semantic breadth
is separately tested in test310; this matrix is a coverage/amount check.
"""
import datetime as dt
import unittest

import test310_chat_query as fixture

class ExactDurationHoldout(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        fixture.ProductionChat.setUpClass()
        cls.addClassCleanup(fixture.ProductionChat.doClassCleanups)

    def test_four_distinct_read_scopes_over_25_calendar_days(self):
        case=fixture.ProductionChat()
        matrix=(
            ("{date} 做了什么？给我主要活动和原始证据。","combined"),
            ("{date} 的抖音使用时长是多少分钟？","application"),
            ("{date} 只看手机，我使用抖音多久？","phone"),
            ("{date} archive.invalid 网站时长是多少？","site"),
        )
        for i in range(2,27):
            date=fixture.BASE+dt.timedelta(days=i)
            for template,key in matrix:
                q=template.format(date=date.isoformat())
                expected={"combined":(i+15)*fixture.M,"application":(i+15)*fixture.M,
                          "phone":(i+10)*fixture.M,"site":15000}[key]
                with self.subTest(question=q):
                    out=case.turn(q)
                    self.assertEqual(case.observed(out),expected)
                    self.assertTrue(out["sources"][0]["refs"])

if __name__=='__main__':
    unittest.main()
