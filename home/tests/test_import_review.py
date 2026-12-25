"""The import review page in three cards: Needs you, Sorted for you, Already entered (FF-48)."""
from datetime import date
from decimal import Decimal

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse

from home.views import TransactionImportFormSet
from home.import_review import review_rows
from home.models import Expense
from home.tests.factories import PLAIN_STORAGES, log_in, make_account, make_category

# TIM HORTONS has a category rule, CORNER GROCER doesn't, and the Dec 7 $111.76 is already in the books.
CSV = """\
12/07/2026,GORE MUTUAL INS,111.76,,5000.00
12/20/2026,CORNER GROCER 123,84.12,,4915.88
12/21/2026,TIM HORTONS #1234,4.50,,4911.38
"""


def groups(rows):
    return {r["form"]["vendor_name"].value(): r["group"] for r in rows}


@override_settings(STORAGES=PLAIN_STORAGES)
class ReviewPageTests(TestCase):
    def setUp(self):
        log_in(self.client)
        self.account = make_account("TD Chequing")
        self.food = make_category("Groceries")
        Expense.objects.create(date=date(2026, 12, 7), vendor_name="Gore Mutual INS", amount=Decimal("111.76"),
                               category=make_category("Insurance"), bank_account=self.account)

    def upload(self, text=CSV):
        csv_file = SimpleUploadedFile("dec.csv", text.encode("utf-8"), content_type="text/csv")
        return self.client.post(reverse("import_transactions"), {"step": "upload", "csv_file": csv_file,
                                                                 "bank_account": self.account.pk})

    def test_three_cards(self):
        response = self.upload()
        self.assertEqual(groups(response.context["review_rows"]), {
            "GORE MUTUAL INS": "skipped", "CORNER GROCER 123": "needs", "TIM HORTONS #1234": "sorted"})
        self.assertContains(response, "Import: TD Chequing")
        self.assertContains(response, "3 rows read, 2 are new")
        self.assertContains(response, "Needs you (<span data-imp-count>1</span>)", html=False)
        self.assertContains(response, "Sorted for you (<span data-imp-count>1</span>)", html=False)
        self.assertContains(response, "<span data-imp-count>1</span> already entered or skipped", html=False)
        self.assertContains(response, "Import 2 transactions", count=2)  # top and bottom
        self.assertContains(response, "data-imp-anyway>Import anyway", count=1)  # only on the folded row
        self.assertContains(response, "Restaurants")                       # the sorted row's pick

    def test_guesses_come_from_the_vendors_past_expenses(self):
        snacks, eating_out = make_category("Snacks"), make_category("Restaurants")
        for n, category in enumerate([snacks, self.food, self.food, self.food, eating_out]):
            Expense.objects.create(date=date(2026, 11, 1 + n), vendor_name="Corner Grocer #77", amount=Decimal("5"),
                                   category=category, bank_account=self.account)
        rows = {r["form"]["vendor_name"].value(): r for r in self.upload().context["review_rows"]}
        grocer = rows["CORNER GROCER 123"]
        # the two it used most, most recent first on a tie; "Snacks" (once, earlier) is left out
        self.assertEqual([name for _, name in grocer["guesses"]], ["Groceries", "Restaurants"])
        self.assertEqual(rows["TIM HORTONS #1234"]["guesses"], [])  # sorted rows show only their pick

    def test_pending_or_check_this_amount_needs_you_even_with_a_category(self):
        base = {"entry_type": "expense", "date": date(2026, 12, 3), "amount": Decimal("5"),
                "expense_category": self.food}
        rows = review_rows(TransactionImportFormSet(initial=[
            {**base, "vendor_name": "PENDING ONE", "pending": True},
            {**base, "vendor_name": "ODD BALANCE", "check_amount": True},
            {**base, "vendor_name": "FINE"},
        ]))
        self.assertEqual(groups(rows), {"PENDING ONE": "needs", "ODD BALANCE": "needs", "FINE": "sorted"})

    def test_transfer_shows_where_it_goes(self):
        ws = make_account("WS Cash")
        rows = review_rows(TransactionImportFormSet(initial=[{
            "entry_type": "transfer", "date": date(2026, 12, 3), "vendor_name": "TFR-TO WS", "amount": Decimal("50"),
            "from_account": self.account.pk, "to_account": ws.pk}]))
        self.assertEqual((rows[0]["group"], rows[0]["chosen"]), ("sorted", "Transfer to WS Cash"))


@override_settings(STORAGES=PLAIN_STORAGES)
class ReviewSaveTests(TestCase):
    def setUp(self):
        log_in(self.client)
        self.account = make_account("TD Chequing")
        self.food = make_category("Groceries")
        self.golf = make_category("Golf")

    def post_rows(self, rows):
        data = {"step": "review", "bank_account_id": self.account.pk, "uploaded_filename": "dec.csv",
                "form-TOTAL_FORMS": len(rows), "form-INITIAL_FORMS": 0,
                "form-MIN_NUM_FORMS": 0, "form-MAX_NUM_FORMS": 1000}
        for i, row in enumerate(rows):
            for key, value in row.items():
                data[f"form-{i}-{key}"] = value
        return self.client.post(reverse("import_transactions"), data, follow=True)

    def row(self, vendor, amount, category=None, **extra):
        out = {"entry_type": "expense", "date": "2026-12-03", "vendor_name": vendor, "amount": amount,
               "location": "Ottawa", **extra}
        if category:
            out["expense_category"] = category.pk
        return out

    def test_a_row_without_a_category_stops_the_import_and_says_which(self):
        response = self.post_rows([self.row("COBS", "19.00"), self.row("METRO", "40.00", self.food)])
        self.assertEqual(Expense.objects.count(), 0)
        self.assertContains(response, "Nothing was imported: 1 row(s) still need a category (COBS). "
                                      "They&#x27;re under Needs you.")
        rows = {r["form"]["vendor_name"].value(): r for r in response.context["review_rows"]}
        self.assertEqual((rows["COBS"]["group"], rows["COBS"]["open"]), ("needs", True))  # opened to fix
        self.assertEqual(rows["METRO"]["group"], "sorted")
        self.assertContains(response, "Please select an expense category.")

    def test_a_split_saves_both_parts(self):
        parts = [self.row("ANIMAL CLINIC", "100.00", self.food, split_group_id="grp-1"),
                 self.row("ANIMAL CLINIC", "46.90", self.golf, split_group_id="grp-1", is_split_child="on")]
        self.post_rows(parts)
        self.assertEqual(sorted((e.amount, e.category.name) for e in Expense.objects.all()),
                         [(Decimal("46.90"), "Golf"), (Decimal("100.00"), "Groceries")])

    def test_import_anyway_from_the_folded_card(self):
        Expense.objects.create(date=date(2026, 12, 3), vendor_name="COSTCO", amount=Decimal("50.00"),
                               category=self.food, bank_account=self.account)
        # The review folded it as already entered; "Import anyway" clears skip and keeps the mark.
        self.post_rows([self.row("COSTCO", "50.00", self.food, already_entered="True", skip="")])
        self.assertEqual(Expense.objects.filter(vendor_name="COSTCO").count(), 2)

    def test_a_skipped_row_comes_back_folded_after_a_form_error(self):
        response = self.post_rows([self.row("COSTCO", "50.00", self.food, skip="True"), self.row("COBS", "19.00")])
        self.assertEqual(groups(response.context["review_rows"]), {"COSTCO": "skipped", "COBS": "needs"})
        self.assertContains(response, "Import 1 transaction<", html=False)
