"""Set the CRA split by hand on one expense (FF-39): home/allocation.py, home/split_form.py."""
import io
import zipfile
from datetime import date
from decimal import Decimal

from django.test import TestCase, override_settings
from django.urls import reverse
from openpyxl import load_workbook

from home.allocation import RuleLookup, allocate_amount, compute_property_allocation
from home.models import Expense
from home.tests.factories import (
    PLAIN_STORAGES, cra_category, log_in, make_account, make_category, make_expense, make_property, make_rule,
    make_unit,
)

D = Decimal
YEAR = 2025   # a past year, so every report covers all of it


def split(expense):
    expense.refresh_from_db()
    prop = expense.rental_unit.property
    return allocate_amount(expense.amount, RuleLookup(prop).resolve(expense))


class ExampleTests(TestCase):
    """The two examples in the roadmap: the septic pump-out."""

    def setUp(self):
        self.prop = make_property()
        self.unit = make_unit(self.prop)
        self.repairs = cra_category("Maintenance & repairs")
        make_rule(self.prop, jenna=0, rental_of_rest=50, cra=self.repairs)

    def pump_out(self, amount, business, rental):
        return make_expense(amount, rental_unit=self.unit, cra_category=self.repairs, vendor_name="Septic",
                            split_business_pct=D(business), split_rental_pct=D(rental))

    def test_the_house_share_only(self):
        self.assertEqual(split(self.pump_out(339, 0, 50)), (D("0.00"), D("169.50"), D("169.50")))

    def test_the_whole_bill(self):
        self.assertEqual(split(self.pump_out(678, 50, 25)), (D("339.00"), D("169.50"), D("169.50")))

    def test_it_says_set_by_hand(self):
        rule = RuleLookup(self.prop).resolve(self.pump_out(100, 0, 100))
        self.assertEqual((rule.scope_label, rule.jenna_pct, rule.personal_pct, rule.rental_pct),
                         ("Set by hand", D(0), D(0), D(100)))

    def test_zero_is_a_real_value(self):
        rule = RuleLookup(self.prop).resolve(self.pump_out(100, 0, 0))   # all personal
        self.assertEqual(rule.personal_pct, D(100))


@override_settings(STORAGES=PLAIN_STORAGES)
class FourPagesTests(TestCase):
    """Blinds for the rental, 0/0/100 by hand, beside a repair the rule splits 0/50/50: every page agrees."""

    def setUp(self):
        log_in(self.client)
        self.prop = make_property()
        self.unit = make_unit(self.prop)
        self.repairs = cra_category("Maintenance & repairs")
        make_rule(self.prop, jenna=0, rental_of_rest=50, cra=self.repairs)
        self.cat = make_category("Foxview Repairs")
        self.plumber = make_expense(200, self.cat, day=date(YEAR, 3, 1), rental_unit=self.unit,
                                    cra_category=self.repairs, vendor_name="Plumber")
        self.blinds = make_expense(300, self.cat, day=date(YEAR, 4, 1), rental_unit=self.unit,
                                   cra_category=self.repairs, vendor_name="Blinds",
                                   split_business_pct=D(0), split_rental_pct=D(100))
        # business 0, personal 100 (plumber's half), rental 100 + 300
        self.expected = (D("500.00"), D("0.00"), D("100.00"), D("400.00"))

    def test_summary_and_its_own_line(self):
        allocation = compute_property_allocation(self.prop, date(YEAR, 1, 1), date(YEAR, 12, 31))
        t = allocation["totals"]
        self.assertEqual((t["raw"], t["jenna"], t["personal"], t["rental"]), self.expected)
        row = next(r for r in allocation["rows"] if r["cat"] == self.repairs)
        self.assertEqual([s["label"] for s in row["subrows"]], ["Foxview Repairs", "Blinds, Apr 1 (set by hand)"])
        page = self.client.get(reverse("rental_tax_summary", args=[self.prop.pk]) + f"?year={YEAR}")
        self.assertContains(page, "Blinds, Apr 1 (set by hand)")

    def test_drilldown(self):
        page = self.client.get(reverse("rental_tax_category_detail", args=[self.prop.pk, self.repairs.pk])
                               + f"?year={YEAR}")
        t = page.context["cat_totals"]
        self.assertEqual((t["raw"], t["jenna"], t["personal"], t["rental"]), self.expected)
        self.assertContains(page, "Set by hand")

    def test_property_page(self):
        # The property page (FF-61) counts what was paid; the split is the tax summary's job.
        page = self.client.get(reverse("rental_property_detail", args=[self.prop.pk]) + f"?year={YEAR}")
        self.assertEqual(page.context["cash"].running, self.expected[0])

    def test_export(self):
        response = self.client.get(reverse("rental_tax_export", args=[self.prop.pk]) + f"?year={YEAR}")
        archive = zipfile.ZipFile(io.BytesIO(response.content))
        name = next(n for n in archive.namelist() if n.endswith(".xlsx"))
        cells = [[c for c in row] for row in load_workbook(io.BytesIO(archive.read(name))).active.values]
        total = next(row for row in cells if row[0] == "TOTAL")
        self.assertEqual([D(str(v)) for v in total[1:5]], list(self.expected))
        blinds = next(row for row in cells if row[1] == "Blinds")
        self.assertIn("Split set by hand: 0/0/100.", blinds[8])
        self.assertTrue(any("split set by hand on the expense" in str(row[0]) for row in cells))

    def test_a_property_without_rules_shows_the_business_column_for_a_hand_split(self):
        arnprior = make_property()
        unit = make_unit(arnprior)
        make_expense(100, day=date(YEAR, 5, 1), rental_unit=unit, cra_category=self.repairs,
                     split_business_pct=D(30), split_rental_pct=D(70))
        page = self.client.get(reverse("rental_tax_summary", args=[arnprior.pk]) + f"?year={YEAR}")
        self.assertTrue(page.context["shows_split"])
        self.assertFalse(page.context["has_allocation_rules"])
        self.assertContains(page, '<th class="ui-num">Jenna\'s business</th>')


