"""Import from screenshots (FF-38)."""
import io
from datetime import date
from decimal import Decimal
from unittest import mock

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from home.models import BankAccount, Category, Expense, Income, ImportBatch, Transfer, IncomeCategory
from home.tests.factories import PLAIN_STORAGES


def _png_bytes(size=(40, 20)):
    from PIL import Image
    buf = io.BytesIO()
    Image.new("RGB", size, "white").save(buf, format="PNG")
    return buf.getvalue()


def _api_row(day, desc, out="", inn="", balance="", pending=False):
    return {"date": day, "description": desc, "money_out": out, "money_in": inn,
            "balance": balance, "pending": pending}


# Rows copied from the example TD Visa screenshot: two pending, then posted newest first.
VISA_ROWS = [
    _api_row("2026-12-21", "FIDO MOBILE ******6105", out="184.19", pending=True),
    _api_row("2026-12-20", "AMZN Mktp CA", out="56.47", pending=True),
    _api_row("2026-12-18", "PAYMENT - THANK YOU", inn="293.12", balance="7085.28"),
    _api_row("2026-12-17", "WWW.TRAININGPEAKS.COM", out="33.50", balance="7378.40"),
    _api_row("2026-12-16", "Amazon.ca*5483P3ET1", out="14.69", balance="7344.90"),
    _api_row("2026-12-15", "W O STINSON AND SON EF", out="166.55", balance="7330.21"),
    _api_row("2026-12-15", "CARLETONVETERINARYSERV", out="293.12", balance="7163.66"),
    _api_row("2026-12-13", "ULTRAMAR # 42221", out="70.23", balance="6870.54"),
]

# From the example TD chequing screenshot (newest first; balance falls with a withdrawal).
CHEQUING_ROWS = [
    _api_row("2026-12-18", "JI140 TFR-TO C/C", out="293.12", balance="14986.66"),
    _api_row("2026-12-16", "WS Investments INV", inn="293.12", balance="15279.78"),
    _api_row("2026-12-15", "GLOBALIZATION P PAY", inn="7024.99", balance="14986.66"),
    _api_row("2026-12-14", "SEND E-TFR ***Cmy", out="185.00", balance="7961.67"),
    _api_row("2026-12-14", "NON-TD ATM W/D", out="223.00", balance="8146.67"),
    _api_row("2026-12-09", "Hydro One BPY", out="144.44", balance="8369.67"),
]


class ScreenshotRowCheckTests(TestCase):
    TODAY = date(2026, 12, 21)

    def clean(self, rows, **extra):
        from home.screenshot_import import clean_rows
        return clean_rows({"is_ledger": True, "transactions": rows, **extra}, today=self.TODAY)

    def test_visa_rows_read_with_pending_kept(self):
        rows, notes = self.clean(VISA_ROWS)
        self.assertEqual(len(rows), 8)
        self.assertEqual([r["pending"] for r in rows[:3]], [True, True, False])
        self.assertEqual(rows[2]["money_in"], Decimal("293.12"))
        self.assertIsNone(rows[2]["money_out"])
        self.assertEqual(notes, [])  # balances all add up
        self.assertFalse(any(r["check_amount"] for r in rows))

    def test_chequing_balances_add_up(self):
        rows, notes = self.clean(CHEQUING_ROWS)
        self.assertFalse(any(r["check_amount"] for r in rows))

    def test_misread_amount_is_flagged(self):
        bad = [dict(r) for r in VISA_ROWS]
        bad[4]["money_out"] = "41.69"  # really 14.69
        rows, notes = self.clean(bad)
        self.assertEqual([r["description"] for r in rows if r["check_amount"]], ["Amazon.ca*5483P3ET1"])
        self.assertTrue(any("check this amount" in n for n in notes))

    def test_future_and_unreadable_rows_left_out(self):
        rows, notes = self.clean([
            _api_row("2026-12-22", "Tomorrow", out="5.00"),
            _api_row("Dec 5", "Bad date", out="5.00"),
            _api_row("2026-12-05", "No amount"),
            _api_row("2026-12-05", "Fine", out="$1,234.50"),
        ])
        self.assertEqual([(r["description"], r["money_out"]) for r in rows], [("Fine", Decimal("1234.50"))])
        self.assertEqual(len(notes), 2)

    def test_signed_single_column(self):
        rows, _ = self.clean([_api_row("2026-12-05", "Refund", out="-20.00")])
        self.assertEqual((rows[0]["money_out"], rows[0]["money_in"]), (None, Decimal("20.00")))

    def test_not_a_ledger(self):
        from home.screenshot_import import ScreenshotReadError, clean_rows
        with self.assertRaises(ScreenshotReadError):
            clean_rows({"is_ledger": False, "transactions": []}, today=self.TODAY)

    def test_image_checks(self):
        from PIL import Image
        from home.screenshot_import import ScreenshotReadError, prepare_image
        with self.assertRaises(ScreenshotReadError):
            prepare_image(b"not an image")
        data, media_type = prepare_image(_png_bytes((3000, 1000)))
        self.assertEqual(media_type, "image/png")
        self.assertEqual(Image.open(io.BytesIO(data)).size, (2400, 800))


