"""Account balances follow transactions, transfers and edits (FF-03; the signals in home/signals.py)."""
import io
from datetime import date
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import TestCase, override_settings

from home.models import BalanceAdjustment, BankAccount, Category, Expense, Income, Transfer
from home.signals import should_update_balance
from home.tests.factories import PLAIN_STORAGES


START = date(2026, 3, 1)
TRACKED_DAY = date(2026, 4, 10)
BEFORE_START = date(2026, 2, 10)


class BalanceTestCase(TestCase):
    def setUp(self):
        self.a = self.account("A")
        self.b = self.account("B")
        self.untracked = BankAccount.objects.create(name="Untracked", current_balance=1000)

    def account(self, name):
        return BankAccount.objects.create(
            name=name, current_balance=1000, balance_tracking_enabled=True,
            balance_tracking_start_date=START)

    def assertBalances(self, a, b=1000):
        for account, expected in ((self.a, a), (self.b, b), (self.untracked, 1000)):
            account.refresh_from_db()
            self.assertEqual(account.current_balance, Decimal(str(expected)), account.name)


class BalancesFollowTransactionsTests(BalanceTestCase):
    """Income, expenses and adjustments share one account field, so they share these tests."""

    def cases(self):
        category = Category.objects.create(name="Food", monthly_limit=0)
        yield 1, Income, {}
        yield -1, Expense, {"vendor_name": "Shop", "category": category}
        yield 1, BalanceAdjustment, {"reason": "Bank reconciliation"}

    def each(self):
        for sign, model, extra in self.cases():
            with self.subTest(model=model.__name__):
                obj = model.objects.create(
                    date=TRACKED_DAY, amount=Decimal("100.10"), bank_account=self.a, **extra)
                self.assertBalances(Decimal("1000") + sign * Decimal("100.10"))
                yield sign, obj
                obj.delete()
                self.assertBalances(1000)

    def test_create_and_delete(self):
        for _ in self.each():
            pass

    def test_edit_amount(self):
        for sign, obj in self.each():
            obj.amount = Decimal("250.25")
            obj.save()
            self.assertBalances(Decimal("1000") + sign * Decimal("250.25"))

    def test_edit_with_form_strings(self):
        for sign, obj in self.each():
            obj.amount, obj.date = "250.25", "2026-05-01"
            obj.save()
            self.assertBalances(Decimal("1000") + sign * Decimal("250.25"))

    def test_edit_account(self):
        for sign, obj in self.each():
            obj.bank_account = self.b
            obj.save(update_fields=["bank_account"])
            self.assertBalances(1000, Decimal("1000") + sign * Decimal("100.10"))

    def test_move_to_untracked_account(self):
        for sign, obj in self.each():
            obj.bank_account = self.untracked
            obj.save()
            self.assertBalances(1000)

    def test_edit_date_across_tracking_start(self):
        for sign, obj in self.each():
            obj.date = BEFORE_START
            obj.save()
            self.assertBalances(1000)
            obj.date = TRACKED_DAY
            obj.save()
            self.assertBalances(Decimal("1000") + sign * Decimal("100.10"))

    def test_saving_without_changes_or_unrelated_edit(self):
        for sign, obj in self.each():
            obj.notes = "note"
            obj.save()
            obj.save()
            self.assertBalances(Decimal("1000") + sign * Decimal("100.10"))

    def test_unsaved_changes_are_ignored(self):
        for sign, obj in self.each():
            obj.amount = Decimal("999")
            obj.save(update_fields=["notes"])
            self.assertBalances(Decimal("1000") + sign * Decimal("100.10"))


