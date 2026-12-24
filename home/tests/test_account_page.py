"""The account page (FF-55): one balance, Reconcile, and the shared list with a running balance."""
from datetime import date, timedelta
from decimal import Decimal

from django.test import TestCase, override_settings
from django.urls import reverse

from home.models import BalanceAdjustment, BankAccount
from home.tests.factories import (
    PLAIN_STORAGES, log_in, make_account, make_expense, make_income, make_tracked_account, make_transfer)

TODAY = date.today()


def D(value):
    return Decimal(str(value))


@override_settings(STORAGES=PLAIN_STORAGES)  # pages render without collectstatic (as on GitHub)
class AccountPageTestCase(TestCase):
    def setUp(self):
        log_in(self.client)
        self.account = make_tracked_account("Chequing", balance=1000, start=TODAY - timedelta(days=60))
        self.url = reverse("bank_account_detail", args=[self.account.pk])

    def live(self):
        self.account.refresh_from_db()
        return self.account.current_balance

    def reconcile(self, bank, **data):
        return self.client.post(reverse("reconcile_account", args=[self.account.pk]), {"bank_balance": bank, **data})

    def page(self, **query):
        return self.client.get(self.url, {"month": f"{TODAY:%Y-%m}", **query})


class ReconcileTests(AccountPageTestCase):
    def test_a_match_saves_today_and_the_balance(self):
        make_expense(40, day=TODAY, bank_account=self.account)

        self.reconcile("960.00")

        self.account.refresh_from_db()
        self.assertEqual((self.account.last_matched_on, self.account.last_matched_balance), (TODAY, D(960)))
        self.assertFalse(BalanceAdjustment.objects.exists())

    def test_a_difference_is_not_saved_as_a_match(self):
        response = self.client.post(reverse("reconcile_account", args=[self.account.pk]),
                                    {"bank_balance": "915.88", "action": "match"}, follow=True)

        self.assertContains(response, "a difference of −$84.12")
        self.account.refresh_from_db()
        self.assertIsNone(self.account.last_matched_on)
        self.assertFalse(BalanceAdjustment.objects.exists())

    def test_an_adjustment_makes_up_the_difference_and_counts_as_a_match(self):
        self.reconcile("$915.88", action="adjust", reason="Bank fee", notes="Monthly plan")

        adjustment = BalanceAdjustment.objects.get()
        self.assertEqual((adjustment.date, adjustment.amount, adjustment.reason, adjustment.notes),
                         (TODAY, D("-84.12"), "Bank fee", "Monthly plan"))
        self.assertEqual(self.live(), D("915.88"))
        self.assertEqual((self.account.last_matched_on, self.account.last_matched_balance), (TODAY, D("915.88")))

    def test_an_adjustment_with_no_reason_says_reconcile(self):
        self.reconcile("1010", action="adjust")
        self.assertEqual(BalanceAdjustment.objects.get().reason, "Reconcile")

    def test_nonsense_does_nothing(self):
        for bank in ("", "lots", "NaN"):
            with self.subTest(bank=bank):
                self.reconcile(bank, action="adjust")
        self.assertFalse(BalanceAdjustment.objects.exists())
        self.assertEqual(self.live(), D(1000))

    def test_an_untracked_account_cannot_be_reconciled(self):
        visa = make_account("Visa", current_balance=D(50))
        self.client.post(reverse("reconcile_account", args=[visa.pk]), {"bank_balance": "70", "action": "adjust"})
        self.assertFalse(BalanceAdjustment.objects.exists())
        self.assertNotContains(self.client.get(reverse("bank_account_detail", args=[visa.pk])), "data-reconcile-open")


class TopOfThePageTests(AccountPageTestCase):
    def test_the_newest_rows_balance_is_the_one_at_the_top(self):
        make_income(250, day=TODAY - timedelta(days=1), bank_account=self.account)
        make_expense(30, day=TODAY, bank_account=self.account)

        response = self.page()

        self.assertEqual(response.context["tx"].rows[0].balance, self.live())
        self.assertContains(response, '<div class="ui-big">$1,220.00</div>', html=True)

    def test_says_when_it_last_matched_and_what_came_since(self):
        BankAccount.objects.filter(pk=self.account.pk).update(last_matched_on=TODAY - timedelta(days=3))
        make_expense(5, day=TODAY - timedelta(days=4), bank_account=self.account)   # before the match
        for days_ago in (2, 1):
            make_expense(5, day=TODAY - timedelta(days=days_ago), bank_account=self.account)

        response = self.page()

        self.assertContains(response, "Matched the bank on")
        self.assertContains(response, "2 transactions since")

    def test_never_matched(self):
        self.assertContains(self.page(), "Not checked against the bank yet")

    def test_an_untracked_account_shows_its_list_without_balances(self):
        visa = make_account("Visa")
        make_expense(12, day=TODAY, bank_account=visa, vendor_name="Coffee")

        response = self.client.get(reverse("bank_account_detail", args=[visa.pk]))

        self.assertContains(response, "Coffee")
        self.assertContains(response, "Follow this account's balance")
        self.assertNotContains(response, 'class="ui-tx-bal"')


class AccountListTests(AccountPageTestCase):
    def setUp(self):
        super().setUp()
        self.other = make_tracked_account("Savings", balance=0, start=TODAY - timedelta(days=60))
        make_expense(40, day=TODAY, bank_account=self.account, vendor_name="Corner Grocer")
        make_expense(99, day=TODAY, bank_account=self.other, vendor_name="Elsewhere")
        make_transfer(200, from_account=self.account, to_account=self.other, day=TODAY)
        BalanceAdjustment.objects.create(bank_account=self.account, date=TODAY, amount=D("-2.50"), reason="Bank fee")

    def test_only_this_accounts_rows_with_adjustments_and_signed_transfers(self):
        rows = {r.name: r for r in self.page().context["tx"].rows}
        self.assertEqual(set(rows), {"Corner Grocer", "To Savings", "Balance adjustment"})
        self.assertEqual((rows["To Savings"].sign, rows["Balance adjustment"].sign), ("−", "−"))

    def test_the_balance_column_shows_only_in_date_order_with_no_filter(self):
        self.assertContains(self.page(), 'class="ui-tx-bal"')
        for query in ({"q": "grocer"}, {"type": "spending"}, {"sort": "largest"}, {"min": "10"}):
            with self.subTest(query=query):
                response = self.page(**query)
                self.assertFalse(response.context["tx"].balances)
                self.assertNotContains(response, 'class="ui-tx-bal"')
        self.assertTrue(self.page(when="all").context["tx"].balances)   # a date range keeps it
        self.assertTrue(self.page(sort="oldest").context["tx"].balances)

    def test_oldest_first_gives_the_same_balances(self):
        newest = [(r.kind, r.pk, r.balance) for r in self.page().context["tx"].rows]
        oldest = [(r.kind, r.pk, r.balance) for r in self.page(sort="oldest").context["tx"].rows]
        self.assertEqual(newest, oldest[::-1])

    def test_no_account_filter_or_saved_views_here(self):
        response = self.page()
        self.assertNotContains(response, 'data-tx-dd="account"')
        self.assertNotContains(response, 'data-tx-dd="save"')
        self.assertEqual(response.context["tx_tags"], [])

    def test_activity_still_lists_every_account_without_adjustments(self):
        rows = self.client.get(reverse("dashboard"), {"month": f"{TODAY:%Y-%m}"}).context["tx"].rows
        self.assertEqual({r.name for r in rows}, {"Corner Grocer", "Elsewhere", "Chequing to Savings"})
