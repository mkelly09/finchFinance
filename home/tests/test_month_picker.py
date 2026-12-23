"""FF-51: one month picker that remembers."""
from datetime import date

from django.conf import settings
from django.contrib.auth import get_user_model
from django.test import RequestFactory, TestCase, override_settings

from home import months
from home.models import MonthEndClose
from home.tests.factories import PLAIN_STORAGES, log_in, make_account, make_property


def shown(response):
    """The month the page's picker shows, e.g. 'September 2026'."""
    html = response.content.decode()
    start = html.index('class="ui-month-name"')
    return html[html.index(">", start) + 1:html.index("▾", start)].strip()


class HelperTests(TestCase):
    def request(self, query="", session=None):
        request = RequestFactory().get("/" + query)
        request.session = {} if session is None else session
        return request

    def test_parse(self):
        self.assertEqual(months.parse("2026-09"), date(2026, 9, 1))
        self.assertEqual(months.parse(" 2026-9 "), date(2026, 9, 1))
        for bad in ("2026-13", "2026-00", "abc", "", None, "2026-09-01", "26-09"):
            self.assertIsNone(months.parse(bad), bad)

    def test_link_wins_and_is_remembered(self):
        request = self.request("?month=2026-09", {months.SESSION_KEY: "2025-01"})
        self.assertEqual(months.selected(request), date(2026, 9, 1))
        self.assertEqual(request.session[months.SESSION_KEY], "2026-09")

    def test_bad_month_falls_back_to_this_month_and_is_not_remembered(self):
        request = self.request("?month=2026-13", {months.SESSION_KEY: "2025-01"})
        self.assertEqual(months.selected(request), months.this_month())
        self.assertEqual(request.session[months.SESSION_KEY], "2025-01")

    def test_reading_without_remembering(self):
        request = self.request("?month=2026-09")
        self.assertEqual(months.selected(request, remember=False), date(2026, 9, 1))
        self.assertNotIn(months.SESSION_KEY, request.session)

    def test_shift_and_last_day(self):
        self.assertEqual(months.shift(date(2026, 12, 1), 1), date(2027, 1, 1))
        self.assertEqual(months.shift(date(2026, 1, 1), -1), date(2025, 12, 1))
        self.assertEqual(months.last_day(date(2028, 2, 1)), date(2028, 2, 29))


@override_settings(STORAGES=PLAIN_STORAGES)
class CarryOverTests(TestCase):
    def setUp(self):
        log_in(self.client)

    def test_month_carries_over_between_pages(self):
        self.assertEqual(shown(self.client.get("/activity/?month=2026-09")), "September 2026")
        for page in ("/", "/withholdings/", "/activity/"):
            with self.subTest(page=page):
                self.assertEqual(shown(self.client.get(page)), "September 2026")

    def test_a_link_with_a_month_wins_and_updates_it(self):
        self.client.get("/?month=2026-09")
        self.assertEqual(shown(self.client.get("/withholdings/?month=2025-03")), "March 2025")
        self.assertEqual(shown(self.client.get("/activity/")), "March 2025")

    def test_bad_month_shows_this_month(self):
        this_month = months.this_month()
        expected = f"{this_month:%B} {this_month.year}"
        self.client.get("/?month=2026-09")
        for bad in ("2026-13", "nope"):
            with self.subTest(bad=bad):
                response = self.client.get(f"/activity/?month={bad}")
                self.assertEqual(response.status_code, 200)
                self.assertEqual(shown(response), expected)
        self.assertEqual(shown(self.client.get("/")), "September 2026")  # a bad link doesn't overwrite it

    def test_account_page_starts_on_the_month_but_keeps_from_and_to(self):
        account = make_account("Chequing")
        self.client.get("/?month=2026-09")
        response = self.client.get(f"/accounts/{account.pk}/")
        self.assertEqual((response.context["start_date"], response.context["end_date"]),
                         (date(2026, 9, 1), date(2026, 9, 30)))
        response = self.client.get(f"/accounts/{account.pk}/?start_date=2026-01-01&end_date=2026-03-31")
        self.assertEqual(response.context["start_date"], date(2026, 1, 1))
        self.assertEqual(shown(self.client.get("/")), "September 2026")  # From/To don't change the month

    def test_picker_checks_closed_months_and_keeps_other_settings(self):
        MonthEndClose.objects.create(month=date(2026, 8, 1), total_income=0, total_expenses=0, net_savings=0)
        prop = make_property("Cottage")
        html = self.client.get(f"/rental-properties/{prop.pk}/?month=2026-09&range=12").content.decode()
        self.assertIn('aria-label="August 2026, closed"', html)
        self.assertIn('aria-label="September 2026"', html)
        self.assertIn('href="?month=2026-10&amp;range=12"', html)  # the next month keeps the range
        for old in ("Update View", ">Go<", "📊 Apply", "View Year"):
            self.assertNotIn(old, html)

    def test_rental_tax_year_picker(self):
        prop = make_property("Cottage")
        response = self.client.get(f"/rental-properties/{prop.pk}/tax-summary/?year=2025")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(shown(response), "2025")


@override_settings(STORAGES=PLAIN_STORAGES)
class NewLoginTests(TestCase):
    def test_a_new_login_starts_on_this_month(self):
        get_user_model().objects.create_user("mike", password="a-long-test-password")
        login = {"username": "mike", "password": "a-long-test-password"}
        self.client.post(settings.LOGIN_URL, login)
        self.client.get("/?month=2025-03")
        self.assertEqual(shown(self.client.get("/activity/")), "March 2025")

        self.client.post(settings.LOGIN_URL, login)  # logging in again on the same browser
        this_month = months.this_month()
        self.assertEqual(shown(self.client.get("/activity/")), f"{this_month:%B} {this_month.year}")
