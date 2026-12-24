"""Saving the import review table."""
from datetime import date
from decimal import Decimal
from unittest import mock

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse

from home.models import BankAccount, Category, Expense, Transfer
from home.tests.factories import PLAIN_STORAGES


@override_settings(STORAGES=PLAIN_STORAGES)
class ImportIdenticalRowsTests(TestCase):
    """Identical rows in one import are all saved; only rows already in the database are skipped."""

    def setUp(self):
        self.chequing = BankAccount.objects.create(name="Chequing")
        self.ws = BankAccount.objects.create(name="WS")
        self.food = Category.objects.create(name="Food", monthly_limit=0)
        self.client.force_login(get_user_model().objects.create_user("tester"))

    def post_rows(self, rows):
        data = {"step": "review", "bank_account_id": self.chequing.pk,
                "form-TOTAL_FORMS": len(rows), "form-INITIAL_FORMS": 0,
                "form-MIN_NUM_FORMS": 0, "form-MAX_NUM_FORMS": 1000}
        for i, row in enumerate(rows):
            for key, value in row.items():
                data[f"form-{i}-{key}"] = value
        return self.client.post(reverse("import_transactions"), data)

    def transfer_row(self, skip=""):
        return {"entry_type": "transfer", "date": "2026-12-03", "vendor_name": "WS Investments INV",
                "amount": "1000.00", "from_account": self.chequing.pk, "to_account": self.ws.pk,
                "location": "Ottawa", "skip": skip}

    def test_three_transfers_one_already_entered(self):
        Transfer.objects.create(date=date(2026, 12, 3), amount=Decimal("1000.00"),
                                from_account=self.chequing, to_account=self.ws)
        self.post_rows([self.transfer_row() for _ in range(3)])
        self.assertEqual(Transfer.objects.filter(date=date(2026, 12, 3)).count(), 3)

    def test_identical_expenses_all_saved(self):
        row = {"entry_type": "expense", "date": "2026-12-03", "vendor_name": "TIM HORTONS",
               "amount": "2.50", "expense_category": self.food.pk, "location": "Ottawa"}
        self.post_rows([row, row])
        self.assertEqual(Expense.objects.filter(vendor_name="TIM HORTONS").count(), 2)
        self.post_rows([row, row, row])  # same file again: two match, one is new
        self.assertEqual(Expense.objects.filter(vendor_name="TIM HORTONS").count(), 3)

    def test_skipped_rows_not_saved(self):
        self.post_rows([self.transfer_row(skip="True"), self.transfer_row()])
        self.assertEqual(Transfer.objects.count(), 1)

    def test_skipped_row_stays_marked_after_a_form_error(self):
        no_category = {"entry_type": "expense", "date": "2026-12-03", "vendor_name": "COBS",
                       "amount": "19.00", "location": "Ottawa"}
        response = self.post_rows([self.transfer_row(skip="True"), no_category])
        self.assertEqual(response.context["step"], "review")
        self.assertEqual(Transfer.objects.count(), 0)
        page = response.content.decode()
        self.assertEqual(page.count("Import anyway"), 1)
        self.assertIn(">Skipped<", page)


@override_settings(STORAGES=PLAIN_STORAGES)
class AllOrNothingTests(TestCase):
    """A row that fails to save leaves nothing behind (FF-19)."""

    def setUp(self):
        self.chequing = BankAccount.objects.create(name="Chequing")
        self.food = Category.objects.create(name="Food", monthly_limit=0)
        self.client.force_login(get_user_model().objects.create_user("tester"))

    def test_a_failed_row_saves_nothing(self):
        from home.models import ImportBatch
        rows = [{"entry_type": "expense", "date": f"2026-12-0{n}", "vendor_name": f"SHOP {n}", "amount": "2.50",
                 "expense_category": self.food.pk, "location": "Ottawa"} for n in (1, 2, 3)]
        data = {"step": "review", "bank_account_id": self.chequing.pk,
                "form-TOTAL_FORMS": len(rows), "form-INITIAL_FORMS": 0,
                "form-MIN_NUM_FORMS": 0, "form-MAX_NUM_FORMS": 1000}
        for i, row in enumerate(rows):
            for key, value in row.items():
                data[f"form-{i}-{key}"] = value
        real_save, calls = Expense.save, []

        def save_then_fail(expense, *args, **kwargs):
            calls.append(expense)
            if len(calls) == 3:
                raise ValueError("disk full")
            return real_save(expense, *args, **kwargs)

        with mock.patch.object(Expense, "save", save_then_fail), self.assertLogs("home.views", "ERROR"):
            response = self.client.post(reverse("import_transactions"), data, follow=True)
        self.assertEqual(Expense.objects.count(), 0)
        self.assertEqual(ImportBatch.objects.count(), 0)
        self.assertContains(response, "Nothing was imported")
