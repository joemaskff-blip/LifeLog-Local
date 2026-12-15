"""Observed MT5 money components are not total P&L and never enter replay context."""
import unittest
import test160_trade_intake as t


def cost(ident,at,seen,currency='USD',gross='-5.60',commission='-0.20',swap='0.10',fee='-0.07',finance_at=None):
    return f"F\t{ident}\t{t.S}\t{at+t.OFFSET}\t{t.upper(seen)}\t{t.upper(seen if finance_at is None else finance_at)}\t{currency}\t{gross}\t{commission}\t{swap}\t{fee}"


class MoneyObservations(unittest.TestCase):
    setUp=t.TradeIntake.setUp
    run_request=t.TradeIntake.run_request
    put=t.TradeIntake.put
    poll=t.TradeIntake.poll

    def test_only_joined_attested_components_are_counted(self):
        cut=t.CUT
        self.put(1,[t.deal("11",cut,cut+1000),t.deal("12",cut,cut+1000),
                    cost("11",cut,cut+1000),cost("13",cut,cut+1000,gross="999")])
        self.assertEqual(self.poll()['accepted'],1)
        out=self.run_request({'mode':'summary'})['summaries'][0]
        self.assertIsNone(out['profit'])
        self.assertEqual((out['known_money_deals'],out['unknown_money_deals']),(1,1))
        self.assertEqual(out['observed_money'][0],dict(currency='USD',count=1,gross='-5.60',
                commission='-0.20',swap='0.10',fee='-0.07',reported_components_subtotal='-5.77'))
        view=self.run_request({'mode':'context','source':t.A,'cut_ms':cut})['context']
        self.assertNotIn('observed_money',view)

    def test_conflicts_or_untrusted_currency_are_not_summed(self):
        cut=t.CUT
        self.put(1,[t.deal("11",cut,cut+1000),cost("11",cut,cut+1000),cost("11",cut,cut+1000,gross='-100')])
        self.put(2,[cost("11",cut,cut+1000,currency='other')])
        totals=self.poll()
        self.assertEqual((totals['accepted'],totals['rejected']),(1,1))
        out=self.run_request({'mode':'summary'})['summaries'][0]
        self.assertFalse(out['observed_money'])
        self.assertEqual(out['gaps']['ambiguous_deal_economics'],1)
        self.assertIsNone(out['profit'])


    def test_cost_from_an_older_revision_is_not_inherited(self):
        cut=t.CUT
        self.put(1,[t.deal("11",cut,cut+1000),cost("11",cut,cut+1000,finance_at=cut+1500)])
        self.put(2,[t.deal("11",cut,cut+4000,price="111")])
        self.assertEqual(self.poll()['accepted'],2)
        out=self.run_request({'mode':'summary'})['summaries'][0]
        self.assertEqual((out['known_money_deals'],out['unknown_money_deals']),(0,1))
        self.assertEqual(out['entry_events'][0]['price'],'111')
