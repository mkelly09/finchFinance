"""One transaction list with search and filters (FF-50): home/transaction_list.py, parts/transaction_list.html."""
from datetime import date
from decimal import Decimal

from django.http import QueryDict
from django.test import TestCase, override_settings

from home import transaction_list
from home.models import ExpenseAttachment, ImportBatch
from home.tests.factories import (
    PLAIN_STORAGES, log_in, make_account, make_bucket, make_category, make_expense, make_income, make_income_category,
    make_property, make_transfer, make_unit,
)

DEC = date(2026, 12, 1)


def build(query="", month=DEC):
    return transaction_list.build(QueryDict(query), month)


def names(tx):
    return sorted(r.name for r in tx.rows)


class FilterTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.visa, cls.chequing = make_account("Visa"), make_account("Chequing")
        cls.food, cls.gas = make_category("Groceries"), make_category("Gas")
        cls.pay, cls.refund = make_income_category("Pay"), make_income_category("Business Reimbursement")
        cls.prop = make_property("Cottage")
        cls.main, cls.loft = make_unit(cls.prop, "MAIN"), make_unit(cls.prop, "LOFT")
        cls.dog = make_bucket(name="Dog")
        cls.batch = ImportBatch.objects.create(bank_account=cls.visa, earliest_date=DEC, latest_date=DEC)

        cls.grocer = make_expense(37.48, cls.food, day=date(2026, 12, 16), vendor_name="Corner Grocer",
                                  bank_account=cls.visa, import_batch=cls.batch)
        cls.vet = make_expense(293.12, cls.food, day=date(2026, 12, 15), vendor_name="Animal Clinic",
                               bank_account=cls.visa, withholding_category=cls.dog, notes="Yearly checkup")
        cls.fuel = make_expense(62.10, cls.gas, day=date(2026, 12, 11), vendor_name="Gas Station",
                                bank_account=cls.chequing, rental_unit=cls.loft)
        cls.old = make_expense(88.15, cls.food, day=date(2026, 11, 27), vendor_name="Hardware Store",
                               bank_account=cls.visa)
        cls.lastyear = make_expense(15, cls.gas, day=date(2025, 6, 1), vendor_name="Old Gas", bank_account=cls.visa)
        cls.salary = make_income(2500, day=date(2026, 12, 15), income_category=cls.pay, bank_account=cls.chequing)
        cls.rent = make_income(1650, day=date(2026, 12, 1), income_category=cls.pay, bank_account=cls.chequing,
                               rental_unit=cls.main, notes="Rent from MAIN")
        type(cls.rent).objects.filter(pk=cls.rent.pk).update(taxable=False)   # new income takes its source's default
        cls.back = make_income(40, day=date(2026, 12, 2), income_category=cls.refund, bank_account=cls.chequing)
        cls.move = make_transfer(200, cls.chequing, cls.dog.account, day=date(2026, 12, 14), withholding_category=cls.dog)
        ExpenseAttachment.objects.create(expense=cls.vet, file="receipts/x.pdf", original_name="x.pdf")

    def test_the_month_merged_newest_first_by_day(self):
        tx = build()
        self.assertEqual(tx.count, 7)
        self.assertEqual([r.name for r in tx.rows][:3], ["Corner Grocer", "Animal Clinic", "Pay"])
        days = [d for d, _ in tx.grouped]
        self.assertEqual(days, sorted(days, reverse=True))

    def test_totals_leave_out_transfers_and_business_reimbursement(self):
        tx = build()
        self.assertEqual(tx.spent, Decimal("392.70"))
        self.assertEqual(tx.money_in, Decimal("4150.00"))

    def test_signs_and_bucket_note(self):
        rows = {r.name: r for r in build().rows}
        self.assertEqual(rows["Corner Grocer"].sign, "−")
        self.assertEqual(rows["Pay"].sign, "+")
        self.assertEqual(rows["Chequing to " + self.dog.account.name].sign, "")
        self.assertEqual(rows["Animal Clinic"].detail, "Groceries, from bucket")
        self.assertEqual(rows["Rent from MAIN"].detail, "Pay")

    def test_type(self):
        self.assertEqual(names(build("type=spending")), ["Animal Clinic", "Corner Grocer", "Gas Station"])
        self.assertEqual(names(build("type=income")), ["Business Reimbursement", "Pay", "Rent from MAIN"])
        self.assertEqual(build("type=transfers").count, 1)

    def test_dates(self):
        self.assertEqual(build("when=3m").count, 8)
        self.assertEqual(build("when=year").count, 8)
        self.assertEqual(build("when=all").count, 9)
        self.assertEqual(names(build("when=custom&from=2026-11-01&to=2026-12-01")), ["Hardware Store", "Rent from MAIN"])
        self.assertEqual(build("from=2026-12-15").filters.when, "custom")   # a date alone means a custom range

    def test_search_vendor_note_category_and_amount(self):
        self.assertEqual(names(build("q=corner")), ["Corner Grocer"])
        self.assertEqual(names(build("q=grocer")), ["Animal Clinic", "Corner Grocer"])   # vendor or category
        self.assertEqual(names(build("q=checkup")), ["Animal Clinic"])
        self.assertEqual(names(build("q=gas")), ["Gas Station"])
        self.assertEqual(names(build("q=293.12")), ["Animal Clinic"])
        self.assertEqual(names(build("q=2,500")), ["Pay"])

    def test_category_several_and_left_out(self):
        both = f"cat=e{self.gas.pk}&cat=i{self.pay.pk}"
        self.assertEqual(names(build(both)), ["Gas Station", "Pay", "Rent from MAIN"])
        self.assertEqual(names(build(both + "&not=1")),
                         sorted(["Corner Grocer", "Animal Clinic", "Business Reimbursement",
                                 "Chequing to " + self.dog.account.name]))

    def test_account(self):
        self.assertEqual(names(build(f"acc={self.visa.pk}")), ["Animal Clinic", "Corner Grocer"])
        self.assertEqual(build(f"acc={self.chequing.pk}").count, 5)   # 1 expense, 3 income, the transfer

    def test_amount(self):
        self.assertEqual(names(build("min=200&max=1000")), ["Animal Clinic", "Chequing to " + self.dog.account.name])
        self.assertEqual(build("min=abc").count, 7)   # a bad number is ignored

    def test_property_and_unit(self):
        self.assertEqual(names(build(f"unit=p{self.prop.pk}")), ["Gas Station", "Rent from MAIN"])
        self.assertEqual(names(build(f"unit=u{self.main.pk}")), ["Rent from MAIN"])

    def test_bucket_receipt_entered_taxable(self):
        self.assertEqual(names(build(f"bucket={self.dog.pk}")), ["Animal Clinic", "Chequing to " + self.dog.account.name])
        self.assertEqual(names(build("receipt=yes")), ["Animal Clinic"])
        self.assertEqual(names(build("receipt=no")), ["Corner Grocer", "Gas Station"])
        self.assertEqual(names(build("entered=imported")), ["Corner Grocer"])
        self.assertEqual(build("entered=typed").count, 6)
        self.assertEqual(names(build("taxable=no")), ["Rent from MAIN"])

    def test_several_together(self):
        tx = build(f"when=year&type=spending&acc={self.visa.pk}&cat=e{self.food.pk}&max=100&q=e")
        self.assertEqual(names(tx), ["Corner Grocer", "Hardware Store"])
        self.assertEqual(tx.spent, Decimal("125.63"))

    def test_sorts(self):
        self.assertEqual(build("sort=largest").rows[0].name, "Pay")
        self.assertEqual(build("sort=oldest").rows[0].name, "Rent from MAIN")
        self.assertEqual(build("sort=name").rows[0].name, "Animal Clinic")
        self.assertEqual(build("sort=name").grouped[0][0], None)   # no day headings when not by date

    def test_long_ranges_load_100_at_a_time(self):
        for n in range(105):
            make_expense(1, self.gas, day=date(2026, 10, 1), vendor_name=f"Bulk {n}")
        tx = build("when=all")
        self.assertEqual((len(tx.rows), tx.more, tx.count), (100, 14, 114))
        self.assertEqual(len(build("when=all&show=200").rows), 114)

    def test_split_transfer_is_one_row(self):
        parent = make_transfer(100, self.chequing, self.dog.account, day=date(2026, 12, 20), is_split_parent=True)
        for order, amount in enumerate((60, 40), start=1):
            make_transfer(amount, self.chequing, self.dog.account, day=date(2026, 12, 20), parent_transfer=parent,
                          split_order=order, withholding_category=self.dog)
        rows = [r for r in build("type=transfers").rows if r.date == date(2026, 12, 20)]
        self.assertEqual([(r.pk, r.detail) for r in rows], [(parent.pk, "Split into 2 parts")])
        self.assertEqual(build(f"bucket={self.dog.pk}&type=transfers").count, 2)   # its parts' bucket finds it

    def test_tags_and_clear_all(self):
        query = QueryDict(f"month=2026-12&when=year&cat=e{self.gas.pk}&min=10&q=x")
        f = transaction_list.Filters.from_query(query, DEC)
        tags = dict(transaction_list.tags(query, f, transaction_list.options(f)))
        self.assertEqual(sorted(tags), ["At least $10", "Gas", "This year"])
        self.assertNotIn("when", tags["This year"])
        self.assertIn("when=year", tags["Gas"])
        clear = transaction_list.clear_all(query)
        self.assertIn("month=2026-12", clear)
        self.assertIn("q=x", clear)
        self.assertNotIn("cat=", clear)


