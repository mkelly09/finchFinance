"""The menu (FF-47): four places and Add, the More list, and the current tab."""
import re
from datetime import date

from django.test import TestCase, override_settings

from home import months
from home.models import MonthEndClose
from home.tests.factories import PLAIN_STORAGES, log_in, make_account


@override_settings(STORAGES=PLAIN_STORAGES)
class NavTests(TestCase):
    def setUp(self):
        self.user = log_in(self.client)

    def current(self, url):
        """The tabs marked current, in the top bar and the phone's bar."""
        html = self.client.get(url, follow=True).content.decode()   # /rental-properties/ opens the first property
        return re.findall(r'aria-current="page">([^<]+)<', html)

    def test_current_tab(self):
        self.assertEqual(self.current("/"), ["Home", "Home"])
        self.assertEqual(self.current("/activity/"), ["Activity", "Activity"])
        self.assertEqual(self.current("/withholdings/"), ["Buckets", "Buckets"])
        for url in ("/net-worth/", "/bank-accounts/", "/categories/", "/import-transactions/", "/more/",
                    "/month-end-close/", "/rental-properties/"):
            self.assertEqual(self.current(url), ["More", "More"], url)

    def test_more_list(self):
        make_account("Test Chequing")
        make_account("Test Jenna", labels_only=True)   # someone else's: not counted
        html = self.client.get("/more/").content.decode()
        for item in ("Net worth", "Properties", "Accounts", "Import", "Close the month", "Settings", "Log out"):
            self.assertIn(f"<b>{item}</b>", html)
        self.assertIn("1 account<", html)
        self.assertIn("Signed in as tester", html)
        last = months.shift(date.today().replace(day=1), -1)
        self.assertIn(f"{last:%B} is not closed yet", html)
        self.assertIn(f"?step=check&amp;month={last:%Y-%m}", html)
        MonthEndClose.objects.create(month=last, total_income=0, total_expenses=0, net_savings=0)
        self.assertIn(f"{last:%B} is closed", self.client.get("/more/").content.decode())

    def test_log_out_is_a_form(self):
        html = self.client.get("/more/").content.decode()
        self.assertRegex(html, r'<form method="post" action="/accounts/logout/">\s*<input type="hidden" name="csrfmiddlewaretoken"')

    def test_gone_from_the_menu(self):
        html = self.client.get("/").content.decode()
        self.assertNotIn("/month-forecast", html)
        self.assertNotIn("unassigned", html.lower())

    def test_add_opens_the_form_on_activity(self):
        html = self.client.get("/").content.decode()
        self.assertIn('href="/activity/?add=1"', html)
        self.assertTrue(self.client.get("/activity/?add=1").context["show_add"])
        self.assertFalse(self.client.get("/activity/").context["show_add"])

    def test_settings_links_profile_and_vendors(self):
        html = self.client.get("/categories/").content.decode()
        self.assertIn('href="/profile/"', html)
        self.assertIn('href="/vendors/"', html)

    def test_no_menu_when_logged_out(self):
        self.client.logout()
        self.assertNotIn("ui-tabbar", self.client.get("/accounts/login/").content.decode())
