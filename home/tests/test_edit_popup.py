"""The one edit pop-up (FF-54): home/edit_popup.py, parts/edit_popup.html, static/js/edit-popup.js."""
import tempfile
from datetime import date
from decimal import Decimal

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, TransactionTestCase, override_settings
from django.urls import reverse

from home import edit_popup
from home.models import BalanceAdjustment, Expense, MonthEndClose, Transfer
from home.tests.factories import (
    PLAIN_STORAGES, cra_category, log_in, make_account, make_bucket, make_category, make_expense, make_income,
    make_income_category, make_property, make_transfer, make_unit,
)

TODAY = date.today()


def popup(kind, obj):
    return reverse("edit_popup", args=[kind, obj.pk])


@override_settings(STORAGES=PLAIN_STORAGES)
class OpenFromEveryListTests(TestCase):
    """Every list of transactions opens the same pop-up, and the copied pop-ups are gone."""

    def setUp(self):
        log_in(self.client)
        self.account = make_account("Chequing")
        self.bucket = make_bucket(name="Car")
        self.food = make_category("Food")
        self.salary = make_income_category("Salary")
        self.prop = make_property("Cottage")
        self.unit = make_unit(self.prop)
        self.insurance = cra_category("Insurance")
        self.expense = make_expense(40, self.food, day=TODAY, bank_account=self.account,
                                    withholding_category=self.bucket, rental_unit=self.unit,
                                    cra_category=self.insurance)
        self.income = make_income(500, day=TODAY, income_category=self.salary, bank_account=self.account)
        self.transfer = make_transfer(25, self.account, self.bucket.account, day=TODAY, withholding_category=self.bucket)
        self.adjustment = BalanceAdjustment.objects.create(bank_account=self.account, date=TODAY, amount=5, reason="Fix")

    def assert_opens(self, page, *objects):
        html = self.client.get(page).content.decode()
        for kind, obj in objects:
            self.assertIn(f'data-edit-url="{popup(kind, obj)}"', html, f"{page} {kind}")
        for copied in ("openEditModal", "openIncomeEditModal", "openTransferEditModal", "editExpenseModal",
                       "editTransferModal", "modalBackdrop"):
            self.assertNotIn(copied, html, page)
        self.assertIn('<dialog id="edit-popup"', html)
        self.assertIn("js/edit-popup.js", html)

    def test_activity(self):
        self.assert_opens(f"/activity/?month={TODAY:%Y-%m}",
                          ("expense", self.expense), ("income", self.income), ("transfer", self.transfer))

    def test_says_what_is_being_edited(self):
        html = self.client.get(edit_popup.url_for("expense", self.expense)).content.decode()
        self.assertIn('is-expense">Money out</span>', html)
        html = self.client.get(edit_popup.url_for("income", self.income)).content.decode()
        self.assertIn('is-income">Money in</span>', html)

    def test_category_page(self):
        self.assert_opens(reverse("category_expense_list", args=["Food"]), ("expense", self.expense))

    def test_income_source_page(self):
        self.assert_opens(reverse("income_category_income_list", args=[self.salary.pk]), ("income", self.income))

    def test_bucket_page(self):
        self.assert_opens(reverse("withholding_category_detail", args=[self.bucket.pk]),
                          ("expense", self.expense), ("transfer", self.transfer))

    def test_rental_tax_page(self):
        self.assert_opens(reverse("rental_tax_category_detail", args=[self.prop.pk, self.insurance.pk]),
                          ("expense", self.expense))

    def test_account_page(self):
        self.assert_opens(reverse("bank_account_detail", args=[self.account.pk]),
                          ("expense", self.expense), ("income", self.income), ("transfer", self.transfer),
                          ("adjustment", self.adjustment))

    def test_old_edit_pages_still_work(self):
        for name, obj in (("expense_edit", self.expense), ("income_edit", self.income),
                          ("transfer_edit", self.transfer), ("balance_adjustment_edit", self.adjustment)):
            self.assertEqual(self.client.get(reverse(name, args=[obj.pk])).status_code, 200, name)


