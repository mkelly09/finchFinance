"""One name per vendor (FF-15, home/vendors.py)."""
from decimal import Decimal
from importlib import import_module

from django.apps import apps
from django.test import TestCase, override_settings
from django.urls import reverse

from home import vendors
from home.models import Expense, Vendor, VendorAlias
from home.tests.factories import PLAIN_STORAGES, log_in, make_expense

migration = import_module("home.migrations.0045_vendors")


class VendorKeyTests(TestCase):
    def test_spellings_that_match_on_their_own(self):
        same = {
            "TIM HORTONS": ["TIM HORTONS #8506", "Tim hortons", "TIM HORTONS #21603"],
            "AMZN MKTP": ["AMZN Mktp CA", "AMZN Mktp CA*162OR4Y93"],
            "AMAZON": ["Amazon", "Amazon.ca", "Amazon.ca*4L68V9RF3"],
            "APPLE BILL": ["Apple.com/BILL", "APPLE.COM/BILL", "Apple Bill"],
            "NOTION": ["Notion", "NOTION AWTTHJW8-0007"],
            "NOTION LABS": ["NOTION LABS, INC.", "Notion Labs"],
            "LOBLAWS": ["LOBLAWS #1114", "LOBLAWS 1035"],
            "FIDO MOBILE": ["FIDO MOBILE ******6105", "Fido Mobile"],
        }
        for key, spellings in same.items():
            for spelling in spellings:
                self.assertEqual(vendors.vendor_key(spelling), key, spelling)

    def test_a_word_after_the_star_is_kept(self):
        self.assertEqual(vendors.vendor_key("UBER   *EATS"), "UBER EATS")
        self.assertEqual(vendors.vendor_key("UBER   *TRIP"), "UBER TRIP")

    def test_names_with_a_digit_or_two_survive(self):
        self.assertEqual(vendors.vendor_key("7-ELEVEN"), "7 ELEVEN")

    def test_blank_has_no_key(self):
        for name in ("", None, "   ", "85.88"):
            self.assertEqual(vendors.vendor_key(name), "")

    def test_best_name(self):
        self.assertEqual(vendors.best_name(["TIM HORTONS #1", "Tim Hortons", "TIM HORTONS"]), "Tim Hortons")
        self.assertEqual(vendors.best_name(["AMZN Mktp CA*1A", "AMZN Mktp CA*2B", "AMZN Mktp CA"]), "AMZN Mktp CA")
        self.assertEqual(vendors.best_name(["COSTCO WHOLESALE"]), "Costco Wholesale")


class EveryExpenseGetsAVendorTests(TestCase):
    def test_spellings_of_one_vendor_share_it(self):
        a = make_expense(5, vendor_name="TIM HORTONS #8506")
        b = make_expense(6, vendor_name="Tim Hortons")
        self.assertIsNotNone(a.vendor)
        self.assertEqual(a.vendor, b.vendor)
        self.assertEqual(a.vendor.name, "Tim Hortons")
        self.assertEqual(a.vendor_name, "TIM HORTONS #8506")  # the spelling itself is kept

    def test_a_new_spelling_is_a_new_vendor(self):
        self.assertNotEqual(make_expense(5, vendor_name="Costco").vendor,
                            make_expense(5, vendor_name="Foodland").vendor)

    def test_editing_the_name_moves_it(self):
        expense = make_expense(5, vendor_name="Costco")
        expense.vendor_name = "Foodland #3435"
        expense.save()
        self.assertEqual(expense.vendor.name, "Foodland")

    def test_no_vendor_for_a_blank_name(self):
        self.assertIsNone(make_expense(5, vendor_name="").vendor)


class MergeTests(TestCase):
    def setUp(self):
        self.labs = make_expense(5, vendor_name="NOTION LABS").vendor
        self.notion = make_expense(6, vendor_name="Notion").vendor

    def test_merging_moves_spellings_and_expenses(self):
        vendors.merge(self.labs, self.notion)
        self.assertFalse(Vendor.objects.filter(pk=self.labs.pk).exists())
        self.assertEqual(self.notion.expenses.count(), 2)
        self.assertEqual(set(self.notion.aliases.values_list("key", flat=True)), {"NOTION", "NOTION LABS"})

    def test_later_spellings_land_on_the_merged_vendor(self):
        vendors.merge(self.labs, self.notion)
        self.assertEqual(make_expense(7, vendor_name="Notion Labs, Inc.").vendor, self.notion)

    def test_rename_refuses_a_name_in_use(self):
        self.assertIn("already a vendor", vendors.rename(self.labs, "notion"))
        self.assertIsNone(vendors.rename(self.labs, "  Notion   Labs  "))
        self.labs.refresh_from_db()
        self.assertEqual(self.labs.name, "Notion Labs")


@override_settings(STORAGES=PLAIN_STORAGES)
class VendorsPageTests(TestCase):
    def setUp(self):
        log_in(self.client)
        self.amzn = make_expense(20, vendor_name="AMZN Mktp CA*162OR4Y93").vendor
        make_expense(30, vendor_name="AMZN Mktp CA")
        self.amazon = make_expense(40, vendor_name="Amazon.ca").vendor

    def post(self, **data):
        return self.client.post(reverse("vendor_list"), data, follow=True)

    def test_lists_each_vendor_with_its_spellings_and_total(self):
        page = self.client.get(reverse("vendor_list"))
        row = next(v for v in page.context["vendors"] if v.pk == self.amzn.pk)
        self.assertEqual((row.count, row.total), (2, Decimal(50)))
        self.assertEqual(row.spellings, ["AMZN Mktp CA", "AMZN Mktp CA*162OR4Y93"])
        self.assertContains(page, "AMZN Mktp CA")

    def test_same_as_joins_two(self):
        response = self.post(vendor_id=self.amzn.pk, action="merge", into="amazon")
        self.assertContains(response, "is now part of Amazon")
        self.assertEqual(Expense.objects.filter(vendor=self.amazon).count(), 3)

    def test_same_as_an_unknown_name_changes_nothing(self):
        response = self.post(vendor_id=self.amzn.pk, action="merge", into="Amazn")
        self.assertContains(response, "no vendor called Amazn")
        self.assertTrue(Vendor.objects.filter(pk=self.amzn.pk).exists())

    def test_rename(self):
        self.post(vendor_id=self.amzn.pk, action="rename", name="Amazon Marketplace")
        self.amzn.refresh_from_db()
        self.assertEqual(self.amzn.name, "Amazon Marketplace")


class StartingVendorsTests(TestCase):
    """Migration 0045 gives existing expenses their vendors, and joins Notion's spellings."""

    def test_fill(self):
        names = ["TIM HORTONS #8506", "Tim Hortons", "NOTION LABS, INC.", "NOTION AWTTHJW8-0007", "Notion", "Costco"]
        expenses = [make_expense(5, vendor_name=n) for n in names]
        Expense.objects.update(vendor=None)
        VendorAlias.objects.all().delete()
        Vendor.objects.all().delete()

        migration.fill_vendors(apps, None)

        by_name = {e.vendor_name: Expense.objects.get(pk=e.pk).vendor for e in expenses}
        self.assertEqual(by_name["TIM HORTONS #8506"], by_name["Tim Hortons"])
        self.assertEqual(by_name["Tim Hortons"].name, "Tim Hortons")
        notion = {by_name[n] for n in ("NOTION LABS, INC.", "NOTION AWTTHJW8-0007", "Notion")}
        self.assertEqual(len(notion), 1)
        self.assertEqual(notion.pop().name, "Notion")
        self.assertEqual(Vendor.objects.count(), 3)
