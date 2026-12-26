"""Missing receipts, grouped by who sends the bill, and one file for many bills (FF-60). home/receipts.py."""
import io
import os
import tempfile
import zipfile
from datetime import date
from decimal import Decimal as D

from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import TestCase, TransactionTestCase, override_settings
from django.urls import reverse

from home import receipts, vendors
from home.models import ExpenseAttachment, MonthEndClose, PropertyMortgage, ReceiptFile, RentalProperty
from home.tests.factories import (
    PLAIN_STORAGES, cra_category, log_in, make_category, make_expense, make_property, make_unit,
)

YEAR = 2026


def pdf(name):
    return SimpleUploadedFile(name, b"%PDF-1.4 test")


class MediaMixin:
    def setUp(self):
        super().setUp()
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.media = tmp.name
        media = override_settings(MEDIA_ROOT=tmp.name, STORAGES=PLAIN_STORAGES)
        media.enable()
        self.addCleanup(media.disable)


class ReceiptsTests(MediaMixin, TestCase):
    def setUp(self):
        super().setUp()
        log_in(self.client)
        RentalProperty.objects.update(is_active=False)
        self.prop = make_property("Test Lakeside")
        unit = make_unit(self.prop)
        interest = make_category("Test Lakeside Interest")
        PropertyMortgage.objects.create(
            owned_property=self.prop, name="Loan", lender_name="First Bank", origination_date=date(2020, 1, 1),
            original_principal=D(300000), tracking_start_date=date(2020, 1, 1), tracking_start_principal=D(300000),
            interest_rate_percent=D("3.4"), regular_payment_amount=D(1450), payment_frequency="MONTHLY",
            interest_category=interest)
        bank, power, repair = cra_category("Interest & bank charges"), cra_category("Utilities"), \
            cra_category("Maintenance & repairs")

        def bill(amount, month, name, cat, cra, day=9):
            return make_expense(amount, cat, date(YEAR, month, day), vendor_name=name, vendor=vendors.vendor_for(name),
                                rental_unit=unit, cra_category=cra)
        self.interest = [bill(800 + m, m, "FIRST BANK MTG", interest, bank) for m in range(1, 4)]
        power_cat = make_category("Test Power")
        self.power = [bill(180 + m, m, "CITY POWER", power_cat, power) for m in (1, 2, 3)]
        self.once = [bill(340, 5, "PLUMBER", make_category("Test Repairs"), repair),
                     bill(128.60, 8, "HARDWARE STORE", make_category("Test Repairs 2"), repair)]
        make_expense(99, make_category("Test Not Tax"), date(YEAR, 3, 1), rental_unit=unit)   # no CRA category

    def group(self, key):
        return receipts.find_group(self.prop, YEAR, key)

    def post(self, **data):
        return self.client.post(reverse("rental_receipts", args=[self.prop.pk]), {"year": YEAR, **data})

    def test_groups(self):
        groups = receipts.missing(self.prop, YEAR)
        self.assertEqual([(g.name, g.count) for g in groups],
                         [("Mortgage interest, First Bank", 3), ("City Power", 3), ("One-time bills", 2)])
        self.assertEqual(groups[0].words, "3 payments, one yearly statement")
        self.assertEqual(groups[2].words, "2 items from 2 vendors")
        self.assertEqual(groups[1].total, D(181 + 182 + 183))
        self.assertEqual(receipts.summary(self.prop, YEAR), {"total": 8, "have": 0, "missing": 8, "percent": 0.0})

    def test_one_file_for_many(self):
        key = receipts.missing(self.prop, YEAR)[0].key
        response = self.post(group=key, for_0="all", files=[pdf("mortgage-statement-2026.pdf")])
        receipt = ReceiptFile.objects.get()
        self.assertEqual(receipt.links.count(), 3)
        self.assertEqual((receipt.label, receipt.covers_count), ("Mortgage interest, First Bank", 3))
        self.assertTrue(receipt.file.name.startswith("receipts/2026/Mortgage-interest-First-Bank_covers-3_2026"))
        self.assertEqual([g.name for g in receipts.missing(self.prop, YEAR)], ["City Power", "One-time bills"])
        self.assertRedirects(response, reverse("rental_tax_summary", args=[self.prop.pk])
                             + f"?year={YEAR}&added={receipt.pk}#receipts", fetch_redirect_response=False)
        html = self.client.get(response.url).content.decode()
        self.assertIn("covers 3 bills", html)
        self.assertIn(">Undo<", html)

    def test_several_files_at_once(self):
        key = receipts.missing(self.prop, YEAR)[1].key
        jan, mar = self.power[0], self.power[2]
        self.post(group=key, for_0=str(jan.pk), for_1=str(mar.pk), files=[pdf("bill_2026-01.pdf"), pdf("scan.jpg")])
        self.assertEqual(ExpenseAttachment.objects.count(), 2)
        self.assertEqual(jan.attachments.get().original_name, "bill_2026-01.pdf")
        self.assertEqual(mar.attachments.get().original_name, "scan.jpg")
        self.assertEqual(self.group(key).count, 1)                  # February still missing

    def test_closed_months_still_take_receipts(self):
        MonthEndClose.objects.create(month=date(YEAR, 1, 1), total_income=0, total_expenses=0, net_savings=0)
        key = receipts.missing(self.prop, YEAR)[0].key
        self.post(group=key, for_0="all", files=[pdf("statement.pdf")])
        self.assertEqual(ReceiptFile.objects.get().links.count(), 3)

    def test_a_file_without_a_bill_saves_nothing(self):
        key = receipts.missing(self.prop, YEAR)[1].key
        self.post(group=key, for_0=str(self.power[0].pk), for_1="", files=[pdf("a.pdf"), pdf("b.pdf")])
        self.assertEqual(ReceiptFile.objects.count(), 0)

    def test_undo(self):
        key = receipts.missing(self.prop, YEAR)[0].key
        self.post(group=key, for_0="all", files=[pdf("statement.pdf")])
        receipt = ReceiptFile.objects.get()
        path = receipt.file.path
        with self.captureOnCommitCallbacks(execute=True):
            self.post(action="undo", receipt=receipt.pk, added=str(receipt.pk))
        self.assertEqual((ReceiptFile.objects.count(), ExpenseAttachment.objects.count()), (0, 0))
        self.assertFalse(os.path.exists(path))
        self.assertEqual(self.group(key).count, 3)

    def test_deleting_one_of_several_links_keeps_the_file(self):
        receipt = receipts.attach_to_many(self.interest, pdf("statement.pdf"), "Mortgage interest, First Bank", YEAR)
        path = receipt.file.path
        with self.captureOnCommitCallbacks(execute=True):
            self.interest[0].attachments.get().delete()
            self.interest[1].delete()                            # deleting an expense takes its link too
        self.assertTrue(os.path.exists(path))
        self.assertEqual(receipt.links.count(), 1)
        with self.captureOnCommitCallbacks(execute=True):
            self.interest[2].attachments.get().delete()          # the last link takes the file with it
        self.assertFalse(ReceiptFile.objects.exists())
        self.assertFalse(os.path.exists(path))

    def test_the_zip_has_a_shared_file_once(self):
        receipts.attach_to_many(self.interest, pdf("statement.pdf"), "Mortgage interest, First Bank", YEAR)
        receipts.attach(self.power[0], pdf("jan.pdf"))
        response = self.client.get(reverse("rental_tax_export", args=[self.prop.pk]) + f"?year={YEAR}")
        names = zipfile.ZipFile(io.BytesIO(response.content)).namelist()
        shared = [n for n in names if "covers" in n]
        self.assertEqual(shared, ["receipts/Interest & bank charges/"
                                  "Mortgage interest, First Bank - covers 3 bills, Jan-Mar 2026.pdf"])
        self.assertEqual(len([n for n in names if n.startswith("receipts/")]), 2)

    def test_the_page(self):
        html = self.client.get(reverse("rental_tax_summary", args=[self.prop.pk]) + f"?year={YEAR}").content.decode()
        self.assertIn("Test Lakeside 2026: 8 receipts missing", html)
        self.assertIn("Add one file for 3", html)
        self.assertIn("Export for accountant", html)
        self.assertIn("2 items from 2 vendors", html)


