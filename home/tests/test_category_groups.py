"""FF-46: Home's categories in groups: Over limit, Everyday spending, Homes, Bills not in yet, and the rest."""
from decimal import Decimal
from importlib import import_module

from django.apps import apps
from django.test import TestCase, override_settings

from home import months
from home.category_groups import CLOSE, OK, OVER, limit_state
from home.models import Category, RentalProperty, UserProfile
from home.tests.factories import PLAIN_STORAGES, log_in, make_category, make_expense


class LimitStateTests(TestCase):
    def test_the_colour_rule(self):
        self.assertEqual(limit_state(Decimal("100"), Decimal("100")), CLOSE)  # exactly on budget: amber, not red
        self.assertEqual(limit_state(Decimal("101"), Decimal("100")), CLOSE)                  # 1% over: still not red
        self.assertEqual(limit_state(Decimal("101.01"), Decimal("100")), OVER)
        self.assertEqual(limit_state(Decimal("90"), Decimal("100")), CLOSE)
        self.assertEqual(limit_state(Decimal("89.99"), Decimal("100")), OK)
        self.assertEqual(limit_state(Decimal("500"), Decimal("0")), OK)                       # no limit


@override_settings(STORAGES=PLAIN_STORAGES)
class GroupTests(TestCase):
    def setUp(self):
        self.user = log_in(self.client)
        self.month = months.this_month()
        Category.objects.all().delete()  # the migrations add Mike's categories; start from none
        self.rental = RentalProperty.objects.create(name="Testrental")
        self.groceries = self.cat("Groceries", 900, spent=310)
        self.gas = self.cat("Gas", 120, spent=110)                      # amber
        self.misc = self.cat("Miscellaneous", 0, spent=420)             # no limit
        self.golf = self.cat("Golf", 0)                                 # nothing at all: folded
        self.subs = self.cat("Subscriptions", 100, Category.BILL, spent=140)   # over
        self.phone = self.cat("Cell phone", 75, Category.BILL)         # not in yet
        self.bank = self.cat("Bank fee", 4, Category.BILL, spent=4)    # paid: folded
        self.heat = self.cat("Testrental heat", 160, Category.HOME, self.rental, spent=130)
        self.net = self.cat("Testrental internet", 85, Category.HOME, self.rental, spent=92)   # over
        self.ins = self.cat("Testrental insurance", 220, Category.HOME, self.rental)            # not in yet
        self.mint = self.cat("Testrental mortgage interest", 600, Category.HOME, self.rental, spent=600)
        self.mpri = self.cat("Testrental mortgage principal", 600, Category.HOME, self.rental, spent=600)
        self.trip = self.cat("Trip", 0, Category.OTHER, spent=50)       # other: folded

    def cat(self, name, limit, group=Category.EVERYDAY, prop=None, spent=0):
        category = Category.objects.create(name=name, monthly_limit=limit, group=group, home_property=prop)
        if spent:
            make_expense(spent, category, self.month)
        return category

    def groups(self, **query):
        response = self.client.get("/", {"month": f"{self.month:%Y-%m}", **query})
        return response, response.context["category_groups"]

    names = staticmethod(lambda rows: [r.name for r in rows])

    def test_each_group(self):
        response, g = self.groups()
        self.assertEqual(self.names(g.over), ["Subscriptions", "Testrental internet"])        # biggest over first
        self.assertEqual(self.names(g.everyday), ["Groceries", "Gas", "Miscellaneous"])
        self.assertEqual(self.names(g.bills), ["Testrental insurance", "Cell phone"])
        self.assertCountEqual(self.names(g.rest), ["Golf", "Bank fee", "Trip"])
        self.assertEqual(len(g.all), 13)
        home = g.homes[0]
        self.assertEqual((home.name, home.spent, home.limit), ("Testrental", Decimal("1422"), Decimal("1665")))
        self.assertEqual(home.note, "Testrental mortgage paid: $1,200 of $1,200 ✓")  # interest and principal together
        self.assertEqual(g.over[0].over_text, "$40 over")
        self.assertEqual(g.everyday[2].text, "$420, no limit")
        self.assertContains(response, "3 more are paid or have nothing to show.")
        self.assertContains(response, "Show all 13")
        self.assertNotContains(response, "Withholding / Transfers")

    def test_over_limit_appears_once(self):
        response, g = self.groups()
        rows = g.over + g.everyday + g.bills + g.rest
        self.assertEqual(self.names(rows).count("Subscriptions"), 1)
        self.assertEqual(self.names(rows).count("Testrental internet"), 1)
        html = response.content.decode()
        groups_html = html[html.index('id="group-over"'):html.index('id="group-all"')]
        self.assertEqual(groups_html.count(">Subscriptions<"), 1)

    def test_exactly_on_budget_is_not_over(self):
        self.cat("Rent", 1000, spent=1000)
        _, g = self.groups()
        self.assertNotIn("Rent", self.names(g.over))
        self.assertIn("Rent", self.names(g.everyday))

    def test_an_empty_group_is_hidden(self):
        Category.objects.filter(pk__in=[self.subs.pk, self.net.pk]).update(is_archived=True)
        response, g = self.groups()
        self.assertEqual(g.over, [])
        self.assertNotContains(response, "Over limit")

    def test_pins_keep_working(self):
        profile, _ = UserProfile.objects.get_or_create(user=self.user)
        profile.pinned_categories.set([self.groceries, self.subs, self.heat])
        response, g = self.groups()
        self.assertEqual(self.names(g.over), ["Subscriptions"])
        self.assertEqual(self.names(g.everyday), ["Groceries"])
        self.assertEqual((g.homes[0].spent, g.homes[0].limit), (Decimal("130"), Decimal("160")))  # pinned only
        self.assertEqual(len(g.all), 3)
        self.assertContains(response, "Showing your pinned categories")
        _, everything = self.groups(show_all="1")
        self.assertEqual(len(everything.all), 13)


