import io
import tempfile
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

from axes.models import AccessAttempt
from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.db import transaction
from django.db.models import ProtectedError
from django.test import TestCase, TransactionTestCase, override_settings
from django.utils import timezone

from unittest import mock

from home.models import (
    BalanceAdjustment, BankAccount, Category, Expense, ExpenseAttachment, Income, MonthEndClose,
    NetWorthSnapshot, PropertyMortgage, PropertyValueSnapshot, RentalProperty, Transfer,
    IncomeCategory, WithholdingCategory, WithholdingTransaction,
)
from home.month_lock import MonthLockedError


class ReceiptAccessTests(TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        media = Path(tmp.name) / "media"
        media.mkdir()
        (media / "Gardens_$337.60.png").write_bytes(b"receipt")
        (Path(tmp.name) / "secret.txt").write_bytes(b"secret")
        overrides = override_settings(MEDIA_ROOT=media)
        overrides.enable()
        self.addCleanup(overrides.disable)
        self.url = ExpenseAttachment(file="Gardens_$337.60.png").file.url

    def log_in(self):
        self.client.force_login(get_user_model().objects.create_user("tester"))

    def test_logged_out_is_sent_to_login_uncached(self):
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 302)
        self.assertTrue(response["Location"].startswith("/accounts/login/"))
        self.assertIn("no-store", response["Cache-Control"])

    def test_logged_in_gets_file_uncached(self):
        self.log_in()
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(b"".join(response.streaming_content), b"receipt")
        self.assertEqual(response["Content-Type"], "image/png")
        self.assertEqual(response["Cache-Control"], "private, no-store")

    def test_missing_file_is_404(self):
        self.log_in()
        self.assertEqual(self.client.get("/receipts/missing.pdf").status_code, 404)

    def test_files_outside_media_are_refused(self):
        self.log_in()
        for path in ("../secret.txt", "%2e%2e/secret.txt"):
            with self.subTest(path=path):
                self.assertEqual(self.client.get(f"/receipts/{path}").status_code, 400)


# The production static storage needs collectstatic, which tests don't run.
PLAIN_STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
}


@override_settings(STORAGES=PLAIN_STORAGES)
class LoginLimitTests(TestCase):
    LOGIN = "/accounts/login/"

    def setUp(self):
        get_user_model().objects.create_superuser("owner", password="right-password")

    def attempt(self, password, ip="203.0.113.5", username="owner", url=LOGIN):
        return self.client.post(
            url, {"username": username, "password": password}, HTTP_CF_CONNECTING_IP=ip)

    def lock(self, **kwargs):
        return [self.attempt("wrong", **kwargs).status_code for _ in range(5)]

    def test_fifth_failure_locks_even_the_right_password(self):
        self.assertEqual(self.lock(), [200, 200, 200, 200, 429])
        response = self.attempt("right-password")
        self.assertContains(response, "Too many failed sign-ins", status_code=429)

    def test_login_page_still_loads_for_passkeys_when_locked(self):
        self.lock()
        response = self.client.get(self.LOGIN, HTTP_CF_CONNECTING_IP="203.0.113.5")
        self.assertContains(response, "passkey-login-btn")

    def test_other_visitors_are_not_locked(self):
        self.lock()
        self.assertEqual(self.attempt("right-password", ip="198.51.100.7").status_code, 302)

    def test_admin_login_is_not_a_second_way_in(self):
        for method in (self.client.get, self.client.post):
            response = method("/admin/login/")
            self.assertEqual(response.status_code, 302)
            self.assertTrue(response["Location"].startswith(self.LOGIN))

    def test_switching_usernames_does_not_help(self):
        codes = [self.attempt("wrong", username=f"user{n}").status_code for n in range(5)]
        self.assertEqual(codes[-1], 429)

    def test_ipv6_network_counts_as_one_visitor(self):
        codes = [self.attempt("wrong", ip=f"2001:db8::{n}").status_code for n in range(1, 6)]
        self.assertEqual(codes[-1], 429)

    def test_trying_during_lockout_does_not_extend_it(self):
        self.lock()
        before = list(AccessAttempt.objects.values_list("attempt_time", flat=True))
        self.assertEqual(self.attempt("wrong").status_code, 429)
        self.assertEqual(list(AccessAttempt.objects.values_list("attempt_time", flat=True)), before)

    def test_lock_expires_after_15_minutes(self):
        self.lock()
        for minutes, expected in ((14, 429), (16, 302)):
            AccessAttempt.objects.update(attempt_time=timezone.now() - timedelta(minutes=minutes))
            self.assertEqual(self.attempt("right-password").status_code, expected)

    def test_success_clears_earlier_failures(self):
        for _ in range(4):
            self.attempt("wrong")
        self.assertEqual(self.attempt("right-password").status_code, 302)
        self.client.logout()
        self.assertEqual(self.attempt("wrong").status_code, 200)

    def test_wrong_password_shows_message(self):
        self.assertContains(self.attempt("wrong"), "Wrong username or password")


