"""The account page's running balance agrees with the live balance (FF-35, home/account_ledger.py; FF-55's list)."""
from datetime import date
from decimal import Decimal

from django.test import TestCase, override_settings
from django.urls import reverse

from home.models import BalanceAdjustment, BankAccount
from home.tests.factories import (
    PLAIN_STORAGES, log_in, make_account, make_expense, make_income, make_tracked_account, make_transfer)


def D(value):
    return Decimal(str(value))


@override_settings(STORAGES=PLAIN_STORAGES)  # pages render without collectstatic (as on GitHub)
class LedgerTestCase(TestCase):
    def setUp(self):
        log_in(self.client)
        # The live balance was typed in by hand, so it isn't the sum of the transactions
        self.account = make_tracked_account("Chequing", balance=5000, start=date(2026, 3, 1))

    def page(self, start, end, account=None):
        account = account or self.account
        url = reverse("bank_account_detail", args=[account.id])
        return self.client.get(url, {"from": start, "to": end})

    def rows(self, response):
        """The listed rows, newest first, as the page shows them."""
        return response.context["tx"].rows

    def balances(self, response):
        return [r.balance for r in self.rows(response)]

    def before(self, response):
        """The balance before the oldest row."""
        oldest = self.rows(response)[-1]
        return oldest.balance - oldest.change

    def live(self):
        self.account.refresh_from_db()
        return self.account.current_balance


class RunningBalanceTests(LedgerTestCase):
    def test_newest_row_shows_the_live_balance(self):
        make_income(200, day=date(2026, 4, 3), bank_account=self.account)
        make_expense(50, day=date(2026, 4, 9), bank_account=self.account)

        response = self.page("2026-04-01", "2026-04-30")

        self.assertEqual(self.live(), D(5150))
        self.assertEqual(self.balances(response), [D(5150), D(5200)])

    def test_a_month_in_the_middle_counts_the_months_before_it(self):
        """Looking at one month used to add only that month's rows to the February snapshot."""
        make_income(1000, day=date(2026, 3, 10), bank_account=self.account)
        make_expense(300, day=date(2026, 4, 10), bank_account=self.account)
        make_expense(100, day=date(2026, 5, 10), bank_account=self.account)

        april = self.page("2026-04-01", "2026-04-30")

        self.assertEqual(self.live(), D(5600))
        self.assertEqual(self.balances(april), [D(5700)])
        self.assertEqual(self.before(april), D(6000))

    def test_one_months_end_is_the_next_months_start(self):
        for month in (3, 4, 5):
            make_income(100 * month, day=date(2026, month, 5), bank_account=self.account)
            make_expense(40, day=date(2026, month, 20), bank_account=self.account)

        april = self.page("2026-04-01", "2026-04-30")
        may = self.page("2026-05-01", "2026-05-31")

        self.assertEqual(self.balances(april)[0], self.before(may))
        self.assertEqual(self.balances(may)[0], self.live())

    def test_ending_balance_is_the_newest_row_not_the_oldest(self):
        make_income(100, day=date(2026, 4, 2), bank_account=self.account)
        make_expense(30, day=date(2026, 4, 25), bank_account=self.account)

        response = self.page("2026-04-01", "2026-04-30")

        self.assertEqual(self.balances(response), [D(5070), D(5100)])

    def test_transfers_and_adjustments_count_both_ways(self):
        other = make_tracked_account("Savings", balance=0, start=date(2026, 3, 1))
        make_transfer(500, from_account=self.account, to_account=other, day=date(2026, 4, 5))
        make_transfer(120, from_account=other, to_account=self.account, day=date(2026, 4, 6))
        BalanceAdjustment.objects.create(
            bank_account=self.account, date=date(2026, 4, 7), amount=D("-2.50"), reason="Bank fee")

        response = self.page("2026-04-01", "2026-04-30")

        self.assertEqual(self.live(), D("4617.50"))
        self.assertEqual(self.balances(response), [D("4617.50"), D(4620), D(4500)])
        self.assertEqual([r.sign for r in self.rows(response)], ["−", "+", "−"])
        self.assertEqual([r.name for r in self.rows(response)][1:], ["From Savings", "To Savings"])

    def test_rows_before_tracking_began_have_no_balance(self):
        make_income(999, day=date(2026, 2, 20), bank_account=self.account)  # before the start: not counted
        make_income(100, day=date(2026, 3, 2), bank_account=self.account)

        response = self.page("2026-02-01", "2026-03-31")

        self.assertEqual(self.balances(response), [D(5100), None])
        self.assertEqual(self.live(), D(5100))


class SplitTransferTests(LedgerTestCase):
    def test_a_split_transfer_is_listed_once(self):
        other = make_tracked_account("Savings", balance=0, start=date(2026, 3, 1))
        parent = make_transfer(300, from_account=self.account, to_account=other,
                               day=date(2026, 4, 5), is_split_parent=True)
        for order, amount in enumerate((100, 200), start=1):
            make_transfer(amount, from_account=self.account, to_account=other, day=date(2026, 4, 5),
                          parent_transfer=parent, split_order=order)

        rows = self.rows(self.page("2026-04-01", "2026-04-30"))

        self.assertEqual([(r.kind, r.pk, r.change) for r in rows], [("transfer", parent.pk, D(-300))])
        self.assertEqual(self.live(), D(4700))
        self.assertEqual(rows[0].balance, D(4700))

    def test_a_part_into_another_account_counts_only_its_own_amount(self):
        savings = make_tracked_account("Savings", balance=0, start=date(2026, 3, 1))
        visa = make_tracked_account("Visa", balance=0, start=date(2026, 3, 1))
        parent = make_transfer(300, from_account=self.account, to_account=savings, day=date(2026, 4, 5),
                               is_split_parent=True)
        make_transfer(100, from_account=self.account, to_account=savings, day=date(2026, 4, 5),
                      parent_transfer=parent, split_order=1)
        make_transfer(200, from_account=savings, to_account=visa, day=date(2026, 4, 5),
                      parent_transfer=parent, split_order=2)

        rows = self.rows(self.page("2026-04-01", "2026-04-30"))

        self.assertEqual([r.change for r in rows], [D(-100)])
        self.assertEqual(rows[0].balance, self.live())
        self.assertEqual(self.live(), D(4900))


class UntrackedAccountTests(LedgerTestCase):
    def test_an_untracked_account_shows_no_balances(self):
        visa = make_account("Visa", current_balance=D(123))
        make_expense(40, day=date(2026, 4, 3), bank_account=visa)

        response = self.page("2026-04-01", "2026-04-30", account=visa)

        self.assertEqual(self.balances(response), [None])
        self.assertFalse(response.context["tx"].balances)
        self.assertEqual(response.status_code, 200)
        BankAccount.objects.get(pk=visa.pk)  # untouched
