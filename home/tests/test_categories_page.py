"""Categories and limits (FF-63): the limit boxes, the 3-month average, groups, and the edit pop-ups."""
from datetime import date
from decimal import Decimal

from django.test import TestCase, override_settings

from home import categories_page, limits, months
from home.models import Category, IncomeCategory, MonthEndClose, MonthEndExpenseCategorySnapshot, UserProfile
from home.tests.factories import (
    PLAIN_STORAGES, log_in, make_account, make_bucket, make_category, make_expense, make_income_category,
    make_property,
)

TODAY = date(2026, 6, 15)  # finished months: March, April, May


class AverageTests(TestCase):
    def test_finished_months(self):
        self.assertEqual(limits.finished_months(TODAY), [date(2026, 3, 1), date(2026, 4, 1), date(2026, 5, 1)])
        self.assertEqual(limits.finished_months(date(2026, 2, 3)),
                         [date(2025, 11, 1), date(2025, 12, 1), date(2026, 1, 1)])

    def test_three_finished_months_without_bucket_paid_and_empty_months_as_zero(self):
        cat = make_category("Test Vet")
        bucket = make_bucket(account=make_account(is_withholding_account=True))
        make_expense(90, cat, date(2026, 3, 10))
        make_expense(60, cat, date(2026, 5, 2))                                  # April: nothing, counts as $0
        make_expense(500, cat, date(2026, 4, 9), withholding_category=bucket)    # a bucket paid it: left out
        make_expense(999, cat, date(2026, 2, 27))                                # before the three months
        make_expense(999, cat, date(2026, 6, 1))                                 # this month isn't finished
        self.assertEqual(limits.spending_averages(TODAY)[cat.pk], Decimal("50.00"))

    def test_compare(self):
        self.assertEqual(limits.compare(Decimal("895"), Decimal("1000")), ("under", "$105 under your limit"))
        self.assertEqual(limits.compare(Decimal("223"), Decimal("100")), ("over", "$123 over your limit"))
        self.assertEqual(limits.compare(Decimal("100"), Decimal("100")), ("", ""))
        self.assertEqual(limits.compare(Decimal("50"), Decimal("0")), ("", ""))

    def test_over_and_suggestion(self):
        self.assertTrue(limits.is_over(Decimal("870"), Decimal("800")))
        self.assertFalse(limits.is_over(Decimal("805"), Decimal("800")))  # within 1%, as Home
        self.assertFalse(limits.is_over(Decimal("870"), Decimal("0")))    # no limit
        self.assertEqual(limits.suggested_limit(Decimal("866.67")), Decimal("870"))
        self.assertEqual(limits.suggested_limit(Decimal("870")), Decimal("870"))

    def test_parse_amount(self):
        self.assertEqual(limits.parse_amount("$1,250.5"), Decimal("1250.50"))
        self.assertEqual(limits.parse_amount("  "), Decimal("0.00"))
        for bad in ("abc", "-5", "1e400", "NaN"):
            self.assertIsNone(limits.parse_amount(bad), bad)


@override_settings(STORAGES=PLAIN_STORAGES)
class LimitBoxTests(TestCase):
    def setUp(self):
        log_in(self.client)
        self.cat = make_category("Test Eating Out", monthly_limit=400)

    def put(self, value, kind="expense", pk=None):
        return self.client.post(f"/categories/{kind}/{pk or self.cat.pk}/amount/", {"value": value})

    def test_saving(self):
        response = self.put("$450")
        self.assertEqual(response.status_code, 200)
        self.cat.refresh_from_db()
        self.assertEqual(self.cat.monthly_limit, Decimal("450.00"))
        data = response.json()
        self.assertEqual(data["box"], "$450")
        self.assertEqual(data["previous"], "400.00")
        self.assertIn("Test Eating Out: $450 a month saved", data["message"])

    def test_undo_puts_back_the_previous_value(self):
        previous = self.put("450").json()["previous"]
        self.put(previous)
        self.cat.refresh_from_db()
        self.assertEqual(self.cat.monthly_limit, Decimal("400.00"))

    def test_empty_means_no_limit(self):
        data = self.put("").json()
        self.cat.refresh_from_db()
        self.assertEqual(self.cat.monthly_limit, Decimal("0.00"))
        self.assertEqual(data["box"], "")
        self.assertIn("no limit", data["message"])

    def test_bad_value_changes_nothing(self):
        response = self.put("lots")
        self.assertEqual(response.status_code, 400)
        self.assertIn("Type an amount", response.json()["error"])
        self.cat.refresh_from_db()
        self.assertEqual(self.cat.monthly_limit, Decimal("400.00"))

    def test_says_when_the_average_is_over(self):
        today = date.today()
        first = limits.finished_months(today)[0]
        make_expense(1500, self.cat, first)  # $500 a month on average
        data = self.put("300").json()
        self.assertEqual((data["state"], data["note"]), ("over", "$200 over your limit"))
        data = self.put("600").json()
        self.assertEqual((data["state"], data["note"]), ("under", "$100 under your limit"))
        data = self.put("496").json()   # average within 1% over: nothing to say
        self.assertEqual((data["state"], data["note"]), ("", ""))
        data = self.put("").json()      # no limit
        self.assertEqual((data["state"], data["note"]), ("", ""))

    def test_bucket_target_empty_is_none(self):
        bucket = make_bucket(account=make_account(is_withholding_account=True), monthly_target=Decimal("100"))
        self.put("", kind="bucket", pk=bucket.pk)
        bucket.refresh_from_db()
        self.assertIsNone(bucket.monthly_target)

    def test_unknown_kind(self):
        self.assertEqual(self.put("5", kind="nope").status_code, 404)

    def test_a_new_limit_leaves_closed_months_alone(self):
        last = months.shift(date.today().replace(day=1), -1)
        close = MonthEndClose.objects.create(month=last, total_income=0, total_expenses=0, net_savings=0)
        MonthEndExpenseCategorySnapshot.objects.create(month_close=close, category=self.cat,
                                                       monthly_limit=Decimal("400"), actual_spent=0)
        self.put("900")
        snap = MonthEndExpenseCategorySnapshot.objects.get(month_close=close, category=self.cat)
        self.assertEqual(snap.monthly_limit, Decimal("400.00"))
        page = self.client.get("/", {"month": f"{last:%Y-%m}"})
        summary = next(s for s in page.context["expense_summaries"] if s["category"] == self.cat)
        self.assertEqual(summary["target"], Decimal("400.00"))