START = date(2026, 3, 1)
TRACKED_DAY = date(2026, 4, 10)
BEFORE_START = date(2026, 2, 10)


class BalanceTestCase(TestCase):
    def setUp(self):
        self.a = self.account("A")
        self.b = self.account("B")
        self.untracked = BankAccount.objects.create(name="Untracked", current_balance=1000)

    def account(self, name):
        return BankAccount.objects.create(
            name=name, current_balance=1000, balance_tracking_enabled=True,
            balance_tracking_start_date=START)

    def assertBalances(self, a, b=1000):
        for account, expected in ((self.a, a), (self.b, b), (self.untracked, 1000)):
            account.refresh_from_db()
            self.assertEqual(account.current_balance, Decimal(str(expected)), account.name)


class BalancesFollowTransactionsTests(BalanceTestCase):
    """Income, expenses and adjustments share one account field, so they share these tests."""

    def cases(self):
        category = Category.objects.create(name="Food", monthly_limit=0)
        yield 1, Income, {}
        yield -1, Expense, {"vendor_name": "Shop", "category": category}
        yield 1, BalanceAdjustment, {"reason": "Bank reconciliation"}

    def each(self):
        for sign, model, extra in self.cases():
            with self.subTest(model=model.__name__):
                obj = model.objects.create(
                    date=TRACKED_DAY, amount=Decimal("100.10"), bank_account=self.a, **extra)
                self.assertBalances(Decimal("1000") + sign * Decimal("100.10"))
                yield sign, obj
                obj.delete()
                self.assertBalances(1000)

    def test_create_and_delete(self):
        for _ in self.each():
            pass

    def test_edit_amount(self):
        for sign, obj in self.each():
            obj.amount = Decimal("250.25")
            obj.save()
            self.assertBalances(Decimal("1000") + sign * Decimal("250.25"))

    def test_edit_with_form_strings(self):
        for sign, obj in self.each():
            obj.amount, obj.date = "250.25", "2026-05-01"
            obj.save()
            self.assertBalances(Decimal("1000") + sign * Decimal("250.25"))

    def test_edit_account(self):
        for sign, obj in self.each():
            obj.bank_account = self.b
            obj.save(update_fields=["bank_account"])
            self.assertBalances(1000, Decimal("1000") + sign * Decimal("100.10"))

    def test_move_to_untracked_account(self):
        for sign, obj in self.each():
            obj.bank_account = self.untracked
            obj.save()
            self.assertBalances(1000)

    def test_edit_date_across_tracking_start(self):
        for sign, obj in self.each():
            obj.date = BEFORE_START
            obj.save()
            self.assertBalances(1000)
            obj.date = TRACKED_DAY
            obj.save()
            self.assertBalances(Decimal("1000") + sign * Decimal("100.10"))

    def test_saving_without_changes_or_unrelated_edit(self):
        for sign, obj in self.each():
            obj.notes = "note"
            obj.save()
            obj.save()
            self.assertBalances(Decimal("1000") + sign * Decimal("100.10"))

    def test_unsaved_changes_are_ignored(self):
        for sign, obj in self.each():
            obj.amount = Decimal("999")
            obj.save(update_fields=["notes"])
            self.assertBalances(Decimal("1000") + sign * Decimal("100.10"))


