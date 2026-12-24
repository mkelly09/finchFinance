"""The short add form on Activity (FF-49, home/add_form.py)."""
from datetime import date
from decimal import Decimal

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse

from home import add_form
from home.models import Expense, Income, Transfer
from home.tests.factories import (
    PLAIN_STORAGES, log_in, make_account, make_bucket, make_category, make_expense, make_income_category,
    make_property, make_unit)


class StartingDateTests(TestCase):
    TODAY = date(2026, 12, 16)

    def test_today_in_this_month(self):
        self.assertEqual(add_form.starting_date(date(2026, 12, 1), self.TODAY), self.TODAY)

    def test_a_past_months_last_day(self):
        self.assertEqual(add_form.starting_date(date(2026, 11, 1), self.TODAY), date(2026, 11, 30))

    def test_a_future_months_first_day(self):
        self.assertEqual(add_form.starting_date(date(2027, 1, 1), self.TODAY), date(2027, 1, 1))


class VendorCategoryTests(TestCase):
    def test_each_vendor_gets_its_latest_category(self):
        groceries, treats = make_category("Groceries"), make_category("Treats")
        make_expense(5, groceries, day=date(2026, 11, 1), vendor_name="Corner Grocer")
        make_expense(5, treats, day=date(2026, 12, 1), vendor_name="corner  grocer")
        make_expense(5, groceries, day=date(2026, 10, 1), vendor_name="Corner Grocer")

        known = add_form.vendor_categories()

        self.assertEqual(known["corner grocer"], ["corner  grocer", treats.pk, "Treats"])

    def test_archived_categories_are_not_suggested(self):
        old = make_category("Old", is_archived=True)
        make_expense(5, old, vendor_name="Gone Shop")
        self.assertNotIn("gone shop", add_form.vendor_categories())


