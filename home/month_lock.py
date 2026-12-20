"""
Month-end lock.

Once a month is closed, the amounts, dates and accounts of its transactions are frozen, because
its saved totals and snapshots were worked out from them. Notes, vendor names, receipts and tax
tags (CRA category, rental unit) stay editable: they don't change any total, and receipts get
added at tax time. To change a frozen field, reopen the month on the Month-End Close page.

The check runs on every save and delete (forms, the dashboard, imports, admin), so no page can
skip it. A blocked change raises MonthLockedError; MonthLockedMiddleware turns it into a message.
"""
from datetime import date

from django.contrib import messages
from django.db.models.signals import pre_delete, pre_save
from django.http import JsonResponse
from django.shortcuts import redirect
from django.utils.http import url_has_allowed_host_and_scheme

from .models import (
    BalanceAdjustment,
    Expense,
    Income,
    MonthEndClose,
    Transfer,
    WithholdingTransaction,
)

# Fields that feed a month's totals or account/bucket balances. Every other field stays editable.
LOCKED_FIELDS = {
    Expense: ["date", "amount", "category_id", "bank_account_id", "withholding_category_id"],
    Income: ["date", "amount", "category", "income_category_id", "bank_account_id"],
    Transfer: [
        "date", "amount", "from_account_id", "to_account_id", "withholding_category_id",
        "parent_transfer_id", "is_split_parent",
    ],
    BalanceAdjustment: ["date", "amount", "bank_account_id"],
    WithholdingTransaction: ["date", "amount", "category_id"],
}


class MonthLockedError(Exception):
    def __init__(self, close):
        self.close = close
        super().__init__(
            f"{close.month_display} is closed, so amounts, dates and accounts in it can't be changed. "
            f"Notes and receipts can still be edited. To change anything else, reopen "
            f"{close.month_display} on the Month-End Close page."
        )


def month_start(d):
    return date(d.year, d.month, 1)


def locked_close_for(d):
    """The locked MonthEndClose covering date d, or None."""
    if d is None:
        return None
    return MonthEndClose.objects.filter(month=month_start(d), is_locked=True).first()


def locked_months():
    """First days of all currently locked months."""
    return set(MonthEndClose.objects.filter(is_locked=True).values_list("month", flat=True))


def check_date(d):
    close = locked_close_for(d)
    if close:
        raise MonthLockedError(close)


def _value(model, instance, attname):
    """The field's value as it will be saved (code sometimes assigns form strings, e.g. "2026-03-10")."""
    field = next(f for f in model._meta.concrete_fields if f.attname == attname)
    return field.to_python(getattr(instance, attname))


def check_save(sender, instance, raw=False, **kwargs):
    if raw:  # loaddata / restoring a backup
        return
    fields = LOCKED_FIELDS[sender]
    new_date = _value(sender, instance, "date")
    old = sender.objects.filter(pk=instance.pk).values(*fields).first() if instance.pk else None
    if old is None:
        check_date(new_date)
        return
    if all(old[f] == _value(sender, instance, f) for f in fields):
        return  # only free fields (notes, receipts, tax tags) changed
    check_date(old["date"])
    check_date(new_date)


def check_delete(sender, instance, **kwargs):
    check_date(_value(sender, instance, "date"))


for _model in LOCKED_FIELDS:
    pre_save.connect(check_save, sender=_model, dispatch_uid=f"month_lock_save_{_model.__name__}")
    pre_delete.connect(check_delete, sender=_model, dispatch_uid=f"month_lock_delete_{_model.__name__}")


class MonthLockedMiddleware:
    """Show a blocked change as a message (or a JSON error for the dashboard's pop-up editors)."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        return self.get_response(request)

    def process_exception(self, request, exception):
        if not isinstance(exception, MonthLockedError):
            return None
        message = str(exception)
        if request.headers.get("X-Requested-With") == "XMLHttpRequest":
            return JsonResponse({"success": False, "error": message}, status=400)
        messages.error(request, message)
        back = request.META.get("HTTP_REFERER", "")
        if not url_has_allowed_host_and_scheme(back, allowed_hosts={request.get_host()},
                                               require_https=request.is_secure()):
            back = "/"
        return redirect(back)