class BalancesFollowTransfersTests(BalanceTestCase):
    def setUp(self):
        super().setUp()
        self.transfer = Transfer.objects.create(
            date=TRACKED_DAY, amount=100, from_account=self.a, to_account=self.b)

    def edit(self, **changes):
        for field, value in changes.items():
            setattr(self.transfer, field, value)
        self.transfer.save()

    def test_create_and_delete(self):
        self.assertBalances(900, 1100)
        self.transfer.delete()
        self.assertBalances(1000, 1000)

    def test_edit_amount(self):
        self.edit(amount=250)
        self.assertBalances(750, 1250)

    def test_swap_accounts(self):
        self.edit(from_account=self.b, to_account=self.a)
        self.assertBalances(1100, 900)

    def test_change_one_side(self):
        self.edit(to_account=self.untracked)
        self.assertBalances(900, 1000)
        self.edit(to_account=None)
        self.assertBalances(900, 1000)

    def test_same_account_both_sides(self):
        self.edit(to_account=self.a)
        self.assertBalances(1000, 1000)

    def test_split_is_not_counted_twice(self):
        self.edit(is_split_parent=True)
        for amount in (30, 70):
            Transfer.objects.create(date=TRACKED_DAY, amount=amount, from_account=self.a,
                                    to_account=self.b, parent_transfer=self.transfer)
        self.assertBalances(900, 1100)
        self.transfer.delete()
        self.assertBalances(1000, 1000)

    def test_edit_date_across_tracking_start(self):
        self.edit(date=BEFORE_START)
        self.assertBalances(1000, 1000)
        self.edit(date=TRACKED_DAY)
        self.assertBalances(900, 1100)


@override_settings(STORAGES=PLAIN_STORAGES)
class BalancePagesTests(BalanceTestCase):
    def setUp(self):
        super().setUp()
        self.client.force_login(get_user_model().objects.create_user("tester"))

    def edit_account(self, account, balance):
        self.client.post("/bank-accounts/", {
            "account_id": account.pk, "name": "Renamed", "account_type": "CHEQUING",
            "is_active": "on", "current_balance": balance})
        account.refresh_from_db()
        self.assertEqual(account.name, "Renamed")
        return account.current_balance

    def adjust(self, **data):
        return self.client.post(
            f"/accounts/{self.a.pk}/adjust-balance/",
            {"adjustment_date": "2026-04-10", "reason": "Bank reconciliation", **data})

    def test_pages_load(self):
        for url in ("/bank-accounts/", f"/accounts/{self.a.pk}/"):
            self.assertEqual(self.client.get(url).status_code, 200)

    def test_accounts_page_cannot_overwrite_tracked_balance(self):
        self.assertEqual(self.edit_account(self.a, "5"), 1000)

    def test_accounts_page_sets_untracked_balance(self):
        self.assertEqual(self.edit_account(self.untracked, "5"), 5)

    def test_actual_balance_creates_the_difference(self):
        self.adjust(actual_balance="1234.56")
        self.assertBalances(Decimal("1234.56"))
        self.assertEqual(BalanceAdjustment.objects.get().amount, Decimal("234.56"))

    def test_amount_still_works(self):
        self.adjust(amount="-25")
        self.assertBalances(975)

    def test_invalid_adjustments_do_nothing(self):
        for data in ({}, {"amount": "1", "actual_balance": "2"}, {"actual_balance": "NaN"},
                     {"actual_balance": "1000"},
                     {"actual_balance": "5", "adjustment_date": "2026-02-01"}):
            with self.subTest(data=data):
                self.adjust(**data)
                self.assertFalse(BalanceAdjustment.objects.exists())
        self.assertBalances(1000)


class RecalculateCommandTests(BalanceTestCase):
    def test_previews_unless_told_to_apply(self):
        BankAccount.objects.filter(pk=self.a.pk).update(current_balance=1500)
        call_command("recalculate_balances", stdout=io.StringIO())
        self.a.refresh_from_db()
        self.assertEqual(self.a.current_balance, 1500)


