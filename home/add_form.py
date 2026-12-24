"""
The short add form on Activity (FF-49): one line per type, the rest folded under one link.

It uses the edit pop-up's forms (home/edit_popup.py), so adding and editing check the same things, plus what only a
new entry needs (an amount above zero, an account). Each type has its own prefix (e-, i-, t-), so the page has one
amount box per type and only the chosen type is read. static/js/add-form.js switches types, folds the extras, and
fills in a known vendor's last category.

    forms, saved = add_form.handle(request, month)   # saved: the new expense, income or transfer, or None
"""
from datetime import date

from django import forms
from django.db.models import Q

from . import months
from .edit_popup import ExpensePopupForm, IncomePopupForm, TransferPopupForm, _accounts
from .models import CRARentalExpenseCategory, Expense, ExpenseAttachment, Income, IncomeCategory, RentalUnit, Transfer
from .month_lock import MonthLockedError

TYPES = ("expense", "income", "transfer")
PREFIX = {"expense": "e", "income": "i", "transfer": "t"}

# The one line, in order; the rest fold under the link
MAIN = {
    "expense": ["amount", "vendor_name", "category", "date", "bank_account"],
    "income": ["amount", "income_category", "date", "bank_account"],
    "transfer": ["amount", "from_account", "to_account", "date", "withholding_category"],
}
MORE = {
    "expense": ["notes", "receipts", "rental_unit", "cra_category", "rental_business_use_pct", "withholding_category",
                "location"],
    "income": ["rental_unit", "taxable", "notes"],
    "transfer": ["notes", "description"],
}
MORE_LINK = {"expense": "Note, receipt, rental, bucket, location", "income": "Rental unit, taxable, note",
             "transfer": "Note, description"}
# Values that don't count as "filled in" when deciding whether the fold opens by itself
QUIET = {"location": "Ottawa", "taxable": ""}


class _AddMixin:
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["amount"].widget.attrs.update({"inputmode": "decimal", "min": "0.01", "placeholder": "0.00"})
        for name in ("amount", "vendor_name"):
            if name in self.fields:
                self.initial[name] = None   # not the model's 0.00 or "Unknown Vendor": the box starts empty
        if "bank_account" in self.fields:
            self.fields["bank_account"].queryset = _accounts()
            self.fields["bank_account"].required = True
            self.fields["bank_account"].empty_label = "Choose…"

    def clean_amount(self):
        amount = self.cleaned_data.get("amount")
        if amount is not None and amount <= 0:
            raise forms.ValidationError("Type an amount above zero.")
        return amount

    def main(self):
        return [self[name] for name in MAIN[self.kind]]

    def more(self):
        return [self[name] for name in MORE[self.kind]]

    def more_filled(self):
        """Is something under the fold filled in (or wrong)? Then it starts open."""
        if not self.is_bound:
            return False
        for name in MORE[self.kind]:
            if self[name].errors:
                return True
            value = self.data.get(self.add_prefix(name)) if name != "receipts" else None
            if value not in (None, "", QUIET.get(name)):
                return True
        return False


class AddExpenseForm(_AddMixin, ExpensePopupForm):
    kind = "expense"

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["vendor_name"].required = True
        self.fields["vendor_name"].widget.attrs.update({"list": "add-vendors", "autocomplete": "off"})
        self.fields["category"].empty_label = "Choose…"
        self.fields["category"].queryset = self.fields["category"].queryset.filter(is_archived=False).order_by("name")
        self.fields["cra_category"].queryset = CRARentalExpenseCategory.objects.filter(is_active=True).order_by(
            "sort_order", "name")
        self.fields["rental_unit"].queryset = RentalUnit.objects.select_related("property").order_by(
            "property__name", "name")


