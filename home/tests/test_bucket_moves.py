"""A bucket keeps its balance when its money moves to another bucket account (FF-13)."""
from datetime import date
from decimal import Decimal
from io import StringIO

from django.core.management import call_command
from django.test import TestCase, override_settings
from django.urls import reverse

from home import buckets as bucket_money
from home.models import BankAccount, Transfer
from home.tests.factories import (
    PLAIN_STORAGES, log_in, make_account, make_bucket, make_expense, make_tracked_account, make_transfer,
)


@override_settings(STORAGES=PLAIN_STORAGES)
class BucketFollowsItsMoneyTests(TestCase):
    def setUp(self):
        log_in(self.client)
        self.chequing = make_tracked_account("Chequing", balance=5000)
        self.old = make_tracked_account("Old savings", balance=0, is_withholding_account=True)
        self.new = make_tracked_account("New savings", balance=0, is_withholding_account=True)
        self.wedding = make_bucket(self.old, "Wedding")
        make_transfer(1000, self.chequing, self.old, day=date(2026, 5, 1), withholding_category=self.wedding)
        make_transfer(500, self.chequing, self.old, day=date(2026, 6, 1), withholding_category=self.wedding)
        make_expense(200, day=date(2026, 6, 15), withholding_category=self.wedding)

    def move(self, tagged):
        make_transfer(1300, self.old, self.new, day=date(2026, 12, 10),
                      withholding_category=self.wedding if tagged else None)
        self.wedding.account = self.new
        self.wedding.save()

    def test_untagged_move_keeps_the_balance(self):
        self.move(tagged=False)
        self.assertEqual(bucket_money.balance(self.wedding), Decimal("1300.00"))

    def test_tagged_move_keeps_the_balance(self):
        self.move(tagged=True)
        self.assertEqual(bucket_money.balance(self.wedding), Decimal("1300.00"))
        december = bucket_money.month_summary([self.wedding], date(2026, 12, 1), date(2026, 12, 31))
        self.assertEqual(december[self.wedding.id].deposited, Decimal("0.00"))
        self.assertEqual(december[self.wedding.id].paid_out, Decimal("0.00"))

    def test_accounts_after_the_move(self):
        self.move(tagged=False)
        self.old.refresh_from_db()
        self.new.refresh_from_db()
        self.assertEqual(self.old.unallocated_balance, Decimal("200.00"))  # the bill was paid from elsewhere
        self.assertEqual(self.new.withholding_total, Decimal("1300.00"))
        self.assertEqual(self.new.unallocated_balance, Decimal("0.00"))

    def test_bucket_page_keeps_its_history(self):
        self.move(tagged=True)
        url = reverse("withholding_category_detail", args=[self.wedding.pk])
        response = self.client.get(url + "?month=2026-12&when=year")
        self.assertEqual(response.context["r"].balance, Decimal("1300.00"))
        rows = [(row.kind, row.change, row.detail) for row in reversed(response.context["tx"].rows)]
        expense = response.context["tx"].rows[1].obj
        self.assertEqual(rows, [
            ("transfer", Decimal("1000"), "Into the bucket"), ("transfer", Decimal("500"), "Into the bucket"),
            ("expense", Decimal("-200"), expense.category.name),
            ("transfer", Decimal("0"), "Moved between bucket accounts"),
        ])
        html = response.content.decode()
        self.assertIn("+$1,000.00", html)
        self.assertIn("−$200.00", html)
        self.assertNotIn('name="bucket"', html)          # locked to the bucket: no Bucket filter
        self.assertNotIn('value="income"', html)         # buckets hold no income

    def test_money_leaving_for_a_normal_account_still_counts(self):
        self.move(tagged=False)
        make_transfer(300, self.new, self.chequing, day=date(2026, 12, 20), withholding_category=self.wedding)
        self.assertEqual(bucket_money.balance(self.wedding), Decimal("1000.00"))


