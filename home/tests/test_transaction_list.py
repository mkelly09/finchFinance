"""One transaction list with search and filters (FF-50): home/transaction_list.py, parts/transaction_list.html."""
from datetime import date
from decimal import Decimal

from django.http import QueryDict
from django.test import TestCase, override_settings

from home import transaction_list
from home.models import ExpenseAttachment, ImportBatch, ReceiptFile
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
        ExpenseAttachment.objects.create(expense=cls.vet, receipt=ReceiptFile.objects.create(file="receipts/x.pdf", original_name="x.pdf"))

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

    def test_rental_unit_note_and_receipt_for_wide_screens(self):
        rows = {r.name: r for r in build().rows}
        self.assertEqual((rows["Gas Station"].unit, rows["Gas Station"].note), ("Cottage – LOFT", ""))
        self.assertEqual((rows["Animal Clinic"].note, rows["Animal Clinic"].receipt), ("Yearly checkup", True))
        self.assertFalse(rows["Corner Grocer"].receipt)
        # an income's first note line is its name, so the note column doesn't repeat it
        self.assertEqual((rows["Rent from MAIN"].unit, rows["Rent from MAIN"].note), ("Cottage – MAIN", ""))

    def test_the_shared_unit_reads_as_the_property(self):
        common = make_unit(self.prop)   # "Shared/Common"
        make_expense(5, self.gas, day=date(2026, 12, 9), vendor_name="Snow", rental_unit=common)
        self.assertEqual({r.name: r.unit for r in build().rows}["Snow"], "Cottage")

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
        self.assertIn('class="ui-tx-unit"', html)
        self.assertIn('class="ui-tx-note"', html)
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
        self.assertFalse(self.client.get("/activity/?month=2026-12").context["show_add"])
        page = self.client.get(f"/activity/?month=2026-12&added={self.expense.pk}&added_type=expense")
        self.assertTrue(page.context["show_add"])
        self.assertContains(page, f'data-transaction-id="{self.expense.pk}" data-transaction-type="expense"')


@override_settings(STORAGES=PLAIN_STORAGES)
class CsvAndSavedViewTests(TestCase):
    def setUp(self):
        self.user = log_in(self.client)
        self.visa = make_account("Visa")
        self.food = make_category("Groceries")
        make_expense(37.48, self.food, day=date(2026, 12, 16), vendor_name="Corner Grocer", bank_account=self.visa,
                     notes="milk, eggs")
        make_expense(12, make_category("Gas"), day=date(2026, 12, 3), vendor_name="Gas Station", bank_account=self.visa)
        make_income(4000, day=date(2026, 12, 15), income_category=make_income_category("Pay"))
        for n in range(120):   # more than one page over all time
            make_expense(1, self.food, day=date(2025, 5, 1), vendor_name=f"Old {n}")

    def csv(self, query):
        import csv, io
        response = self.client.get("/activity/csv/?" + query)
        self.assertEqual(response["Content-Type"], "text/csv; charset=utf-8")
        return list(csv.reader(io.StringIO(response.content.decode("utf-8-sig"))))

    def test_csv_is_exactly_what_shows(self):
        rows = self.csv(f"month=2026-12&cat=e{self.food.pk}")
        self.assertEqual(rows[0], transaction_list.CSV_HEADER)
        self.assertEqual(rows[1], ["2026-12-16", "Expense", "Corner Grocer", "Groceries", "Visa", "-37.48", "", "",
                                   "milk, eggs", "No"])
        self.assertEqual(len(rows), 2)
        self.assertEqual(len(self.csv("month=2026-12&when=all")), 1 + 123)   # every page, not just the first 100
        self.assertEqual(self.csv("month=2026-12&type=income")[1][5], "4000.00")

    def test_the_page_links_its_csv_with_its_filters(self):
        html = self.client.get("/activity/?month=2026-12&type=spending").content.decode()
        self.assertIn('href="/activity/csv/?type=spending&amp;month=2026-12" download', html)

    def test_save_open_and_remove_a_view(self):
        query = f"type=spending&when=year&cat=e{self.food.pk}"   # the order the list keeps it in
        response = self.client.post("/activity/views/save/", {"name": "  Food  this year ", "query": query,
                                                             "month": "2026-12"})
        self.assertRedirects(response, f"/activity/?{query}&month=2026-12", fetch_redirect_response=False)
        view = self.user.profile.saved_views.get()
        self.assertEqual((view.name, view.query), ("Food this year", query))

        page = self.client.get("/activity/?month=2026-12&" + query)
        self.assertContains(page, "Saved views ▾")
        href = f"?{query}&month=2026-12".replace("&", "&amp;")
        self.assertContains(page, f'href="{href}" aria-current="true"')

        # the same name again replaces it
        self.client.post("/activity/views/save/", {"name": "Food this year", "query": "type=income"})
        self.assertEqual(self.user.profile.saved_views.get().query, "type=income")

        self.client.post(f"/activity/views/{view.pk}/delete/")
        self.assertFalse(self.user.profile.saved_views.exists())

    def test_views_belong_to_one_profile(self):
        from django.contrib.auth import get_user_model
        from home.models import SavedView, UserProfile
        other, _ = UserProfile.objects.get_or_create(user=get_user_model().objects.create_user("other"))
        view = SavedView.objects.create(profile=other, name="Theirs", query="type=income")
        self.assertNotContains(self.client.get("/activity/?month=2026-12"), "Theirs")
        self.assertEqual(self.client.post(f"/activity/views/{view.pk}/delete/").status_code, 404)

    def test_saved_query_leaves_out_the_month_and_page(self):
        self.assertEqual(transaction_list.query_to_save(QueryDict("month=2026-12&show=200&q=gas&added=4")), "q=gas")


class VendorFilterTests(TestCase):
    """Filter by vendor (FF-66): every spelling joined to the vendor (FF-15), expenses only."""

    @classmethod
    def setUpTestData(cls):
        from home import vendors
        from home.models import Vendor
        food = make_category("Groceries")
        make_expense(10, food, day=date(2026, 12, 3), vendor_name="Costco")
        make_expense(20, food, day=date(2026, 11, 3), vendor_name="Kirkland Depot")
        make_expense(30, food, day=date(2026, 12, 4), vendor_name="Loblaws")
        make_income(40, day=date(2026, 12, 5), category=make_income_category("Pay"))
        costco = Vendor.objects.get(name="Costco")
        vendors.merge(Vendor.objects.get(name="Kirkland Depot"), costco)

    def test_every_spelling_of_the_vendor(self):
        tx = build("vendor=costco&when=all")
        self.assertEqual(sorted(r.amount for r in tx.rows), [Decimal("10.00"), Decimal("20.00")])
        self.assertTrue(tx.filters.active)

    def test_its_tag_clears_it(self):
        query = QueryDict("vendor=Costco")
        f = build("vendor=Costco").filters
        tags = dict(transaction_list.tags(query, f, transaction_list.options(f)))
        self.assertIn("Costco", tags)
        self.assertNotIn("vendor=", tags["Costco"])

    def test_a_saved_view_keeps_it(self):
        self.assertEqual(transaction_list.query_to_save(QueryDict("vendor=Costco&month=2026-12")), "vendor=Costco")

    def test_the_menu_lists_vendors_with_expenses(self):
        self.assertIn("Costco", transaction_list.options(build().filters)["vendors"])

    @override_settings(STORAGES=PLAIN_STORAGES)
    def test_vendors_page_links_to_activity(self):
        log_in(self.client)
        response = self.client.get("/vendors/")
        self.assertContains(response, "?vendor=Costco&amp;when=all")