class AlreadyEnteredTests(TestCase):
    def setUp(self):
        self.visa = BankAccount.objects.create(name="Visa")
        self.chequing = BankAccount.objects.create(name="Chequing")
        self.ws = BankAccount.objects.create(name="WS")
        self.food = Category.objects.create(name="Food", monthly_limit=0)

    def row(self, day, desc, amount, direction="out"):
        return {"date": day, "vendor_name": desc, "amount": Decimal(amount), "direction": direction}

    def test_pending_entry_found_after_it_posts(self):
        from home.import_matching import mark_already_entered
        # Entered from the pending screenshot on Dec 20; posts on Dec 18 under another name.
        Expense.objects.create(date=date(2026, 12, 20), vendor_name="AMZN Mktp CA", amount=Decimal("56.47"),
                               category=self.food, bank_account=self.visa)
        rows = [self.row(date(2026, 12, 18), "Amazon.ca*1234", "56.47"),
                self.row(date(2026, 12, 18), "Amazon.ca*9999", "56.48")]
        self.assertEqual(mark_already_entered(rows, self.visa), 1)
        self.assertTrue(rows[0]["already_entered"])
        self.assertTrue(rows[0]["skip"])
        self.assertIn("Dec 20", rows[0]["already_entered_as"])
        self.assertNotIn("already_entered", rows[1])

    def test_other_accounts_and_far_dates_ignored(self):
        from home.import_matching import mark_already_entered
        Expense.objects.create(date=date(2026, 12, 10), vendor_name="COBS", amount=Decimal("19.00"),
                               category=self.food, bank_account=self.visa)
        Expense.objects.create(date=date(2026, 12, 19), vendor_name="COBS", amount=Decimal("19.00"),
                               category=self.food, bank_account=self.chequing)
        rows = [self.row(date(2026, 12, 19), "COBS Bread", "19.00")]
        self.assertEqual(mark_already_entered(rows, self.visa), 0)

    def test_identical_rows_counted(self):
        from home.import_matching import mark_already_entered
        Transfer.objects.create(date=date(2026, 12, 3), amount=Decimal("1000.00"),
                                from_account=self.chequing, to_account=self.ws)
        rows = [self.row(date(2026, 12, 3), "WS Investments INV", "1000.00") for _ in range(3)]
        self.assertEqual(mark_already_entered(rows, self.chequing), 1)

    def test_exact_date_wins(self):
        from home.import_matching import mark_already_entered
        Expense.objects.create(date=date(2026, 12, 2), vendor_name="TIM HORTONS", amount=Decimal("2.50"),
                               category=self.food, bank_account=self.visa)
        rows = [self.row(date(2026, 12, 1), "TIM HORTONS", "2.50"),
                self.row(date(2026, 12, 2), "TIM HORTONS", "2.50")]
        mark_already_entered(rows, self.visa)
        self.assertEqual([r.get("already_entered", False) for r in rows], [False, True])

    def test_direction_must_match(self):
        from home.import_matching import mark_already_entered
        salary = IncomeCategory.objects.create(name="Pay test")
        Income.objects.create(date=date(2026, 12, 15), amount=Decimal("293.12"), income_category=salary,
                              category="Pay test", bank_account=self.chequing)
        rows = [self.row(date(2026, 12, 15), "Something", "293.12", "out"),
                self.row(date(2026, 12, 15), "GLOBALIZATION P PAY", "293.12", "in")]
        mark_already_entered(rows, self.chequing)
        self.assertEqual([r.get("already_entered", False) for r in rows], [False, True])


