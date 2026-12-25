"""Reading a TD bank CSV into the import review table, with the automatic category rules."""
from decimal import Decimal

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings

from home.category_rules import Rules
from home.models import CategoryRule
from home.tests.factories import PLAIN_STORAGES, log_in, make_account, make_category

# TD's layout: no header row; date (MM/DD/YYYY), description, withdrawal, deposit, balance.
TD_CSV = """\
12/03/2026,TIM HORTONS #1234,2.50,,1000.00
12/04/2026,GLOBALIZATION P PAY,,"7,024.99",8024.99

12/01/2026,SEND E-TRANSFER RENT,,2500.00,10524.99
12/05/2026,JI140 TFR-TO C/C,293.12,,10231.87
12/06/2026,HYDRO ONE BPY,144.44,,10087.43
12/07/2026,HYDRO ONE BPY,412.10,,9675.33
12/08/2026,SEND E-TFR ***abc,180.80,,9494.53
2026-12-09,SOMETHING NEW,15.00,,9479.53
not a date,ignored row,1.00,,
"""


@override_settings(STORAGES=PLAIN_STORAGES)
class TDCsvTests(TestCase):
    def setUp(self):
        log_in(self.client)
        self.account = make_account("TD Chequing")

    def upload(self, text=TD_CSV):
        csv_file = SimpleUploadedFile("accountactivity.csv", text.encode("utf-8"), content_type="text/csv")
        response = self.client.post("/import-transactions/", {"step": "upload", "csv_file": csv_file,
                                                 "bank_account": self.account.pk})
        self.assertEqual(response.context["step"], "review")
        return response.context["formset"].initial

    def by_vendor(self, rows):
        return {(r["vendor_name"], r["amount"]): r for r in rows}

    def test_rows_dates_and_amounts(self):
        rows = self.upload()
        self.assertEqual(len(rows), 7)  # card payment and the junk row left out
        first = rows[0]
        self.assertEqual(str(first["date"]), "2026-12-03")
        self.assertEqual(first["amount"], Decimal("2.50"))
        self.assertEqual(first["entry_type"], "expense")
        self.assertEqual(rows[-1]["vendor_name"], "SOMETHING NEW")  # YYYY-MM-DD dates work too
        self.assertEqual(rows[1]["amount"], Decimal("7024.99"))   # thousands separator

    def test_card_payments_are_left_out(self):
        self.assertNotIn("JI140 TFR-TO C/C", [r["vendor_name"] for r in self.upload()])

    def test_category_rules(self):
        rows = self.by_vendor(self.upload())
        self.assertEqual(rows["TIM HORTONS #1234", Decimal("2.50")]["expense_category"].name, "Restaurants")
        self.assertEqual(rows["SEND E-TFR ***abc", Decimal("180.80")]["expense_category"].name,
                         "Arnprior Snow Removal")
        self.assertIsNone(rows["SOMETHING NEW", Decimal("15.00")]["expense_category"])

    def test_two_hydro_bills_split_between_the_houses(self):
        rows = self.by_vendor(self.upload())
        self.assertEqual(rows["HYDRO ONE BPY", Decimal("144.44")]["expense_category"].name, "Arnprior Hydro")
        self.assertEqual(rows["HYDRO ONE BPY", Decimal("412.10")]["expense_category"].name, "Foxview Hydro")

    def test_income_rules(self):
        rows = self.by_vendor(self.upload())
        pay = rows["GLOBALIZATION P PAY", Decimal("7024.99")]
        self.assertEqual((pay["entry_type"], pay["income_source"].name), ("income", "Employment Income"))
        rent = rows["SEND E-TRANSFER RENT", Decimal("2500.00")]
        self.assertEqual(rent["income_source"].name, "Arnprior Rental Income (MAIN)")

    def test_file_with_no_transactions(self):
        csv_file = SimpleUploadedFile("empty.csv", b"Date,Description\n", content_type="text/csv")
        response = self.client.post("/import-transactions/", {"step": "upload", "csv_file": csv_file,
                                                 "bank_account": self.account.pk})
        self.assertEqual(response.context["step"], "upload")
        self.assertContains(response, "No valid transactions")