@override_settings(STORAGES=PLAIN_STORAGES)
class PropertyEquityTests(TestCase):
    """Loft: worth 500k, owing 300k on Feb 1 (after that day's payment), 1k principal on the 1st."""

    def setUp(self):
        principal = Category.objects.create(name="Principal", monthly_limit=0)
        self.loft = RentalProperty.objects.create(
            name="Loft", estimated_value=500000, last_valued_date=date.today())
        PropertyMortgage.objects.create(
            owned_property=self.loft, name="Loan", origination_date=date(2022, 4, 1),
            tracking_start_date=date(2026, 2, 1), tracking_start_principal=300000,
            principal_category=principal)
        for month in (1, 2, 3, 4):
            Expense.objects.create(
                date=date(2026, month, 1), amount=1000, vendor_name="Bank", category=principal)
        self.house = RentalProperty.objects.create(
            name="House", estimated_value=900000, last_valued_date=date.today())
        PropertyMortgage.objects.create(
            owned_property=self.house, name="Loan", origination_date=date(2026, 3, 15),
            original_principal=600000)

    def close(self, month):
        close = MonthEndClose.objects.create(
            month=date(2026, month, 1), total_income=0, total_expenses=0, net_savings=0)
        NetWorthSnapshot.objects.create(
            month_close=close, liquid_assets=50, investment_assets=0, credit_card_debt=10,
            property_value=1, property_mortgage=1, liabilities=1, total_net_worth=1)
        return close

    def backfill(self, *args):
        call_command("backfill_property_snapshots", *args, stdout=io.StringIO())

    def test_mortgage_balance_as_of(self):
        for day, expected in (
            (date(2025, 12, 31), 302000), (date(2026, 1, 31), 301000), (date(2026, 2, 1), 300000),
            (date(2026, 3, 31), 299000), (date(2026, 4, 1), 298000),
        ):
            with self.subTest(day=day):
                self.assertEqual(self.loft.mortgage_balance_as_of(day), expected)

    def test_property_not_owned_yet(self):
        self.assertIsNone(self.house.mortgage_balance_as_of(date(2026, 2, 28)))
        self.assertEqual(self.house.mortgage_balance_as_of(date(2026, 3, 31)), 600000)

    def test_property_without_mortgage_owes_nothing(self):
        cabin = RentalProperty.objects.create(name="Cabin")
        self.assertEqual(cabin.mortgage_balance_as_of(date(2026, 3, 31)), 0)

    def test_needs_valuation(self):
        for days, expected in ((365, False), (366, True)):
            self.loft.last_valued_date = date.today() - timedelta(days=days)
            self.assertEqual(self.loft.needs_valuation, expected)
        self.loft.last_valued_date = None
        self.assertTrue(self.loft.needs_valuation)

    def test_preview_saves_nothing(self):
        self.close(3)
        self.backfill()
        self.assertFalse(PropertyValueSnapshot.objects.exists())
        self.assertEqual(NetWorthSnapshot.objects.get().total_net_worth, 1)

    def test_backfill(self):
        feb, march = self.close(2), self.close(3)
        for _ in range(2):  # running it again changes nothing
            self.backfill("--apply")
            self.assertEqual(
                list(PropertyValueSnapshot.objects.order_by("month_close__month", "property__name")
                     .values_list("month_close", "property__name", "equity")),
                [(feb.pk, "Loft", 200000), (march.pk, "House", 300000), (march.pk, "Loft", 201000)])
            snapshot = NetWorthSnapshot.objects.get(month_close=march)
            self.assertEqual(snapshot.property_value, 1400000)
            self.assertEqual(snapshot.property_mortgage, 899000)
            self.assertEqual(snapshot.liabilities, 899010)
            self.assertEqual(snapshot.total_net_worth, 501040)

    def test_backfill_keeps_old_value_after_a_new_valuation(self):
        feb, march = self.close(2), self.close(3)
        PropertyValueSnapshot.objects.create(
            month_close=march, property=self.loft, market_value=500000,
            mortgage_balance=298000, equity=202000)
        RentalProperty.objects.filter(pk=self.loft.pk).update(estimated_value=800000)
        self.backfill("--apply")
        self.assertEqual(
            set(PropertyValueSnapshot.objects.filter(property=self.loft)
                .values_list("market_value", flat=True)), {500000})

    def test_pages_use_month_end_and_prompt_for_old_valuations(self):
        self.client.force_login(get_user_model().objects.create_user("tester"))
        self.close(3)
        self.backfill("--apply")
        RentalProperty.objects.filter(pk=self.loft.pk).update(last_valued_date=date(2020, 1, 1))

        response = self.client.get("/month-end-close/?step=4&month=2026-02")
        self.assertEqual([(r["name"], r["equity"]) for r in response.context["property_rows"]],
                         [("Loft", 200000)])
        self.assertContains(response, "before closing")

        response = self.client.get("/net-worth/")
        self.assertContains(response, "was last updated Jan 2020")
        loft = next(p for p in response.context["property_charts"] if p["name"] == "Loft")
        self.assertIn(201000.0, loft["equity_series"])
        self.assertEqual(response.context["total_property_equity"], 500000 - 298000 + 300000)


