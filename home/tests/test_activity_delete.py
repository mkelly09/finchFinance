"""Deleting from Activity's edit pop-ups. The page sends the form in the background; the Delete button's own
name (delete_transfer / delete_expense / delete_income) must go with it, or the server treats it as a save."""
from django.test import TestCase, override_settings

from home import months
from home.models import Transfer
from home.tests.factories import PLAIN_STORAGES, log_in, make_account, make_transfer


@override_settings(STORAGES=PLAIN_STORAGES)
class ActivityDeleteTests(TestCase):
    def setUp(self):
        log_in(self.client)
        self.month = months.this_month()
        self.url = f"/activity/?month={self.month:%Y-%m}"

    def test_the_page_sends_the_pressed_button(self):
        html = self.client.get(self.url).content.decode()
        self.assertIn("event.submitter", html)
        for form in ("expenseForm", "incomeForm", "transferForm"):
            self.assertIn(f"formWithButton({form}, e)", html)
        self.assertNotIn("new FormData(transferForm)", html)

    def test_delete_transfer_from_the_pop_up(self):
        transfer = make_transfer(25, make_account("A"), make_account("B"), day=self.month)
        response = self.client.post(self.url, {"transfer_id": transfer.pk, "delete_transfer": "1"},
                                    HTTP_X_REQUESTED_WITH="XMLHttpRequest")
        self.assertEqual(response.json()["deleted"], True)
        self.assertFalse(Transfer.objects.filter(pk=transfer.pk).exists())
