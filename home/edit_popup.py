"""
One edit pop-up for every list of transactions (FF-54).

GET /edit/<kind>/<id>/ returns the pop-up's form as an HTML fragment; POST saves it through these forms,
so the checks live in one place. static/js/edit-popup.js opens it from any row with data-edit-url and,
after a save, refreshes the page in place. The old edit addresses (expense_edit, ...) still work as pages.

In a closed month only the fields that don't feed a total stay editable (home/month_lock.py), and the
pop-up says so.
"""
from django import forms
from django.db import transaction
from django.db.models import ProtectedError
from django.http import Http404, JsonResponse
from django.shortcuts import get_object_or_404, render
from django.urls import reverse
from django.views.decorators.http import require_http_methods

from . import transfer_splits
from .forms import MultipleFileField
from .split_form import SplitMixin
from .month_lock import LOCKED_FIELDS, MonthLockedError, locked_close_for
from .models import (
    BalanceAdjustment, BankAccount, Expense, ExpenseAttachment, Income, RentalUnit, Transfer,
    WithholdingCategory,
)
from .templatetags.finance_filters import format_day, format_money


class PopupForm(forms.ModelForm):
    """Locks the fields a closed month freezes, and says which ones are wide or only for rentals."""
    wide = ()          # fields that take the whole row
    rental_only = ()   # shown once a rental unit is chosen

    def __init__(self, *args, close=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.close = close
        if close:
            locked = {name.removesuffix("_id") for name in LOCKED_FIELDS[self._meta.model]}
            for name, field in self.fields.items():
                if name in locked:
                    field.disabled = True
        for name, field in self.fields.items():
            if isinstance(field, forms.ModelChoiceField):
                field.empty_label = "None"


def _accounts():
    return BankAccount.objects.filter(is_active=True).order_by("name")


class ExpensePopupForm(SplitMixin, PopupForm):
    receipts = MultipleFileField(required=False, label="Receipt")
    wide = ()
    rental_only = ("cra_category", "is_one_time")
    # FF-61: suggest "One-time cost" for a repair this big (static/js/edit-popup.js shows the hint)
    ONE_TIME_HINT = {"cra": "Maintenance & repairs", "over": 2000}

    class Meta:
        model = Expense
        fields = ["vendor_name", "amount", "category", "date", "bank_account", "withholding_category",
                  "rental_unit", "cra_category", "is_one_time", "location", "notes"]
        labels = {"vendor_name": "Vendor", "bank_account": "Account", "withholding_category": "Pay from bucket",
                  "rental_unit": "Rental unit", "cra_category": "CRA category", "notes": "Note"}
        widgets = {"date": forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"),
                   "notes": forms.TextInput(), "amount": forms.NumberInput(attrs={"step": "0.01"})}

    field_order = ["vendor_name", "amount", "category", "date", "bank_account", "withholding_category",
                   "rental_unit", "receipts", "cra_category", *SplitMixin.split_fields, "is_one_time", "location",
                   "notes"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["bank_account"].queryset = _accounts() | BankAccount.objects.filter(
            pk=self.instance.bank_account_id)
        self.fields["rental_unit"].queryset = RentalUnit.objects.select_related("property")
        self.fields["withholding_category"].queryset = WithholdingCategory.objects.filter(is_archived=False) | \
            WithholdingCategory.objects.filter(pk=self.instance.withholding_category_id)


class IncomePopupForm(PopupForm):
    TAXABLE = ((True, "Yes"), (False, "No"))
    taxable = forms.TypedChoiceField(choices=TAXABLE, coerce=lambda v: v in (True, "True"), label="Taxable")
    wide = ("notes",)

    class Meta:
        model = Income
        fields = ["income_category", "amount", "date", "bank_account", "rental_unit", "taxable", "notes"]
        labels = {"income_category": "Source", "bank_account": "Account", "rental_unit": "Rental unit",
                  "notes": "Note"}
        widgets = {"date": forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"),
                   "notes": forms.TextInput(), "amount": forms.NumberInput(attrs={"step": "0.01"})}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["bank_account"].queryset = _accounts() | BankAccount.objects.filter(
            pk=self.instance.bank_account_id)
        self.fields["rental_unit"].queryset = RentalUnit.objects.select_related("property")

    def save(self, commit=True):
        income = super().save(commit=False)
        if income.income_category and "income_category" in self.changed_data:
            income.category = income.income_category.name  # the old text field, kept in step
        if commit:
            income.save()
        return income


class TransferPopupForm(PopupForm):
    wide = ("description",)

    class Meta:
        model = Transfer
        fields = ["from_account", "to_account", "amount", "date", "withholding_category", "notes", "description"]
        labels = {"from_account": "From", "to_account": "To", "withholding_category": "Bucket", "notes": "Note"}
        widgets = {"date": forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"),
                   "notes": forms.TextInput(), "amount": forms.NumberInput(attrs={"step": "0.01"})}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for name in ("from_account", "to_account"):
            self.fields[name].queryset = _accounts() | BankAccount.objects.filter(
                pk=getattr(self.instance, f"{name}_id"))
            self.fields[name].empty_label = "Outside (none of your accounts)"

    def clean(self):
        cleaned = super().clean()
        if cleaned.get("from_account") and cleaned.get("from_account") == cleaned.get("to_account"):
            self.add_error("to_account", "From and To are the same account.")
        return cleaned


class AdjustmentPopupForm(PopupForm):
    wide = ("reason",)

    class Meta:
        model = BalanceAdjustment
        fields = ["amount", "date", "bank_account", "notes", "reason"]
        labels = {"bank_account": "Account", "notes": "Note"}
        widgets = {"date": forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"),
                   "notes": forms.TextInput(), "amount": forms.NumberInput(attrs={"step": "0.01"})}


KINDS = {
    "expense": (Expense, ExpensePopupForm, "Edit expense"),
    "income": (Income, IncomePopupForm, "Edit income"),
    "transfer": (Transfer, TransferPopupForm, "Edit transfer"),
    "adjustment": (BalanceAdjustment, AdjustmentPopupForm, "Edit balance adjustment"),
}

# What stays editable in a closed month, in words for the message
STILL_EDITABLE = {
    "expense": "the vendor, note, receipt and rental details",
    "income": "the note, rental unit and taxable",
    "transfer": "the note and description",
    "adjustment": "the note and reason",
}


def describe(kind, obj):
    """One line under the title saying what is being edited, as it was saved: "Money out · TAX REFUND REIT ·
    $4,892.84 · Apr 27, 2026 · TD Chequing". A big "expense" named like income is easy to spot."""
    from .templatetags.finance_filters import money

    if kind == "expense":
        word, name, account = "Money out", obj.vendor_name, obj.bank_account
    elif kind == "income":
        word, name, account = "Money in", obj.income_category or obj.category, obj.bank_account
    elif kind == "transfer":
        word, name = "Moved", obj.description
        account = " to ".join(str(a) for a in (obj.from_account, obj.to_account) if a)
    else:
        word, name, account = "Balance fix", obj.reason, obj.bank_account
    day = f"{obj.date:%b} {obj.date.day}, {obj.date.year}" if obj.date else ""
    return " · ".join(str(p) for p in (word, name, money(obj.amount), day, account) if p)


def url_for(kind, obj):
    return reverse("edit_popup", args=[kind, obj.pk])


def _context(kind, obj, form, title, extra=None):
    context = {
        "kind": kind, "obj": obj, "form": form, "title": title, "close": form.close, "about": describe(kind, obj),
        "still_editable": STILL_EDITABLE[kind], "action_url": url_for(kind, obj),
    }
    if kind == "expense":
        context["attachments"] = list(obj.attachments.all())
        context["full_page_url"] = reverse("expense_edit", args=[obj.pk])
    if kind == "transfer":
        context["parts"] = list(obj.splits.order_by("split_order", "id")) if obj.is_split_parent else []
        context["accounts"] = list(_accounts())
        context["buckets"] = list(WithholdingCategory.objects.filter(is_archived=False).order_by("name"))
    context.update(extra or {})
    return context


def _deleted_message(kind, obj):
    what = {"expense": obj.vendor_name if kind == "expense" else "", "income": "Income", "transfer": "Transfer",
            "adjustment": "Balance adjustment"}[kind] or "Expense"
    return f"Deleted {what}, {format_money(obj.amount)} on {format_day(obj.date)}."


@require_http_methods(["GET", "POST"])
def edit_popup(request, kind, pk):
    if kind not in KINDS:
        raise Http404
    model, form_class, title = KINDS[kind]
    obj = get_object_or_404(model, pk=pk)
    if kind == "transfer" and obj.parent_transfer_id:
        obj = obj.parent_transfer  # a part opens the whole split
    close = locked_close_for(obj.date)

    if request.method == "GET":
        return render(request, "parts/edit_popup.html", _context(kind, obj, form_class(instance=obj, close=close), title))

    if request.POST.get("action") == "delete":
        message = _deleted_message(kind, obj)
        try:
            obj.delete()
        except (MonthLockedError, ProtectedError) as e:
            error = str(e) if isinstance(e, MonthLockedError) else "It can't be deleted while other records use it."
            form = form_class(instance=obj, close=close)
            return render(request, "parts/edit_popup.html", _context(kind, obj, form, title, {"error": error}),
                          status=400)
        return JsonResponse({"ok": True, "message": message})

    form = form_class(request.POST, request.FILES, instance=obj, close=close)
    if form.is_valid():
        try:
            with transaction.atomic():
                saved = form.save()
                if kind == "expense":
                    for f in form.cleaned_data.get("receipts") or []:
                        ExpenseAttachment.objects.create(expense=saved, file=f, original_name=f.name or "")
                if kind == "transfer" and not close:  # a closed month's split stays as it is
                    if request.POST.get("split_mode") == "1":
                        transfer_splits.split(saved, transfer_splits.read_parts(request.POST))
                    elif saved.is_split_parent:
                        transfer_splits.unsplit(saved)
        except (MonthLockedError, transfer_splits.SplitError) as e:
            form.add_error(None, str(e))
        else:
            return JsonResponse({"ok": True, "message": "Saved."})
    split_open = request.POST.get("split_mode") == "1"
    return render(request, "parts/edit_popup.html",
                  _context(kind, obj, form, title, {"split_open": split_open,
                                                    "posted_parts": _posted_parts(request.POST) if split_open else None}),
                  status=400)


def _posted_parts(post):
    """The split rows as typed, to show them again with an error."""
    rows, i = [], 0
    while f"split-{i}-amount" in post:
        rows.append({key: post.get(f"split-{i}-{key}", "")
                     for key in ("amount", "from_account", "to_account", "withholding_category", "notes")})
        i += 1
    return rows
