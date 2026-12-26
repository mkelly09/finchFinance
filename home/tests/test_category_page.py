"""The category page (FF-59): month by month, and which vendors the money went to. home/category_page.py."""
from datetime import date
from decimal import Decimal as D

from django.test import TestCase, override_settings
from django.urls import reverse

from home import category_page, vendors
from home.models import Expense, Vendor
from home.tests.factories import PLAIN_STORAGES, log_in, make_category, make_expense

TODAY = date(2026, 7, 15)


def spend(cat, amount, day, name, notes=""):
    return make_expense(amount, cat, day, vendor_name=name, vendor=vendors.vendor_for(name), notes=notes)


@override_settings(STORAGES=PLAIN_STORAGES)
class CategoryPageTests(TestCase):
    def setUp(self):
        log_in(self.client)
        self.cat = make_category("Test Misc")
        spend(self.cat, 120, date(2026, 1, 9), "ONLINE SHOP")
        spend(self.cat, 80, date(2026, 2, 5), "Online Shop #22")          # the same key: one vendor already
        spend(self.cat, 2480, date(2026, 4, 4), "BIKE SHOP")
        spend(self.cat, 60, date(2026, 4, 10), "ONLINESHOP MKTP")         # a different key until joined
        spend(self.cat, 300, date(2026, 6, 16), "E transfer", notes="Hedge trimming")
        spend(self.cat, 150, date(2026, 6, 20), "E-transfer")             # no note: stays under its name
        spend(self.cat, 40, date(2026, 7, 2), "PHARMACY")                 # this month: not in the average
        spend(self.cat, 999, date(2025, 5, 1), "HOTEL")                   # last year

    def page(self, **kw):
        return category_page.build(self.cat, TODAY, **kw)

    def names(self, page):
        return {v.name: (v.total, v.count) for v in page["vendors"] + page["rest"]}

    def test_vendors_add_up_to_the_total(self):
        p = self.page()
        self.assertEqual(p["total"], D(3230))
        self.assertEqual(sum(v.total for v in p["vendors"] + p["rest"]), p["total"])
        self.assertEqual(p["vendors"][0].name, "Bike Shop")
        # Six full months (Jan to Jun) average 3,190 / 6; July is left out
        self.assertEqual(p["average"], D("531.67"))
        self.assertEqual(p["words"], "this year so far")

    def test_e_transfers_with_and_without_a_note(self):
        names = self.names(self.page())
        self.assertEqual(names["E-transfer: hedge trimming"], (D(300), 1))
        self.assertEqual(names["E Transfer"], (D(150), 1))

    def test_two_spellings_as_one_vendor_then_separated_again(self):
        names = self.names(self.page())
        self.assertEqual(names["Online Shop"], (D(200), 2))
        self.assertIn("Onlineshop Mktp", names)
        source = Vendor.objects.get(name="Onlineshop Mktp")
        target = Vendor.objects.get(name="Online Shop")
        url = reverse("category_expense_list", args=[self.cat.name]) + "?range=ytd"
        self.client.post(url, {"action": "merge", "vendor": source.pk, "target": target.pk})
        p = self.page()
        names = self.names(p)
        self.assertEqual(names["Online Shop"], (D(260), 3))
        self.assertNotIn("Onlineshop Mktp", names)
        shop = next(v for v in p["vendors"] if v.name == "Online Shop")
        self.assertEqual([s["key"] for s in shop.spellings], ["ONLINE SHOP", "ONLINESHOP MKTP"])
        # Later imports of that spelling land on the joined vendor too
        self.assertEqual(vendors.vendor_for("ONLINESHOP MKTP #9"), target)

        self.client.post(url, {"action": "separate", "vendor": target.pk, "key": "ONLINESHOP MKTP"})
        names = self.names(self.page())
        self.assertEqual(names["Online Shop"], (D(200), 2))
        self.assertEqual(names["Onlineshop Mktp"], (D(60), 1))
        self.assertEqual(Expense.objects.get(vendor_name="ONLINESHOP MKTP").vendor.name, "Onlineshop Mktp")

    def test_separating_the_only_spelling_does_nothing(self):
        shop = Vendor.objects.get(name="Bike Shop")
        self.assertIsNone(vendors.separate(shop, "BIKE SHOP"))

    def test_a_single_month(self):
        p = self.page(month_key="2026-04")
        self.assertEqual(p["picked"], date(2026, 4, 1))
        self.assertEqual(p["total"], D(3230))                     # the top still shows the whole period
        self.assertEqual(p["listed_total"], D(2540))
        self.assertEqual(set(self.names(p)), {"Bike Shop", "Onlineshop Mktp"})
        self.assertEqual(p["chart"]["picked"], 3)

    def test_arriving_from_home_with_last_years_month(self):
        p = self.page(month_key="2025-05")
        self.assertEqual((p["range"], p["picked"]), ("2025", date(2025, 5, 1)))
        self.assertEqual(p["words"], "in 2025")

    def test_an_empty_year(self):
        p = self.page(range_key="2025")
        self.assertEqual(p["total"], D(999))
        empty = make_category("Test Empty")
        q = category_page.build(empty, TODAY, range_key="ytd")
        self.assertEqual((q["total"], q["vendors"], q["average"]), (D(0), [], D(0)))
        html = self.client.get(reverse("category_expense_list", args=["Test Empty"])).content.decode()
        self.assertIn("Nothing spent on Test Empty", html)

    def test_top_eight_then_the_rest(self):
        for i in range(10):
            spend(self.cat, 5 + i, date(2026, 3, 1), f"Small Vendor {chr(65 + i)}")
        p = self.page()
        self.assertEqual(len(p["vendors"]), 8)
        self.assertEqual(sum(v.total for v in p["vendors"] + p["rest"]), p["total"])
        html = self.client.get(reverse("category_expense_list", args=[self.cat.name]) + "?range=ytd").content.decode()
        self.assertIn(f"{len(p['rest'])} more vendors", html)

    def test_the_page(self):
        html = self.client.get(reverse("category_expense_list", args=[self.cat.name])).content.decode()
        self.assertIn('aria-label="Period"', html)
        self.assertIn("Set a limit", html)
        self.assertIn('id="categoryMonthsChart"', html)
        self.assertIn("data-edit-url=", html)                     # each expense opens the edit pop-up
        self.assertIn("Same as another vendor?", html)


