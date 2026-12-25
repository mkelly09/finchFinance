"""The month-end close's Check step (FF-53): each check found and not found, and what the close saves."""
import io
from contextlib import redirect_stdout
from datetime import date
from decimal import Decimal
from unittest import mock

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings

from home import month_check
from home.models import (
    AccountSnapshot, BalanceAdjustment, BankAccount, BankAccountType, Category, ExpenseAttachment, MonthEndClose, MonthEndExpenseCategorySnapshot,
    NetWorthSnapshot,
)
from home.tests.factories import (
    PLAIN_STORAGES, log_in, make_account, make_bucket, make_category, make_expense, make_income,
    make_income_category, make_property, make_transfer, make_unit,
)

JUNE = date(2026, 6, 1)
LAST = date(2026, 6, 30)
DAY = date(2026, 6, 10)


def run(check):
    return check(JUNE, LAST)


class CheckTests(TestCase):
    def test_pay(self):
        self.assertIsNone(run(month_check.pay))  # no targets: nothing to check
        salary = make_income_category("Test Salary", monthly_target=Decimal("3700"))
        make_income(2500, DAY, income_category=salary)
        found = run(month_check.pay)
        self.assertEqual(found.title, "$1,200 of expected income hasn't arrived")
        self.assertIn("$2,500 of $3,700 received", found.detail)
        self.assertIn("type=income", found.url)
        make_income(1200, DAY, income_category=salary)
        self.assertEqual(run(month_check.pay), "All the income you expect arrived")

    def test_buckets(self):
        self.assertIsNone(run(month_check.buckets))
        account = make_account(is_withholding_account=True)
        source = make_account("Test Chequing")
        tax = make_bucket(account, "Test Tax", monthly_target=Decimal("500"))
        make_bucket(account, "Test Roof", monthly_target=Decimal("300"))
        make_transfer(500, source, account, DAY, withholding_category=tax)
        found = run(month_check.buckets)
        self.assertEqual(found.title, "1 bucket not funded, $300")
        self.assertIn("1 is done", found.detail)
        self.assertIn("Test Roof", found.detail)
        self.assertIn("month=2026-06", found.url)
        make_transfer(300, source, account, DAY, withholding_category=account.withholding_categories.get(name="Test Roof"))
        self.assertEqual(run(month_check.buckets), "Every bucket got its monthly amount")

    @override_settings(STORAGES=PLAIN_STORAGES)
    def test_receipts(self):
        self.assertIsNone(run(month_check.receipts))
        prop = make_property("Test Loft")
        unit = make_unit(prop)
        water = make_expense(80, day=DAY, vendor_name="Water Co", rental_unit=unit)
        make_expense(50, day=DAY, vendor_name="Not Rental")
        found = run(month_check.receipts)
        self.assertEqual(found.title, "1 rental expense without a receipt")
        self.assertEqual(found.detail, "Water Co")
        self.assertIn("receipt=no", found.url)
        self.assertIn(f"unit=p{prop.pk}", found.url)
        with self.settings(MEDIA_ROOT=self._tmp()):
            ExpenseAttachment.objects.create(expense=water, file=SimpleUploadedFile("r.pdf", b"%PDF"))
            self.assertEqual(run(month_check.receipts), "Every rental expense has a receipt")

    def _tmp(self):
        import tempfile
        path = tempfile.mkdtemp()
        self.addCleanup(__import__("shutil").rmtree, path, True)
        return path

    def test_miscellaneous(self):
        misc = make_category("Miscellaneous")
        make_expense(100, misc, DAY, vendor_name="Exactly 100")      # not over
        self.assertEqual(run(month_check.miscellaneous), "No Miscellaneous item over $100")
        make_expense(300, misc, DAY, vendor_name="Hotel")
        make_expense(240, misc, DAY, vendor_name="Cash withdrawal")
        found = run(month_check.miscellaneous)
        self.assertEqual(found.title, "2 Miscellaneous items over $100")
        self.assertEqual(found.detail, "$540: Hotel and Cash withdrawal")
        self.assertIn(f"cat=e{misc.pk}", found.url)

    def test_over_limit_with_each_mortgage_as_one_line(self):
        Category.objects.update(monthly_limit=0)  # the default categories have limits
        subs = make_category("Test Subs", monthly_limit=100)
        make_expense(140, subs, DAY)
        make_expense(100.50, make_category("Test Phone", monthly_limit=100), DAY)   # within 1%: fine
        prop = make_property("Test Loft")
        interest = make_category("Test Loft mortgage interest", monthly_limit=600, group=Category.HOME,
                                 home_property=prop)
        principal = make_category("Test Loft mortgage principal", monthly_limit=400, group=Category.HOME,
                                  home_property=prop)
        make_expense(700, interest, DAY)
        make_expense(350, principal, DAY)  # $1,050 of $1,000 together: $50 over, one line
        found = run(month_check.over_limit)
        self.assertEqual(found.title, "2 categories over limit, $90")
        self.assertEqual(found.detail, "Test Loft mortgage $50 and Test Subs $40")
        for c in (subs, interest, principal):
            self.assertIn(f"cat=e{c.pk}", found.url)
        make_expense(-40, subs, DAY)
        make_expense(-50, principal, DAY)
        self.assertEqual(run(month_check.over_limit), "No category is over its limit")

    def test_duplicates(self):
        make_expense(84.12, day=DAY, vendor_name="Corner Grocer")
        make_expense(84.12, day=date(2026, 6, 11), vendor_name="Corner Grocer")  # another day: fine
        self.assertEqual(run(month_check.duplicates), "No two transactions share a date and amount")
        make_expense(84.12, day=DAY, vendor_name="Corner Grocer")
        found = run(month_check.duplicates)
        self.assertEqual(found.title, "1 possible duplicate")
        self.assertEqual(found.detail, "Corner Grocer, $84.12, twice on Jun 10")
        self.assertIn("q=84.12", found.url)

    def test_bank_match(self):
        self.assertIsNone(run(month_check.bank_match))
        chequing = make_account("Test Chequing", balance_tracking_enabled=True,
                                balance_tracking_start_date=date(2026, 1, 1))
        found = run(month_check.bank_match)
        self.assertEqual(found.title, "1 account not checked against the bank since Jun 30")
        self.assertIn("never matched", found.detail)
        self.assertIn(f"/accounts/{chequing.pk}/", found.url)
        chequing.last_matched_on = date(2026, 6, 20)
        chequing.save()
        self.assertIn("matched Jun 20", run(month_check.bank_match).detail)
        chequing.last_matched_on = date(2026, 7, 3)
        chequing.save()
        self.assertEqual(run(month_check.bank_match), "Account balances match the bank")

    def test_investments(self):
        self.assertIsNone(run(month_check.investments))
        rrsp = make_account("Test RRSP", account_type=BankAccountType.RETIREMENT, last_updated=date(2026, 6, 2))
        found = run(month_check.investments)
        self.assertEqual(found.title, "1 investment balance to type in for Jun 30")
        self.assertIn("step=totals", found.url)
        rrsp.last_updated = LAST
        rrsp.save()
        self.assertEqual(run(month_check.investments), "Investment balances are up to date for Jun 30")