class StartingGroupsTests(TestCase):
    """The migration's starting values: names beginning with a property go to it."""

    def test_fill_groups(self):
        Category.objects.all().delete()
        foxview = RentalProperty.objects.create(name="Foxtest")
        for name in ("Foxtest Heat", "Groceries", "Cell Phone", "Subaru Insurance", "Business Expense", "Golf"):
            Category.objects.create(name=name, monthly_limit=0, group=Category.OTHER)
        import_module("home.migrations.0044_category_group").fill_groups(apps, None)
        got = {c.name: (c.group, c.home_property_id) for c in Category.objects.all()}
        self.assertEqual(got, {
            "Foxtest Heat": ("home", foxview.pk), "Groceries": ("everyday", None), "Cell Phone": ("bill", None),
            "Subaru Insurance": ("bill", None), "Business Expense": ("other", None), "Golf": ("everyday", None)})


@override_settings(STORAGES=PLAIN_STORAGES)
class SettingsTests(TestCase):
    def setUp(self):
        log_in(self.client)
        self.prop = RentalProperty.objects.create(name="Settingshouse")

    def save(self, **fields):
        return self.client.post("/categories/", {"action": "expense_save", "id": "", "name": "New thing",
                                                 "monthly_limit": "50", **fields}, follow=True)

    def test_choose_a_group(self):
        self.save(group="home", home_property=self.prop.pk)
        category = Category.objects.get(name="New thing")
        self.assertEqual((category.group, category.home_property), ("home", self.prop))

    def test_home_needs_a_property(self):
        response = self.save(group="home")
        self.assertFalse(Category.objects.filter(name="New thing").exists())
        self.assertContains(response, "Pick the property")

    def test_other_groups_drop_the_property(self):
        self.save(group="bill", home_property=self.prop.pk)
        self.assertIsNone(Category.objects.get(name="New thing").home_property)
