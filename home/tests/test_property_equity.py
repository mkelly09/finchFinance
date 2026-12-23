"""Property equity and month-end property snapshots (FF-11)."""
import io
from datetime import date, timedelta

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import TestCase, override_settings

from home.models import (
    Category, Expense, MonthEndClose, NetWorthSnapshot, PropertyMortgage, PropertyValueSnapshot, RentalProperty,
)
from home.tests.factories import PLAIN_STORAGES


@override_settings(STORAGES=PLAIN_STORAGES)
class PropertyEquityTests(TestCase):
    """Loft: worth 500k, owing 300k on Feb 1 (after that day's payment), 1k principal on the 1st."""

    def setUp(self):
        principal = Category.objects.create(name="Principal", monthly_limit=0)
        self.loft = RentalProperty.objects.create(
            name="Loft", estimated_value=500000, last_valued_date=date.today())
        PropertyMortgage.objects.create(
            owned_property=self.loft, name="Loan", origination_date=date(2022, 4, 1),
            tracking_start_date=date(2026, 2, 1), tracking_start_principal=300000,
            principal_category=principal)
        for month in (1, 2, 3, 4):
            Expense.objects.create(
                date=date(2026, month, 1), amount=1000, vendor_name="Bank", category=principal)
        self.house = RentalProperty.objects.create(
            name="House", estimated_value=900000, last_valued_date=date.today())
        PropertyMortgage.objects.create(
            owned_property=self.house, name="Loan", origination_date=date(2026, 3, 15),
            original_principal=600000)

    def close(self, month):
        close = MonthEndClose.objects.create(
            month=date(2026, month, 1), total_income=0, total_expenses=0, net_savings=0)
        NetWorthSnapshot.objects.create(
            month_close=close, liquid_assets=50, investment_assets=0, credit_card_debt=10,
            property_value=1, property_mortgage=1, liabilities=1, total_net_worth=1)
        return close

    def backfill(self, *args):
        call_command("backfill_property_snapshots", *args, stdout=io.StringIO())

    def test_mortgage_balance_as_of(self):
        for day, expected in (
            (date(2025, 12, 31), 302000), (date(2026, 1, 31), 301000), (date(2026, 2, 1), 300000),
            (date(2026, 3, 31), 299000), (date(2026, 4, 1), 298000),
        ):
            with self.subTest(day=day):
                self.assertEqual(self.loft.mortgage_balance_as_of(day), expected)

    def test_property_not_owned_yet(self):
        self.assertIsNone(self.house.mortgage_balance_as_of(date(2026, 2, 28)))
        self.assertEqual(self.house.mortgage_balance_as_of(date(2026, 3, 31)), 600000)

    def test_property_without_mortgage_owes_nothing(self):
        cabin = RentalProperty.objects.create(name="Cabin")
        self.assertEqual(cabin.mortgage_balance_as_of(date(2026, 3, 31)), 0)

    def test_needs_valuation(self):
        for days, expected in ((365, False), (366, True)):
            self.loft.last_valued_date = date.today() - timedelta(days=days)
            self.assertEqual(self.loft.needs_valuation, expected)
        self.loft.last_valued_date = None
        self.assertTrue(self.loft.needs_valuation)

    def test_preview_saves_nothing(self):
        self.close(3)
        self.backfill()
        self.assertFalse(PropertyValueSnapshot.objects.exists())
        self.assertEqual(NetWorthSnapshot.objects.get().total_net_worth, 1)

    def test_backfill(self):
        feb, march = self.close(2), self.close(3)
        for _ in range(2):  # running it again changes nothing
            self.backfill("--apply")
            self.assertEqual(
                list(PropertyValueSnapshot.objects.order_by("month_close__month", "property__name")
                     .values_list("month_close", "property__name", "equity")),
                [(feb.pk, "Loft", 200000), (march.pk, "House", 300000), (march.pk, "Loft", 201000)])
            snapshot = NetWorthSnapshot.objects.get(month_close=march)
            self.assertEqual(snapshot.property_value, 1400000)
            self.assertEqual(snapshot.property_mortgage, 899000)
            self.assertEqual(snapshot.liabilities, 899010)
            self.assertEqual(snapshot.total_net_worth, 501040)

    def test_backfill_keeps_old_value_after_a_new_valuation(self):
        feb, march = self.close(2), self.close(3)
        PropertyValueSnapshot.objects.create(
            month_close=march, property=self.loft, market_value=500000,
            mortgage_balance=298000, equity=202000)
        RentalProperty.objects.filter(pk=self.loft.pk).update(estimated_value=800000)
        self.backfill("--apply")
        self.assertEqual(
            set(PropertyValueSnapshot.objects.filter(property=self.loft)
                .values_list("market_value", flat=True)), {500000})

    def test_pages_use_month_end_and_prompt_for_old_valuations(self):
        self.client.force_login(get_user_model().objects.create_user("tester"))
        self.close(3)
        self.backfill("--apply")
        RentalProperty.objects.filter(pk=self.loft.pk).update(last_valued_date=date(2020, 1, 1))

        response = self.client.get("/month-end-close/?step=4&month=2026-02")
        self.assertEqual([(r["name"], r["equity"]) for r in response.context["property_rows"]],
                         [("Loft", 200000)])
        self.assertContains(response, "before closing")

        response = self.client.get("/net-worth/")
        self.assertContains(response, "was last updated January 2020")
        loft = next(p for p in response.context["property_charts"] if p["name"] == "Loft")
        self.assertIn(201000.0, loft["equity_series"])
        self.assertEqual(response.context["total_property_equity"], 500000 - 298000 + 300000)