class BalancesFollowTransfersTests(BalanceTestCase):
    def setUp(self):
        super().setUp()
        self.transfer = Transfer.objects.create(
            date=TRACKED_DAY, amount=100, from_account=self.a, to_account=self.b)

    def edit(self, **changes):
        for field, value in changes.items():
            setattr(self.transfer, field, value)
        self.transfer.save()

    def test_create_and_delete(self):
        self.assertBalances(900, 1100)
        self.transfer.delete()
        self.assertBalances(1000, 1000)

    def test_edit_amount(self):
        self.edit(amount=250)
        self.assertBalances(750, 1250)

    def test_swap_accounts(self):
        self.edit(from_account=self.b, to_account=self.a)
        self.assertBalances(1100, 900)

    def test_change_one_side(self):
        self.edit(to_account=self.untracked)
        self.assertBalances(900, 1000)
        self.edit(to_account=None)
        self.assertBalances(900, 1000)

    def test_same_account_both_sides(self):
        self.edit(to_account=self.a)
        self.assertBalances(1000, 1000)

    def test_split_is_not_counted_twice(self):
        self.edit(is_split_parent=True)
        for amount in (30, 70):
            Transfer.objects.create(date=TRACKED_DAY, amount=amount, from_account=self.a,
                                    to_account=self.b, parent_transfer=self.transfer)
        self.assertBalances(900, 1100)
        self.transfer.delete()
        self.assertBalances(1000, 1000)

    def test_edit_date_across_tracking_start(self):
        self.edit(date=BEFORE_START)
        self.assertBalances(1000, 1000)
        self.edit(date=TRACKED_DAY)
        self.assertBalances(900, 1100)


@override_settings(STORAGES=PLAIN_STORAGES)
class BalancePagesTests(BalanceTestCase):
    def setUp(self):
        super().setUp()
        self.client.force_login(get_user_model().objects.create_user("tester"))

    def edit_account(self, account, balance):
        self.client.post("/bank-accounts/", {
            "account_id": account.pk, "name": "Renamed", "account_type": "CHEQUING",
            "is_active": "on", "current_balance": balance})
        account.refresh_from_db()
        self.assertEqual(account.name, "Renamed")
        return account.current_balance

    def adjust(self, **data):
        return self.client.post(
            f"/accounts/{self.a.pk}/adjust-balance/",
            {"adjustment_date": "2026-04-10", "reason": "Bank reconciliation", **data})

    def test_pages_load(self):
        for url in ("/bank-accounts/", f"/accounts/{self.a.pk}/"):
            self.assertEqual(self.client.get(url).status_code, 200)

    def test_accounts_page_cannot_overwrite_tracked_balance(self):
        self.assertEqual(self.edit_account(self.a, "5"), 1000)

    def test_accounts_page_sets_untracked_balance(self):
        self.assertEqual(self.edit_account(self.untracked, "5"), 5)

    def test_actual_balance_creates_the_difference(self):
        self.adjust(actual_balance="1234.56")
        self.assertBalances(Decimal("1234.56"))
        self.assertEqual(BalanceAdjustment.objects.get().amount, Decimal("234.56"))

    def test_amount_still_works(self):
        self.adjust(amount="-25")
        self.assertBalances(975)

    def test_invalid_adjustments_do_nothing(self):
        for data in ({}, {"amount": "1", "actual_balance": "2"}, {"actual_balance": "NaN"},
                     {"actual_balance": "1000"},
                     {"actual_balance": "5", "adjustment_date": "2026-02-01"}):
            with self.subTest(data=data):
                self.adjust(**data)
                self.assertFalse(BalanceAdjustment.objects.exists())
        self.assertBalances(1000)


class RecalculateCommandTests(BalanceTestCase):
    def test_previews_unless_told_to_apply(self):
        BankAccount.objects.filter(pk=self.a.pk).update(current_balance=1500)
        call_command("recalculate_balances", stdout=io.StringIO())
        self.a.refresh_from_db()
        self.assertEqual(self.a.current_balance, 1500)


class ShouldUpdateBalanceTests(TestCase):
    """The signals only move a balance for tracked accounts, from the tracking start date on."""

    def test_rules(self):
        tracked = BankAccount(balance_tracking_enabled=True, balance_tracking_start_date=START)
        for account, day, expected in (
            (None, TRACKED_DAY, False),
            (BankAccount(), TRACKED_DAY, False),
            (BankAccount(balance_tracking_enabled=True), TRACKED_DAY, False),  # no start date
            (tracked, BEFORE_START, False),
            (tracked, START, True),
            (tracked, TRACKED_DAY, True),
        ):
            with self.subTest(account=account, day=day):
                self.assertEqual(should_update_balance(account, day), expected)