@override_settings(STORAGES=PLAIN_STORAGES)
class ActivityPageTests(TestCase):
    def setUp(self):
        log_in(self.client)
        self.visa = make_account("Visa")
        self.expense = make_expense(37.48, make_category("Groceries"), day=date(2026, 12, 16),
                                    vendor_name="Corner Grocer", bank_account=self.visa)
        self.income = make_income(4000, day=date(2026, 12, 15), income_category=make_income_category("Pay"))

    def test_one_list_with_the_filter_bar(self):
        html = self.client.get("/activity/?month=2026-12").content.decode()
        self.assertIn('id="tx-block"', html)
        self.assertIn("Search vendor, note or amount", html)
        for word in ("Dates", "Category", "Account", "Amount", "More filters"):
            self.assertIn(f"{word} ▾", html)
        self.assertIn("−$37.48", html)
        self.assertIn("+$4,000.00", html)
        self.assertIn(f'data-edit-url="/edit/expense/{self.expense.pk}/"', html)
        for gone in ("expense-table", "income-table", "transfer-table", "toggleSection"):
            self.assertNotIn(gone, html)

    def test_filters_come_from_the_address(self):
        response = self.client.get("/activity/?month=2026-12&type=income")
        self.assertEqual(response.context["tx"].count, 1)
        self.assertContains(response, "Remove Income")
        self.assertContains(response, "Clear all")

    def test_nothing_matches(self):
        self.assertContains(self.client.get("/activity/?month=2026-12&q=zzz"), "Nothing matches.")
        self.assertContains(self.client.get("/activity/?month=2026-01"), "Nothing recorded for January 2026 yet.")

    def test_add_form_opens_after_adding(self):
        self.assertContains(self.client.get("/activity/?month=2026-12"), 'id="add-transaction-card" hidden')
        page = self.client.get(f"/activity/?month=2026-12&added={self.expense.pk}&added_type=expense")
        self.assertNotContains(page, 'id="add-transaction-card" hidden')
        self.assertContains(page, f'data-transaction-id="{self.expense.pk}" data-transaction-type="expense"')
