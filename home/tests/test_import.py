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


@override_settings(STORAGES=PLAIN_STORAGES)
class DuplicateCheckTests(TestCase):
    """The save step uses the review's own rule: account, amount and direction within 3 days (FF-19)."""

    def setUp(self):
        self.chequing = BankAccount.objects.create(name="Chequing")
        self.visa = BankAccount.objects.create(name="Visa")
        self.food = Category.objects.create(name="Food", monthly_limit=0)
        self.client.force_login(get_user_model().objects.create_user("tester"))

    def post_rows(self, rows):
        data = {"step": "review", "bank_account_id": self.chequing.pk,
                "form-TOTAL_FORMS": len(rows), "form-INITIAL_FORMS": 0,
                "form-MIN_NUM_FORMS": 0, "form-MAX_NUM_FORMS": 1000}
        for i, row in enumerate(rows):
            for key, value in row.items():
                data[f"form-{i}-{key}"] = value
        return self.client.post(reverse("import_transactions"), data, follow=True)

    def row(self, vendor="COSTCO", day="2026-12-03", amount="50.00", **extra):
        return {"entry_type": "expense", "date": day, "vendor_name": vendor, "amount": amount,
                "expense_category": self.food.pk, "location": "Ottawa", **extra}

    def existing(self, vendor="COSTCO", day=date(2026, 12, 3), account=None):
        return Expense.objects.create(date=day, vendor_name=vendor, amount=Decimal("50.00"), category=self.food,
                                      location="Ottawa", bank_account=account or self.chequing)

    def test_import_anyway_is_saved(self):
        self.existing()
        self.post_rows([self.row(already_entered="True")])  # marked by the review, then brought back
        self.assertEqual(Expense.objects.filter(vendor_name="COSTCO").count(), 2)

    def test_saving_twice_saves_once(self):
        rows = [self.row(), self.row("METRO", amount="12.00")]
        self.post_rows(rows)
        response = self.post_rows(rows)
        self.assertEqual(Expense.objects.count(), 2)
        self.assertContains(response, "Left out 2 row(s) already in the books")
        self.assertContains(response, "COSTCO $50.00 (expense &quot;COSTCO&quot; on Dec 3)")

    def test_a_different_name_a_day_later_still_matches(self):
        self.existing("AMZN Mktp CA", day=date(2026, 12, 1))
        self.post_rows([self.row("Amazon.ca*5483P3ET1")])
        self.assertEqual(Expense.objects.count(), 1)

    def test_four_days_apart_is_new(self):
        self.existing(day=date(2026, 11, 29))
        self.post_rows([self.row()])
        self.assertEqual(Expense.objects.count(), 2)

    def test_same_purchase_on_another_account_is_new(self):
        self.existing(account=self.visa)
        self.post_rows([self.row()])
        self.assertEqual(Expense.objects.count(), 2)

    def test_a_skipped_marked_row_keeps_its_match(self):
        # One $50 already in the books, two in the file: the review marked the first; the second is new.
        self.existing()
        self.post_rows([self.row(already_entered="True", skip="True"), self.row()])
        self.assertEqual(Expense.objects.count(), 2)

    def test_transfer_already_in_from_the_other_account(self):
        Transfer.objects.create(date=date(2026, 12, 3), amount=Decimal("300.00"),
                                from_account=self.chequing, to_account=self.visa)
        transfer = {"entry_type": "transfer", "date": "2026-12-04", "vendor_name": "PAYMENT THANK YOU",
                    "amount": "300.00", "from_account": self.chequing.pk, "to_account": self.visa.pk,
                    "location": "Ottawa"}
        self.post_rows([transfer])
        self.assertEqual(Transfer.objects.count(), 1)

