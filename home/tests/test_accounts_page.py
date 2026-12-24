"""The Accounts page: groups with totals (FF-62, home/accounts_page.py)."""
import importlib
from datetime import date
from decimal import Decimal

from django.apps import apps
from django.test import TestCase, override_settings
from django.urls import reverse

from home import accounts_page, buckets, net_worth
from home.models import BankAccount, BankAccountType
from home.tests.factories import log_in, make_account, make_bucket, make_transfer, PLAIN_STORAGES

TODAY = date(2026, 12, 24)


def D(value):
    return Decimal(str(value))


class GroupTests(TestCase):
    def setUp(self):
        self.chequing = make_account("Chequing", account_type=BankAccountType.CHEQUING, current_balance=D("9100.40"),
                                     last_updated=date(2026, 12, 15))
        self.visa = make_account("Visa", account_type=BankAccountType.CREDIT_CARD, current_balance=D("-842.60"))
        self.cash = make_account("Wealthsimple Cash", account_type=BankAccountType.CHEQUING,
                                 is_withholding_account=True, current_balance=D(2000))
        self.rrsp = make_account("RRSP", account_type=BankAccountType.RETIREMENT, current_balance=D(96400),
                                 last_updated=date(2026, 12, 3))
        self.pension = make_account("Pension", account_type=BankAccountType.RETIREMENT, current_balance=D(25000),
                                    last_updated=date(2026, 11, 1))
        self.closed = make_account("Old", is_active=False, current_balance=D(5))
        self.jenna = make_account("Jenna (EXT)", labels_only=True, current_balance=D(7))
        self.page = accounts_page.build(TODAY)
        self.groups = {g.name: g for g in self.page["groups"]}

    def names(self, group):
        return [r.account.name for r in self.groups[group].rows]

    def test_each_account_in_its_group(self):
        self.assertEqual(self.names("Everyday"), ["Chequing", "Visa"])
        self.assertEqual(self.names("Savings"), ["Wealthsimple Cash"])
        self.assertEqual(self.names("Investments"), ["Pension", "RRSP"])

    def test_group_totals_add_up_to_the_top_and_match_net_worth(self):
        self.assertEqual(self.groups["Everyday"].total, D("8257.80"))   # the card's debt comes off
        self.assertEqual(sum(g.total for g in self.page["groups"]), self.page["total"])
        totals = net_worth.Totals(accounts=[r.account for g in self.page["groups"] for r in g.rows])
        self.assertEqual(self.page["total"], totals.liquid + totals.investment - totals.credit_card_debt)
        self.assertTrue(self.page["owes_on_card"])

    def test_money_not_in_a_bucket_matches_the_buckets(self):
        bucket = make_bucket(account=self.cash, name="Vacation")
        make_transfer(470, to_account=self.cash, withholding_category=bucket, day=date(2026, 12, 1))
        self.cash.refresh_from_db()
        row = accounts_page.build(TODAY)["groups"][1].rows[0]
        self.assertEqual(row.not_in_bucket, self.cash.current_balance - buckets.balance(bucket))

    def test_an_investment_not_updated_since_month_end_is_due(self):
        due = {r.account.name: r.due for r in self.groups["Investments"].rows}
        self.assertEqual(due, {"Pension": True, "RRSP": False})

    def test_closed_and_label_only_accounts_are_hidden_and_left_out(self):
        self.assertEqual({a.name for a in self.page["hidden"]}, {"Old", "Jenna (EXT)"})
        self.assertEqual((self.page["hidden_closed"], self.page["hidden_labels"]), (1, 1))
        shown = [r.account.name for g in self.page["groups"] for r in g.rows]
        self.assertNotIn("Old", shown)
        self.assertNotIn("Jenna (EXT)", shown)


class TfsaTests(TestCase):
    """A TFSA holding savings in buckets is Savings; one with only a contribution bucket stays an investment."""

    def test_where_a_tfsa_goes(self):
        savings = make_account("TFSA Savings", account_type=BankAccountType.TFSA, is_withholding_account=True)
        invest = make_account("TFSA", account_type=BankAccountType.TFSA, is_withholding_account=True)
        make_transfer(43000, to_account=savings, withholding_category=make_bucket(account=savings, name="Wedding"),
                      day=date(2026, 12, 10))
        make_transfer(3500, to_account=invest, withholding_category=make_bucket(account=invest, name="TFSA"),
                      day=date(2026, 12, 10))
        BankAccount.objects.filter(pk=savings.pk).update(current_balance=D(43000))
        BankAccount.objects.filter(pk=invest.pk).update(current_balance=D(103000))
        savings.refresh_from_db()
        invest.refresh_from_db()
        self.assertEqual((accounts_page.group_of(savings), accounts_page.group_of(invest)), ("Savings", "Investments"))


class MigrationTests(TestCase):
    def test_ext_accounts_are_marked_label_only(self):
        jenna, mine = make_account("Jenna (EXT)"), make_account("Chequing")
        migration = importlib.import_module("home.migrations.0048_account_labels_only")
        migration.mark_external(apps, None)
        jenna.refresh_from_db()
        mine.refresh_from_db()
        self.assertEqual((jenna.labels_only, mine.labels_only), (True, False))


@override_settings(STORAGES=PLAIN_STORAGES)
class PageTests(TestCase):
    def setUp(self):
        log_in(self.client)
        self.chequing = make_account("Chequing", current_balance=D(100))
        make_account("Jenna (EXT)", labels_only=True)

    def test_the_page_shows_groups_and_hidden(self):
        response = self.client.get(reverse("bank_accounts"))
        self.assertContains(response, "Everyday")
        self.assertContains(response, "1 hidden: 1 used only to label transfers.")
        self.assertContains(response, reverse("bank_account_detail", args=[self.chequing.pk]))

    def test_add_and_edit(self):
        self.client.post(reverse("bank_accounts"), {"name": "Savings", "account_type": "SAVINGS",
                                                    "current_balance": "50", "is_active": "on"})
        self.assertTrue(BankAccount.objects.filter(name="Savings").exists())
        self.client.post(reverse("bank_accounts"), {"account_id": self.chequing.pk, "name": "Main",
                                                    "account_type": "CHEQUING", "current_balance": "100",
                                                    "is_active": "on", "labels_only": "on"})
        self.chequing.refresh_from_db()
        self.assertEqual((self.chequing.name, self.chequing.labels_only), ("Main", True))

    def test_a_mistake_reopens_its_form(self):
        response = self.client.post(reverse("bank_accounts"), {"account_id": self.chequing.pk, "name": "",
                                                               "account_type": "CHEQUING", "current_balance": "1"})
        self.assertEqual(response.context["open_dialog"], f"account-{self.chequing.pk}")
        self.assertContains(response, "This field is required.")
