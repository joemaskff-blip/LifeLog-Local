"""Defensive CP28 check: local consent and immutable version history."""
import datetime as dt
import unittest
import test225_research as base
from test225_research import r, plan, ms, REGISTER


class VoluntaryFollowUp(unittest.TestCase):
    setUp=base.ResearchTests.setUp
    invoke=base.ResearchTests.invoke

    def test_successor_links_exact_previous_hash_without_mutation(self):
        p=plan()
        p['protocol_note']='只记录我自愿选择的改变。'
        parent,_=r.commit(self.con,p,ms(REGISTER),confirmed=True)
        child,_=r.commit(self.con,dict(p,title='合成新假设'),ms(REGISTER),confirmed=True,previous=parent['study_id'])
        self.assertNotEqual(child['study_id'],parent['study_id'])
        self.assertEqual(child['previous_id'],parent['study_id'])
        self.assertEqual(child['previous_sha256'],parent['prereg_sha256'])
        self.assertEqual(r.by_id(self.con,parent['study_id'])[0],parent)
        self.assertEqual(r.by_id(self.con,child['study_id'])[0],child)
        with self.assertRaises(ValueError):
            r.commit(self.con,p,ms(REGISTER),confirmed=True,previous='0'*32)

    def test_adherence_opt_in_only_today_and_revision_preserved(self):
        study,_=r.commit(self.con,plan(axis='paired',design='voluntary_randomized'),ms(REGISTER),
                         confirmed=True,randomize=True,random_bit=lambda:0)
        y=study['schedule'][0]['comparison_day']; x=study['schedule'][0]['baseline_day']
        self.assertIsNone(r.adherence(self.con,r.by_id(self.con,
            r.commit(self.con,plan(),ms(REGISTER),confirmed=True)[0]['study_id'])[0])['unreported'])
        when=ms(dt.datetime.combine(dt.date.fromisoformat(y),dt.time(12),tzinfo=r.ZONE))
        for key,ok in [(y,False),(x,True)]:
            with self.assertRaises(ValueError):
                r.attest(self.con,study['study_id'],key,'followed',ok,when)
        self.assertEqual(r.attest(self.con,study['study_id'],y,'unsure',True,when)['recorded'],1)
        self.assertEqual(r.attest(self.con,study['study_id'],y,'unsure',True,when)['recorded'],1)
        last=r.attest(self.con,study['study_id'],y,'not_followed',True,when)
        self.assertEqual(last['latest'][0]['state'],'not_followed')
        rows=self.con.execute('SELECT state FROM behavioral_adherence_v1 ORDER BY seq').fetchall()
        self.assertEqual([x[0] for x in rows],['unsure','not_followed'])
        self.assertEqual(last['method'],'voluntary_self_report_not_verified')
