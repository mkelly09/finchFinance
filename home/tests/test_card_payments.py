"""The TD Visa as a credit card: following its balance and importing its payments (FF-12)."""
from datetime import date, timedelta
from decimal import Decimal

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse

from home import net_worth
from home.models import BalanceAdjustment, BankAccountType
from home.tests.factories import (
    PLAIN_STORAGES, log_in, make_account, make_expense, make_income, make_transfer)


def D(value):
    return Decimal(str(value))


def make_card(name="Visa", **fields):
    return make_account(name, account_type=BankAccountType.CREDIT_CARD, **fields)


@override_settings(STORAGES=PLAIN_STORAGES)
class StartTrackingTests(TestCase):
    def setUp(self):
        log_in(self.client)
        self.chequing = make_account("Chequing")
        self.visa = make_card()

    def start(self, account, statement_date, balance):
        return self.client.post(reverse("start_balance_tracking", args=[account.id]),
                                {"statement_date": statement_date, "statement_balance": balance})

    def test_a_card_starts_from_what_was_owed_and_counts_what_came_after(self):
        make_expense(999, day=date(2026, 12, 1), bank_account=self.visa)   # on the statement already
        make_expense(40, day=date(2026, 12, 10), bank_account=self.visa)
        make_transfer(200, self.chequing, self.visa, day=date(2026, 12, 12))
        make_income(5, day=date(2026, 12, 14), bank_account=self.visa)      # a refund

        self.start(self.visa, "2026-12-05", "500.00")

        self.visa.refresh_from_db()
        self.assertTrue(self.visa.balance_tracking_enabled)
        self.assertEqual(self.visa.balance_tracking_start_date, date(2026, 12, 6))
        self.assertEqual(self.visa.current_balance, D(-335))  # owed 500 + 40, paid 200, refund 5

    def test_after_that_new_charges_and_payments_move_it(self):
        self.start(self.visa, "2026-12-05", "500")
        make_expense(60, day=date(2026, 12, 20), bank_account=self.visa)
        make_transfer(560, self.chequing, self.visa, day=date(2026, 12, 21))
        self.visa.refresh_from_db()
        self.assertEqual(self.visa.current_balance, D(0))

    def test_card_debt_shows_on_net_worth(self):
        self.start(self.visa, "2026-12-05", "500")
        self.assertEqual(net_worth.Totals().credit_card_debt, D(500))

    def test_a_bank_account_keeps_the_sign_it_was_given(self):
        make_income(100, day=date(2026, 12, 8), bank_account=self.chequing)
        self.start(self.chequing, "2026-12-05", "1000")
        self.chequing.refresh_from_db()
        self.assertEqual(self.chequing.current_balance, D(1100))

    def test_refused_for_a_future_date_or_an_account_already_followed(self):
        tomorrow = (date.today() + timedelta(days=1)).isoformat()
        self.start(self.visa, tomorrow, "500")
        self.visa.refresh_from_db()
        self.assertFalse(self.visa.balance_tracking_enabled)

        self.start(self.visa, "2026-12-05", "500")
        self.start(self.visa, "2026-11-05", "9999")  # second time: ignored
        self.visa.refresh_from_db()
        self.assertEqual(self.visa.current_balance, D(-500))

    def test_the_account_page_offers_it_only_until_it_is_on(self):
        url = reverse("bank_account_detail", args=[self.visa.id])
        self.assertContains(self.client.get(url), "Amount owed on the statement")
        self.start(self.visa, "2026-12-05", "500")
        page = self.client.get(url)
        self.assertNotContains(page, "Start following the balance")
        self.assertContains(page, "Amount owed now")

    def test_reconciling_a_card_takes_the_amount_owed(self):
        self.start(self.visa, "2026-12-05", "500")
        self.client.post(reverse("create_balance_adjustment", args=[self.visa.id]), {
            "adjustment_date": "2026-12-20", "actual_balance": "512.34", "reason": "Interest"})
        adjustment = BalanceAdjustment.objects.get(bank_account=self.visa)
        self.assertEqual(adjustment.amount, D("-12.34"))
        self.visa.refresh_from_db()
        self.assertEqual(self.visa.current_balance, D("-512.34"))


# TD's layout: date, description, withdrawal, deposit, balance.
CHEQUING_CSV = """\
12/05/2026,TIM HORTONS #1234,2.50,,1000.00
12/06/2026,JI140 TFR-TO C/C,293.12,,706.88
"""
VISA_CSV = """\
12/04/2026,AMAZON.CA,25.00,,
12/07/2026,PAYMENT - THANK YOU,,293.12,
"""


@override_settings(STORAGES=PLAIN_STORAGES)
class ImportTests(TestCase):
    def setUp(self):
        log_in(self.client)
        self.chequing = make_account("Chequing")

    def upload(self, account, text):
        csv_file = SimpleUploadedFile("activity.csv", text.encode("utf-8"), content_type="text/csv")
        response = self.client.post(reverse("import_transactions"),
                                    {"step": "upload", "csv_file": csv_file, "bank_account": account.pk})
        return {r["vendor_name"]: r for r in response.context["formset"].initial}

    def test_chequing_side_becomes_a_transfer_to_the_card(self):
        visa = make_card()
        row = self.upload(self.chequing, CHEQUING_CSV)["JI140 TFR-TO C/C"]
        self.assertEqual((row["entry_type"], row["from_account"], row["to_account"]),
                         ("transfer", self.chequing.pk, visa.pk))
        self.assertFalse(row.get("skip"))

    def test_chequing_side_is_left_out_without_exactly_one_card(self):
        self.assertNotIn("JI140 TFR-TO C/C", self.upload(self.chequing, CHEQUING_CSV))
        make_card("Visa")
        make_card("Mastercard")
        self.assertNotIn("JI140 TFR-TO C/C", self.upload(self.chequing, CHEQUING_CSV))

    def test_card_side_becomes_a_transfer_from_whoever_paid_it_last(self):
        visa = make_card()
        make_transfer(100, self.chequing, visa, day=date(2026, 11, 6))
        rows = self.upload(visa, VISA_CSV)
        row = rows["PAYMENT - THANK YOU"]
        self.assertEqual((row["entry_type"], row["from_account"], row["to_account"]),
                         ("transfer", self.chequing.pk, visa.pk))
        self.assertEqual(rows["AMAZON.CA"]["entry_type"], "expense")

    def test_card_side_stays_as_it_was_when_the_card_was_never_paid(self):
        visa = make_card()
        row = self.upload(visa, VISA_CSV)["PAYMENT - THANK YOU"]
        self.assertNotEqual(row["entry_type"], "transfer")

    def test_importing_the_second_side_finds_the_first(self):
        visa = make_card()
        make_transfer(293.12, self.chequing, visa, day=date(2026, 12, 6))  # saved from the chequing import
        row = self.upload(visa, VISA_CSV)["PAYMENT - THANK YOU"]
        self.assertTrue(row["already_entered"])
        self.assertTrue(row["skip"])
