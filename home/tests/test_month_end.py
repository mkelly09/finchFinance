"""Month-end close totals: income, expenses and savings for the month."""
import io
import tempfile
import zipfile
from contextlib import redirect_stdout
from datetime import date
from pathlib import Path
from decimal import Decimal
from unittest import mock

from django.test import TestCase, override_settings

from home import month_totals
from home.models import MonthEndClose, Transfer
from home.views import create_comprehensive_backup
from home.tests.factories import (
    PLAIN_STORAGES, log_in, make_account, make_bucket, make_category, make_expense, make_income,
    make_income_category, make_transfer,
)

JUNE = date(2026, 6, 10)


@override_settings(STORAGES=PLAIN_STORAGES)
class MonthEndTotalsTests(TestCase):
    def setUp(self):
        log_in(self.client)
        salary = make_income_category("Employment Income")
        reimbursement = make_income_category("Business Reimbursement")
        make_income(3000, JUNE, income_category=salary)
        make_income(400, JUNE, income_category=reimbursement)    # not income: paying back a business expense
        make_income(1000, date(2026, 7, 1), income_category=salary)  # next month
        make_expense(1200, day=JUNE)
        make_expense(300.50, day=date(2026, 6, 30))
        make_expense(999, day=date(2026, 5, 31))                # last month

    def summary(self):
        return self.client.get("/month-end-close/?step=2&month=2026-06").context

    def test_summary_totals(self):
        context = self.summary()
        self.assertEqual(context["total_income"], Decimal("3000"))
        self.assertEqual(context["total_expenses"], Decimal("1500.50"))
        self.assertEqual(context["net_savings"], Decimal("1499.50"))

    def test_jenna_transfers_count_as_income_on_the_summary(self):
        jenna = make_account("Jenna (EXT)")
        make_transfer(800, jenna, make_account("Joint"), day=JUNE)
        self.assertEqual(self.summary()["total_income"], Decimal("3800"))

    def close_june(self):
        with mock.patch("home.views.create_comprehensive_backup",
                        return_value=("backup.zip", {"zip_size": 0, "components": []})), \
                redirect_stdout(io.StringIO()):  # the close prints its progress
            self.client.post("/month-end-close/?step=5&month=2026-06")
        return MonthEndClose.objects.get(month=date(2026, 6, 1))

    def test_closing_saves_the_totals(self):
        close = self.close_june()
        self.assertTrue(close.is_locked)
        self.assertEqual(close.total_income, Decimal("3000"))
        self.assertEqual(close.jenna_total, Decimal("0"))
        self.assertEqual(close.total_expenses, Decimal("1500.50"))
        self.assertEqual(close.net_savings, Decimal("1499.50"))
        self.assertEqual(close.transaction_count, 4)

    def test_saved_close_matches_the_summary_with_jenna(self):
        # FF-41: the summary counted Jenna's share, the saved close didn't.
        jenna = make_account("Jenna (EXT)")
        make_transfer(800, jenna, make_account("Joint"), day=JUNE)
        summary = self.summary()
        close = self.close_june()
        self.assertEqual(close.total_income, Decimal("3000"))  # income stays income
        self.assertEqual(close.jenna_total, Decimal("800"))
        self.assertEqual(close.net_savings, summary["net_savings"])
        self.assertEqual(close.net_savings, Decimal("2299.50"))

    def test_confirm_page_shows_jenna_separately(self):
        jenna = make_account("Jenna (EXT)")
        make_transfer(800, jenna, make_account("Joint"), day=JUNE)
        context = self.client.get("/month-end-close/?step=5&month=2026-06").context
        self.assertEqual(context["total_income"], Decimal("3000"))
        self.assertEqual(context["jenna_total"], Decimal("800"))
        self.assertEqual(context["net_savings"], Decimal("2299.50"))


@override_settings(STORAGES=PLAIN_STORAGES)
class MonthTotalsFunctionTests(TestCase):
    """home/month_totals.py returns each part separately."""

    def setUp(self):
        log_in(self.client)
        self.jenna = make_account("Jenna (EXT)")
        self.joint = make_account("Joint")
        make_income(3000, JUNE, income_category=make_income_category("Employment Income"))
        make_income(400, JUNE, income_category=make_income_category("Business Reimbursement"))
        make_transfer(4000, self.jenna, self.joint, day=JUNE)
        make_expense(100, category=make_category("Business Expense"), day=JUNE)
        make_expense(250, day=JUNE, withholding_category=make_bucket())
        make_expense(50, day=JUNE)

    def test_parts(self):
        totals = month_totals.for_month(JUNE)
        self.assertEqual(totals.income, Decimal("3000.00"))
        self.assertEqual(totals.business_reimbursement, Decimal("400.00"))
        self.assertEqual(totals.jenna, Decimal("4000.00"))
        self.assertEqual(totals.money_in, Decimal("7000.00"))
        self.assertEqual(totals.spent, Decimal("400.00"))
        self.assertEqual(totals.business_expense, Decimal("100.00"))
        self.assertEqual(totals.paid_from_buckets, Decimal("250.00"))
        self.assertEqual(totals.net_savings, Decimal("6600.00"))
        self.assertEqual(totals.transfers, Decimal("4000.00"))
        self.assertEqual(totals.transaction_count, 6)

    def test_split_transfer_counts_once(self):
        parent = Transfer.objects.get(from_account=self.jenna)
        parent.is_split_parent = True
        parent.save()
        for part in (2500, 1500):
            make_transfer(part, self.jenna, self.joint, day=JUNE, parent_transfer=parent)
        totals = month_totals.for_month(JUNE)
        self.assertEqual(totals.jenna, Decimal("4000.00"))
        self.assertEqual(totals.transfers, Decimal("4000.00"))

    def test_home_and_activity_keep_their_figures(self):
        home = self.client.get("/?month=2026-06").context
        self.assertEqual(home["jenna_transfers"], Decimal("4000.00"))
        activity = self.client.get("/activity/?month=2026-06").context
        self.assertEqual(activity["total_income"], Decimal("3000.00"))  # Activity leaves out Jenna's share
        self.assertEqual(activity["total_expenses"], Decimal("400.00"))
        self.assertEqual(activity["net_savings"], Decimal("2600.00"))


class BackupFolderTests(TestCase):
    """Month-end backups go to BACKUP_DIR (set in .env), not into the app folder."""

    def test_zip_written_to_backup_dir(self):
        tmp = Path(tempfile.mkdtemp())
        self.addCleanup(__import__("shutil").rmtree, tmp, True)
        (tmp / "app").mkdir()
        (tmp / "app" / "db.sqlite3").write_bytes(b"db")
        (tmp / "media").mkdir()
        (tmp / "media" / "receipt.pdf").write_bytes(b"pdf")
        with self.settings(BACKUP_DIR=str(tmp / "nas"), BASE_DIR=tmp / "app", MEDIA_ROOT=tmp / "media"), \
                redirect_stdout(io.StringIO()):
            name, info = create_comprehensive_backup("2026-06")
        self.assertEqual(list((tmp / "nas").iterdir()), [tmp / "nas" / name])  # temp files cleaned up
        with zipfile.ZipFile(tmp / "nas" / name) as backup:
            names = backup.namelist()
        self.assertIn("media/receipt.pdf", names)
        self.assertTrue(any(n.startswith("database_2026-06") for n in names))
        self.assertFalse((tmp / "app" / "backups").exists())