@override_settings(STORAGES=PLAIN_STORAGES)
class EditTests(TestCase):
    def setUp(self):
        log_in(self.client)
        self.account = make_account("Chequing")
        self.other = make_account("Savings")
        self.food = make_category("Food")
        self.bucket = make_bucket(name="Car")

    def post(self, kind, obj, **data):
        return self.client.post(popup(kind, obj), data, HTTP_X_REQUESTED_WITH="XMLHttpRequest")

    def expense_data(self, expense, **changes):
        return {"vendor_name": expense.vendor_name, "amount": str(expense.amount), "category": expense.category_id,
                "date": f"{expense.date:%Y-%m-%d}", "bank_account": expense.bank_account_id or "",
                "location": expense.location, "notes": expense.notes, **changes}

    def test_expense_form_has_every_field_of_the_edit_page(self):
        expense = make_expense(40, self.food, bank_account=self.account)
        html = self.client.get(popup("expense", expense)).content.decode()
        for name in ("vendor_name", "amount", "category", "date", "bank_account", "withholding_category",
                     "rental_unit", "receipts", "cra_category", "split_mode", "split_business", "split_personal",
                     "split_rental", "location", "notes"):
            self.assertIn(f'name="{name}"', html, name)
        self.assertIn("Pay from bucket", html)
        self.assertIn("ui-pop-rental", html)       # CRA category waits for a rental unit
        self.assertIn("data-edit-delete", html)

    def test_save_an_expense_with_a_bucket_and_a_receipt(self):
        expense = make_expense(40, self.food, bank_account=self.account)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        with override_settings(MEDIA_ROOT=tmp.name):
            response = self.post("expense", expense, **self.expense_data(
                expense, amount="42.50", withholding_category=self.bucket.pk, notes="Lunch",
                receipts=SimpleUploadedFile("receipt.pdf", b"%PDF")))
        self.assertEqual(response.json(), {"ok": True, "message": "Saved."})
        expense.refresh_from_db()
        self.assertEqual((expense.amount, expense.withholding_category, expense.notes),
                         (Decimal("42.50"), self.bucket, "Lunch"))
        self.assertEqual(expense.attachments.get().original_name, "receipt.pdf")

    def test_an_error_comes_back_inside_the_pop_up(self):
        expense = make_expense(40, self.food, bank_account=self.account)
        response = self.post("expense", expense, **self.expense_data(expense, amount=""))
        self.assertEqual(response.status_code, 400)
        self.assertContains(response, "ui-pop-field-error", status_code=400)
        self.assertContains(response, "data-edit-form", status_code=400)
        expense.refresh_from_db()
        self.assertEqual(expense.amount, Decimal("40"))

    def test_income_source_keeps_the_old_name_in_step(self):
        salary, bonus = make_income_category("Salary"), make_income_category("Bonus")
        income = make_income(500, income_category=salary, category="Salary", bank_account=self.account)
        response = self.post("income", income, income_category=bonus.pk, amount="600", date=f"{income.date:%Y-%m-%d}",
                             bank_account=self.account.pk, taxable="False", notes="")
        self.assertTrue(response.json()["ok"])
        income.refresh_from_db()
        self.assertEqual((income.income_category, income.category, income.amount, income.taxable),
                         (bonus, "Bonus", Decimal("600"), False))

    def test_transfer_and_adjustment_save(self):
        transfer = make_transfer(25, self.account, self.other)
        response = self.post("transfer", transfer, from_account=self.other.pk, to_account=self.account.pk,
                             amount="30", date=f"{transfer.date:%Y-%m-%d}", notes="Back", description="")
        self.assertTrue(response.json()["ok"])
        transfer.refresh_from_db()
        self.assertEqual((transfer.from_account, transfer.amount), (self.other, Decimal("30")))

        adjustment = BalanceAdjustment.objects.create(bank_account=self.account, date=transfer.date, amount=5,
                                                      reason="Fix")
        response = self.post("adjustment", adjustment, amount="-7", date=f"{adjustment.date:%Y-%m-%d}",
                             bank_account=self.account.pk, reason="Bank fee", notes="")
        self.assertTrue(response.json()["ok"])
        adjustment.refresh_from_db()
        self.assertEqual((adjustment.amount, adjustment.reason), (Decimal("-7"), "Bank fee"))

    def test_same_account_on_both_sides_is_refused(self):
        transfer = make_transfer(25, self.account, self.other)
        response = self.post("transfer", transfer, from_account=self.account.pk, to_account=self.account.pk,
                             amount="25", date=f"{transfer.date:%Y-%m-%d}")
        self.assertContains(response, "From and To are the same account.", status_code=400)

    def test_delete_each_kind(self):
        objects = [("expense", make_expense(40, self.food)), ("income", make_income(5)),
                   ("transfer", make_transfer(5, self.account, self.other)),
                   ("adjustment", BalanceAdjustment.objects.create(bank_account=self.account, date=TODAY,
                                                                   amount=1, reason="x"))]
        for kind, obj in objects:
            response = self.post(kind, obj, action="delete")
            self.assertTrue(response.json()["message"].startswith("Deleted"), kind)
            self.assertFalse(type(obj).objects.filter(pk=obj.pk).exists(), kind)

    def test_unknown_kind_is_not_found(self):
        self.assertEqual(self.client.get("/edit/vendor/1/").status_code, 404)


