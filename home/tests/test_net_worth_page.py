"""The net worth page (FF-58): the number, what changed, what you own and what it is made of, on made-up closes."""
from datetime import date
from decimal import Decimal as D

from django.test import TestCase, override_settings

from home import net_worth_page
from home.models import (AccountSnapshot, BankAccountType, MonthEndClose, NetWorthSnapshot, PropertyValueSnapshot,
                         RentalProperty)
from home.tests.factories import PLAIN_STORAGES, log_in, make_account, make_property


def close(month, liquid, investments, home_value=0, mortgage=0, card=0):
    c = MonthEndClose.objects.create(month=month, total_income=0, total_expenses=0, net_savings=0, is_locked=True)
    NetWorthSnapshot.objects.create(
        month_close=c, liquid_assets=D(liquid), investment_assets=D(investments), property_value=D(home_value),
        property_mortgage=D(mortgage), credit_card_debt=D(card), liabilities=D(mortgage) + D(card),
        total_net_worth=D(liquid) + D(investments) + D(home_value) - D(mortgage) - D(card))
    return c


@override_settings(STORAGES=PLAIN_STORAGES)
class NetWorthPageTests(TestCase):
    def setUp(self):
        log_in(self.client)
        RentalProperty.objects.update(is_active=False)   # the ones migrations seed

    def with_a_home(self):
        home = make_property("Test Lakeside", estimated_value=D(400000))
        months = [close(date(2026, m, 1), 10000 + m * 1000, 50000 + m * 500, 400000, 300000 - m * 1000)
                  for m in range(1, 8)]
        for c, m in zip(months, range(1, 8)):
            PropertyValueSnapshot.objects.create(month_close=c, property=home, market_value=D(400000),
                                                 mortgage_balance=D(300000 - m * 1000), equity=D(100000 + m * 1000))
        return months

    def test_what_changed_adds_up_to_the_change(self):
        self.with_a_home()
        c = close(date(2026, 8, 1), 15000, 52000, 420000, 292000, card=1500)   # a new value and some card debt
        page = net_worth_page.build(date(2026, 12, 1))
        before = NetWorthSnapshot.objects.get(month_close__month=date(2026, 7, 1)).total_net_worth
        change = c.net_worth_snapshot.first().total_net_worth - before
        self.assertEqual(page["change"], change)
        self.assertEqual(sum(r["amount"] for r in page["changes"]), change)
        self.assertEqual({r["name"]: r["amount"] for r in page["changes"]}, {"Cash saved": D(-2000), "Investments": D(-1500),
                                                 "Mortgages paid down": D(1000), "Home values": D(20000),
                                                 "Card debt": D(-1500)})

    def test_bars_match_each_month(self):
        self.with_a_home()
        page = net_worth_page.build(date(2026, 12, 1))
        chart = page["chart"]
        for i, snap in enumerate(NetWorthSnapshot.objects.order_by("month_close__month")):
            self.assertAlmostEqual(chart["homes"][i] + chart["cash"][i] + chart["investments"][i],
                                   float(snap.total_net_worth), places=2)
            self.assertEqual(chart["homes"][i], float(snap.property_value - snap.property_mortgage))
        self.assertIsNone(chart["other"])

    def test_change_over_each_range(self):
        self.with_a_home()
        page = net_worth_page.build(date(2026, 12, 1))
        months = list(NetWorthSnapshot.objects.order_by("month_close__month").values_list("total_net_worth", flat=True))
        spans = page["spans"]
        self.assertEqual((spans[6]["change"], spans[6]["label"]), (months[-1] - months[0], "in six months"))
        # Seven months of history: a year and "All" both go back to the first close, and say so.
        self.assertEqual((spans[12]["change"], spans[12]["label"]), (months[-1] - months[0], "since Jan 2026"))
        self.assertEqual(spans[0]["label"], "since Jan 2026")
        self.assertEqual(page["span"], spans[12])
        html = self.client.get("/net-worth/").content.decode()
        self.assertIn('data-span="6" hidden>', html)
        self.assertIn('data-span="12">', html)

    def test_what_changed_opens_to_the_accounts_and_homes(self):
        months = self.with_a_home()
        chequing = make_account("Test Chequing")
        savings = make_account("Test Savings")
        tfsa = make_account("Test TFSA", account_type=BankAccountType.TFSA)
        for c, cheq, sav, tf in ((months[-2], 12000, 4000, 53000), (months[-1], 11000, 6000, 53500)):
            AccountSnapshot.objects.create(month_close=c, bank_account=chequing, balance=D(cheq))
            AccountSnapshot.objects.create(month_close=c, bank_account=savings, balance=D(sav))
            AccountSnapshot.objects.create(month_close=c, bank_account=tfsa, balance=D(tf))
        page = net_worth_page.build(date(2026, 12, 1))
        rows = {r["name"]: r for r in page["changes"]}
        # Cash rose 1,000 in July: savings +2,000 and chequing -1,000, biggest first.
        self.assertEqual(rows["Cash saved"]["detail"], [("Test Savings", D(2000)), ("Test Chequing", D(-1000))])
        self.assertEqual(rows["Investments"]["detail"], [("Test TFSA", D(500))])
        self.assertEqual(rows["Mortgages paid down"]["detail"], [("Test Lakeside", D(1000))])
        for r in page["changes"]:
            self.assertEqual(sum(a for _, a in r["detail"]), r["amount"])
        html = self.client.get("/net-worth/").content.decode()
        self.assertIn('aria-controls="chg-1"', html)

    def test_detail_says_what_it_cannot_tie_to_an_account(self):
        months = self.with_a_home()
        chequing = make_account("Test Chequing")
        AccountSnapshot.objects.create(month_close=months[-1], bank_account=chequing, balance=D(400))
        cash = {r["name"]: r for r in net_worth_page.build(date(2026, 12, 1))["changes"]}["Cash saved"]
        self.assertEqual(cash["detail"], [("Test Chequing", D(400)), ("Not tied to one account", D(600))])

    def test_each_month_has_its_biggest_moves(self):
        months = self.with_a_home()
        chequing = make_account("Test Chequing")
        tfsa = make_account("Test TFSA", account_type=BankAccountType.TFSA)
        for i, c in enumerate(months):
            AccountSnapshot.objects.create(month_close=c, bank_account=chequing, balance=D(11000 + i * 1000))
            AccountSnapshot.objects.create(month_close=c, bank_account=tfsa, balance=D(50500 + i * 500))
        rows = net_worth_page.build(date(2026, 12, 1))["rows"]
        self.assertEqual(rows[-1]["movers"], [])                       # the first close has nothing to compare with
        self.assertEqual(rows[0]["movers"], [("Test Chequing", D(1000)), ("Test Lakeside mortgage paid down", D(1000)),
                                             ("Test TFSA", D(500))])
        self.assertEqual(sum(a for _, a in rows[0]["movers"]), rows[0]["change"])
        html = self.client.get("/net-worth/").content.decode()
        self.assertIn("Biggest moves in Jul 2026", html)
        self.assertNotIn("Biggest moves in Jan 2026", html)

    def test_movers_keep_the_top_five(self):
        rows = [{"name": "Cash saved", "amount": D(21), "detail": [(f"A{i}", D(i)) for i in range(1, 7)]}]
        self.assertEqual(net_worth_page.movers(rows), [("A6", D(6)), ("A5", D(5)), ("A4", D(4)), ("A3", D(3)),
                                                       ("A2", D(2)), ("Everything else", D(1))])

    def test_the_page(self):
        self.with_a_home()
        html = self.client.get("/net-worth/").content.decode()
        self.assertIn("Net worth at the end of July", html)
        self.assertIn("What changed in July", html)
        self.assertIn('aria-label="Months shown"', html)
        self.assertIn("After mortgages", html)
        self.assertIn('id="madeOfChart"', html)
        self.assertIn("Every month in numbers", html)
        self.assertNotIn("Asset Allocation", html)          # the pie and its tables are gone

    def test_what_you_own_opens_to_the_accounts(self):
        months = self.with_a_home()
        chequing = make_account("Test Chequing")
        tfsa = make_account("Test TFSA", account_type=BankAccountType.TFSA)
        AccountSnapshot.objects.create(month_close=months[-1], bank_account=chequing, balance=D(17000))
        AccountSnapshot.objects.create(month_close=months[-1], bank_account=tfsa, balance=D(53500))
        owned = {r["key"]: r for r in net_worth_page.build(date(2026, 12, 1))["owned"]}
        self.assertEqual([(b["name"], b["after"]) for b in owned["cash"]["behind"]], [("Test Chequing", D(17000))])
        self.assertEqual([(b["name"], b["after"]) for b in owned["investments"]["behind"]], [("Test TFSA", D(53500))])
        self.assertEqual((owned["homes"]["after"], owned["homes"]["full"]), (D(107000), D(400000)))
        self.assertEqual(owned["homes"]["after_percent"] + owned["investments"]["after_percent"]
                         + owned["cash"]["after_percent"], 100)

    def test_one_closed_month_only(self):
        close(date(2026, 11, 1), 20000, 30000)
        page = net_worth_page.build(date(2026, 12, 1))
        self.assertNotIn("change", page)
        html = self.client.get("/net-worth/").content.decode()
        self.assertIn("Net worth at the end of November", html)
        self.assertNotIn("What changed", html)
        self.assertNotIn('id="madeOfChart"', html)
        self.assertNotIn('aria-label="Months shown"', html)

    def test_no_properties(self):
        close(date(2026, 10, 1), 20000, 30000)
        close(date(2026, 11, 1), 21000, 30500)
        page = net_worth_page.build(date(2026, 12, 1))
        self.assertEqual([r["key"] for r in page["owned"]], ["investments", "cash"])
        html = self.client.get("/net-worth/").content.decode()
        self.assertNotIn('aria-label="Homes counted at"', html)
        self.assertNotIn('class="ui-nw-figs"', html)   # no home cards
        self.assertIn("<b>+$1,500</b> in November", html)

    def test_no_closes_yet(self):
        make_account("Test Chequing", current_balance=D(2500))
        html = self.client.get("/net-worth/").content.decode()
        self.assertIn("Net worth today", html)
        self.assertIn("$2,500", html)
        self.assertIn("Close a month to start the history", html)

    def test_unlocked_closes_are_left_out(self):
        close(date(2026, 10, 1), 20000, 30000)
        MonthEndClose.objects.update(is_locked=False)
        self.assertIsNone(net_worth_page.build(date(2026, 12, 1))["latest"])
