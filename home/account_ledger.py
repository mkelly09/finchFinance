"""
Running balances for one account's ledger (FF-35).

The account's live balance (`current_balance`) already includes every tracked transaction, on any
date (home/signals.py keeps it up to date, and balance adjustments correct it to the bank). So the
ledger works backwards from it: the balance after a row is the live balance minus everything
tracked that came after that row. The newest row therefore always shows the live balance, and
balances typed in by hand before tracking began are already part of it.

A transaction counts ("is tracked") when the signals count it: the account tracks its balance and
the transaction is dated on or after the tracking start. A split transfer's parent doesn't count;
its parts carry the amounts.
"""
from datetime import timedelta
from decimal import Decimal

from django.db import transaction
from django.db.models import Q, Sum

from .models import Transfer

ZERO = Decimal("0.00")


def is_tracked(account):
    return bool(account.balance_tracking_enabled and account.balance_tracking_start_date)


def counts(account, day):
    """True when a transaction on `day` moves this account's live balance."""
    return is_tracked(account) and day >= account.balance_tracking_start_date


def _total(qs):
    total = qs.aggregate(total=Sum("amount"))["total"] or ZERO
    return Decimal(total).quantize(ZERO)  # SQLite sums can carry stray decimal places


def change_after(account, day):
    """The sum of every tracked change to the account dated after `day`."""
    if not is_tracked(account):
        return ZERO
    dated = {"date__gt": day, "date__gte": account.balance_tracking_start_date}
    return (
        _total(account.incomes.filter(**dated))
        - _total(account.expenses.filter(**dated))
        + _total(account.incoming_transfers.filter(is_split_parent=False, **dated))
        - _total(account.outgoing_transfers.filter(is_split_parent=False, **dated))
        + _total(account.balance_adjustments.filter(**dated))
    )


def count_after(account, day):
    """How many transactions moved the account after `day` (each part of a split transfer counts once)."""
    later = {"date__gt": day}
    return (account.incomes.filter(**later).count() + account.expenses.filter(**later).count()
            + Transfer.objects.filter(Q(from_account=account) | Q(to_account=account), is_split_parent=False,
                                      **later).count()
            + account.balance_adjustments.filter(**later).count())


def start_tracking(account, statement_date, statement_balance):
    """
    Start following the account's balance from a statement (FF-12).

    `statement_balance` is the balance at the end of `statement_date` (negative for money owed on a
    card). Tracking starts the next day, and anything already recorded from then on is counted, so
    the live balance comes out as it is today.
    """
    with transaction.atomic():
        account.balance_tracking_enabled = True
        account.balance_tracking_start_date = statement_date + timedelta(days=1)
        account.current_balance = statement_balance + change_after(account, statement_date)
        account.last_updated = statement_date
        account.save(update_fields=[
            "balance_tracking_enabled", "balance_tracking_start_date", "current_balance", "last_updated"])
    return account.current_balance


def fill_balances(account, entries, last_day):
    """
    Set entry["balance"] on each entry (sorted oldest first, all dated on or before `last_day`).

    Returns (starting, ending): the balance before the first entry and after the last one, or
    (None, None) when the account doesn't track its balance. Untracked rows get a balance of None.
    """
    if not is_tracked(account):
        for entry in entries:
            entry["balance"] = None
        return None, None

    ending = account.current_balance - change_after(account, last_day)
    balance = ending
    for entry in reversed(entries):
        if counts(account, entry["date"]):
            entry["balance"] = balance
            balance -= entry["signed_amount"]
        else:
            entry["balance"] = None
    return balance, ending