@override_settings(STORAGES=PLAIN_STORAGES)
class IncomePageTests(TestCase):
    """An income source's page (FF-65): the same graph and figures, then each payment."""

    def setUp(self):
        from home.tests.factories import make_income, make_income_category, make_property, make_unit
        log_in(self.client)
        self.source = make_income_category("Test rent", monthly_target=D("1600"))
        unit = make_unit(make_property("Testhouse"), "LOFT")
        make_income(1600, date(2026, 5, 1), income_category=self.source, rental_unit=unit)
        make_income(1600, date(2026, 6, 1), income_category=self.source, notes="June rent\nlate by a day")
        make_income(800, date(2026, 7, 1), income_category=self.source)
        make_income(999, date(2025, 3, 1), income_category=self.source)

    def test_figures(self):
        page = category_page.build_income(self.source, TODAY)
        self.assertEqual(page["total"], D("4000"))
        self.assertEqual(page["average"], D("533.33"))                 # Jan to Jun, July is not over
        self.assertEqual(page["target"], D("1600"))
        self.assertEqual([r for r, _ in page["ranges"]], ["ytd", "12", "2025"])
        self.assertEqual([p["name"] for p in page["payments"]], ["Test rent", "June rent", "Rent, LOFT"])
        self.assertEqual(page["chart"]["name"], "Received")
        self.assertEqual(page["chart"]["limit"], 1600.0)

    def test_picked_month(self):
        page = category_page.build_income(self.source, TODAY, "ytd", "2026-06")
        self.assertEqual([p["income"].amount for p in page["payments"]], [D("1600")])
        self.assertEqual(page["listed_total"], D("1600"))

    def test_page(self):
        html = self.client.get(reverse("income_category_income_list", args=[self.source.pk])).content.decode()
        self.assertIn("Target $1,600 a month.", html)
        self.assertIn(reverse("category_amount", args=["income", self.source.pk]), html)
        self.assertIn("3 payments", html)