@override_settings(STORAGES=PLAIN_STORAGES)
class MonthLockTests(TestCase):
    """FF-04: a closed month's amounts, dates and accounts are frozen until it is reopened."""

    def setUp(self):
        self.account = BankAccount.objects.create(name="Chequing")
        self.food = Category.objects.create(name="Food", monthly_limit=0)
        self.expense = Expense.objects.create(
            date=date(2026, 3, 10), vendor_name="Gardens", category=self.food, amount=Decimal("40.00"),
            bank_account=self.account)
        self.april = Expense.objects.create(
            date=date(2026, 4, 2), vendor_name="Bakery", category=self.food, amount=Decimal("8.00"))
        self.close = MonthEndClose.objects.create(
            month=date(2026, 3, 1), total_income=0, total_expenses=40, net_savings=-40)
        self.user = get_user_model().objects.create_user("tester")
        self.client.force_login(self.user)

    def reload(self, obj):
        return type(obj).objects.get(pk=obj.pk)

    def test_amount_date_and_account_are_frozen(self):
        for field, value in [("amount", Decimal("41.00")), ("date", date(2026, 4, 1)),
                             ("bank_account", None), ("category", Category.objects.create(name="Lock test", monthly_limit=0))]:
            expense = self.reload(self.expense)
            setattr(expense, field, value)
            with self.assertRaises(MonthLockedError, msg=field):
                expense.save()
        self.assertEqual(self.reload(self.expense).amount, Decimal("40.00"))

    def test_notes_vendor_and_tax_tags_stay_editable(self):
        expense = self.reload(self.expense)
        expense.notes = "Business lunch"
        expense.vendor_name = "Farm Boy"
        expense.rental_business_use_pct = Decimal("50")
        expense.save()
        self.assertEqual(self.reload(self.expense).notes, "Business lunch")

    def test_cannot_move_into_add_to_or_delete_from_a_closed_month(self):
        self.april.date = date(2026, 3, 31)
        with self.assertRaises(MonthLockedError):
            self.april.save()
        with self.assertRaises(MonthLockedError), transaction.atomic():
            self.expense.delete()
        withholding = WithholdingCategory.objects.create(account=self.account, name="Tax")
        for model, fields in [
            (Expense, dict(vendor_name="X", category=self.food, amount=1)),
            (Income, dict(amount=1)),
            (Transfer, dict(amount=1, to_account=self.account)),
            (BalanceAdjustment, dict(bank_account=self.account, amount=1, reason="x")),
            (WithholdingTransaction, dict(category=withholding, amount=1)),
        ]:
            with self.assertRaises(MonthLockedError, msg=model.__name__):
                model.objects.create(date=date(2026, 3, 15), **fields)

    def test_reopened_month_can_be_changed(self):
        self.close.is_locked = False
        self.close.save()
        self.expense.amount = Decimal("41.00")
        self.expense.save()
        self.expense.delete()

    def popup_edit(self, **changes):
        data = {"expense_id": self.expense.pk, "date": "2026-03-10", "vendor_name": "Gardens",
                "category": "Food", "amount": "40.00", "bank_account": self.account.pk, **changes}
        return self.client.post("/activity/", data, HTTP_X_REQUESTED_WITH="XMLHttpRequest")

    def test_dashboard_popup_blocks_amount_but_saves_notes(self):
        response = self.popup_edit(amount="41.00")
        self.assertEqual(response.status_code, 400)
        self.assertTrue(response.json()["error"].startswith("March 2026 is closed"))
        self.assertEqual(self.reload(self.expense).amount, Decimal("40.00"))

        response = self.popup_edit(notes="Client dinner")
        self.assertTrue(response.json()["success"])
        self.assertEqual(self.reload(self.expense).notes, "Client dinner")

    def test_edit_page_redirects_back_with_a_message(self):
        page = f"/expenses/{self.expense.pk}/edit/"
        response = self.client.post(page, {
            "date": "2026-03-10", "vendor_name": "Gardens", "category": self.food.pk, "amount": "99.00",
            "location": "Ottawa", "bank_account": self.account.pk,
        }, HTTP_REFERER="http://testserver" + page, follow=True)
        self.assertEqual(response.redirect_chain[0][0], "http://testserver" + page)
        self.assertContains(response, "March 2026 is closed")
        self.assertEqual(self.reload(self.expense).amount, Decimal("40.00"))

    def test_receipts_can_be_added_to_a_closed_month(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        with override_settings(MEDIA_ROOT=tmp.name):
            from django.core.files.uploadedfile import SimpleUploadedFile
            self.client.post(f"/expenses/{self.expense.pk}/edit/", {
                "expense_id": self.expense.pk,
                "files": SimpleUploadedFile("receipt.pdf", b"%PDF"),
            })
        self.assertEqual(self.expense.attachments.count(), 1)

    def test_reopen_needs_a_reason_and_records_who_and_why(self):
        self.client.post("/month-end-close/reopen/", {"month": "2026-03", "reason": " "})
        self.assertTrue(self.reload(self.close).is_locked)

        response = self.client.post(
            "/month-end-close/reopen/", {"month": "2026-03", "reason": "Wrong account on Gardens"}, follow=True)
        close = self.reload(self.close)
        self.assertFalse(close.is_locked)
        self.assertEqual(close.reopened_by, "tester")
        self.assertEqual(close.reopen_reason, "Wrong account on Gardens")
        self.assertIsNotNone(close.reopened_at)
        self.assertContains(response, "Reopened")

    def test_wizard_offers_reopen_on_closed_months(self):
        response = self.client.get("/month-end-close/")
        self.assertContains(response, "Reopen March 2026")

    @mock.patch("home.views.create_comprehensive_backup",
                return_value=("backup.zip", {"zip_size": 0, "components": []}))
    def test_closing_a_reopened_month_again_replaces_its_totals(self, _backup):
        NetWorthSnapshot.objects.create(
            month_close=self.close, liquid_assets=500, investment_assets=0, credit_card_debt=0,
            property_value=0, property_mortgage=0, liabilities=0, total_net_worth=500)
        self.close.account_snapshots.create(bank_account=self.account, balance=500)
        BankAccount.objects.filter(pk=self.account.pk).update(current_balance=9999)  # months later
        self.client.post("/month-end-close/reopen/", {"month": "2026-03", "reason": "Fix amount"})
        expense = self.reload(self.expense)
        expense.amount = Decimal("45.00")
        expense.save()

        self.client.post("/month-end-close/?step=5&month=2026-03")

        close = MonthEndClose.objects.get(month=date(2026, 3, 1))
        self.assertTrue(close.is_locked)
        self.assertEqual(close.total_expenses, Decimal("45.00"))
        self.assertEqual(close.reopen_reason, "Fix amount")
        self.assertEqual(close.reopened_by, "tester")
        self.assertEqual(close.net_worth_snapshot.get().liquid_assets, 500)
        self.assertEqual(close.account_snapshots.get().balance, 500)


@override_settings(STORAGES=PLAIN_STORAGES)
class MonthLockDeleteTests(TransactionTestCase):
    """Deleting runs in Django's own transaction, so this needs real commits to behave as on the site."""

    def test_dashboard_delete_shows_the_reason(self):
        food = Category.objects.create(name="Food", monthly_limit=0)
        expense = Expense.objects.create(date=date(2026, 3, 10), category=food, amount=Decimal("40.00"))
        MonthEndClose.objects.create(month=date(2026, 3, 1), total_income=0, total_expenses=40, net_savings=-40)
        self.client.force_login(get_user_model().objects.create_user("tester"))

        response = self.client.post(
            "/activity/", {"expense_id": expense.pk, "delete_expense": "1"},
            HTTP_X_REQUESTED_WITH="XMLHttpRequest")

        self.assertEqual(response.status_code, 400)
        self.assertIn("March 2026 is closed", response.json()["error"])
        self.assertTrue(Expense.objects.filter(pk=expense.pk).exists())


@override_settings(STORAGES=PLAIN_STORAGES)
class ProtectDeletesTests(TestCase):
    """FF-05: deleting a category, account or bucket never takes transactions or history with it."""

    def setUp(self):
        self.account = BankAccount.objects.create(name="Chequing")
        self.food = Category.objects.create(name="Food", monthly_limit=0)
        self.salary = IncomeCategory.objects.create(name="Salary")
        self.bucket_account = BankAccount.objects.create(name="Savings", is_withholding_account=True)
        self.bucket = WithholdingCategory.objects.create(account=self.bucket_account, name="Insurance")
        self.expense = Expense.objects.create(
            date=date(2026, 12, 3), vendor_name="Gardens", category=self.food, amount=10,
            bank_account=self.account, withholding_category=self.bucket)
        Income.objects.create(date=date(2026, 12, 5), amount=100, income_category=self.salary,
                              bank_account=self.account)
        self.client.force_login(get_user_model().objects.create_user("tester"))

    def post_settings(self, action, obj):
        return self.client.post("/categories/", {"action": action, "id": obj.pk}, follow=True)

    def test_used_items_cannot_be_deleted_anywhere(self):
        for obj in (self.food, self.salary, self.bucket, self.account, self.bucket_account):
            with self.assertRaises(ProtectedError, msg=str(obj)), transaction.atomic():
                obj.delete()
        self.assertEqual(Expense.objects.count(), 1)
        self.assertEqual(Income.objects.count(), 1)

    def test_settings_page_explains_and_suggests_archive(self):
        response = self.post_settings("expense_delete", self.food)
        self.assertContains(response, "Food can&#x27;t be deleted because it is still used by 1 expense.")
        self.assertContains(response, "Archive it instead")
        self.assertTrue(Category.objects.filter(pk=self.food.pk).exists())

        response = self.post_settings("income_delete", self.salary)
        self.assertContains(response, "still used by 1 income entry")
        response = self.post_settings("withholding_delete", self.bucket)
        self.assertContains(response, "still used by 1 expense")

    def test_accounts_page_suggests_marking_inactive(self):
        response = self.client.post(
            "/bank-accounts/", {"delete_account": "1", "account_id": self.bucket_account.pk}, follow=True)
        self.assertContains(response, "still used by 1 bucket")
        self.assertContains(response, "Untick Active")
        self.assertTrue(BankAccount.objects.filter(pk=self.bucket_account.pk).exists())

    def test_unused_items_can_still_be_deleted(self):
        spare = Category.objects.create(name="Spare", monthly_limit=0)
        response = self.post_settings("expense_delete", spare)
        self.assertContains(response, "Deleted Spare.")
        self.assertFalse(Category.objects.filter(pk=spare.pk).exists())

    def test_archive_and_restore_income_categories_and_buckets(self):
        for prefix, obj in (("income", self.salary), ("withholding", self.bucket)):
            self.post_settings(f"{prefix}_archive", obj)
            self.assertTrue(type(obj).objects.get(pk=obj.pk).is_archived)
            response = self.client.get("/categories/")
            self.assertContains(response, "Show Archived (1)")
            self.post_settings(f"{prefix}_unarchive", obj)
            self.assertFalse(type(obj).objects.get(pk=obj.pk).is_archived)

    def test_activity_menus_hide_archived_unless_used_that_month(self):
        IncomeCategory.objects.filter(pk=self.salary.pk).update(is_archived=True)
        WithholdingCategory.objects.filter(pk=self.bucket.pk).update(is_archived=True)

        december = self.client.get("/activity/?month=2026-12").context
        self.assertIn(self.salary, december["income_categories"])
        self.assertIn(self.bucket, december["withholding_categories"])

        january = self.client.get("/activity/?month=2027-01").context
        self.assertNotIn(self.salary, january["income_categories"])
        self.assertNotIn(self.bucket, january["withholding_categories"])
