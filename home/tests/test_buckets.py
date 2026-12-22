"""Withholding bucket balances on the Withholdings page: transfers in, minus transfers out and bucket-paid bills."""
from datetime import date
from decimal import Decimal

from django.test import TestCase, override_settings

from home.models import WithholdingTransaction
from home.tests.factories import (
    PLAIN_STORAGES, log_in, make_account, make_bucket, make_expense, make_transfer,
)


@override_settings(STORAGES=PLAIN_STORAGES)
class BucketBalanceTests(TestCase):
    def setUp(self):
        log_in(self.client)
        self.chequing = make_account("Chequing")
        self.savings = make_account("Savings", is_withholding_account=True)
        self.insurance = make_bucket(self.savings, "Insurance", target_amount=Decimal("1000"))
        self.tax = make_bucket(self.savings, "Property tax")

    def page(self, month="2026-06"):
        response = self.client.get(f"/withholdings/?month={month}")
        account = next(a for a in response.context["accounts"] if a.pk == self.savings.pk)
        return account, {b.pk: b for b in account.withholding_categories.all()}

    def test_balance_is_in_minus_out_minus_bills(self):
        make_transfer(500, self.chequing, self.savings, withholding_category=self.insurance)
        make_transfer(100, self.savings, self.chequing, withholding_category=self.insurance)
        make_expense(50, withholding_category=self.insurance)
        _, buckets = self.page()
        self.assertEqual(buckets[self.insurance.pk].derived_balance, Decimal("350"))
        self.assertEqual(buckets[self.insurance.pk].remaining_to_target, Decimal("650"))
        self.assertEqual(buckets[self.tax.pk].derived_balance, Decimal("0"))

    def test_month_figures_only_count_that_month(self):
        make_transfer(300, self.chequing, self.savings, day=date(2026, 5, 20), withholding_category=self.insurance)
        make_transfer(200, self.chequing, self.savings, day=date(2026, 6, 3), withholding_category=self.insurance)
        make_expense(80, day=date(2026, 6, 10), withholding_category=self.insurance)
        _, buckets = self.page("2026-06")
        bucket = buckets[self.insurance.pk]
        self.assertEqual(bucket.derived_balance, Decimal("420"))  # all time
        self.assertEqual(bucket.month_contrib, Decimal("200"))
        self.assertEqual(bucket.month_payout, Decimal("80"))
        self.assertEqual(bucket.month_net, Decimal("120"))

    def test_account_total_adds_its_buckets(self):
        make_transfer(500, self.chequing, self.savings, withholding_category=self.insurance)
        make_transfer(250, self.chequing, self.savings, withholding_category=self.tax)
        account, _ = self.page()
        self.assertEqual(account.total_bucket_balance, Decimal("750"))

    def test_transfers_without_a_bucket_dont_count(self):
        make_transfer(500, self.chequing, self.savings)
        _, buckets = self.page()
        self.assertEqual(buckets[self.insurance.pk].derived_balance, Decimal("0"))

    def test_old_ledger_rows_are_not_used(self):
        # WithholdingTransaction is the legacy ledger; the page ignores it (FF-14 retires it).
        WithholdingTransaction.objects.create(category=self.insurance, date=date(2026, 6, 1), amount=999)
        _, buckets = self.page()
        self.assertEqual(buckets[self.insurance.pk].derived_balance, Decimal("0"))
