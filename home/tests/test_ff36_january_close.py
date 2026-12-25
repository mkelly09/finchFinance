"""FF-36: the data fix that adds Foxview to the January 2026 close (migration 0052), on made-up figures."""
import importlib
from datetime import date
from decimal import Decimal as D

from django.apps import apps
from django.test import TestCase

from home.models import (AccountSnapshot, MonthEndClose, NetWorthSnapshot, PropertyMortgage, PropertyValueSnapshot,
                         RentalProperty)
from home.tests.factories import make_account, make_category, make_expense, make_property

fix = importlib.import_module("home.migrations.0052_ff36_january_close")


def close(month, **net_worth):
    c = MonthEndClose.objects.create(month=month, total_income=0, total_expenses=0, net_savings=0)
    figures = dict(total_net_worth=0, liquid_assets=0, investment_assets=0, property_value=0, property_mortgage=0,
                   credit_card_debt=0, liabilities=0, notes="")
    figures.update(net_worth)
    NetWorthSnapshot.objects.create(month_close=c, **figures)
    return c


class JanuaryCloseFixTests(TestCase):
    def setUp(self):
        self.home = make_property("Lakeside", estimated_value=D("500000"))
        PropertyMortgage.objects.create(owned_property=self.home, name="First", original_principal=D("300000"),
                                        origination_date=date(2020, 1, 1))
        RentalProperty.objects.exclude(pk=self.home.pk).update(is_active=False)   # the ones migrations seed
        self.foxview, _ = RentalProperty.objects.update_or_create(
            name="Foxview", defaults={"estimated_value": D("800000"), "is_active": True})
        self.foxview.mortgages.all().delete()
        principal = make_category("Test Foxview Principal")
        self.mortgage = PropertyMortgage.objects.create(
            owned_property=self.foxview, name="First", original_principal=D("600000"),
            tracking_start_principal=D("600000"), tracking_start_date=date(2026, 2, 1),
            origination_date=date(2026, 2, 1), amortization_start_date=date(2026, 1, 30), principal_category=principal)
        make_expense(1000, principal, date(2026, 2, 20))   # a February payment: not in January's balance
        self.chequing = make_account("Test Chequing", account_type="CHEQUING")
        self.tfsa = make_account("Test TFSA", account_type="TFSA")
        # January as it was closed: Lakeside only, and the TFSA counted as Liquid.
        self.january = close(date(2026, 1, 1), total_net_worth=D("230000"), liquid_assets=D("30000"),
                             property_value=D("500000"), property_mortgage=D("300000"), liabilities=D("300000"),
                             notes="Lakeside equity included. Foxview excluded.")
        PropertyValueSnapshot.objects.create(month_close=self.january, property=self.home, market_value=D("500000"),
                                             mortgage_balance=D("300000"), equity=D("200000"))
        AccountSnapshot.objects.create(month_close=self.january, bank_account=self.chequing, balance=D("10000"))
        AccountSnapshot.objects.create(month_close=self.january, bank_account=self.tfsa, balance=D("20000"))
        # February already has both, with stale notes.
        self.february = close(date(2026, 2, 1), total_net_worth=D("530000"), liquid_assets=D("10000"),
                              investment_assets=D("20000"), property_value=D("1300000"),
                              property_mortgage=D("899000"), liabilities=D("899000"), notes="Lakeside: $1")
        PropertyValueSnapshot.objects.create(month_close=self.february, property=self.home, market_value=D("500000"),
                                             mortgage_balance=D("300000"), equity=D("200000"))
        PropertyValueSnapshot.objects.create(month_close=self.february, property=self.foxview,
                                             market_value=D("800000"), mortgage_balance=D("599000"),
                                             equity=D("201000"))

    def run_fix(self):
        fix.forwards(apps, None)

    def test_foxview_starts_jan_30(self):
        self.run_fix()
        self.mortgage.refresh_from_db()
        self.assertEqual(self.mortgage.origination_date, date(2026, 1, 30))

    def test_january_counts_foxview(self):
        self.run_fix()
        nw = self.january.net_worth_snapshot.first()
        self.assertEqual(nw.property_value, D("1300000"))
        self.assertEqual(nw.property_mortgage, D("900000"))   # the full $600,000: no payment yet on Jan 31
        self.assertEqual(nw.liabilities, D("900000"))
        self.assertEqual(nw.total_net_worth, D("430000"))
        snap = PropertyValueSnapshot.objects.get(month_close=self.january, property=self.foxview)
        self.assertEqual((snap.market_value, snap.mortgage_balance, snap.equity), (D("800000"), D("600000"), D("200000")))

    def test_january_tfsa_moves_to_investments(self):
        self.run_fix()
        nw = self.january.net_worth_snapshot.first()
        self.assertEqual((nw.liquid_assets, nw.investment_assets), (D("10000"), D("20000")))

    def test_notes_match_the_saved_figures(self):
        self.run_fix()
        self.assertEqual(self.january.net_worth_snapshot.first().notes,
                         "Foxview: value $800,000.00, mortgage $600,000.00, equity $200,000.00; "
                         "Lakeside: value $500,000.00, mortgage $300,000.00, equity $200,000.00")
        self.assertTrue(self.february.net_worth_snapshot.first().notes.startswith("Foxview: value $800,000.00"))

    def test_february_figures_unchanged(self):
        self.run_fix()
        nw = self.february.net_worth_snapshot.first()
        self.assertEqual((nw.total_net_worth, nw.property_value, nw.liquid_assets), (D("530000"), D("1300000"), D("10000")))
        self.assertEqual(PropertyValueSnapshot.objects.filter(month_close=self.february).count(), 2)

    def test_running_twice_changes_nothing_more(self):
        self.run_fix()
        self.run_fix()
        nw = self.january.net_worth_snapshot.first()
        self.assertEqual((nw.total_net_worth, nw.liquid_assets), (D("430000"), D("10000")))
        self.assertEqual(PropertyValueSnapshot.objects.filter(month_close=self.january).count(), 2)

    def test_other_data_left_alone(self):
        """A mortgage that doesn't look like Foxview's keeps its date; a property bought later stays out."""
        self.mortgage.amortization_start_date = date(2026, 2, 1)
        self.mortgage.save()
        self.run_fix()
        self.mortgage.refresh_from_db()
        self.assertEqual(self.mortgage.origination_date, date(2026, 2, 1))
        self.assertFalse(PropertyValueSnapshot.objects.filter(month_close=self.january, property=self.foxview).exists())
        self.assertEqual(self.january.net_worth_snapshot.first().total_net_worth, D("230000"))
