"""
Receipts (FF-60).

A stored file is a `ReceiptFile`; an expense's receipt is an `ExpenseAttachment` linking the two, so one file (a yearly
mortgage statement) can be the receipt for many payments. A file is deleted with its last link, never before.

`missing()` groups a property's tax-deductible expenses that have no receipt by who sends the bill: each mortgage's
interest, then each vendor with two or more bills, then "One-time bills" for the rest. No AI.
"""
import re
from collections import defaultdict
from decimal import Decimal

from django.db import transaction
from django.db.models import Count
from django.db.models.signals import post_delete
from django.dispatch import receiver

from .models import Expense, ExpenseAttachment, PropertyMortgage, ReceiptFile

ZERO = Decimal("0.00")


# ----- one file, any number of expenses -----

def attach(expense, upload):
    """Store an uploaded file as one expense's receipt; it is named after the expense, as before."""
    receipt = ReceiptFile(original_name=getattr(upload, "name", "") or "")
    receipt._expense = expense
    receipt.file.save(upload.name or "receipt", upload, save=False)
    receipt.save()
    return ExpenseAttachment.objects.create(expense=expense, receipt=receipt)


def attach_to_many(expenses, upload, label, year):
    """Store one file as the receipt for several expenses ("Add one file for 22"). Returns the ReceiptFile."""
    expenses = list(expenses)
    if len(expenses) == 1:
        return attach(expenses[0], upload).receipt
    receipt = ReceiptFile(original_name=getattr(upload, "name", "") or "", label=label,
                          covers_year=year, covers_count=len(expenses))
    receipt.file.save(upload.name or "receipt", upload, save=False)
    receipt.save()
    ExpenseAttachment.objects.bulk_create([ExpenseAttachment(expense=e, receipt=receipt) for e in expenses],
                                          ignore_conflicts=True)
    return receipt


def undo(receipt):
    """Take a file off every expense it was added to; the file goes with its last link."""
    receipt.links.all().delete()


@receiver(post_delete, sender=ExpenseAttachment)
def _drop_unused_file(sender, instance, **kwargs):
    """Removing a receipt from one expense keeps a file others still use; the last link takes the file with it."""
    if not ExpenseAttachment.objects.filter(receipt_id=instance.receipt_id).exists():
        ReceiptFile.objects.filter(pk=instance.receipt_id).delete()


@receiver(post_delete, sender=ReceiptFile)
def _delete_stored_file(sender, instance, **kwargs):
    if instance.file:
        storage, name = instance.file.storage, instance.file.name
        transaction.on_commit(lambda: storage.delete(name))


# ----- what's missing, grouped by who sends the bill -----

def tax_expenses(prop, year):
    """The list's rule, unchanged: the property and year, a CRA category set."""
    return Expense.objects.filter(rental_unit__property=prop, date__year=year, cra_category__isnull=False)


class Group:
    def __init__(self, key, name, yearly=False, mixed=False):
        self.key, self.name, self.yearly, self.mixed = key, name, yearly, mixed
        self.bills = []

    @property
    def count(self):
        return len(self.bills)

    @property
    def total(self):
        return sum((b.amount for b in self.bills), ZERO)

    @property
    def words(self):
        n = self.count
        if self.yearly:
            return f"{n} payment{'s' if n != 1 else ''}, one yearly statement"
        if self.mixed:
            vendors = len({bill_name(b) for b in self.bills})
            return f"{n} item{'s' if n != 1 else ''} from {vendors} vendor{'s' if vendors != 1 else ''}"
        return f"{n} bill{'s' if n != 1 else ''}"


def bill_name(expense):
    return expense.vendor.name if expense.vendor_id else (expense.vendor_name or "No vendor")


def missing(prop, year):
    """[Group], mortgage interest first, then the biggest billers, then "One-time bills"."""
    bills = list(tax_expenses(prop, year).annotate(n=Count("attachments")).filter(n=0)
                 .select_related("vendor", "cra_category").order_by("date", "id"))
    interest = {}
    for m in PropertyMortgage.objects.filter(owned_property=prop, is_active=True).exclude(interest_category=None):
        interest[m.interest_category_id] = Group(f"m{m.pk}", f"Mortgage interest, {m.lender_name or m.name}",
                                                 yearly=True)
    def key(b):
        return f"v{b.vendor_id}" if b.vendor_id else "n" + (b.vendor_name or "").lower()

    # A biller sends more than one bill a year; a bill whose vendor sent only one this year is a one-time bill
    sent = defaultdict(int)
    for b in tax_expenses(prop, year).only("vendor_id", "vendor_name"):
        sent[key(b)] += 1
    by_vendor = defaultdict(list)
    for b in bills:
        if b.category_id in interest:
            interest[b.category_id].bills.append(b)
        else:
            by_vendor[(key(b), bill_name(b))].append(b)
    groups, once = [g for g in interest.values() if g.bills], Group("once", "One-time bills", mixed=True)
    billers = []
    for (k, name), items in by_vendor.items():
        if sent[k] == 1:
            once.bills += items
        else:
            g = Group(k, name)
            g.bills = items
            billers.append(g)
    groups += sorted(billers, key=lambda g: (-g.count, -g.total, g.name.lower()))
    if once.bills:
        once.bills.sort(key=lambda b: (b.date, b.pk))
        groups.append(once)
    return groups


def summary(prop, year):
    qs = tax_expenses(prop, year)
    total = qs.count()
    have = qs.filter(attachments__isnull=False).distinct().count()
    return {"total": total, "have": have, "missing": total - have,
            "percent": round(have / total * 100, 1) if total else 100}


def find_group(prop, year, key):
    return next((g for g in missing(prop, year) if g.key == key), None)


def save_files(prop, year, key, uploads, targets):
    """
    "Which bill is each file for?": uploads[i] goes to targets[i], "all" (every missing bill in the group) or an
    expense id from the group. Returns (the ReceiptFiles made, an error or None). Nothing is saved on an error.
    """
    group = find_group(prop, year, key)
    if group is None:
        return [], "Those bills already have receipts."
    by_id = {str(b.pk): b for b in group.bills}
    plan = []
    for upload, target in zip(uploads, targets):
        if target == "all":
            plan.append((upload, group.bills))
        elif target in by_id:
            plan.append((upload, [by_id[target]]))
        else:
            return [], f"Choose a bill for {upload.name}."
    if not plan:
        return [], "Choose a file first."
    made = []
    with transaction.atomic():
        for upload, expenses in plan:
            made.append(attach_to_many(expenses, upload, group.name, year))
    return made, None


# ----- the tax package -----

def _safe(name):
    return re.sub(r'[\\/:*?"<>|]', "_", name).strip()


def zip_name(receipt, expenses):
    """A shared file goes in the zip once, named after who sent it and what it covers."""
    ext = re.search(r"\.[^./]+$", receipt.file.name)
    ext = ext.group(0) if ext else ""
    days = sorted(e.date for e in expenses)
    span = f"{days[0]:%b}-{days[-1]:%b} {days[-1].year}" if days[0].month != days[-1].month else f"{days[0]:%b %Y}"
    label = receipt.label or bill_name(expenses[0])
    return f"{_safe(label)} - covers {len(expenses)} bills, {span}{ext}"
