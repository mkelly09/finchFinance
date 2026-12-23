"""
The Buckets page (FF-44): what's still to fund this month, progress to each goal, and one-click funding (FF-17).

rows() works out what each bucket shows; fund() records the transfers for "Fund these". Money comes from
home/buckets.py, so the page agrees with Home and each bucket's own page.
"""
from dataclasses import dataclass
from datetime import date
from decimal import Decimal, InvalidOperation

from django.db import transaction

from . import buckets as bucket_money
from . import months
from .models import BankAccount, Transfer
from .templatetags.finance_filters import MONTHS

ZERO = Decimal("0.00")
CENT = Decimal("0.01")
FUNDING_DESCRIPTION = "Bucket funding"


def due_text(day, today):
    """'December 1', or 'December 1, 2025' outside this year."""
    text = f"{MONTHS[day.month - 1]} {day.day}"
    return text if day.year == today.year else f"{text}, {day.year}"


def _pct(part, whole):
    """part / whole as a percentage between 0 and 100, for bar widths."""
    if not whole or whole <= 0:
        return 0
    return float(max(ZERO, min(Decimal(100), part * 100 / whole)).quantize(Decimal("0.1")))


@dataclass
class BucketRow:
    bucket: object
    balance: Decimal          # today
    deposited: Decimal        # put in during the month shown
    paid_out: Decimal
    monthly_target: Decimal
    goal: Decimal
    today: date

    # --- this month ---
    @property
    def has_monthly(self):
        return self.monthly_target > 0

    @property
    def to_fund(self):
        """What's missing from this month's target (0 when met or none set)."""
        return max(ZERO, self.monthly_target - self.deposited) if self.has_monthly else ZERO

    @property
    def month_met(self):
        return self.has_monthly and self.to_fund == 0

    # --- total goal ---
    @property
    def has_goal(self):
        return self.goal > 0

    @property
    def goal_reached(self):
        return self.has_goal and self.balance >= self.goal

    @property
    def extra(self):
        return self.balance - self.goal if self.goal_reached else ZERO

    @property
    def to_go(self):
        return max(ZERO, self.goal - self.balance)

    @property
    def percent(self):
        """Whole percent of the goal, 0-100 (92 for 91.7%)."""
        return int(_pct(self.balance, self.goal)) if self.has_goal else 0

    @property
    def saved_before(self):
        """The part of today's balance that was there before this month's deposits."""
        return max(ZERO, self.balance - self.deposited)

    @property
    def bar_before(self):
        """Width of the dark part: everything once the goal is reached, else what was saved before this month."""
        return 100 if self.goal_reached else _pct(self.saved_before, self.goal)

    @property
    def bar_added(self):
        """Width of the light tip: this month's deposits, none once the goal is reached."""
        if self.goal_reached:
            return 0
        return max(0, round(_pct(max(self.balance, ZERO), self.goal) - self.bar_before, 1))

    # --- past due ---
    @property
    def due(self):
        return self.bucket.next_due_date

    @property
    def past_due(self):
        """Red only when the due date has passed and the bucket is empty or short of its goal."""
        if not self.due or self.due >= self.today:
            return False
        return self.balance <= 0 or (self.has_goal and self.balance < self.goal)

    @property
    def due_text(self):
        return due_text(self.due, self.today) if self.due else ""


def rows(buckets, month_start, today=None):
    """BucketRow for each bucket, for the month starting month_start."""
    today = today or date.today()
    summary = bucket_money.month_summary(buckets, month_start, months.last_day(month_start))
    return [BucketRow(
        bucket=b, balance=summary[b.id].balance, deposited=summary[b.id].deposited, paid_out=summary[b.id].paid_out,
        monthly_target=b.monthly_target or ZERO, goal=b.target_amount or ZERO, today=today,
    ) for b in buckets]


def funding_date(month_start, today=None):
    """Today in the current month, the last day of a past month, the first day of a future one."""
    today = today or date.today()
    if month_start > today:
        return month_start
    if months.last_day(month_start) < today:
        return months.last_day(month_start)
    return today


def _funding_transfers():
    """Transfers that put money into a bucket from an everyday (non-withholding) account."""
    return (Transfer.objects
            .filter(withholding_category__isnull=False, to_account__is_withholding_account=True,
                    from_account__isnull=False, from_account__is_withholding_account=False,
                    from_account__is_active=True)
            .select_related("from_account"))


def last_source_account():
    """The account that money last came from into any bucket."""
    transfer = _funding_transfers().order_by("-date", "-id").first()
    return transfer.from_account if transfer else None


def last_sources(buckets):
    """{bucket id: the account that last funded that bucket}, falling back to the last account used for any bucket."""
    fallback = last_source_account()
    found = {}
    for transfer in _funding_transfers().filter(withholding_category__in=buckets).order_by("date", "id"):
        found[transfer.withholding_category_id] = transfer.from_account  # later ones win
    return {b.id: found.get(b.id, fallback) for b in buckets}


def source_accounts():
    return BankAccount.objects.filter(is_active=True, is_withholding_account=False).order_by("name")


class FundingError(ValueError):
    pass


def parse_amount(text):
    try:
        amount = Decimal(str(text).replace(",", "").replace("$", "").strip())
    except (InvalidOperation, ValueError):
        raise FundingError(f"“{text}” isn't an amount.")
    if amount <= 0:
        raise FundingError("Amounts must be more than $0.")
    if amount != amount.quantize(CENT):
        raise FundingError(f"{text} has more than two decimals.")
    if amount >= Decimal("1000000"):
        raise FundingError(f"{text} is too large.")
    return amount


def fund(items, day):
    """Record one transfer per (bucket, amount, from_account), all or none. Returns the transfers."""
    if not items:
        raise FundingError("Tick at least one bucket.")
    for bucket, _amount, from_account in items:
        if from_account is None or from_account.is_withholding_account:
            raise FundingError(f"Pick the account the money for {bucket.name} comes from.")
    with transaction.atomic():
        return [Transfer.objects.create(
            date=day, amount=amount, from_account=from_account, to_account=bucket.account,
            withholding_category=bucket, description=FUNDING_DESCRIPTION,
        ) for bucket, amount, from_account in items]


def undo(transfer_ids):
    """Delete a batch that fund() recorded (only bucket-funding transfers). Returns how many were removed."""
    batch = Transfer.objects.filter(pk__in=transfer_ids, description=FUNDING_DESCRIPTION)
    count = batch.count()
    with transaction.atomic():
        for transfer in batch:
            transfer.delete()  # one by one, so account balances are put back by the signals
    return count