class ScreenshotMergeTests(TestCase):
    def test_overlap_kept_once_but_repeats_kept(self):
        from home.import_matching import merge_overlapping
        coffee = {"date": date(2026, 12, 3), "description": "TIM HORTONS", "money_out": Decimal("2.50"),
                  "money_in": None, "balance": None, "pending": True}
        ws = [{"date": date(2026, 12, 3), "description": "WS Investments INV", "money_out": Decimal("1000.00"),
               "money_in": None, "balance": Decimal(b), "pending": False} for b in ("15012.87", "16012.87")]
        first = [dict(coffee), dict(coffee), ws[0]]
        second = [dict(coffee), dict(coffee), ws[0], ws[1]]
        rows, dropped = merge_overlapping([first, second])
        self.assertEqual(dropped, 3)
        self.assertEqual(len(rows), 4)  # two coffees, two different $1,000 transfers

    def test_transfer_words(self):
        from home.import_matching import looks_like_transfer
        for text in ("JI140 TFR-TO C/C", "PAYMENT - THANK YOU", "WS Investments INV"):
            self.assertTrue(looks_like_transfer(text), text)
        for text in ("SEND E-TFR ***Cmy", "E-TRANSFER ***8pg", "CARLETONVETERINARYSERV", "PAYMENT"):
            self.assertFalse(looks_like_transfer(text), text)


