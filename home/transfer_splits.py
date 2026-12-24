"""
Splitting one transfer into parts, e.g. one deposit shared between several buckets.

The parent keeps the bank's amount and date; its parts (child transfers) carry the money, so the balance
signals and the ledgers count the parts and skip the parent. Used by the edit pop-up (FF-54) and the
older Activity handler.
"""
from decimal import Decimal, InvalidOperation

from django.db import transaction

from .models import Transfer

TOLERANCE = Decimal("0.005")


class SplitError(Exception):
    pass


def read_parts(post):
    """The parts typed into a form as split-0-amount, split-0-from_account, ... Rows without an amount are dropped."""
    parts = []
    i = 0
    while f"split-{i}-amount" in post:
        try:
            amount = Decimal((post.get(f"split-{i}-amount") or "0").replace(",", ""))
        except (InvalidOperation, ValueError):
            raise SplitError(f"Part {i + 1} has an amount that isn't a number.")
        if amount > 0:
            parts.append({
                "amount": amount,
                "from_account_id": post.get(f"split-{i}-from_account") or None,
                "to_account_id": post.get(f"split-{i}-to_account") or None,
                "withholding_category_id": post.get(f"split-{i}-withholding_category") or None,
                "notes": post.get(f"split-{i}-notes", ""),
            })
        i += 1
    return parts


@transaction.atomic
def split(transfer, parts):
    """Replace the transfer's parts with these. Raises SplitError if they don't add up to its amount."""
    if len(parts) < 2:
        raise SplitError("A split needs at least two parts with an amount.")
    total = sum(p["amount"] for p in parts)
    if abs(transfer.amount - total) > TOLERANCE:
        raise SplitError(f"The parts add up to ${total:,.2f}, but the transfer is ${transfer.amount:,.2f}.")
    if not transfer.is_split_parent:
        transfer.is_split_parent = True
        transfer.save()
    transfer.splits.all().delete()
    for order, part in enumerate(parts, start=1):
        Transfer.objects.create(
            date=transfer.date,
            amount=part["amount"],
            description=transfer.description,
            notes=part["notes"],
            from_account_id=part["from_account_id"],
            to_account_id=part["to_account_id"],
            withholding_category_id=part["withholding_category_id"],
            parent_transfer=transfer,
            split_order=order,
        )


@transaction.atomic
def unsplit(transfer):
    """Make a split transfer whole again: its parts go, and it carries the money itself."""
    transfer.splits.all().delete()
    transfer.is_split_parent = False
    transfer.save()