@override_settings(STORAGES=PLAIN_STORAGES)
class FormTests(TestCase):
    """The CRA split control in the edit pop-up, the add form and the full edit page."""

    def setUp(self):
        log_in(self.client)
        self.prop = make_property()
        self.unit = make_unit(self.prop)
        self.repairs = cra_category("Maintenance & repairs")
        make_rule(self.prop, jenna=0, rental_of_rest=50, cra=self.repairs)
        self.account = make_account("Chequing")
        self.cat = make_category("Foxview Repairs")
        self.expense = make_expense(339, self.cat, bank_account=self.account, rental_unit=self.unit,
                                    cra_category=self.repairs, vendor_name="Septic")

    def fields(self, **changes):
        e = self.expense
        return {"vendor_name": e.vendor_name, "amount": str(e.amount), "category": e.category_id,
                "date": f"{e.date:%Y-%m-%d}", "bank_account": e.bank_account_id, "rental_unit": self.unit.pk,
                "cra_category": self.repairs.pk, "location": e.location, "notes": e.notes, **changes}

    def hand(self, business, personal, rental):
        return {"split_mode": "hand", "split_business": business, "split_personal": personal, "split_rental": rental}

    def post_popup(self, **changes):
        return self.client.post(reverse("edit_popup", args=["expense", self.expense.pk]), self.fields(**changes))

    def saved(self):
        self.expense.refresh_from_db()
        return self.expense.split_business_pct, self.expense.split_rental_pct

    def test_set_by_hand_then_back_to_the_rule(self):
        self.post_popup(**self.hand("0", "0", "100"))
        self.assertEqual(self.saved(), (D("0.00"), D("100.00")))
        self.post_popup(split_mode="rule", split_business="0", split_personal="0", split_rental="100")
        self.assertEqual(self.saved(), (None, None))
        self.assertEqual(split(self.expense), (D("0.00"), D("169.50"), D("169.50")))

    def test_an_edit_keeps_the_split(self):
        """Every list (Activity, category, bucket, CRA drilldown) opens this one pop-up; it shows the split as set."""
        self.post_popup(**self.hand("50", "25", "25"))
        html = self.client.get(reverse("edit_popup", args=["expense", self.expense.pk])).content.decode()
        self.assertIn('value="hand" checked', html)
        self.post_popup(notes="Pumped out", **self.hand("50.00", "25.00", "25.00"))
        self.assertEqual(self.saved(), (D("50.00"), D("25.00")))
        self.assertEqual(self.expense.notes, "Pumped out")

    def test_must_add_up_to_100(self):
        response = self.post_popup(**self.hand("50", "30", "30"))
        self.assertContains(response, "add up to 110%, not 100%", status_code=400)
        self.assertEqual(self.saved(), (None, None))

    def test_no_rental_unit_means_no_split(self):
        self.post_popup(**self.hand("0", "0", "100"), rental_unit="")
        self.assertEqual(self.saved(), (None, None))

    def test_the_add_form(self):
        self.client.post(reverse("dashboard"), {
            "entry_type": "expense", "month": "2026-12", "e-location": "Ottawa", "e-amount": "678", "e-vendor_name": "Septic two", "e-category": self.cat.pk,
            "e-date": "2026-12-01", "e-bank_account": self.account.pk, "e-rental_unit": self.unit.pk,
            "e-cra_category": self.repairs.pk, "e-split_mode": "hand", "e-split_business": "50",
            "e-split_personal": "25", "e-split_rental": "25"})
        added = Expense.objects.get(vendor_name="Septic two")
        self.assertEqual((added.split_business_pct, added.split_rental_pct), (D("50.00"), D("25.00")))

    def test_the_full_edit_page(self):
        fields = self.fields(**self.hand("0", "50", "50"))
        self.client.post(reverse("expense_edit", args=[self.expense.pk]), fields)
        self.assertEqual(self.saved(), (D("0.00"), D("50.00")))
