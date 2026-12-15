"""CP34: alternate native reading still sees only the authorized report sources."""
import json
import unittest
import test250_product_research as fixture_base
from WorkerSource import statistics as st
from test140_memory import atlas

class GroundedReport(unittest.TestCase):
    def test_note_excerpt_and_visibility_are_production_statistics(self):
        fixture=fixture_base.ProductResearch()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        with fixture_base.api.database(fixture.home) as con:
            atlas.schema(con)
            identifier="00000000-0000-4000-8000-000000003401"
            at=fixture_base.api.bounds("2026-04-05")[0]+3_600_000
            fixture_base.api.maclog(con,[dict(id=identifier,at=at,kind="note",body="合成：尚未决定方案甲")])
        def read():
            return fixture.worker(dict(mode='report',period='day',anchor='2026-04-05',include_content=True))
        out=read()['report']
        self.assertEqual(out['content_records'][0]['id'],identifier)
        self.assertEqual(out['content_records'][0]['excerpt'],"合成：尚未决定方案甲")
        self.assertEqual(out['content_records'][0]['provenance'],'user_record')
        self.assertEqual(out['model_observations']['status'],'not_generated')
        with fixture_base.api.database(fixture.home) as con:
            con.execute("INSERT INTO ll_review VALUES (?, ?, ?)",(identifier,"隐藏",""))
        hidden=read()['report']
        self.assertNotIn(identifier,json.dumps(hidden))
        self.assertNotIn("方案甲",hidden['markdown'])

    def test_role_does_not_conflate_chatgpt_with_user_intent(self):
        self.assertEqual(st.labels("open","ChatGPT"),(("AI 工具",),"app_role_not_intent"))


class NativeDashboardDimensions(unittest.TestCase):
    def test_app_website_hour_parity_and_unknown_time(self):
        from contextlib import closing
        import sqlite3
        import test310_chat_query as cp31
        cp31.ProductionChat.setUpClass()
        self.addCleanup(cp31.ProductionChat.doClassCleanups)
        sample=cp31.ProductionChat()
        result=sample.worker("statistics",dict(mode="dashboard",distribution=True,**{"from":str(cp31.LAST),"through":str(cp31.LAST)}))
        extra=result['distribution']
        app={r['name']:r for r in extra['applications']}['抖音']
        site={r['name']:r for r in extra['websites']}['archive.invalid']
        self.assertEqual(app['observed_ms'],44*60_000)
        self.assertEqual(site['observed_ms'],15_000)
        self.assertEqual(result['totals']['observed_ms'],44*60_000)
        self.assertEqual(extra['hours'][9]['observed_ms'],44*60_000)
        self.assertIsNone(extra['hours'][0]['observed_ms'])
        self.assertGreaterEqual(len(app['refs']),4)
        self.assertEqual(len(site['refs']),1)
        self.assertEqual(extra['basis'],'observed_only_dimensions_overlap')
        self.assertEqual(sample.observed(sample.turn('昨天主要浏览了哪些网站？')),site['observed_ms'])
        # Revocation is observed by both projections; original source remains.
        with closing(sqlite3.connect(sample.home/'LifeLog.sqlite3')) as c,c:
            c.execute("CREATE TABLE IF NOT EXISTS ll_review(id TEXT PRIMARY KEY,state TEXT,correction TEXT)")
            c.execute("INSERT INTO ll_review VALUES (?, '排除', '')",(site['refs'][0],))
        redacted=sample.worker("statistics",dict(mode="dashboard",distribution=True,**{"from":str(cp31.LAST),"through":str(cp31.LAST)}))
        self.assertEqual(redacted['distribution']['websites'],[])
