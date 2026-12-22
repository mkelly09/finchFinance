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

from home.models import MonthEndClose
from home.views import create_comprehensive_backup
from home.tests.factories import (
    PLAIN_STORAGES, log_in, make_account, make_expense, make_income, make_income_category, make_transfer,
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

    @mock.patch("home.views.create_comprehensive_backup",
                return_value=("backup.zip", {"zip_size": 0, "components": []}))
    def test_closing_saves_the_totals(self, _backup):
        with redirect_stdout(io.StringIO()):  # the close prints its progress
            self.client.post("/month-end-close/?step=5&month=2026-06")
        close = MonthEndClose.objects.get(month=date(2026, 6, 1))
        self.assertTrue(close.is_locked)
        self.assertEqual(close.total_income, Decimal("3000"))
        self.assertEqual(close.total_expenses, Decimal("1500.50"))
        self.assertEqual(close.net_savings, Decimal("1499.50"))
        self.assertEqual(close.transaction_count, 4)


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
