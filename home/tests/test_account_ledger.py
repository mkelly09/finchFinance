"""The account page's running balance agrees with the live balance (FF-35, home/account_ledger.py)."""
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
        return self.client.get(url, {"start_date": start, "end_date": end})

    def rows(self, response):
        """The listed rows, newest first, as the page shows them."""
        return [e for month in response.context["entries_by_month"] for e in month["entries"]]

    def live(self):
        self.account.refresh_from_db()
        return self.account.current_balance


class RunningBalanceTests(LedgerTestCase):
    def test_newest_row_shows_the_live_balance(self):
        make_income(200, day=date(2026, 4, 3), bank_account=self.account)
        make_expense(50, day=date(2026, 4, 9), bank_account=self.account)

        rows = self.rows(self.page("2026-04-01", "2026-04-30"))

        self.assertEqual(self.live(), D(5150))
        self.assertEqual([r["balance"] for r in rows], [D(5150), D(5200)])

    def test_a_month_in_the_middle_counts_the_months_before_it(self):
        """Looking at one month used to add only that month's rows to the February snapshot."""
        make_income(1000, day=date(2026, 3, 10), bank_account=self.account)
        make_expense(300, day=date(2026, 4, 10), bank_account=self.account)
        make_expense(100, day=date(2026, 5, 10), bank_account=self.account)

        april = self.page("2026-04-01", "2026-04-30")

        self.assertEqual(self.live(), D(5600))
        self.assertEqual([r["balance"] for r in self.rows(april)], [D(5700)])
        self.assertEqual(april.context["starting_balance"], D(6000))
        self.assertEqual(april.context["ending_balance"], D(5700))

    def test_one_months_end_is_the_next_months_start(self):
        for month in (3, 4, 5):
            make_income(100 * month, day=date(2026, month, 5), bank_account=self.account)
            make_expense(40, day=date(2026, month, 20), bank_account=self.account)

        april = self.page("2026-04-01", "2026-04-30").context
        may = self.page("2026-05-01", "2026-05-31").context

        self.assertEqual(april["ending_balance"], may["starting_balance"])
        self.assertEqual(may["ending_balance"], self.live())

    def test_ending_balance_is_the_newest_row_not_the_oldest(self):
        make_income(100, day=date(2026, 4, 2), bank_account=self.account)
        make_expense(30, day=date(2026, 4, 25), bank_account=self.account)

        response = self.page("2026-04-01", "2026-04-30")

        self.assertEqual(response.context["ending_balance"], self.rows(response)[0]["balance"])
        self.assertEqual(response.context["ending_balance"], D(5070))

    def test_transfers_and_adjustments_count_both_ways(self):
        other = make_tracked_account("Savings", balance=0, start=date(2026, 3, 1))
        make_transfer(500, from_account=self.account, to_account=other, day=date(2026, 4, 5))
        make_transfer(120, from_account=other, to_account=self.account, day=date(2026, 4, 6))
        BalanceAdjustment.objects.create(
            bank_account=self.account, date=date(2026, 4, 7), amount=D("-2.50"), reason="Bank fee")

        rows = self.rows(self.page("2026-04-01", "2026-04-30"))

        self.assertEqual(self.live(), D("4617.50"))
        self.assertEqual([r["balance"] for r in rows], [D("4617.50"), D(4620), D(4500)])

    def test_rows_before_tracking_began_have_no_balance(self):
        make_income(999, day=date(2026, 2, 20), bank_account=self.account)  # before the start: not counted
        make_income(100, day=date(2026, 3, 2), bank_account=self.account)

        response = self.page("2026-02-01", "2026-03-31")

        self.assertEqual([r["balance"] for r in self.rows(response)], [D(5100), None])
        self.assertEqual(response.context["ending_balance"], D(5100))
        self.assertEqual(self.live(), D(5100))


class SplitTransferTests(LedgerTestCase):
    def test_a_split_transfer_is_listed_once_as_its_parts(self):
        other = make_tracked_account("Savings", balance=0, start=date(2026, 3, 1))
        parent = make_transfer(300, from_account=self.account, to_account=other,
                               day=date(2026, 4, 5), is_split_parent=True)
        for order, amount in enumerate((100, 200), start=1):
            make_transfer(amount, from_account=self.account, to_account=other, day=date(2026, 4, 5),
                          parent_transfer=parent, split_order=order)

        rows = self.rows(self.page("2026-04-01", "2026-04-30"))

        self.assertNotIn(parent.id, [r["transfer_id"] for r in rows])
        self.assertEqual(sorted(r["raw_amount"] for r in rows), [D(100), D(200)])
        self.assertEqual(self.live(), D(4700))
        self.assertEqual(rows[0]["balance"], D(4700))


class UntrackedAccountTests(LedgerTestCase):
    def test_an_untracked_account_shows_no_balances(self):
        visa = make_account("Visa", current_balance=D(123))
        make_expense(40, day=date(2026, 4, 3), bank_account=visa)

        response = self.page("2026-04-01", "2026-04-30", account=visa)

        self.assertEqual([r["balance"] for r in self.rows(response)], [None])
        self.assertIsNone(response.context["starting_balance"])
        self.assertIsNone(response.context["ending_balance"])
        self.assertEqual(response.status_code, 200)
        BankAccount.objects.get(pk=visa.pk)  # untouched
