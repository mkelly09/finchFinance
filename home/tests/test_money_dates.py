"""FF-52: one way to write money and dates."""
import datetime
import re
from datetime import date
from decimal import Decimal
from zoneinfo import ZoneInfo

from django.template import Context, Template
from django.test import TestCase, override_settings
from django.utils import timezone

from home.models import MonthEndClose
from home.templatetags.finance_filters import format_day, format_money
from home.tests.factories import (
    PLAIN_STORAGES, log_in, make_account, make_bucket, make_category, make_expense, make_income, make_tracked_account,
    make_transfer,
)

MINUS = "\u2212"


def render(text, **context):
    return Template("{% load finance_filters %}" + text).render(Context(context))


class MoneyTests(TestCase):
    def test_negative_puts_a_real_minus_before_the_dollar_sign(self):
        self.assertEqual(render("{{ x|money }}", x=Decimal("-1742.36")), MINUS + "$1,742.36")
        self.assertEqual(render("{{ x|money0 }}", x=Decimal("-40909.4")), MINUS + "$40,909")
        self.assertNotIn("-", render("{{ x|money }}", x=-5))

    def test_positive_cents_and_rounding(self):
        self.assertEqual(render("{{ x|money }}", x=Decimal("500086.51")), "$500,086.51")
        self.assertEqual(render("{{ x|money0 }}", x=Decimal("500086.51")), "$500,087")
        self.assertEqual(render("{{ x|money0 }}", x=Decimal("2.5")), "$3")  # half up, like floatformat
        self.assertEqual(render("{{ x|money }}", x=0.1 + 0.2), "$0.30")
        self.assertEqual(render("{{ x|money }}", x="1234.5"), "$1,234.50")

    def test_money_in_gets_a_plus(self):
        self.assertEqual(render('{{ x|money:"+" }}', x=Decimal("2500")), "+$2,500.00")
        self.assertEqual(render('{{ x|money0:"+" }}', x=Decimal("6649.2")), "+$6,649")
        self.assertEqual(render('{{ x|money:"+" }}', x=Decimal("-41.30")), MINUS + "$41.30")
        self.assertEqual(render('{{ x|money:"+" }}', x=0), "$0.00")

    def test_zero_stays_and_no_value_is_blank(self):
        self.assertEqual(render("{{ x|money }}", x=0), "$0.00")
        self.assertEqual(render("{{ x|money0 }}", x=Decimal("0.00")), "$0")
        self.assertEqual(render("{{ x|money }}", x=Decimal("-0.004")), "$0.00")  # no "−$0.00"
        self.assertEqual(render("{{ x|money }}", x=None), "")
        self.assertEqual(render("{{ x|money0 }}", x=""), "")
        self.assertEqual(render("{{ missing|money }}"), "")

    def test_negate_and_abs(self):
        self.assertEqual(render("{{ x|negate|money }}", x=Decimal("37.48")), MINUS + "$37.48")
        self.assertEqual(render("{{ x|abs|money }}", x=Decimal("-37.48")), "$37.48")

    def test_format_money_for_views(self):
        self.assertEqual(format_money(Decimal("-18742.36")), MINUS + "$18,742.36")
        self.assertEqual(format_money(Decimal("2500"), plus=True), "+$2,500.00")


class DateTests(TestCase):
    TODAY = date(2026, 12, 23)

    def test_this_year_has_no_year(self):
        self.assertEqual(format_day(date(2026, 12, 16), today=self.TODAY), "Dec 16")
        self.assertEqual(format_day(date(2026, 1, 5), today=self.TODAY), "Jan 5")

    def test_last_year_has_the_year(self):
        self.assertEqual(format_day(date(2025, 11, 30), today=self.TODAY), "Nov 30, 2025")
        self.assertEqual(format_day(date(2027, 3, 1), today=self.TODAY), "Mar 1, 2027")

    def test_filter_uses_today(self):
        today = timezone.localdate()
        self.assertEqual(render("{{ d|day }}", d=today), f"{today:%b} {today.day}")
        last_year = today.replace(year=today.year - 1, day=1)
        self.assertEqual(render("{{ d|day }}", d=last_year), f"{last_year:%b} 1, {last_year.year}")

    @override_settings(TIME_ZONE="America/Toronto")
    def test_times_are_read_in_local_time(self):
        late = datetime.datetime(2026, 12, 17, 2, 30, tzinfo=ZoneInfo("UTC"))  # Dec 16, 9:30 pm in Ottawa
        self.assertEqual(format_day(late, today=self.TODAY), "Dec 16")

    def test_months_and_blanks(self):
        self.assertEqual(render("{{ d|month }}", d=date(2026, 12, 1)), "December 2026")
        self.assertEqual(render("{{ d|day }}|{{ d|month }}", d=None), "|")


@override_settings(STORAGES=PLAIN_STORAGES)
class PagesTests(TestCase):
    """Made-up data with money going both ways: no page may show $- or a hyphen before $."""

    def setUp(self):
        log_in(self.client)
        self.chequing = make_tracked_account("Chequing", balance=-250, start=date(2026, 1, 1))
        savings = make_account("Savings", is_withholding_account=True, current_balance=600)
        bucket = make_bucket(savings, "Vacation", monthly_target=200, target_amount=1000)
        food = make_category("Food", monthly_limit=100)
        make_income(3000, date(2026, 5, 15), bank_account=self.chequing)
        self.expense = make_expense(1742.36, category=food, day=date(2026, 5, 2), bank_account=self.chequing)
        make_expense(-25, category=food, day=date(2026, 5, 3), bank_account=self.chequing)  # a refund
        make_transfer(500, self.chequing, savings, day=date(2026, 5, 3), withholding_category=bucket)
        MonthEndClose.objects.create(month=date(2026, 4, 1), total_income=0, total_expenses=900, net_savings=-900)

    def test_no_page_shows_dollar_minus(self):
        pages = ["/?month=2026-05", "/activity/?month=2026-05", "/withholdings/?month=2026-05", "/bank-accounts/",
                 f"/accounts/{self.chequing.pk}/", "/net-worth/", "/month-end-close/?step=2&month=2026-05",
                 "/month-forecast/?month=2026-05", "/categories/"]
        for page in pages:
            with self.subTest(page=page):
                response = self.client.get(page)
                self.assertEqual(response.status_code, 200)
                html = response.content.decode()
                for bad in re.finditer(r"\$-\d|(?<![\w'\"])-\$\d", html):
                    self.fail(page + ": " + " ".join(html[bad.start() - 120:bad.end() + 20].split()))

    def test_activity_lists_use_the_shared_formats(self):
        html = self.client.get("/activity/?month=2026-05").content.decode()
        self.assertIn("+$3,000.00", html)       # money in, in a list
        self.assertIn("$1,742.36", html)
        self.assertIn(">May 2<", html.replace(" ", "").replace("May2", "May 2"))

    def test_popup_edit_sends_back_the_same_formats(self):
        response = self.client.post("/activity/", {
            "expense_id": self.expense.pk, "date": "2025-11-30", "vendor_name": "Shop", "category": "Food",
            "amount": "1742.36", "bank_account": self.chequing.pk,
        }, HTTP_X_REQUESTED_WITH="XMLHttpRequest")
        expense = response.json()
        expense = expense["transaction"]
        self.assertEqual(expense["amount_display"], "$1,742.36")
        self.assertEqual(expense["date_display"], format_day(date(2025, 11, 30)))
