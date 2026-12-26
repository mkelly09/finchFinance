"""The property page (FF-61): is the rental paying its way? home/property_page.py, rental_property_detail.html."""
from datetime import date
from decimal import Decimal as D

from django.test import TestCase, override_settings
from django.urls import reverse

from home import property_page
from home.models import Category, MonthEndClose, PropertyMortgage, RentalProperty
from home.property_page import Cash, MortgagePlan
from home.tests.factories import (PLAIN_STORAGES, cra_category, log_in, make_account, make_bucket, make_category,
                                  make_expense, make_income, make_property, make_rule, make_unit)

YEAR = 2025
START, END = date(YEAR, 1, 1), date(YEAR, 12, 31)


@override_settings(STORAGES=PLAIN_STORAGES)
class PropertyPageTests(TestCase):
    def setUp(self):
        log_in(self.client)
        RentalProperty.objects.update(is_active=False)   # the ones migrations seed
        self.prop = make_property("Test Lakeside", estimated_value=D(385000), last_valued_date=date(2025, 6, 1))
        self.upper = make_unit(self.prop, "Upper")
        self.lower = make_unit(self.prop, "Lower")
        self.tax = make_category("Lakeside Tax")
        self.heat = make_category("Lakeside Heat")
        self.repairs = make_category("Lakeside Repairs")
        self.interest = Category.objects.create(name="Lakeside Interest", monthly_limit=0)
        self.principal = Category.objects.create(name="Lakeside Principal", monthly_limit=0)
        PropertyMortgage.objects.create(
            owned_property=self.prop, name="Loan", origination_date=date(2020, 1, 1), original_principal=D(300000),
            tracking_start_date=date(2020, 1, 1), tracking_start_principal=D(300000), interest_rate_percent=D("3.4"),
            regular_payment_amount=D(1450), payment_frequency="MONTHLY",
            interest_category=self.interest, principal_category=self.principal)

    def money(self, rent=(), running=(), mortgage=()):
        """Rent per unit, running costs per category and mortgage payments, all in March."""
        day = date(YEAR, 3, 1)
        for unit, amount in rent:
            make_income(amount, day, rental_unit=unit)
        for cat, amount in running:
            make_expense(amount, cat, day, rental_unit=self.upper)
        for cat, amount in mortgage:
            make_expense(amount, cat, day, rental_unit=self.upper)

    def page(self, **params):
        query = "&".join(f"{k}={v}" for k, v in {"year": YEAR, **params}.items())
        return self.client.get(reverse("rental_property_detail", args=[self.prop.pk]) + "?" + query)

    def test_a_surplus(self):
        self.money(rent=[(self.upper, 18600), (self.lower, 14400)], running=[(self.tax, 4210), (self.heat, 1930)],
                   mortgage=[(self.interest, 7610), (self.principal, 9790)])
        cash = Cash(self.prop, START, END)
        self.assertEqual((cash.rent, cash.running, cash.mortgage, cash.left), (D(33000), D(6140), D(17400), D(9460)))
        self.assertEqual([r[:2] for r in cash.rent_rows], [("Upper", D(18600)), ("Lower", D(14400))])
        self.assertEqual([r[:2] for r in cash.mortgage_rows], [("Interest", D(7610)), ("Principal", D(9790))])
        self.assertEqual(cash.covered, 140)
        html = self.page().content.decode()
        self.assertIn("Test Lakeside paid for itself, with this left over", html)
        self.assertIn("$9,460", html)
        self.assertIn("Rent covered 140% of running costs and the mortgage.", html)
        self.assertIn("Value, set June 2025", html)
        self.assertIn("<small>Equity</small>", html)

    def test_each_line_opens_its_transactions(self):
        self.money(rent=[(self.upper, 1000)], running=[(self.tax, 400)], mortgage=[(self.interest, 300)])
        cash = Cash(self.prop, START, END)
        dates = "from=2025-01-01&to=2025-12-31"
        self.assertEqual(cash.rent_rows[0][2], f"/activity/?{dates}&type=income&unit=u{self.upper.pk}")
        self.assertEqual(cash.running_rows[0][2], f"/activity/?{dates}&type=spending&cat=e{self.tax.pk}&unit=p{self.prop.pk}")
        self.assertEqual(cash.mortgage_rows[0][2], f"/activity/?{dates}&type=spending&cat=e{self.interest.pk}")
        listed = self.client.get(cash.running_rows[0][2]).context["tx"]
        self.assertEqual([r.amount for r in listed.rows], [D(400)])

    def test_the_bars_line_up(self):
        self.money(rent=[(self.upper, 12100)], running=[(self.tax, 12360)], mortgage=[(self.interest, 22670)])
        bars = {b["key"]: b for b in Cash(self.prop, START, END).bars()}
        # From you: the scale runs from -22,930 to 12,100, so 0 sits at 65.5%.
        self.assertEqual(bars["left"]["zero"], 65.46)
        self.assertEqual(bars["rent"]["left"] + bars["rent"]["width"], 100)
        self.assertEqual(bars["left"]["left"], 0)
        self.assertEqual(bars["left"]["name"], "From you")
        self.assertAlmostEqual(bars["mortgage"]["left"] + bars["mortgage"]["width"],
                               bars["running"]["left"], places=1)

    def test_a_shortfall_on_a_rental(self):
        self.money(rent=[(self.upper, 12100)], running=[(self.tax, 12360)], mortgage=[(self.interest, 22670)])
        html = self.page().content.decode()
        self.assertIn("Test Lakeside needed this from you", html)
        self.assertIn("$22,930", html)
        self.assertIn("From you", html)
        self.assertNotIn("loss", html.lower())

    def test_a_home_with_a_rented_basement_costs_you_never_a_loss(self):
        make_rule(self.prop, jenna=0, rental_of_rest=30)
        self.money(rent=[(self.lower, 12100)], running=[(self.tax, 12360)], mortgage=[(self.interest, 22670)])
        html = self.page().content.decode()
        self.assertIn("Test Lakeside cost you this, after rent", html)
        self.assertNotIn("loss", html.lower())

    def test_a_one_time_cost_is_shown_apart_and_tax_is_unchanged(self):
        self.money(rent=[(self.upper, 33000)], running=[(self.tax, 4210)])
        repairs = cra_category("Maintenance & repairs")
        windows = make_expense(12500, self.repairs, date(YEAR, 5, 1), rental_unit=self.upper, cra_category=repairs,
                               vendor_name="Window Co", withholding_category=make_bucket(name="Lakeside windows"))
        tax_url = reverse("rental_tax_summary", args=[self.prop.pk]) + f"?year={YEAR}"
        before = self.client.get(tax_url).context
        before = (before["total_expenses_raw"], before["total_expenses_rental"])

        windows.is_one_time = True
        windows.save()
        cash = Cash(self.prop, START, END)
        self.assertEqual((cash.running, cash.left, cash.one_time_total), (D(4210), D(28790), D(12500)))
        html = self.page().content.decode()
        self.assertIn("One-time: Lakeside Repairs", html)
        self.assertIn("Window Co, May 1, 2025, paid from the Lakeside windows bucket", html)
        after = self.client.get(tax_url).context
        self.assertEqual((after["total_expenses_raw"], after["total_expenses_rental"]), before)

    def test_a_property_with_no_mortgage(self):
        PropertyMortgage.objects.filter(owned_property=self.prop).delete()
        self.money(rent=[(self.upper, 20000)], running=[(self.tax, 5000)])
        cash = Cash(self.prop, START, END)
        self.assertEqual([b["key"] for b in cash.bars()], ["rent", "running", "left"])
        html = self.page().content.decode()
        self.assertIn("Rent covered 400% of running costs.", html)
        self.assertIn("<small>Mortgage</small>\n        <b class=\"ui-num\">None</b>", html)
        self.assertIn("No mortgage on Test Lakeside", self.page(tab="mortgage").content.decode())

    def test_nothing_recorded(self):
        html = self.page().content.decode()
        self.assertIn("Nothing recorded for Test Lakeside in 2025 yet.", html)
        self.assertNotIn('id="propertyMonthsChart"', html)

    def test_mortgage_tab(self):
        self.money(mortgage=[(self.interest, 800), (self.principal, 650)])
        html = self.page(tab="mortgage").content.decode()
        self.assertIn("Payment, a month", html)
        self.assertIn("$1,450.00", html)
        self.assertIn("Paid down", html)
        self.assertIn("$650.00", html)
        self.assertIn('id="mortgageHistoryChart-', html)
        self.assertIn('id="mortgagePlanChart-', html)
        self.assertIn('aria-label="Years ahead"', html)
        self.assertIn("At today's payments it's paid off around", html)

    def test_switch_years_and_tabs(self):
        other = make_property("Test Maple")
        html = self.page().content.decode()
        self.assertIn(f'href="/rental-properties/{other.pk}/?year={YEAR}&amp;tab=cash"', html)
        self.assertIn(f'href="/rental-properties/{self.prop.pk}/tax-summary/?year={YEAR}"', html)
        self.assertIn('<option value="2025" selected>2025</option>', html)

    def test_old_links_still_open(self):
        response = self.client.get("/rental-properties/?year=2025")
        first = RentalProperty.objects.filter(is_active=True).order_by("name").first()
        self.assertRedirects(response, f"/rental-properties/{first.pk}/?year=2025")
        self.assertEqual(self.client.get(f"/rental-properties/{self.prop.pk}/?month=2026-09&range=12").status_code,
                         200)

    def test_changing_the_value(self):
        response = self.client.post(reverse("rental_property_detail", args=[self.prop.pk]) + f"?year={YEAR}",
                                    {"action": "update_property_value", "estimated_value": "400000",
                                     "last_valued_date": "2025-11-01"})
        self.assertRedirects(response, f"/rental-properties/{self.prop.pk}/?year={YEAR}&tab=cash")
        self.prop.refresh_from_db()
        self.assertEqual((self.prop.estimated_value, self.prop.last_valued_date), (D(400000), date(2025, 11, 1)))