@override_settings(STORAGES=PLAIN_STORAGES)
class CloseTests(TestCase):
    def setUp(self):
        log_in(self.client)
        Category.objects.update(monthly_limit=0)
        self.subs = make_category("Test Subs", monthly_limit=100)
        make_expense(140, self.subs, DAY)
        make_income(3000, DAY, income_category=make_income_category("Test Salary", monthly_target=Decimal("3000")))
        self.rrsp = make_account("Test RRSP", account_type=BankAccountType.RETIREMENT,
                                 current_balance=Decimal("1000"), last_updated=date(2026, 5, 31))

    def close(self, url="/month-end-close/?step=lock&month=2026-06"):
        with mock.patch("home.views.create_comprehensive_backup",
                        return_value=("backup.zip", {"zip_size": 0, "components": []})), \
                redirect_stdout(io.StringIO()):
            self.client.post(url)
        return MonthEndClose.objects.get(month=JUNE)

    def figures(self, close):
        nw = NetWorthSnapshot.objects.get(month_close=close)
        return (close.total_income, close.total_expenses, close.net_savings, close.planned_budget_total,
                close.planned_spent_total, close.unplanned_spent_total, nw.total_net_worth, nw.investment_assets,
                sorted(AccountSnapshot.objects.filter(month_close=close).values_list("bank_account_id", "balance")),
                sorted(MonthEndExpenseCategorySnapshot.objects.filter(month_close=close)
                       .values_list("category_id", "monthly_limit", "actual_spent")))

    def test_check_page(self):
        response = self.client.get("/month-end-close/?month=2026-06")  # a month alone opens the check
        self.assertEqual(response.context["step"], "check")
        self.assertContains(response, "2 things to look at")
        self.assertContains(response, "1 category over limit, $40")
        self.assertContains(response, "Already fine")
        self.assertContains(response, "All the income you expect arrived")
        self.assertContains(response, "Continue to totals")

    def test_old_step_links(self):
        for old, new in (("2", "totals"), ("3", "totals"), ("4", "totals"), ("5", "lock")):
            self.assertEqual(self.client.get(f"/month-end-close/?step={old}&month=2026-06").context["step"], new)

    def test_the_old_and_new_close_save_the_same_figures_and_open_checks(self):
        old = self.figures(self.close("/month-end-close/?step=5&month=2026-06"))
        MonthEndClose.objects.all().delete()
        self.client.get("/month-end-close/?step=check&month=2026-06")   # looking changes nothing
        self.client.get("/month-end-close/?step=totals&month=2026-06")
        close = self.close()
        self.assertEqual(self.figures(close), old)
        self.assertTrue(close.is_locked)
        self.assertEqual([c["key"] for c in close.open_checks], ["over", "investments"])
        self.assertEqual(close.open_checks[0]["title"], "1 category over limit, $40")

    def test_closed_month_lists_what_was_open(self):
        self.close()
        self.assertContains(self.client.get("/month-end-close/"), "Closed with 2 things open: 1 category over limit")

    def test_lock_page_says_what_is_still_open(self):
        self.assertContains(self.client.get("/month-end-close/?step=lock&month=2026-06"),
                            "Still open, and noted on the month:")

    def test_typing_in_an_investment_balance(self):
        url = "/month-end-close/?step=totals&month=2026-06"
        self.client.post(url, {f"balance_{self.rrsp.pk}": "$1,250.50"})
        self.rrsp.refresh_from_db()
        self.assertEqual((self.rrsp.current_balance, self.rrsp.last_updated), (Decimal("1250.50"), LAST))
        self.assertEqual(month_check.investments(JUNE, LAST), "Investment balances are up to date for Jun 30")
        self.assertEqual(self.close().net_worth_snapshot.first().investment_assets, Decimal("1250.50"))

    def test_a_bad_balance_saves_nothing(self):
        response = self.client.post("/month-end-close/?step=totals&month=2026-06",
                                    {f"balance_{self.rrsp.pk}": "lots"}, follow=True)
        self.assertContains(response, "Type each balance as an amount")
        self.rrsp.refresh_from_db()
        self.assertEqual(self.rrsp.current_balance, Decimal("1000"))

    def test_a_followed_investment_gets_the_market_change_on_the_last_day(self):
        wsrrsp = make_account("Test WS RRSP", account_type=BankAccountType.RETIREMENT, current_balance=Decimal("5000"),
                              balance_tracking_enabled=True, balance_tracking_start_date=date(2026, 1, 1))
        self.assertIsNone(month_check.bank_match(JUNE, LAST))           # investments have their own check
        self.assertIn("Test WS RRSP", month_check.investments(JUNE, LAST).detail)
        self.client.post("/month-end-close/?step=totals&month=2026-06", {f"balance_{wsrrsp.pk}": "5,120"})
        adjustment = BalanceAdjustment.objects.get(bank_account=wsrrsp)
        self.assertEqual((adjustment.date, adjustment.amount), (LAST, Decimal("120.00")))
        wsrrsp.refresh_from_db()
        self.assertEqual((wsrrsp.current_balance, wsrrsp.last_matched_on, wsrrsp.last_matched_balance),
                         (Decimal("5120.00"), LAST, Decimal("5120.00")))
        self.assertNotIn("Test WS RRSP", month_check.investments(JUNE, LAST).detail)
        # the same again: no second adjustment
        self.client.post("/month-end-close/?step=totals&month=2026-06", {f"balance_{wsrrsp.pk}": "5120"})
        self.assertEqual(BalanceAdjustment.objects.filter(bank_account=wsrrsp).count(), 1)

    def test_empty_boxes_are_skipped(self):
        self.client.post("/month-end-close/?step=totals&month=2026-06", {f"balance_{self.rrsp.pk}": ""})
        self.rrsp.refresh_from_db()
        self.assertEqual(self.rrsp.last_updated, date(2026, 5, 31))

    def test_a_balance_updated_after_the_month_is_not_typed_over(self):
        self.rrsp.last_updated = date(2026, 7, 5)
        self.rrsp.save()
        self.client.post("/month-end-close/?step=totals&month=2026-06", {f"balance_{self.rrsp.pk}": "5"})
        self.rrsp.refresh_from_db()
        self.assertEqual(self.rrsp.current_balance, Decimal("1000"))
