"""Closed months are locked (FF-04)."""
import tempfile
from datetime import date
from decimal import Decimal
from unittest import mock

from django.contrib.auth import get_user_model
from django.db import transaction
from django.test import TestCase, TransactionTestCase, override_settings

from home.models import (
    BalanceAdjustment, BankAccount, Category, Expense, Income, MonthEndClose, NetWorthSnapshot, Transfer, WithholdingCategory, WithholdingTransaction,
)
from home.month_lock import MonthLockedError
from home.tests.factories import PLAIN_STORAGES


@override_settings(STORAGES=PLAIN_STORAGES)
class MonthLockTests(TestCase):
    """FF-04: a closed month's amounts, dates and accounts are frozen until it is reopened."""

    def setUp(self):
        self.account = BankAccount.objects.create(name="Chequing")
        self.food = Category.objects.create(name="Food", monthly_limit=0)
        self.expense = Expense.objects.create(
            date=date(2026, 3, 10), vendor_name="Gardens", category=self.food, amount=Decimal("40.00"),
            bank_account=self.account)
        self.april = Expense.objects.create(
            date=date(2026, 4, 2), vendor_name="Bakery", category=self.food, amount=Decimal("8.00"))
        self.close = MonthEndClose.objects.create(
            month=date(2026, 3, 1), total_income=0, total_expenses=40, net_savings=-40)
        self.user = get_user_model().objects.create_user("tester")
        self.client.force_login(self.user)

    def reload(self, obj):
        return type(obj).objects.get(pk=obj.pk)

    def test_amount_date_and_account_are_frozen(self):
        for field, value in [("amount", Decimal("41.00")), ("date", date(2026, 4, 1)),
                             ("bank_account", None), ("category", Category.objects.create(name="Lock test", monthly_limit=0))]:
            expense = self.reload(self.expense)
            setattr(expense, field, value)
            with self.assertRaises(MonthLockedError, msg=field):
                expense.save()
        self.assertEqual(self.reload(self.expense).amount, Decimal("40.00"))

    def test_notes_vendor_and_tax_tags_stay_editable(self):
        expense = self.reload(self.expense)
        expense.notes = "Business lunch"
        expense.vendor_name = "Farm Boy"
        expense.rental_business_use_pct = Decimal("50")
        expense.save()
        self.assertEqual(self.reload(self.expense).notes, "Business lunch")

    def test_cannot_move_into_add_to_or_delete_from_a_closed_month(self):
        self.april.date = date(2026, 3, 31)
        with self.assertRaises(MonthLockedError):
            self.april.save()
        with self.assertRaises(MonthLockedError), transaction.atomic():
            self.expense.delete()
        withholding = WithholdingCategory.objects.create(account=self.account, name="Tax")
        for model, fields in [
            (Expense, dict(vendor_name="X", category=self.food, amount=1)),
            (Income, dict(amount=1)),
            (Transfer, dict(amount=1, to_account=self.account)),
            (BalanceAdjustment, dict(bank_account=self.account, amount=1, reason="x")),
            (WithholdingTransaction, dict(category=withholding, amount=1)),
        ]:
            with self.assertRaises(MonthLockedError, msg=model.__name__):
                model.objects.create(date=date(2026, 3, 15), **fields)

    def test_reopened_month_can_be_changed(self):
        self.close.is_locked = False
        self.close.save()
        self.expense.amount = Decimal("41.00")
        self.expense.save()
        self.expense.delete()

    def popup_edit(self, **changes):
        data = {"expense_id": self.expense.pk, "date": "2026-03-10", "vendor_name": "Gardens",
                "category": "Food", "amount": "40.00", "bank_account": self.account.pk, **changes}
        return self.client.post("/activity/", data, HTTP_X_REQUESTED_WITH="XMLHttpRequest")

    def test_dashboard_popup_blocks_amount_but_saves_notes(self):
        response = self.popup_edit(amount="41.00")
        self.assertEqual(response.status_code, 400)
        self.assertTrue(response.json()["error"].startswith("March 2026 is closed"))
        self.assertEqual(self.reload(self.expense).amount, Decimal("40.00"))

        response = self.popup_edit(notes="Client dinner")
        self.assertTrue(response.json()["success"])
        self.assertEqual(self.reload(self.expense).notes, "Client dinner")

    def test_edit_page_redirects_back_with_a_message(self):
        page = f"/expenses/{self.expense.pk}/edit/"
        response = self.client.post(page, {
            "date": "2026-03-10", "vendor_name": "Gardens", "category": self.food.pk, "amount": "99.00",
            "location": "Ottawa", "bank_account": self.account.pk,
        }, HTTP_REFERER="http://testserver" + page, follow=True)
        self.assertEqual(response.redirect_chain[0][0], "http://testserver" + page)
        self.assertContains(response, "March 2026 is closed")
        self.assertEqual(self.reload(self.expense).amount, Decimal("40.00"))

    def test_receipts_can_be_added_to_a_closed_month(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        with override_settings(MEDIA_ROOT=tmp.name):
            from django.core.files.uploadedfile import SimpleUploadedFile
            self.client.post(f"/expenses/{self.expense.pk}/edit/", {
                "expense_id": self.expense.pk,
                "files": SimpleUploadedFile("receipt.pdf", b"%PDF"),
            })
        self.assertEqual(self.expense.attachments.count(), 1)

    def test_reopen_needs_a_reason_and_records_who_and_why(self):
        self.client.post("/month-end-close/reopen/", {"month": "2026-03", "reason": " "})
        self.assertTrue(self.reload(self.close).is_locked)

        response = self.client.post(
            "/month-end-close/reopen/", {"month": "2026-03", "reason": "Wrong account on Gardens"}, follow=True)
        close = self.reload(self.close)
        self.assertFalse(close.is_locked)
        self.assertEqual(close.reopened_by, "tester")
        self.assertEqual(close.reopen_reason, "Wrong account on Gardens")
        self.assertIsNotNone(close.reopened_at)
        self.assertContains(response, "Reopened")

    def test_wizard_offers_reopen_on_closed_months(self):
        response = self.client.get("/month-end-close/")
        self.assertContains(response, "Reopen March 2026")

    @mock.patch("home.views.create_comprehensive_backup",
                return_value=("backup.zip", {"zip_size": 0, "components": []}))
    def test_closing_a_reopened_month_again_replaces_its_totals(self, _backup):
        NetWorthSnapshot.objects.create(
            month_close=self.close, liquid_assets=500, investment_assets=0, credit_card_debt=0,
            property_value=0, property_mortgage=0, liabilities=0, total_net_worth=500)
        self.close.account_snapshots.create(bank_account=self.account, balance=500)
        BankAccount.objects.filter(pk=self.account.pk).update(current_balance=9999)  # months later
        self.client.post("/month-end-close/reopen/", {"month": "2026-03", "reason": "Fix amount"})
        expense = self.reload(self.expense)
        expense.amount = Decimal("45.00")
        expense.save()

        self.client.post("/month-end-close/?step=5&month=2026-03")

        close = MonthEndClose.objects.get(month=date(2026, 3, 1))
        self.assertTrue(close.is_locked)
        self.assertEqual(close.total_expenses, Decimal("45.00"))
        self.assertEqual(close.reopen_reason, "Fix amount")
        self.assertEqual(close.reopened_by, "tester")
        self.assertEqual(close.net_worth_snapshot.get().liquid_assets, 500)
        self.assertEqual(close.account_snapshots.get().balance, 500)


@override_settings(STORAGES=PLAIN_STORAGES)
class MonthLockDeleteTests(TransactionTestCase):
    """Deleting runs in Django's own transaction, so this needs real commits to behave as on the site."""

    def test_dashboard_delete_shows_the_reason(self):
        food = Category.objects.create(name="Food", monthly_limit=0)
        expense = Expense.objects.create(date=date(2026, 3, 10), category=food, amount=Decimal("40.00"))
        MonthEndClose.objects.create(month=date(2026, 3, 1), total_income=0, total_expenses=40, net_savings=-40)
        self.client.force_login(get_user_model().objects.create_user("tester"))

        response = self.client.post(
            "/activity/", {"expense_id": expense.pk, "delete_expense": "1"},
            HTTP_X_REQUESTED_WITH="XMLHttpRequest")

        self.assertEqual(response.status_code, 400)
        self.assertIn("March 2026 is closed", response.json()["error"])
        self.assertTrue(Expense.objects.filter(pk=expense.pk).exists())