@override_settings(STORAGES=PLAIN_STORAGES)
class PageTests(TestCase):
    def setUp(self):
        log_in(self.client)

    def test_groups_and_over_count(self):
        prop = make_property("Test Loft")
        make_category("Test Food", monthly_limit=10)
        make_category("Test Heat", group=Category.HOME, home_property=prop)
        make_category("Test Phone", group=Category.BILL)
        make_category("Test Old", is_archived=True)
        food = Category.objects.get(name="Test Food")
        make_expense(300, food, limits.finished_months()[1])
        page = categories_page.build(None)
        names = [g.name for g in page["spending"]]
        self.assertEqual(names[0], "Everyday")
        self.assertIn("Test Loft", names)
        self.assertIn("Bills", names)
        everyday = page["spending"][0]
        self.assertTrue(everyday.open)
        self.assertEqual(everyday.over_count, 1)
        self.assertEqual([r.item.name for r in page["archived"]["expense"]], ["Test Old"])

        html = self.client.get("/categories/").content.decode()
        self.assertIn("Categories and limits", html)
        self.assertIn("$90 over your limit", html)
        self.assertIn("1 over the limit", html)

    def test_moving_to_a_group(self):
        cat = make_category("Test Movies", monthly_limit=50)
        prop = make_property("Test House")
        response = self.client.post("/categories/", {
            "action": "expense_save", "id": cat.pk, "name": "Test Movies", "monthly_limit": "50",
            "group": Category.HOME, "home_property": prop.pk})
        self.assertRedirects(response, "/categories/?tab=spending", fetch_redirect_response=False)
        cat.refresh_from_db()
        self.assertEqual((cat.group, cat.home_property), (Category.HOME, prop))
        page = categories_page.build(None)
        house = next(g for g in page["spending"] if g.name == "Test House")
        self.assertEqual([r.item for r in house.rows], [cat])

    def test_home_group_needs_a_property(self):
        cat = make_category("Test Movies")
        self.client.post("/categories/", {"action": "expense_save", "id": cat.pk, "name": "Test Movies",
                                          "group": Category.HOME})
        cat.refresh_from_db()
        self.assertEqual(cat.group, Category.EVERYDAY)

    def test_add_with_an_empty_limit_and_pin(self):
        self.client.post("/categories/", {"action": "expense_save", "name": "Test New", "monthly_limit": "",
                                          "group": Category.EVERYDAY, "pinned": "on"})
        cat = Category.objects.get(name="Test New")
        self.assertEqual(cat.monthly_limit, Decimal("0.00"))
        self.assertIn(cat, UserProfile.objects.get().pinned_categories.all())

    def test_rename_keeps_the_rest_and_duplicate_names_are_refused(self):
        cat = make_category("Test A", monthly_limit=75)
        make_category("Test B")
        self.client.post("/categories/", {"action": "expense_save", "id": cat.pk, "name": "Test B",
                                          "monthly_limit": "75", "group": Category.EVERYDAY})
        cat.refresh_from_db()
        self.assertEqual(cat.name, "Test A")
        self.client.post("/categories/", {"action": "expense_save", "id": cat.pk, "name": "Test C",
                                          "monthly_limit": "75", "group": Category.EVERYDAY})
        cat.refresh_from_db()
        self.assertEqual((cat.name, cat.monthly_limit), ("Test C", Decimal("75.00")))

    def test_income_keeps_taxable_and_rental_unit(self):
        inc = make_income_category("Test Rent", taxable_default=False)
        response = self.client.post("/categories/", {"action": "income_save", "id": inc.pk, "name": "Test Rent",
                                                     "monthly_target": "", "taxable_default": "on"})
        self.assertRedirects(response, "/categories/?tab=income", fetch_redirect_response=False)
        inc.refresh_from_db()
        self.assertTrue(inc.taxable_default)
        self.assertEqual(inc.monthly_target, Decimal("0.00"))

    def test_archive_and_unarchive(self):
        cat = make_category("Test Hide")
        self.client.post("/categories/", {"action": "expense_archive", "id": cat.pk})
        cat.refresh_from_db()
        self.assertTrue(cat.is_archived)
        self.client.post("/categories/", {"action": "expense_unarchive", "id": cat.pk})
        cat.refresh_from_db()
        self.assertFalse(cat.is_archived)

    def test_delete_in_use_is_explained(self):
        cat = make_category("Test Used")
        make_expense(5, cat)
        response = self.client.post("/categories/", {"action": "expense_delete", "id": cat.pk}, follow=True)
        self.assertTrue(Category.objects.filter(pk=cat.pk).exists())
        self.assertContains(response, "be deleted because it is still used by 1 expense")

    def test_buckets_tab(self):
        bucket = make_bucket(account=make_account(name="Test Savings", is_withholding_account=True))
        html = self.client.get("/categories/?tab=buckets").content.decode()
        self.assertIn('data-tab="buckets"', html)
        self.assertIn(bucket.name, html)
        self.assertIn("Test Savings", html)
