"""Net worth says the same thing everywhere (FF-37, home/net_worth.py)."""
import io
from contextlib import redirect_stdout
from datetime import date
from decimal import Decimal
from unittest import mock

from django.test import TestCase, override_settings

from home import net_worth
from home.models import AccountSnapshot, BankAccountType, MonthEndClose, NetWorthSnapshot
from home.tests.factories import (
    PLAIN_STORAGES, log_in, make_account, make_expense, make_income, make_property,
    make_tracked_account)


def D(value):
    return Decimal(str(value))


class KindTests(TestCase):
    def test_tfsa_and_retirement_are_investments(self):
        for account_type in (BankAccountType.TFSA, BankAccountType.RETIREMENT):
            self.assertEqual(net_worth.kind(make_account(account_type=account_type)), net_worth.INVESTMENT)

    def test_cards_are_their_own_kind_and_the_rest_is_liquid(self):
        self.assertEqual(net_worth.kind(make_account(account_type=BankAccountType.CREDIT_CARD)),
                         net_worth.CREDIT_CARD)
        for account_type in (BankAccountType.CHEQUING, BankAccountType.SAVINGS, BankAccountType.OTHER):
            self.assertEqual(net_worth.kind(make_account(account_type=account_type)), net_worth.LIQUID)


class TotalsTests(TestCase):
    def setUp(self):
        make_account("Chequing", current_balance=D(1000))
        make_account("TFSA", account_type=BankAccountType.TFSA, current_balance=D(5000))
        make_account("RRSP", account_type=BankAccountType.RETIREMENT, current_balance=D(7000))
        make_account("Visa", account_type=BankAccountType.CREDIT_CARD, current_balance=D(-300))
        make_account("Closed", current_balance=D(999), is_active=False)

    def test_totals(self):
        totals = net_worth.Totals()
        self.assertEqual(totals.liquid, D(1000))
        self.assertEqual(totals.investment, D(12000))
        self.assertEqual(totals.credit_card_debt, D(300))  # a debt, not negative Liquid

    def test_a_card_in_credit_is_liquid(self):
        make_account("Amex", account_type=BankAccountType.CREDIT_CARD, current_balance=D(40))
        totals = net_worth.Totals()
        self.assertEqual(totals.liquid, D(1040))
        self.assertEqual(totals.credit_card_debt, D(300))


class BalanceOnTests(TestCase):
    def test_a_tracked_account_leaves_out_what_came_after(self):
        account = make_tracked_account(balance=1000, start=date(2026, 1, 1))
        make_income(200, day=date(2026, 6, 20), bank_account=account)
        make_expense(50, day=date(2026, 7, 3), bank_account=account)
        account.refresh_from_db()

        self.assertEqual(net_worth.balance_on(account), D(1150))
        self.assertEqual(net_worth.balance_on(account, date(2026, 6, 30)), D(1200))
        self.assertEqual(net_worth.balance_on(account, date(2026, 5, 31)), D(1000))

    def test_an_untracked_balance_is_used_as_typed(self):
        account = make_account(current_balance=D(500))
        make_expense(50, day=date(2026, 7, 3), bank_account=account)
        self.assertEqual(net_worth.balance_on(account, date(2026, 6, 30)), D(500))


@override_settings(STORAGES=PLAIN_STORAGES)  # pages render without collectstatic (as on GitHub)
class PagesAgreeTests(TestCase):
    def setUp(self):
        log_in(self.client)
        self.chequing = make_tracked_account("Chequing", balance=1000, start=date(2026, 1, 1))
        self.tfsa = make_account("TFSA", account_type=BankAccountType.TFSA, current_balance=D(5000))
        make_expense(100, day=date(2026, 7, 2), bank_account=self.chequing)  # after June ended

    def test_live_page_counts_the_tfsa_as_investments(self):
        context = self.client.get("/net-worth/").context
        self.assertEqual(context["liquid_assets"], D(900))
        self.assertEqual(context["retirement_assets"], D(5000))
        self.assertEqual([a["name"] for a in context["retirement_accounts"]], ["TFSA"])

    def test_close_preview_uses_month_end_balances(self):
        context = self.client.get("/month-end-close/?step=4&month=2026-06").context
        self.assertEqual(context["liquid_assets"], D(1000))
        self.assertEqual(context["investment_assets"], D(5000))

        step3 = self.client.get("/month-end-close/?step=3&month=2026-06").context
        self.assertEqual([a["balance"] for a in step3["regular_accounts"]], [D(1000)])
        self.assertEqual([a["name"] for a in step3["retirement_accounts"]], [" - TFSA"])

    def test_close_records_month_end_balances(self):
        with mock.patch("home.views.create_comprehensive_backup",
                        return_value=("backup.zip", {"zip_size": 0, "components": []})), \
                redirect_stdout(io.StringIO()):
            self.client.post("/month-end-close/?step=5&month=2026-06")
        close = MonthEndClose.objects.get(month=date(2026, 6, 1))

        snapshot = AccountSnapshot.objects.get(month_close=close, bank_account=self.chequing)
        self.assertEqual(snapshot.balance, D(1000))  # not today's 900
        totals = NetWorthSnapshot.objects.get(month_close=close)
        self.assertEqual(totals.liquid_assets, D(1000))
        self.assertEqual(totals.investment_assets, D(5000))


@override_settings(STORAGES=PLAIN_STORAGES)
class ValuationLabelTests(TestCase):
    def setUp(self):
        log_in(self.client)

    def test_each_property_shows_when_it_was_valued(self):
        make_property("Loft", estimated_value=D(400000), last_valued_date=date(2021, 5, 1))
        make_property("Cabin", estimated_value=D(200000))

        page = self.client.get("/net-worth/").content.decode()

        self.assertIn("Value, set May 2021", page)
        self.assertIn("Value, no valuation date", page)
        self.assertNotIn("Update it", page)  # the old revaluation prompt is gone
