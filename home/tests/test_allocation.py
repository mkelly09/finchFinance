"""Three-way expense allocation: Jenna's business / personal / rental (home/allocation.py)."""
from datetime import date
from decimal import Decimal

from django.test import TestCase

from home.allocation import RuleLookup, allocate_amount, compute_property_allocation
from home.models import RentalProperty
from home.tests.factories import (
    cra_category, make_category, make_expense, make_property, make_rule, make_unit,
)

D = Decimal


class AllocateAmountTests(TestCase):
    def test_business_off_the_top_then_rest_split(self):
        rule = make_rule(make_property(), jenna=70, rental_of_rest=50)
        self.assertEqual(allocate_amount(D("100.00"), rule), (D("70.00"), D("15.00"), D("15.00")))

    def test_parts_always_add_back_to_the_amount(self):
        rule = make_rule(make_property(), jenna=33, rental_of_rest=50)
        for amount in ("10.01", "0.01", "678.00", "1234.57", "99.99"):
            with self.subTest(amount=amount):
                parts = allocate_amount(D(amount), rule)
                self.assertEqual(sum(parts), D(amount))
                for part in parts:
                    self.assertEqual(part, part.quantize(D("0.01")))


class RuleResolutionTests(TestCase):
    """Finest rule wins: budget category, then CRA category, then the property default."""

    def setUp(self):
        self.prop = make_property()
        self.unit = make_unit(self.prop)
        self.hydro = make_category("Test Hydro")
        self.heat = make_category("Test Heat")
        self.utilities = cra_category("Utilities")
        self.insurance = cra_category("Insurance")
        self.default = make_rule(self.prop, jenna=0, rental_of_rest=50)
        self.by_cra = make_rule(self.prop, jenna=50, rental_of_rest=50, cra=self.utilities)
        self.by_budget = make_rule(self.prop, jenna=70, rental_of_rest=50, budget=self.hydro)

    def resolve(self, category, cra):
        expense = make_expense(100, category, rental_unit=self.unit, cra_category=cra)
        return RuleLookup(self.prop).resolve(expense)

    def test_budget_category_rule_beats_cra_rule(self):
        self.assertEqual(self.resolve(self.hydro, self.utilities), self.by_budget)

    def test_cra_rule_beats_default(self):
        self.assertEqual(self.resolve(self.heat, self.utilities), self.by_cra)

    def test_default_catches_the_rest(self):
        self.assertEqual(self.resolve(self.heat, self.insurance), self.default)

    def test_inactive_rules_are_ignored(self):
        self.by_budget.is_active = False
        self.by_budget.save()
        self.assertEqual(self.resolve(self.hydro, self.utilities), self.by_cra)


class NoRulesTests(TestCase):
    """Properties without rules (Arnprior) stay 100% rental, or use the expense's own split (FF-39)."""

    def setUp(self):
        self.prop = make_property()
        self.unit = make_unit(self.prop)

    def split(self, **fields):
        expense = make_expense(200, rental_unit=self.unit, cra_category=cra_category("Insurance"), **fields)
        return allocate_amount(expense.amount, RuleLookup(self.prop).resolve(expense))

    def test_all_rental_by_default(self):
        self.assertEqual(self.split(), (D("0.00"), D("0.00"), D("200.00")))

    def test_a_split_set_by_hand_is_used(self):
        self.assertEqual(self.split(split_business_pct=D("0"), split_rental_pct=D("40")),
                         (D("0.00"), D("120.00"), D("80.00")))


class PropertyAllocationTests(TestCase):
    def setUp(self):
        self.prop = make_property()
        self.unit = make_unit(self.prop)
        self.utilities = cra_category("Utilities")
        self.hydro = make_category("Test Hydro")
        self.internet = make_category("Test Internet")
        make_rule(self.prop, jenna=0, rental_of_rest=50)
        make_rule(self.prop, jenna=70, rental_of_rest=50, budget=self.hydro)

    def expense(self, amount, category, day=date(2026, 5, 10), cra="Utilities"):
        return make_expense(amount, category, day=day, rental_unit=self.unit,
                            cra_category=cra_category(cra) if cra else None)

    def allocation(self):
        return compute_property_allocation(self.prop, date(2026, 1, 1), date(2026, 12, 31))

    def row(self, result, name):
        return next(r for r in result["rows"] if r["cat"].name == name)

    def test_totals_and_breakdown(self):
        self.expense(100, self.hydro)
        self.expense(60, self.internet)
        result = self.allocation()
        utilities = self.row(result, "Utilities")
        self.assertEqual(utilities["total_raw"], D("160.00"))
        self.assertEqual(utilities["total_jenna"], D("70.00"))
        self.assertEqual(utilities["total_personal"], D("45.00"))  # 15 + 30
        self.assertEqual(utilities["total_rental"], D("45.00"))
        # Two rules inside one CRA category: broken out by budget category.
        self.assertEqual([s["budget_category"].name for s in utilities["subrows"]], ["Test Hydro", "Test Internet"])
        self.assertEqual(result["totals"], {"raw": D("160.00"), "jenna": D("70.00"),
                                            "personal": D("45.00"), "rental": D("45.00")})

    def test_one_rule_needs_no_breakdown(self):
        self.expense(100, self.hydro)
        self.assertEqual(self.row(self.allocation(), "Utilities")["subrows"], [])

    def test_only_tagged_expenses_in_the_range_count(self):
        self.expense(100, self.hydro)
        self.expense(999, self.hydro, day=date(2025, 12, 31))   # outside the range
        self.expense(999, self.hydro, cra=None)                  # no CRA category
        make_expense(999, self.hydro, cra_category=self.utilities)  # no rental unit
        self.assertEqual(self.allocation()["totals"]["raw"], D("100.00"))

    def test_every_active_cra_category_gets_a_row(self):
        names = [r["cat"].name for r in self.allocation()["rows"]]
        self.assertIn("Advertising", names)
        self.assertEqual(self.row(self.allocation(), "Advertising")["total_raw"], D("0"))


class FoxviewRulesTests(TestCase):
    """The rules the migrations load for Foxview give the splits the tax summary relies on."""

    def setUp(self):
        self.foxview = RentalProperty.objects.get(name="Foxview")
        self.unit = self.foxview.units.first()

    def split(self, amount, category, cra):
        expense = make_expense(amount, make_category(category), rental_unit=self.unit,
                               cra_category=cra_category(cra))
        return allocate_amount(expense.amount, RuleLookup(self.foxview).resolve(expense))

    def test_seeded_splits(self):
        for category, cra, expected in (
            ("Foxview Hydro", "Utilities", ("70.00", "15.00", "15.00")),
            ("Foxview Internet", "Utilities", ("50.00", "25.00", "25.00")),
            ("Foxview Insurance", "Insurance", ("70.00", "15.00", "15.00")),
            ("Miscellaneous", "Maintenance & repairs", ("0.00", "50.00", "50.00")),
            ("Miscellaneous", "Advertising", ("0.00", "100.00", "0.00")),
        ):
            with self.subTest(category=category, cra=cra):
                self.assertEqual(self.split(100, category, cra), tuple(D(x) for x in expected))