class MigrationTests(MediaMixin, TransactionTestCase):
    """Every receipt there before FF-60 is still there after it, with the same stored file and web address."""

    def test_existing_receipts_after_the_migration(self):
        executor = MigrationExecutor(connection)
        executor.migrate([("home", "0053_ff61_one_time_cost")])
        old = executor.loader.project_state([("home", "0053_ff61_one_time_cost")]).apps
        Category, Expense = old.get_model("home", "Category"), old.get_model("home", "Expense")
        Attachment = old.get_model("home", "ExpenseAttachment")
        expense = Expense.objects.create(date=date(YEAR, 2, 1), amount=D(10), vendor_name="X",
                                         category=Category.objects.create(name="Test Mig", monthly_limit=0))
        Attachment.objects.create(expense=expense, file="expense_attachments/2026/02/a.pdf", original_name="a.pdf")
        Attachment.objects.create(expense=expense, file="expense_attachments/2026/02/b.jpg", original_name="b.jpg")

        executor = MigrationExecutor(connection)
        executor.loader.build_graph()
        executor.migrate(executor.loader.graph.leaf_nodes())
        links = ExpenseAttachment.objects.filter(expense_id=expense.pk).order_by("pk")
        self.assertEqual([(a.file.name, a.original_name) for a in links],
                         [("expense_attachments/2026/02/a.pdf", "a.pdf"), ("expense_attachments/2026/02/b.jpg", "b.jpg")])
        self.assertEqual(links[0].file.url, "/receipts/expense_attachments/2026/02/a.pdf")
        self.assertEqual(ReceiptFile.objects.count(), 2)