@override_settings(STORAGES=PLAIN_STORAGES)
class MoveBetweenBucketsTests(TestCase):
    """The Buckets page's "move money between buckets" form."""

    def setUp(self):
        log_in(self.client)
        self.chequing = make_tracked_account("Chequing", balance=5000)
        self.cash = make_tracked_account("Cash", balance=0, is_withholding_account=True)
        self.tfsa = make_tracked_account("TFSA", balance=0, is_withholding_account=True)
        self.vacation = make_bucket(self.cash, "Vacation")
        self.roof = make_bucket(self.cash, "Roof")
        self.wedding = make_bucket(self.tfsa, "Wedding")
        make_transfer(1000, self.chequing, self.cash, withholding_category=self.vacation)

    def move(self, from_bucket, to_bucket, amount="400"):
        self.client.post(reverse("withholding_bucket_transfer"), {
            "from_bucket": from_bucket.pk, "to_bucket": to_bucket.pk, "amount": amount, "date": "2026-06-20"})

    def balance(self, account):
        return BankAccount.objects.get(pk=account.pk).current_balance

    def test_same_account(self):
        self.move(self.vacation, self.roof)
        self.assertEqual(bucket_money.balance(self.vacation), Decimal("600.00"))
        self.assertEqual(bucket_money.balance(self.roof), Decimal("400.00"))
        self.assertEqual(self.balance(self.cash), Decimal("1000.00"))

    def test_different_accounts_moves_the_money_once(self):
        self.move(self.vacation, self.wedding)
        self.assertEqual(bucket_money.balance(self.vacation), Decimal("600.00"))
        self.assertEqual(bucket_money.balance(self.wedding), Decimal("400.00"))
        self.assertEqual(self.balance(self.cash), Decimal("600.00"))
        self.assertEqual(self.balance(self.tfsa), Decimal("400.00"))


@override_settings(STORAGES=PLAIN_STORAGES)
class FF13CommandTests(TestCase):
    def setUp(self):
        self.chequing = make_tracked_account("TD CHEQUINGS", balance=5000)
        self.ws_cash = make_tracked_account("Wealthsimple Cash", balance=0, is_withholding_account=True)
        self.rrsp = make_tracked_account("Wealthsimple RRSP", balance=100000, is_withholding_account=True)
        self.sunlife = make_tracked_account("Sunlife Retirement", balance=200000)
        self.wedding = make_bucket(self.ws_cash, "Wedding")
        self.tax = make_bucket(self.ws_cash, "Property tax")
        self.rrsp_bucket = make_bucket(self.rrsp, "RRSP Contributions")
        make_transfer(43032.76, self.chequing, self.ws_cash, day=date(2026, 6, 1), withholding_category=self.wedding)
        make_transfer(53514.79, self.chequing, self.ws_cash, day=date(2026, 6, 1), withholding_category=self.tax)

    def run_command(self, *args):
        out = StringIO()
        call_command("ff13_move_ws_cash", *args, stdout=out)
        return out.getvalue()

    def test_dry_run_changes_nothing(self):
        transfers = Transfer.objects.count()
        output = self.run_command()
        self.assertIn("Dry run", output)
        self.assertEqual(Transfer.objects.count(), transfers)
        self.assertFalse(BankAccount.objects.filter(name="Wealthsimple Savings").exists())
        self.wedding.refresh_from_db()
        self.assertEqual(self.wedding.account, self.ws_cash)

    def test_apply(self):
        self.run_command("--apply")
        tfsa_savings = BankAccount.objects.get(name="Wealthsimple TFSA Savings")
        ws_savings = BankAccount.objects.get(name="Wealthsimple Savings")
        for bucket, account in [(self.wedding, tfsa_savings), (self.tax, ws_savings), (self.rrsp_bucket, self.rrsp)]:
            bucket.refresh_from_db()
            self.assertEqual(bucket.account, account)
        self.assertEqual(bucket_money.balance(self.wedding), Decimal("43032.76"))
        self.assertEqual(bucket_money.balance(self.tax), Decimal("53514.79"))
        self.assertEqual(tfsa_savings.current_balance, Decimal("43032.76"))
        self.assertEqual(ws_savings.current_balance, Decimal("53514.79"))
        self.assertEqual(self.balance("Wealthsimple Cash"), Decimal("0.00"))
        self.assertEqual(self.balance("Sunlife Retirement"), Decimal("64238.48"))
        self.assertEqual(self.balance("Wealthsimple RRSP"), Decimal("235761.52"))

        self.run_command("--apply")  # a second run changes nothing
        self.assertEqual(Transfer.objects.filter(date=date(2026, 12, 10)).count(), 3)
        self.assertEqual(BankAccount.objects.get(name="Wealthsimple Savings").current_balance, Decimal("53514.79"))

    def balance(self, name):
        return BankAccount.objects.get(name=name).current_balance