@override_settings(STORAGES=PLAIN_STORAGES)
class OneTimeTickTests(TestCase):
    def setUp(self):
        log_in(self.client)
        self.account = make_account("Test Chequing")
        self.unit = make_unit(make_property("Test Lakeside"))
        self.roof = make_expense(6000, make_category("Roof"), date(2026, 9, 15), bank_account=self.account,
                                 rental_unit=self.unit, cra_category=cra_category("Maintenance & repairs"))

    def test_the_pop_up_has_the_tick_and_saves_it_in_a_closed_month(self):
        MonthEndClose.objects.create(month=date(2026, 9, 1), total_income=0, total_expenses=0, net_savings=0,
                                     is_locked=True)
        url = reverse("edit_popup", args=["expense", self.roof.pk])
        html = self.client.get(url).content.decode()
        self.assertIn('name="is_one_time"', html)
        self.assertIn('data-one-time-cra="Maintenance &amp; repairs" data-one-time-over="2000"', html)
        self.assertFalse(self.roof.is_one_time)   # off by default
        form = self.client.get(url).context["form"]
        data = {k: v for k, v in form.initial.items() if v is not None and k != "receipts"}
        data.update(is_one_time="on", date="2026-09-15")
        response = self.client.post(url, data)
        self.assertEqual(response.json()["ok"], True)
        self.roof.refresh_from_db()
        self.assertTrue(self.roof.is_one_time)
        self.assertEqual(self.roof.amount, D(6000))