@override_settings(STORAGES=PLAIN_STORAGES, ANTHROPIC_API_KEY="test-key")
class ScreenshotImportPageTests(TestCase):
    def setUp(self):
        self.visa = BankAccount.objects.create(name="Visa", account_type="CREDIT_CARD")
        self.chequing = BankAccount.objects.create(name="Chequing")
        self.food = Category.objects.create(name="Food", monthly_limit=0)
        self.client.force_login(get_user_model().objects.create_user("tester"))
        self.url = reverse("import_transactions")

    def post_screenshots(self, shots):
        """shots: list of (account, api_rows or an error message). Each image gets its own
        width so the fake API can tell them apart (they're read at the same time)."""
        from PIL import Image
        from django.core.files.uploadedfile import SimpleUploadedFile
        from home.screenshot_import import ScreenshotReadError
        answers = {}
        files, accounts = [], []
        for i, (account, answer) in enumerate(shots):
            width = 40 + i
            answers[width] = answer
            files.append(SimpleUploadedFile(f"shot{i}.png", _png_bytes((width, 20)), content_type="image/png"))
            accounts.append(account.pk)

        def fake_api(image_bytes, media_type):
            answer = answers[Image.open(io.BytesIO(image_bytes)).size[0]]
            if isinstance(answer, str):
                raise ScreenshotReadError(answer)
            return {"is_ledger": True, "transactions": answer}

        with mock.patch("home.screenshot_import._call_api", side_effect=fake_api) as api, \
                mock.patch("home.screenshot_import.timezone.localdate", return_value=date(2026, 12, 21)):
            response = self.client.post(self.url, {"step": "screenshot", "screenshots": files, "accounts": accounts})
        return response, api

    def test_hidden_without_key(self):
        with self.settings(ANTHROPIC_API_KEY=""):
            page = self.client.get(self.url).content.decode()
            account_page = self.client.get(reverse("bank_account_detail", args=[self.visa.pk])).content.decode()
            activity = self.client.get(reverse("dashboard")).content.decode()
        self.assertNotIn("Import from Screenshots", page)
        self.assertNotIn("Import from screenshot", account_page)
        self.assertNotIn('data-entry-type="screenshot"', activity)
        self.assertIn("Import from a CSV File", page)

    def test_shown_with_key(self):
        page = self.client.get(self.url + f"?account={self.visa.pk}").content.decode()
        self.assertIn("Import from Screenshots", page)
        self.assertIn(f'const defaultAccount = "{self.visa.pk}";', page)
        account_page = self.client.get(reverse("bank_account_detail", args=[self.visa.pk])).content.decode()
        self.assertIn("Import from screenshot", account_page)
        activity = self.client.get(reverse("dashboard")).content.decode()
        self.assertIn('data-entry-type="screenshot"', activity)
        self.assertIn('id="screenshot-panel"', activity)

    def test_screenshot_to_review_table(self):
        Expense.objects.create(date=date(2026, 12, 17), vendor_name="WWW.TRAININGPEAKS.COM", amount=Decimal("33.50"),
                               category=self.food, bank_account=self.visa)
        response, api = self.post_screenshots([(self.visa, VISA_ROWS)])
        api.assert_called_once()
        page = response.content.decode()
        self.assertEqual(response.context["step"], "review")
        self.assertFalse(response.context["multi_account"])
        self.assertEqual(response.context["formset"].total_form_count(), 8)
        self.assertEqual(page.count('badge bg-warning text-dark">Pending'), 2)
        self.assertEqual(page.count(">Already entered<"), 1)
        self.assertIn("Import anyway", page)
        self.assertIn("Screenshot Dec 13 to Dec 21", page)

    def test_api_problem_shown(self):
        response, _ = self.post_screenshots([(self.visa, "The AI service is busy, try again in a minute.")])
        self.assertEqual(response.context["step"], "upload")
        self.assertContains(response, "The AI service is busy")

    def test_account_needed_for_each_screenshot(self):
        from django.core.files.uploadedfile import SimpleUploadedFile
        response = self.client.post(self.url, {
            "step": "screenshot", "accounts": [self.visa.pk, ""],
            "screenshots": [SimpleUploadedFile(f"s{i}.png", _png_bytes(), content_type="image/png") for i in range(2)],
        })
        self.assertEqual(response.context["step"], "upload")
        self.assertContains(response, "Pick the account for each screenshot.")

    def test_one_bad_screenshot_doesnt_lose_the_others(self):
        response, _ = self.post_screenshots([(self.visa, "Couldn't read that image."), (self.chequing, CHEQUING_ROWS)])
        self.assertEqual(response.context["step"], "review")
        self.assertContains(response, "Screenshot 1 (Visa): Couldn&#x27;t read that image.")
        self.assertEqual({r["bank_account"] for r in response.context["formset"].initial}, {self.chequing.pk})

    def test_overlapping_screenshots_of_one_account(self):
        first, second = VISA_ROWS[:6], VISA_ROWS[4:]  # rows 4 and 5 are in both
        response, _ = self.post_screenshots([(self.visa, first), (self.visa, second)])
        self.assertEqual(response.context["formset"].total_form_count(), 8)
        self.assertContains(response, "2 row(s) appeared in more than one screenshot")
        self.assertFalse(response.context["multi_account"])

    def test_two_accounts_with_a_card_payment_between_them(self):
        response, _ = self.post_screenshots([(self.visa, VISA_ROWS), (self.chequing, CHEQUING_ROWS)])
        self.assertTrue(response.context["multi_account"])
        rows = response.context["formset"].initial
        by_desc = {r["vendor_name"]: r for r in rows}
        # The chequing "TFR-TO C/C" row becomes the transfer to the card...
        payment = by_desc["JI140 TFR-TO C/C"]
        self.assertEqual((payment["entry_type"], payment["from_account"], payment["to_account"]),
                         ("transfer", self.chequing.pk, self.visa.pk))
        # ...and the card's "PAYMENT - THANK YOU" row is skipped as its other side.
        self.assertTrue(by_desc["PAYMENT - THANK YOU"]["skip"])
        self.assertEqual(by_desc["PAYMENT - THANK YOU"]["paired_with"], "Chequing")
        # Same amount a day apart, but a vet bill isn't a transfer.
        self.assertNotIn("paired_to", by_desc["CARLETONVETERINARYSERV"])
        self.assertNotIn("paired_with", by_desc["WS Investments INV"])
        self.assertContains(response, "1 transfer(s) between your accounts were matched up")
        self.assertContains(response, "Accounts in this import:")

        # Import everything: rows land on their own accounts, one batch per account.
        self.client.post(self.url, self.review_post_data(response))
        self.assertEqual(Transfer.objects.filter(from_account=self.chequing, to_account=self.visa,
                                                 amount=Decimal("293.12")).count(), 1)
        self.assertEqual(Expense.objects.filter(bank_account=self.visa).count(), 7)
        self.assertEqual(Expense.objects.filter(bank_account=self.chequing).count(), 3)
        self.assertFalse(Income.objects.filter(bank_account=self.visa).exists())
        self.assertEqual(set(ImportBatch.objects.values_list("bank_account", flat=True)), {self.visa.pk, self.chequing.pk})
        self.assertEqual(ImportBatch.objects.get(bank_account=self.visa).total_transactions, 7)

    def review_post_data(self, response):
        """The review form as the browser would send it, with a category filled in where missing."""
        salary = IncomeCategory.objects.create(name="Pay test")
        formset = response.context["formset"]
        data = {"step": "review", "bank_account_id": response.context["selected_bank_account"].pk,
                "multi_account": "1" if response.context["multi_account"] else "",
                "form-TOTAL_FORMS": formset.total_form_count(), "form-INITIAL_FORMS": 0,
                "form-MIN_NUM_FORMS": 0, "form-MAX_NUM_FORMS": 1000}
        for i, form in enumerate(formset):
            initial = dict(form.initial)
            if initial["entry_type"] == "expense" and not initial.get("expense_category"):
                initial["expense_category"] = self.food
            if initial["entry_type"] == "income" and not initial.get("income_source"):
                initial["income_source"] = salary
            for name in form.fields:
                value = initial.get(name)
                if value is None or value is False:
                    value = ""
                elif value is True:
                    value = "True"
                elif hasattr(value, "pk"):
                    value = value.pk
                data[f"form-{i}-{name}"] = value
        return data

    def test_csv_import_still_works(self):
        from django.core.files.uploadedfile import SimpleUploadedFile
        csv_text = ("2026-12-01,COBS BREAD,19.00,\n"
                    "2026-12-02,JI140 TFR-TO C/C,293.12,\n"
                    "not a date,junk,1,\n"
                    "12/03/2026,REFUND,,5.00\n")
        response = self.client.post(self.url, {
            "step": "upload", "bank_account": self.visa.pk,
            "csv_file": SimpleUploadedFile("td.csv", csv_text.encode(), content_type="text/csv"),
        })
        self.assertEqual(response.context["step"], "review")
        rows = response.context["formset"].initial
        self.assertEqual([(r["vendor_name"], r["amount"]) for r in rows],
                         [("COBS BREAD", Decimal("19.00")), ("REFUND", Decimal("5.00"))])
