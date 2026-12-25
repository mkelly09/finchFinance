"""The import review page in three cards (FF-48): Needs you, Sorted for you, and Already entered.

Every row of the formset is still drawn and posted, folded or not; this only decides which card a row
starts in and which category buttons it shows. A row's buttons are up to two guesses from that vendor's
past expenses (FF-15's one name per vendor), plus "Other…" for the full list.
"""
from collections import Counter, defaultdict
from datetime import date

from django import forms
from django.db.models import Count, Max

from .models import BankAccount, Category, Expense, IncomeCategory, VendorAlias
from .templatetags.finance_filters import format_day, format_money
from .vendors import vendor_key

GUESSES = 2
GROUPS = (("needs", "Needs you"), ("sorted", "Sorted for you"), ("skipped", "Already entered or skipped"))

_bool = forms.BooleanField(required=False)


def _value(form, name):
    return form[name].value()


def _flag(form, name):
    return _bool.to_python(_value(form, name))


def _id(value):
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _day(value):
    if isinstance(value, str):
        try:
            value = date.fromisoformat(value)
        except ValueError:
            return value
    return format_day(value)


def vendor_guesses(vendor_names):
    """{vendor_name: [(category id, name), ...]}: the categories that vendor's past expenses used most."""
    keys = {name: vendor_key(name) for name in vendor_names if name}
    aliases = dict(VendorAlias.objects.filter(key__in=set(keys.values()) - {""}).values_list("key", "vendor_id"))
    vendor_ids = {aliases[k] for k in keys.values() if k in aliases}
    by_vendor = defaultdict(list)
    rows = (Expense.objects.filter(vendor_id__in=vendor_ids, category__is_archived=False)
            .values("vendor_id", "category_id", "category__name")
            .annotate(n=Count("id"), last=Max("date"))
            .order_by("vendor_id", "-n", "-last"))
    for row in rows:
        if len(by_vendor[row["vendor_id"]]) < GUESSES:
            by_vendor[row["vendor_id"]].append((row["category_id"], row["category__name"]))
    return {name: by_vendor.get(aliases.get(key), []) for name, key in keys.items()}


def review_rows(formset):
    """One entry per form, in file order: the form, its card, its category buttons and what's chosen."""
    forms_ = list(formset)
    guesses = vendor_guesses({_value(f, "vendor_name") for f in forms_})
    expense_names = dict(Category.objects.values_list("id", "name"))
    income_names = dict(IncomeCategory.objects.values_list("id", "name"))
    account_names = dict(BankAccount.objects.values_list("id", "name"))

    out = []
    for form in forms_:
        kind = _value(form, "entry_type") or "expense"
        expense_id, income_id = _id(_value(form, "expense_category")), _id(_value(form, "income_source"))
        from_id, to_id = _id(_value(form, "from_account")), _id(_value(form, "to_account"))
        if kind == "income":
            chosen = income_names.get(income_id)
        elif kind == "transfer":
            chosen = "Transfer" if (from_id or to_id) else None
            if to_id and to_id in account_names:
                chosen = f"Transfer to {account_names[to_id]}"
            elif from_id and from_id in account_names:
                chosen = f"Transfer from {account_names[from_id]}"
        else:
            chosen = expense_names.get(expense_id)

        initial = form.initial or {}
        if _flag(form, "skip"):
            group = "skipped"
        elif not chosen or initial.get("pending") or initial.get("check_amount") or form.errors:
            group = "needs"
        else:
            group = "sorted"

        row_guesses = guesses.get(_value(form, "vendor_name"), [])
        if group == "sorted":
            row_guesses = []  # a sorted row shows only what was picked; click it to change
        out.append({
            "form": form,
            "group": group,
            "skipped": group == "skipped",
            "date_label": _day(_value(form, "date")),
            "amount_label": format_money(_value(form, "amount"), plus=kind == "income"),
            "account_name": account_names.get(_id(_value(form, "bank_account")), ""),
            "kind": kind,
            "chosen": chosen,
            "chosen_id": expense_id if kind == "expense" else income_id if kind == "income" else None,
            "guesses": row_guesses,
            "open": bool(form.errors),
        })
    return out


def review_context(formset):
    rows = review_rows(formset)
    counts = Counter(r["group"] for r in rows)
    return {
        "review_rows": rows,
        "review_groups": [(key, label, counts[key]) for key, label in GROUPS],
        "rows_read": len(rows),
        "rows_new": len(rows) - counts["skipped"],
    }


def missing_category(formset):
    """Vendor names of the rows that still need a category, so the page can say which (FF-48)."""
    names = []
    for form in formset:
        if not form.errors:
            continue
        keys = set(form.errors)
        if keys & {"expense_category", "income_source"} or any(
                "account" in str(e) for e in form.non_field_errors()):
            names.append(_value(form, "vendor_name") or "a row")
    return names