class CarletonRuleTests(TestCase):
    """FF-40: only Carleton Golf & Yacht Club is Golf; any vet is Jazz Dog; other Carletons get no category."""

    def setUp(self):
        golf = make_category("Golf")
        make_category("Jazz Dog")  # vets are matched in code
        # The Carleton rules as migration 0050 seeds them (a test database has no Golf category then)
        for order, (text, category) in enumerate([("CARLETON GOLF", golf), ("CARLETONGOLF", golf),
                                                  ("CARLETONVET", make_category("Jazz Dog"))], start=100):
            CategoryRule.objects.create(text=text, category=category, order=order)

    def category(self, description):
        found = Rules().expense(description, Decimal("50.00"))
        return found.name if found else None

    def test_carletons(self):
        for description, expected in (
            ("CARLETON GOLF & YACHT CLU", "Golf"),
            ("Carleton Golf and Yacht Club", "Golf"),
            ("CARLETONGOLF", "Golf"),
            ("CARLETONVETERINARYSERV", "Jazz Dog"),
            ("CARLETON VET SERVICES", "Jazz Dog"),
            ("CARLETONVET", "Jazz Dog"),
            ("ALTA VISTA ANIMAL HOSPITAL VET", "Jazz Dog"),
            ("Bank St Vets", "Jazz Dog"),
            ("VCA VETERINARY HOSP", "Jazz Dog"),
            ("SQ *MOBILEVETERINARIAN", "Jazz Dog"),
            ("UPS CARLETON", None),
            ("CARLETON", None),
            ("CORVETTE PARTS", None),
            ("VETERANS MEMORIAL", None),
            ("CHEVETTE", None),
        ):
            with self.subTest(description=description):
                self.assertEqual(self.category(description), expected)


@override_settings(STORAGES=PLAIN_STORAGES)
class EncodingTests(TestCase):
    """The file's text is read before the rows (FF-19)."""

    def setUp(self):
        log_in(self.client)
        self.account = make_account("TD Chequing")

    def rows(self, data):
        csv_file = SimpleUploadedFile("accountactivity.csv", data, content_type="text/csv")
        response = self.client.post("/import-transactions/", {"step": "upload", "csv_file": csv_file,
                                                             "bank_account": self.account.pk})
        return response.context["formset"].initial

    def test_a_byte_order_mark_keeps_the_first_row(self):
        rows = self.rows("12/03/2026,FIRST ROW,2.50,,100.00\n12/04/2026,SECOND,1.00,,99.00\n".encode("utf-8-sig"))
        self.assertEqual([r["vendor_name"] for r in rows], ["FIRST ROW", "SECOND"])

    def test_windows_accents(self):
        text = "12/03/2026,CAF\u00c9 D\u00c9PANNEUR,4.00,,100.00\n12/04/2026,SECOND,1.00,,99.00\n"
        rows = self.rows(text.encode("cp1252"))
        self.assertEqual(rows[0]["vendor_name"], "CAF\u00c9 D\u00c9PANNEUR")
        self.assertEqual(len(rows), 2)


@override_settings(STORAGES=PLAIN_STORAGES)
class SeveralFilesTests(TestCase):
    """Several CSV files of one account are read as one import (FF-19)."""

    def setUp(self):
        log_in(self.client)
        self.account = make_account("TD Chequing")

    def upload(self, *texts):
        files = [SimpleUploadedFile(f"part{n}.csv", t.encode("utf-8"), content_type="text/csv")
                 for n, t in enumerate(texts, start=1)]
        return self.client.post("/import-transactions/", {"step": "upload", "csv_file": files,
                                                         "bank_account": self.account.pk})

    def test_a_row_in_both_files_is_shown_once(self):
        november = "11/29/2026,SHOP A,10.00,,500.00\n12/01/2026,SHOP B,20.00,,480.00\n"
        december = "12/01/2026,SHOP B,20.00,,480.00\n12/02/2026,SHOP C,30.00,,450.00\n"
        response = self.upload(november, december)
        rows = response.context["formset"].initial
        self.assertEqual([r["vendor_name"] for r in rows], ["SHOP A", "SHOP B", "SHOP C"])
        self.assertContains(response, "1 row(s) were in more than one file")
        self.assertEqual(response.context["uploaded_filename"], "part1.csv, part2.csv")

    def test_a_repeat_inside_one_file_is_kept(self):
        # Same shop, same amount, same day, but a different running balance: two real purchases.
        text = "12/01/2026,TIM HORTONS,2.50,,100.00\n12/01/2026,TIM HORTONS,2.50,,97.50\n"
        rows = self.upload(text, "12/05/2026,OTHER,1.00,,96.50\n").context["formset"].initial
        self.assertEqual([r["vendor_name"] for r in rows], ["TIM HORTONS", "TIM HORTONS", "OTHER"])

    def test_no_file_chosen(self):
        response = self.client.post("/import-transactions/", {"step": "upload", "bank_account": self.account.pk})
        self.assertEqual(response.context["step"], "upload")

