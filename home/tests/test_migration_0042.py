"""Migration 0042 fills in Jenna's share on closes saved before FF-41 and corrects their net savings."""
from datetime import date
from decimal import Decimal
from importlib import import_module

from django.apps import apps
from django.test import TestCase

from home.models import MonthEndClose
from home.tests.factories import make_account, make_transfer

migration = import_module("home.migrations.0042_month_close_jenna_total")


class FillJennaTotalTests(TestCase):
    def test_past_close_corrected(self):
        jenna = make_account("Jenna (EXT)")
        make_transfer(4000, jenna, make_account("Joint"), day=date(2026, 10, 1))
        make_transfer(6000, jenna, make_account("Joint 2"), day=date(2026, 10, 31))
        make_transfer(500, jenna, make_account("Joint 3"), day=date(2026, 11, 1))  # next month
        close = MonthEndClose.objects.create(
            month=date(2026, 10, 1), total_income=Decimal("20699.98"), total_expenses=Decimal("40511.14"),
            net_savings=Decimal("-19811.16"), is_locked=True)

        migration.fill_jenna_total(apps, None)
        close.refresh_from_db()
        self.assertEqual(close.total_income, Decimal("20699.98"))
        self.assertEqual(close.jenna_total, Decimal("10000.00"))
        self.assertEqual(close.net_savings, Decimal("-9811.16"))

        migration.undo(apps, None)
        close.refresh_from_db()
        self.assertEqual(close.net_savings, Decimal("-19811.16"))
