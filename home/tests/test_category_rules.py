"""The import's category rules live in a table, and changing a category on the import page teaches one (FF-16)."""
from datetime import date
from decimal import Decimal

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse

from home.category_rules import Rules, learn
from home.models import Category, CategoryRule, Expense
from home.tests.factories import PLAIN_STORAGES, log_in, make_account, make_category

MAIN, LOFT = "Arnprior Rental Income (MAIN)", "Arnprior Rental Income (LOFT)"


class SeededRulesTests(TestCase):
    """Migration 0050 moved the rules that were written in views.py into the table, in the same order."""

    def income(self, description, amount, day):
        found = Rules().income(description, Decimal(amount), day)
        return found.name if found else None

    def test_keyword_rules(self):
        self.assertEqual(Rules().expense("TIM HORTONS #8506", Decimal("2.50")).name, "Restaurants")
        self.assertEqual(Rules().expense("COSTCO WHOLESALE W1234", Decimal("90")).name, "Groceries")
        self.assertIsNone(Rules().expense("CORNER GROCER", Decimal("5")))

    def test_rent_bands(self):
        early, late = date(2026, 12, 3), date(2026, 12, 20)
        self.assertEqual(self.income("SEND E-TRANSFER RENT", "2500.00", early), MAIN)
        self.assertEqual(self.income("E-TRANSFER ***x1", "1600.00", early), LOFT)
        self.assertEqual(self.income("E-TRANSFER ***x1", "2450.00", late), MAIN)   # the looser band, any day
        self.assertEqual(self.income("E-TRANSFER ***x1", "1600.00", late), LOFT)   # under $2,000
        self.assertIsNone(self.income("E-TRANSFER ***x1", "3000.00", early))
        self.assertEqual(self.income("GLOBALIZATION P PAY", "7024.99", late), "Employment Income")

    def test_a_rule_can_be_changed_in_the_table(self):
        rule = CategoryRule.objects.get(text="TIM HORTONS")
        rule.category = make_category("Coffee")
        rule.save()
        self.assertEqual(Rules().expense("TIM HORTONS #8506", Decimal("2.50")).name, "Coffee")


class LearnTests(TestCase):
    def setUp(self):
        self.groceries = make_category("Groceries")
        self.coffee = make_category("Coffee")

    def test_a_learned_rule_beats_the_keyword_rules(self):
        learn([("TIM HORTONS #1234", self.coffee)])
        self.assertEqual(Rules().expense("Tim Hortons #8506", Decimal("2.50")), self.coffee)
        learn([("TIM HORTONS #77", self.groceries)])  # picked again: the rule changes, still one rule
        self.assertEqual(CategoryRule.objects.filter(match="vendor", text="TIM HORTONS").count(), 1)
        self.assertEqual(Rules().expense("TIM HORTONS", Decimal("2.50")), self.groceries)

    def test_nothing_learned_from_e_transfers_transfers_or_hydro(self):
        saved = learn([("SEND E-TFR ***abc", self.coffee), ("INTERAC E-TRANSFER", self.coffee),
                       ("WS INVESTMENTS INV", self.coffee), ("HYDRO ONE BPY", self.coffee)])
        self.assertEqual(saved, [])
        self.assertFalse(CategoryRule.objects.filter(match="vendor").exists())

    def test_two_different_picks_for_one_vendor_teach_nothing(self):
        self.assertEqual(learn([("METRO #1", self.groceries), ("METRO #2", self.coffee)]), [])
        self.assertEqual(learn([("METRO #1", self.groceries), ("METRO #2", self.groceries)]),
                         [("METRO #1", self.groceries)])


@override_settings(STORAGES=PLAIN_STORAGES)
class ImportPageLearnsTests(TestCase):
    def setUp(self):
        log_in(self.client)
        self.account = make_account("TD Chequing")
        self.groceries = make_category("Groceries")
        self.coffee = make_category("Coffee")

    def upload(self, text):
        csv_file = SimpleUploadedFile("dec.csv", text.encode("utf-8"), content_type="text/csv")
        response = self.client.post(reverse("import_transactions"), {"step": "upload", "csv_file": csv_file,
                                                                     "bank_account": self.account.pk})
        return {r["form"]["vendor_name"].value(): r for r in response.context["review_rows"]}

    def save(self, rows):
        """Post the review back as the page would, with each row's category as given."""
        data = {"step": "review", "bank_account_id": self.account.pk, "uploaded_filename": "dec.csv",
                "form-TOTAL_FORMS": len(rows), "form-INITIAL_FORMS": 0,
                "form-MIN_NUM_FORMS": 0, "form-MAX_NUM_FORMS": 1000}
        for i, (row, category, extra) in enumerate(rows):
            form = row["form"]
            fields = {"entry_type": "expense", "date": str(form["date"].value()),
                      "vendor_name": form["vendor_name"].value(), "amount": str(form["amount"].value()),
                      "location": "Ottawa", "expense_category": category.pk,
                      "suggested_category": form["suggested_category"].value() or "", **extra}
            for key, value in fields.items():
                data[f"form-{i}-{key}"] = value
        return self.client.post(reverse("import_transactions"), data, follow=True)

    def test_a_category_picked_for_a_new_vendor_is_used_next_time(self):
        rows = self.upload("12/20/2026,CORNER GROCER 123,84.12,,500.00\n")
        self.assertEqual(rows["CORNER GROCER 123"]["group"], "needs")
        response = self.save([(rows["CORNER GROCER 123"], self.groceries, {})])
        self.assertContains(response, "Learned for next time: CORNER GROCER 123 \u2192 Groceries")
        rows = self.upload("12/27/2026,CORNER GROCER 456,20.00,,480.00\n")
        self.assertEqual(rows["CORNER GROCER 456"]["group"], "sorted")
        self.assertEqual(rows["CORNER GROCER 456"]["chosen"], "Groceries")

    def test_changing_what_the_rules_picked_teaches_the_new_pick(self):
        rows = self.upload("12/21/2026,TIM HORTONS #1234,4.50,,500.00\n")
        self.assertEqual(rows["TIM HORTONS #1234"]["chosen"], "Restaurants")
        self.save([(rows["TIM HORTONS #1234"], self.coffee, {})])
        rows = self.upload("12/28/2026,TIM HORTONS #99,3.10,,495.50\n")
        self.assertEqual(rows["TIM HORTONS #99"]["chosen"], "Coffee")

    def test_keeping_the_pick_or_splitting_teaches_nothing(self):
        rows = self.upload("12/21/2026,TIM HORTONS #1234,4.50,,500.00\n12/22/2026,COBS BREAD,9.00,,491.00\n")
        restaurants = Category.objects.get(name="Restaurants")
        response = self.save([(rows["TIM HORTONS #1234"], restaurants, {}),
                              (rows["COBS BREAD"], self.groceries, {"split_group_id": "grp-1"})])
        self.assertNotContains(response, "Learned for next time")
        self.assertFalse(CategoryRule.objects.filter(match="vendor").exists())
        self.assertEqual(Expense.objects.count(), 2)
