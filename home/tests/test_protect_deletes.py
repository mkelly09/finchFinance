"""Things in use can't be deleted (FF-05)."""
from datetime import date

from django.contrib.auth import get_user_model
from django.db import transaction
from django.db.models import ProtectedError
from django.test import TestCase, override_settings

from home.models import BankAccount, Category, Expense, Income, IncomeCategory, WithholdingCategory
from home.tests.factories import PLAIN_STORAGES


@override_settings(STORAGES=PLAIN_STORAGES)
class ProtectDeletesTests(TestCase):
    """FF-05: deleting a category, account or bucket never takes transactions or history with it."""

    def setUp(self):
        self.account = BankAccount.objects.create(name="Chequing")
        self.food = Category.objects.create(name="Food", monthly_limit=0)
        self.salary = IncomeCategory.objects.create(name="Salary")
        self.bucket_account = BankAccount.objects.create(name="Savings", is_withholding_account=True)
        self.bucket = WithholdingCategory.objects.create(account=self.bucket_account, name="Insurance")
        self.expense = Expense.objects.create(
            date=date(2026, 12, 3), vendor_name="Gardens", category=self.food, amount=10,
            bank_account=self.account, withholding_category=self.bucket)
        Income.objects.create(date=date(2026, 12, 5), amount=100, income_category=self.salary,
                              bank_account=self.account)
        self.client.force_login(get_user_model().objects.create_user("tester"))

    def post_settings(self, action, obj):
        return self.client.post("/categories/", {"action": action, "id": obj.pk}, follow=True)

    def test_used_items_cannot_be_deleted_anywhere(self):
        for obj in (self.food, self.salary, self.bucket, self.account, self.bucket_account):
            with self.assertRaises(ProtectedError, msg=str(obj)), transaction.atomic():
                obj.delete()
        self.assertEqual(Expense.objects.count(), 1)
        self.assertEqual(Income.objects.count(), 1)

    def test_settings_page_explains_and_suggests_archive(self):
        response = self.post_settings("expense_delete", self.food)
        self.assertContains(response, "Food can&#x27;t be deleted because it is still used by 1 expense.")
        self.assertContains(response, "Archive it instead")
        self.assertTrue(Category.objects.filter(pk=self.food.pk).exists())

        response = self.post_settings("income_delete", self.salary)
        self.assertContains(response, "still used by 1 income entry")
        response = self.post_settings("withholding_delete", self.bucket)
        self.assertContains(response, "still used by 1 expense")

    def test_accounts_page_suggests_marking_inactive(self):
        response = self.client.post(
            "/bank-accounts/", {"delete_account": "1", "account_id": self.bucket_account.pk}, follow=True)
        self.assertContains(response, "still used by 1 bucket")
        self.assertContains(response, "Untick Active")
        self.assertTrue(BankAccount.objects.filter(pk=self.bucket_account.pk).exists())

    def test_unused_items_can_still_be_deleted(self):
        spare = Category.objects.create(name="Spare", monthly_limit=0)
        response = self.post_settings("expense_delete", spare)
        self.assertContains(response, "Deleted Spare.")
        self.assertFalse(Category.objects.filter(pk=spare.pk).exists())

    def test_archive_and_restore_income_categories_and_buckets(self):
        for prefix, obj in (("income", self.salary), ("withholding", self.bucket)):
            self.post_settings(f"{prefix}_archive", obj)
            self.assertTrue(type(obj).objects.get(pk=obj.pk).is_archived)
            response = self.client.get("/categories/")
            self.assertContains(response, "1 hidden from menus")  # the folded Archived card (FF-63)
            self.post_settings(f"{prefix}_unarchive", obj)
            self.assertFalse(type(obj).objects.get(pk=obj.pk).is_archived)

    def test_activity_menus_hide_archived_unless_used_that_month(self):
        IncomeCategory.objects.filter(pk=self.salary.pk).update(is_archived=True)
        WithholdingCategory.objects.filter(pk=self.bucket.pk).update(is_archived=True)

        december = self.client.get("/activity/?month=2026-12").context
        self.assertIn(self.salary, december["income_categories"])
        self.assertIn(self.bucket, december["withholding_categories"])

        january = self.client.get("/activity/?month=2027-01").context
        self.assertNotIn(self.salary, january["income_categories"])
        self.assertNotIn(self.bucket, january["withholding_categories"])