class MortgagePlanTests(TestCase):
    """The mortgage tab's balance graph: the months so far and where it's going at today's payment."""

    def setUp(self):
        self.principal = Category.objects.create(name="Plan Principal", monthly_limit=0)
        self.home = make_property("Test Plan")
        self.loan = PropertyMortgage.objects.create(
            owned_property=self.home, name="Loan", origination_date=date(2026, 1, 1), original_principal=D(12000),
            tracking_start_date=date(2026, 1, 1), tracking_start_principal=D(12000), interest_rate_percent=D("0"),
            regular_payment_amount=D(1000), payment_frequency="MONTHLY", compounding_frequency="MONTHLY",
            amortization_start_date=date(2026, 1, 1), amortization_years_total=2, principal_category=self.principal)
        for month in (2, 3):
            make_expense(1000, self.principal, date(2026, month, 1))

    def test_rate_compounds_twice_a_year(self):
        self.loan.interest_rate_percent, self.loan.compounding_frequency = D("5"), "SEMI_ANNUAL"
        self.assertAlmostEqual(property_page.period_rate(self.loan), (1 + 0.05 / 2) ** (2 / 12) - 1)
        self.loan.payment_frequency = "ACCEL_BIWEEKLY"
        self.assertAlmostEqual(property_page.period_rate(self.loan), (1 + 0.05 / 2) ** (2 / 26) - 1)

    def test_history_then_paid_off(self):
        plan = MortgagePlan(self.loan, date(2026, 3, 20))
        self.assertEqual([round(b) for _, b in plan.history], [12000, 11000, 10000])
        # 10,000 left at 1,000 a month: ten more payments, the last on Jan 1, 2027
        self.assertEqual(plan.paid_off, date(2027, 1, 1))
        self.assertEqual(plan.left_words, "10 months")
        self.assertEqual(plan.ahead, 12)     # the 2-year schedule ends in January 2028
        chart = plan.chart()
        self.assertEqual(chart["labels"][:3], ["Jan 2026", "Feb 2026", "Mar 2026"])
        self.assertEqual(chart["labels"][-1], "Jan 2027")
        self.assertEqual(chart["expected"][2], chart["actual"][2])   # the dashed line starts at the last real point
        self.assertEqual(chart["expected"][-1], 0)
        self.assertIsNone(chart["actual"][-1])

    def test_a_payment_that_does_not_cover_the_interest(self):
        self.loan.interest_rate_percent, self.loan.regular_payment_amount = D("200"), D(10)
        plan = MortgagePlan(self.loan, date(2026, 3, 20))
        self.assertIsNone(plan.paid_off)
        self.assertEqual(plan.points, [])
