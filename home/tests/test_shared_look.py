"""FF-64: the shared look (styles, font, parts page), the figures check and the screenshot command."""
import re
import tempfile
from datetime import date
from io import StringIO
from pathlib import Path
from unittest import mock

from django.conf import settings
from django.contrib.sessions.models import Session
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase, override_settings

from home.management.commands.screenshots import file_name
from home.models import Expense, MonthEndClose, Transfer
from home.tests.factories import (
    PLAIN_STORAGES, log_in, make_account, make_bucket, make_expense, make_income, make_income_category,
    make_transfer,
)

STATIC = Path(settings.BASE_DIR) / "home" / "static"


class StylesTests(TestCase):
    def test_every_colour_in_the_style_guide_is_defined_once(self):
        guide = (Path(settings.BASE_DIR) / "docs" / "ui" / "STYLE.md").read_text(encoding="utf-8")
        css = (STATIC / "css" / "finch-ui.css").read_text(encoding="utf-8")
        tokens = dict(re.findall(r"\| `(--ui-[a-z-]+)` \| `(#[0-9a-f]{6})` \|", guide))
        self.assertGreaterEqual(len(tokens), 10)
        for token, colour in tokens.items():
            self.assertEqual(re.findall(rf"{token}:\s*(#[0-9a-f]{{6}})", css), [colour], token)

    def test_inter_is_served_from_static(self):
        font = STATIC / "fonts" / "inter" / "inter-latin-wght.woff2"
        self.assertEqual(font.read_bytes()[:4], b"wOF2")
        self.assertTrue((STATIC / "fonts" / "inter" / "OFL.txt").exists())
        css = (STATIC / "css" / "finch-ui.css").read_text(encoding="utf-8")
        self.assertIn('url("../fonts/inter/inter-latin-wght.woff2")', css)
        self.assertNotIn("fonts.googleapis", css)


@override_settings(STORAGES=PLAIN_STORAGES)
class PartsPageTests(TestCase):
    def test_parts_page(self):
        log_in(self.client)
        response = self.client.get("/ui-parts/")
        self.assertEqual(response.status_code, 200)
        for part in ("ui-card", "ui-row", "ui-bar", "ui-btn-go", "ui-switch", "ui-menu", "ui-dialog", "ui-toast"):
            self.assertContains(response, part)


@override_settings(STORAGES=PLAIN_STORAGES)
class FiguresCheckTests(TestCase):
    def setUp(self):
        log_in(self.client)
        self.folder = Path(tempfile.mkdtemp())
        self.addCleanup(__import__("shutil").rmtree, self.folder, True)
        chequing = make_account("Chequing", current_balance=1000)
        savings = make_account("Savings", is_withholding_account=True, current_balance=600)
        bucket = make_bucket(savings, "Vacation", monthly_target=200)
        make_income(3000, date(2026, 5, 15), income_category=make_income_category("Employment Income"))
        make_expense(120, day=date(2026, 6, 2), bank_account=chequing)
        make_transfer(500, chequing, savings, day=date(2026, 6, 3), withholding_category=bucket)
        MonthEndClose.objects.create(month=date(2026, 5, 1), total_income=3000, total_expenses=0, net_savings=3000)

    def run_check(self, name):
        path = self.folder / name
        call_command("figures_check", out=str(path), stdout=StringIO())
        return path

    def test_two_runs_are_identical(self):
        first, second = self.run_check("a.txt"), self.run_check("b.txt")
        self.assertEqual(first.read_bytes(), second.read_bytes())
        out = StringIO()
        call_command("figures_check", compare=[str(first), str(second)], stdout=out)
        self.assertIn("Same", out.getvalue())

    def test_records_the_main_figures(self):
        text = self.run_check("a.txt").read_text(encoding="utf-8")
        self.assertIn("# figures check: 2 months", text)  # May and June 2026
        for line in ("month totals 2026-05 | income | 3000.00",
                     "month totals 2026-06 | spent | 120.00",
                     "home 2026-06 | total_expenses_actual |",
                     "activity 2026-05 | total_income | 3000.00",
                     "buckets 2026-06 | Savings/Vacation.derived_balance | 500.00",
                     "close 2026-05 | net_savings | 3000.00",
                     "account Savings | unallocated | 100.00",
                     "bucket Vacation | balance | 500.00",
                     "net worth | "):
            self.assertIn(line, text)
        self.assertNotIn("ERROR", text)

    def test_read_only(self):
        counts = (Expense.objects.count(), Transfer.objects.count(), Session.objects.count())
        self.run_check("a.txt")
        self.assertEqual((Expense.objects.count(), Transfer.objects.count(), Session.objects.count()), counts)

    def test_compare_shows_what_moved(self):
        before = self.run_check("before.txt")
        Expense.objects.update(amount=130)
        after = self.run_check("after.txt")
        out = StringIO()
        call_command("figures_check", compare=[str(before), str(after)], stdout=out)
        self.assertIn("-month totals 2026-06 | spent | 120.00", out.getvalue())
        self.assertIn("+month totals 2026-06 | spent | 130.00", out.getvalue())


class ScreenshotsCommandTests(TestCase):
    def test_file_names(self):
        self.assertEqual(file_name("/?month=2026-12", 1440), "home-month-2026-12-1440.png")
        self.assertEqual(file_name("?month=2026-12", 390), "home-month-2026-12-390.png")
        self.assertEqual(file_name("/", 390), "home-390.png")
        self.assertEqual(file_name("/withholdings/", 1440), "withholdings-1440.png")
        self.assertEqual(file_name("docs/ui/ff-44-bucket-bars.html", 390), "mockup-ff-44-bucket-bars-390.png")

    def test_says_how_to_install_playwright(self):
        with mock.patch.dict("sys.modules", {"playwright": None, "playwright.sync_api": None}):
            with self.assertRaisesMessage(CommandError, "requirements-dev.txt"):
                call_command("screenshots", "/", stdout=StringIO())

    def test_playwright_is_not_on_the_server(self):
        requirements = (Path(settings.BASE_DIR) / "requirements.txt").read_text(encoding="utf-8").lower()
        self.assertNotIn("playwright", requirements)
