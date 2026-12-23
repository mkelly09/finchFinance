"""Bucket balances: transfers in, minus transfers out and bucket-paid bills, worked out in home/buckets.py (FF-14)."""
from types import SimpleNamespace
from datetime import date
from decimal import Decimal

from django.test import TestCase, override_settings
from django.urls import reverse

from home import buckets as bucket_money
from home.models import Expense, WithholdingTransaction
from home.tests.factories import (
    PLAIN_STORAGES, log_in, make_account, make_bucket, make_category, make_expense, make_transfer,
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
        """The Savings account's figures and its buckets' figures, as the Buckets page shows them (FF-44 rows)."""
        response = self.client.get(f"/withholdings/?month={month}")
        rows = [r for r in response.context["with_goal"] + response.context["without_goal"]
                if r.bucket.account_id == self.savings.pk]
        buckets = {r.bucket.pk: SimpleNamespace(
            derived_balance=r.balance, month_contrib=r.deposited, month_payout=r.paid_out,
            month_net=r.deposited - r.paid_out,
            remaining_to_target=(r.goal - r.balance) if r.has_goal else None) for r in rows}
        account = SimpleNamespace(total_bucket_balance=sum(r.balance for r in rows))
        return account, buckets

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


@override_settings(STORAGES=PLAIN_STORAGES)
class SharedBucketFunctionTests(TestCase):
    """home/buckets.py, and every page that shows a bucket balance agrees with it."""

    def setUp(self):
        log_in(self.client)
        self.chequing = make_account("Chequing")
        self.savings = make_account("Savings", is_withholding_account=True, current_balance=Decimal("2000"))
        self.insurance = make_bucket(self.savings, "Insurance", monthly_target=Decimal("300"),
                                     target_amount=Decimal("1000"))
        self.tax = make_bucket(self.savings, "Property tax", monthly_target=Decimal("100"))
        make_transfer(300, self.chequing, self.savings, day=date(2026, 5, 20), withholding_category=self.insurance)
        make_transfer(200, self.chequing, self.savings, day=date(2026, 6, 3), withholding_category=self.insurance)
        make_transfer(50, self.savings, self.chequing, day=date(2026, 6, 4), withholding_category=self.insurance)
        make_expense(80, day=date(2026, 6, 10), withholding_category=self.insurance)
        make_transfer(100, self.chequing, self.savings, day=date(2026, 6, 5), withholding_category=self.tax)
        # The retired ledger is ignored everywhere.
        WithholdingTransaction.objects.create(category=self.insurance, date=date(2026, 6, 1), amount=999)

    def test_balance(self):
        self.assertEqual(bucket_money.balance(self.insurance), Decimal("370.00"))  # 300 + 200 - 50 - 80
        self.assertEqual(bucket_money.balances([self.insurance.id, self.tax.id]),
                         {self.insurance.id: Decimal("370.00"), self.tax.id: Decimal("100.00")})

    def test_bucket_with_nothing_recorded_is_zero(self):
        empty = make_bucket(self.savings, "Roof")
        self.assertEqual(bucket_money.balance(empty), Decimal("0.00"))

    def test_month_summary(self):
        summary = bucket_money.month_summary([self.insurance, self.tax], date(2026, 6, 1), date(2026, 6, 30))
        insurance = summary[self.insurance.id]
        self.assertEqual(insurance.balance, Decimal("370.00"))
        self.assertEqual(insurance.deposited, Decimal("200.00"))
        self.assertEqual(insurance.paid_out, Decimal("130.00"))   # 50 moved back out + the 80 bill
        self.assertEqual(insurance.to_fund(), Decimal("100.00"))  # target 300, 200 put in
        self.assertEqual(insurance.to_fund(Decimal("150")), Decimal("0.00"))  # never below 0
        self.assertEqual(insurance.remaining_to_target, Decimal("630.00"))
        self.assertEqual(summary[self.tax.id].to_fund(), Decimal("0.00"))

        may = bucket_money.month_summary([self.insurance], date(2026, 5, 1), date(2026, 5, 31))
        self.assertEqual(may[self.insurance.id].deposited, Decimal("300.00"))
        self.assertEqual(may[self.insurance.id].balance, Decimal("370.00"))  # balance is always today's

    def test_model_properties(self):
        self.assertEqual(self.insurance.balance, Decimal("370.00"))
        self.assertEqual(self.insurance.remaining_to_target(), Decimal("630.00"))
        self.assertEqual(self.savings.withholding_total, Decimal("470.00"))
        self.assertEqual(self.savings.unallocated_balance, Decimal("1530.00"))  # 2000 in the account - 470

    def test_bank_accounts_page_shows_unallocated(self):
        response = self.client.get(reverse("bank_accounts"))
        self.assertContains(response, "$1,530.00")

    def test_home_page(self):
        response = self.client.get("/?month=2026-06")
        rows = {row["name"]: row for row in response.context["withholding_summaries"]}
        insurance = rows["Insurance"]
        self.assertEqual(insurance["balance"], Decimal("370.00"))
        self.assertEqual(insurance["remaining"], Decimal("630.00"))
        self.assertEqual(insurance["month_contrib"], Decimal("200.00"))
        self.assertEqual(insurance["month_payout"], Decimal("130.00"))

    def test_bucket_page(self):
        response = self.client.get(reverse("withholding_category_detail", args=[self.insurance.pk]))
        self.assertEqual(response.context["derived_balance"], Decimal("370.00"))


@override_settings(STORAGES=PLAIN_STORAGES)
class ImportPaidFromBucketTests(TestCase):
    """The import review's "Paid from bucket" tags the expense; the retired ledger is no longer written."""

    def setUp(self):
        log_in(self.client)
        self.chequing = make_account("Chequing")
        self.bucket = make_bucket(make_account("Savings", is_withholding_account=True), "Insurance")
        self.food = make_category("Insurance bills")

    def post_row(self, **row):
        row = {"entry_type": "expense", "date": "2026-12-03", "vendor_name": "INSURER", "amount": "120.00",
               "expense_category": self.food.pk, "location": "Ottawa", **row}
        data = {"step": "review", "bank_account_id": self.chequing.pk, "form-TOTAL_FORMS": 1,
                "form-INITIAL_FORMS": 0, "form-MIN_NUM_FORMS": 0, "form-MAX_NUM_FORMS": 1000}
        data.update({f"form-0-{key}": value for key, value in row.items()})
        return self.client.post(reverse("import_transactions"), data)

    def test_paid_from_bucket(self):
        self.post_row(apply_to_withholding="on", withholding_category=self.bucket.pk)
        expense = Expense.objects.get(vendor_name="INSURER")
        self.assertEqual(expense.withholding_category, self.bucket)
        self.assertEqual(bucket_money.balance(self.bucket), Decimal("-120.00"))
        self.assertFalse(WithholdingTransaction.objects.exists())

    def test_bucket_chosen_but_not_ticked(self):
        self.post_row(withholding_category=self.bucket.pk)
        self.assertIsNone(Expense.objects.get(vendor_name="INSURER").withholding_category)

    def test_ticked_without_a_bucket_is_refused(self):
        response = self.post_row(apply_to_withholding="on")
        self.assertEqual(response.context["step"], "review")
        self.assertFalse(Expense.objects.exists())