@override_settings(STORAGES=PLAIN_STORAGES)  # pages render without collectstatic (as on GitHub)
class SavingTests(TestCase):
    def setUp(self):
        log_in(self.client)
        self.url = reverse("dashboard")
        self.chequing = make_account("Chequing")
        self.savings = make_account("Savings")
        self.groceries = make_category("Groceries")

    def post(self, kind, prefix, **fields):
        data = {"entry_type": kind, "month": "2026-12", **{f"{prefix}-{k}": v for k, v in fields.items()}}
        return self.client.post(self.url, data)

    def test_an_expense_from_the_one_line(self):
        response = self.post("expense", "e", amount="37.48", vendor_name="Corner Grocer", category=self.groceries.pk,
                             date="2026-12-16", bank_account=self.chequing.pk, location="Ottawa")

        expense = Expense.objects.get()
        self.assertEqual((expense.amount, expense.vendor_name, expense.category, expense.bank_account, expense.location),
                         (Decimal("37.48"), "Corner Grocer", self.groceries, self.chequing, "Ottawa"))
        self.assertRedirects(response, f"{self.url}?month=2026-12&added={expense.pk}&added_type=expense",
                             fetch_redirect_response=False)

    def test_an_expense_with_the_folded_fields(self):
        prop = make_property("Cottage")
        unit = make_unit(prop, "MAIN")
        bucket = make_bucket(name="Repairs")
        receipt = SimpleUploadedFile("r.pdf", b"%PDF-1.4", content_type="application/pdf")
        self.client.post(self.url, {
            "entry_type": "expense", "e-amount": "340", "e-vendor_name": "Plumber", "e-category": self.groceries.pk,
            "e-date": "2026-12-08", "e-bank_account": self.chequing.pk, "e-notes": "Kitchen tap",
            "e-rental_unit": unit.pk, "e-withholding_category": bucket.pk, "e-location": "Arnprior",
            "e-receipts": receipt})

        expense = Expense.objects.get()
        self.assertEqual((expense.notes, expense.rental_unit, expense.withholding_category, expense.location),
                         ("Kitchen tap", unit, bucket, "Arnprior"))
        self.assertEqual(expense.attachments.count(), 1)

    def test_income_takes_the_sources_taxable_unless_chosen(self):
        pay = make_income_category("Pay", taxable_default=True)
        self.post("income", "i", amount="2500", income_category=pay.pk, date="2026-12-15",
                  bank_account=self.chequing.pk)
        self.post("income", "i", amount="100", income_category=pay.pk, date="2026-12-15",
                  bank_account=self.chequing.pk, taxable="False", notes="Gift card")

        first, second = Income.objects.order_by("amount")[1], Income.objects.order_by("amount")[0]
        self.assertTrue(first.taxable)
        self.assertEqual((second.taxable, second.notes, second.category), (False, "Gift card", "Pay"))

    def test_a_transfer_with_and_without_a_bucket(self):
        bucket = make_bucket(account=self.savings, name="Vacation")
        self.post("transfer", "t", amount="200", from_account=self.chequing.pk, to_account=self.savings.pk,
                  date="2026-12-14", withholding_category=bucket.pk, notes="Trip")
        self.post("transfer", "t", amount="50", from_account=self.chequing.pk, date="2026-12-14")

        trip, out = Transfer.objects.order_by("-amount")
        self.assertEqual((trip.withholding_category, trip.notes), (bucket, "Trip"))
        self.assertEqual((out.from_account, out.to_account), (self.chequing, None))

    def test_mistakes_show_in_the_form_and_save_nothing(self):
        other = make_bucket(account=make_account("Elsewhere"), name="Other")
        for kind, prefix, fields, field in (
                ("expense", "e", {"amount": "0", "vendor_name": "X", "category": self.groceries.pk,
                                  "date": "2026-12-01", "bank_account": self.chequing.pk}, "amount"),
                ("expense", "e", {"amount": "5", "vendor_name": "X", "category": self.groceries.pk,
                                  "date": "2026-12-01"}, "bank_account"),
                ("transfer", "t", {"amount": "5", "from_account": self.chequing.pk, "to_account": self.savings.pk,
                                   "date": "2026-12-01", "withholding_category": other.pk}, "withholding_category")):
            with self.subTest(field=field):
                response = self.post(kind, prefix, **fields)
                self.assertEqual(response.status_code, 200)
                form = response.context["add"]["forms"][kind]
                self.assertIn(field, form.errors)
                self.assertTrue(response.context["show_add"])
        self.assertFalse(Expense.objects.exists() or Transfer.objects.exists())

    def test_a_transfer_needs_an_account(self):
        response = self.post("transfer", "t", amount="5", date="2026-12-01")
        self.assertContains(response, "Choose a From or a To account.")

    def test_a_mistake_in_a_folded_field_opens_the_fold(self):
        response = self.post("expense", "e", amount="5", vendor_name="X", category=self.groceries.pk,
                             date="2026-12-01", bank_account=self.chequing.pk, rental_business_use_pct="500")
        self.assertTrue(response.context["add"]["forms"]["expense"].more_filled())


@override_settings(STORAGES=PLAIN_STORAGES)
class FormStartTests(TestCase):
    def setUp(self):
        log_in(self.client)
        self.chequing = make_account("Chequing")

    def forms(self, query):
        return self.client.get(reverse("dashboard") + query).context["add"]["forms"]

    def test_the_date_starts_on_the_months_last_day_for_a_past_month(self):
        self.assertEqual(self.forms("?month=2025-02")["expense"]["date"].value(), date(2025, 2, 28))

    def test_after_saving_the_date_and_account_stay(self):
        saved = make_expense(9, day=date(2026, 11, 20), bank_account=self.chequing)
        form = self.forms(f"?month=2026-11&added={saved.pk}&added_type=expense")["expense"]
        self.assertEqual((form["date"].value(), form["bank_account"].value(), form["amount"].value(),
                          form["vendor_name"].value(), form["category"].value()),
                         (date(2026, 11, 20), self.chequing.pk, None, None, None))

    def test_only_one_type_is_sent(self):
        page = self.client.get(reverse("dashboard") + "?month=2026-12").content.decode()
        self.assertEqual(page.count('name="e-amount"') + page.count('name="i-amount"') + page.count('name="t-amount"'), 3)
        self.assertIn('data-add-kind="income" hidden disabled', page)
        self.assertIn('data-add-kind="transfer" hidden disabled', page)


@override_settings(STORAGES=PLAIN_STORAGES)
class FoldLinkTests(TestCase):
    def test_the_fold_is_called_more(self):
        log_in(self.client)
        page = self.client.get(reverse("dashboard") + "?month=2026-12").content.decode()
        self.assertEqual(page.count('<summary class="ui-tx-link">More</summary>'), 3)