@override_settings(STORAGES=PLAIN_STORAGES)
class SplitTransferTests(TestCase):
    def setUp(self):
        log_in(self.client)
        self.chequing = make_account("Chequing")
        self.savings = make_account("Savings", is_withholding_account=True)
        self.car, self.tax = make_bucket(self.savings, "Car"), make_bucket(self.savings, "Tax")
        self.transfer = make_transfer(100, self.chequing, self.savings)

    def save(self, *parts, split="1"):
        data = {"from_account": self.chequing.pk, "to_account": self.savings.pk, "amount": "100",
                "date": f"{self.transfer.date:%Y-%m-%d}", "split_mode": split}
        for i, (amount, bucket) in enumerate(parts):
            data.update({f"split-{i}-amount": amount, f"split-{i}-from_account": self.chequing.pk,
                         f"split-{i}-to_account": self.savings.pk,
                         f"split-{i}-withholding_category": bucket.pk, f"split-{i}-notes": ""})
        return self.client.post(popup("transfer", self.transfer), data, HTTP_X_REQUESTED_WITH="XMLHttpRequest")

    def test_split_between_buckets(self):
        self.assertTrue(self.save(("60", self.car), ("40", self.tax)).json()["ok"])
        self.transfer.refresh_from_db()
        self.assertTrue(self.transfer.is_split_parent)
        parts = list(self.transfer.splits.order_by("split_order").values_list("amount", "withholding_category"))
        self.assertEqual(parts, [(Decimal("60"), self.car.pk), (Decimal("40"), self.tax.pk)])

        # A part opens the whole split, with its parts listed
        html = self.client.get(popup("transfer", self.transfer.splits.first())).content.decode()
        self.assertIn(f'action="{popup("transfer", self.transfer)}"', html)
        self.assertIn('name="split-1-amount" value="40.00"', html)

        # Resplit replaces the parts; Don't split makes it whole again
        self.assertTrue(self.save(("50", self.car), ("30", self.tax), ("20", self.car)).json()["ok"])
        self.assertEqual(self.transfer.splits.count(), 3)
        self.assertTrue(self.save(split="0").json()["ok"])
        self.transfer.refresh_from_db()
        self.assertFalse(self.transfer.is_split_parent)
        self.assertEqual(Transfer.objects.count(), 1)

    def test_parts_must_add_up(self):
        response = self.save(("60", self.car), ("30", self.tax))
        self.assertContains(response, "The parts add up to $90.00, but the transfer is $100.00.", status_code=400)
        self.assertContains(response, 'name="split-1-amount" value="30"', status_code=400)  # kept as typed
        self.transfer.refresh_from_db()
        self.assertFalse(self.transfer.is_split_parent)


@override_settings(STORAGES=PLAIN_STORAGES)
class ClosedMonthTests(TestCase):
    def setUp(self):
        log_in(self.client)
        self.account = make_account("Chequing")
        self.expense = make_expense(40, make_category("Food"), day=date(2026, 3, 10), bank_account=self.account)
        MonthEndClose.objects.create(month=date(2026, 3, 1), total_income=0, total_expenses=40, net_savings=-40)

    def test_says_so_and_locks_the_money_fields(self):
        html = self.client.get(popup("expense", self.expense)).content.decode()
        self.assertIn("March 2026 is closed. You can still change the vendor, note, receipt and rental details.", html)
        self.assertNotIn("data-edit-delete", html)
        for name in ("amount", "date", "category", "bank_account", "withholding_category"):
            self.assertRegex(html, rf'name="{name}"[^>]*disabled', name)
        self.assertNotRegex(html, r'name="notes"[^>]*disabled')

    def test_note_saves_and_the_amount_stays(self):
        response = self.client.post(popup("expense", self.expense), {
            "vendor_name": "Gardens", "amount": "99", "notes": "Client dinner", "location": "Ottawa"},
            HTTP_X_REQUESTED_WITH="XMLHttpRequest")
        self.assertTrue(response.json()["ok"])
        self.expense.refresh_from_db()
        self.assertEqual((self.expense.amount, self.expense.notes), (Decimal("40"), "Client dinner"))


@override_settings(STORAGES=PLAIN_STORAGES)
class ClosedMonthDeleteTests(TransactionTestCase):
    """Deleting runs in Django's own transaction, so this needs real commits to behave as on the site."""

    def test_delete_is_refused_inside_the_pop_up(self):
        log_in(self.client)
        expense = make_expense(40, make_category("Food"), day=date(2026, 3, 10))
        MonthEndClose.objects.create(month=date(2026, 3, 1), total_income=0, total_expenses=40, net_savings=-40)
        response = self.client.post(popup("expense", expense), {"action": "delete"},
                                    HTTP_X_REQUESTED_WITH="XMLHttpRequest")
        self.assertContains(response, "March 2026 is closed", status_code=400)
        self.assertTrue(Expense.objects.filter(pk=expense.pk).exists())