class AddIncomeForm(_AddMixin, IncomePopupForm):
    kind = "income"
    # Blank means "as the source says" (Income.save applies the source's default to a new entry)
    taxable = forms.TypedChoiceField(choices=(("", "As the source says"), ("True", "Yes"), ("False", "No")),
                                     coerce=lambda v: v == "True", empty_value=None, required=False, label="Taxable")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["income_category"].required = True
        self.fields["income_category"].empty_label = "Choose…"
        self.fields["income_category"].queryset = IncomeCategory.objects.filter(is_archived=False).order_by("name")
        self.fields["rental_unit"].queryset = RentalUnit.objects.select_related("property").order_by(
            "property__name", "name")

    def save(self, commit=True):
        income = super().save(commit=False)
        chosen = self.cleaned_data.get("taxable")
        income.save()   # applies the source's taxable default
        if chosen is not None and chosen != income.taxable:
            type(income).objects.filter(pk=income.pk).update(taxable=chosen)
            income.taxable = chosen
        return income


class AddTransferForm(_AddMixin, TransferPopupForm):
    kind = "transfer"

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for name in ("from_account", "to_account"):
            self.fields[name].queryset = _accounts()
        self.fields["withholding_category"].queryset = self.fields["withholding_category"].queryset.filter(
            is_archived=False).select_related("account").order_by("name")

    def clean(self):
        cleaned = super().clean()
        source, target, bucket = (cleaned.get(k) for k in ("from_account", "to_account", "withholding_category"))
        if not source and not target and not self.errors:
            raise forms.ValidationError("Choose a From or a To account.")
        if bucket and bucket.account not in (source, target):
            self.add_error("withholding_category", f"The {bucket.name} bucket is in {bucket.account}, which isn't "
                                                   "the From or To account.")
        return cleaned


FORMS = {"expense": AddExpenseForm, "income": AddIncomeForm, "transfer": AddTransferForm}


def starting_date(month, today=None):
    """Today in the current month; a past month's last day; a future month's first."""
    today = today or date.today()
    if today.replace(day=1) == month:
        return today
    return months.last_day(month) if month < today else month


def _starts(month, request):
    """What each form starts with: the date, and after a save the account(s) just used."""
    day = starting_date(month)
    starts = {kind: {"date": day} for kind in TYPES}
    added, kind = request.GET.get("added", ""), request.GET.get("added_type", "")
    if added.isdigit() and kind in TYPES:
        model = {"expense": Expense, "income": Income, "transfer": Transfer}[kind]
        last = model.objects.filter(pk=added).first()
        if last:
            starts[kind]["date"] = last.date
            if kind == "transfer":
                starts[kind].update(from_account=last.from_account_id, to_account=last.to_account_id)
            else:
                starts[kind]["bank_account"] = last.bank_account_id
    return starts


def handle(request, month):
    """The three forms for the page, and on a good POST the saved entry."""
    starts = _starts(month, request)
    chosen = request.POST.get("entry_type") if request.method == "POST" else request.GET.get("added_type")
    chosen = chosen if chosen in TYPES else "expense"
    out, saved = {}, None
    for kind in TYPES:
        if request.method == "POST" and kind == chosen:
            form = FORMS[kind](request.POST, request.FILES, prefix=PREFIX[kind])
        else:
            form = FORMS[kind](initial=starts[kind], prefix=PREFIX[kind])
        out[kind] = form
    form = out[chosen]
    if request.method == "POST" and form.is_valid():
        try:
            saved = form.save()
        except MonthLockedError as error:
            form.add_error("date", str(error))
        else:
            if chosen == "expense":
                for f in form.cleaned_data.get("receipts") or []:
                    ExpenseAttachment.objects.create(expense=saved, file=f, original_name=f.name or "")
    kinds = [(kind, kind.capitalize(), out[kind], MORE_LINK[kind]) for kind in TYPES]
    return {"forms": out, "kinds": kinds, "chosen": chosen}, saved


def vendor_categories(limit=800):
    """{lowercase vendor name: [shown name, category id, category name]} from each vendor's latest expense."""
    out = {}
    rows = (Expense.objects.filter(~Q(vendor_name=""), category__is_archived=False)
            .order_by("-date", "-id").values_list("vendor_name", "category_id", "category__name")[:5000])
    for name, cat_id, cat_name in rows:
        key = " ".join(name.lower().split())
        if key not in out:
            out[key] = [name.strip(), cat_id, cat_name]
            if len(out) >= limit:
                break
    return out
