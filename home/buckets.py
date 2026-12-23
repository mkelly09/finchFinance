"""
Bucket balances, worked out in one place (FF-14).

A bucket (WithholdingCategory) is money set aside inside the savings accounts that hold buckets
(BankAccount.is_withholding_account). Its balance is worked out from what was recorded:

  + transfers tagged with the bucket from any other account INTO a bucket account   (money set aside)
  - transfers tagged with the bucket OUT of a bucket account to any other account   (money moved back out)
  - expenses tagged as paid from the bucket                                         (the bill it was saved for)

A tagged transfer from one bucket account to another is the bucket's money moving house: it doesn't change the
balance (FF-13). So a bucket keeps its history when it moves to a new account, e.g. Wedding from Wealthsimple Cash to
Wealthsimple TFSA Savings on 2026-12-10. The bucket's account says where its money is now (the "unallocated" column).

The old WithholdingTransaction ledger is no longer read or written: it stopped being kept up to date in Feb 2026.
Home, the Buckets page, each bucket's page and the Bank Accounts "unallocated" column all use the functions here.
"""
from dataclasses import dataclass
from decimal import Decimal

from django.db.models import Case, DecimalField, F, Q, Sum, Value, When

ZERO = Decimal("0.00")
CENT = Decimal("0.01")
_MONEY = DecimalField(max_digits=12, decimal_places=2)


@dataclass
class BucketMoney:
    """What went in and out of one bucket, all-time or over some dates."""
    transfers_in: Decimal = ZERO
    transfers_out: Decimal = ZERO
    expenses: Decimal = ZERO

    @property
    def paid_in(self):
        return self.transfers_in

    @property
    def paid_out(self):
        return self.transfers_out + self.expenses

    @property
    def net(self):
        return self.paid_in - self.paid_out


def money_by_bucket(bucket_ids=None, start=None, end=None):
    """
    {bucket id: BucketMoney} for the given buckets (all of them if None), between start and end (inclusive; either
    may be None for no limit). Buckets with nothing recorded are left out; use .get(id, BucketMoney()).
    """
    from home.models import Expense, Transfer

    def narrow(qs):
        if bucket_ids is not None:
            qs = qs.filter(withholding_category_id__in=list(bucket_ids))
        else:
            qs = qs.filter(withholding_category__isnull=False)
        if start is not None:
            qs = qs.filter(date__gte=start)
        if end is not None:
            qs = qs.filter(date__lte=end)
        return qs

    to_bucket_account = Q(to_account__is_withholding_account=True)
    from_bucket_account = Q(from_account__is_withholding_account=True)

    result = {}
    # A split transfer counts once: its parts carry the amounts.
    transfers = narrow(Transfer.objects.filter(is_split_parent=False)).values("withholding_category_id").annotate(
        into=Sum(Case(When(to_bucket_account & ~from_bucket_account, then=F("amount")),
                      default=Value(0), output_field=_MONEY)),
        out_of=Sum(Case(When(from_bucket_account & ~to_bucket_account, then=F("amount")),
                        default=Value(0), output_field=_MONEY)),
    )
    for row in transfers:
        money = result.setdefault(row["withholding_category_id"], BucketMoney())
        money.transfers_in = _cents(row["into"])
        money.transfers_out = _cents(row["out_of"])

    expenses = narrow(Expense.objects.all()).values("withholding_category_id").annotate(
        total=Sum("amount", output_field=_MONEY))
    for row in expenses:
        result.setdefault(row["withholding_category_id"], BucketMoney()).expenses = _cents(row["total"])
    return result


def transfer_effect(transfer):
    """What one transfer tagged with a bucket does to it: +amount in, -amount out, 0 for a move between bucket
    accounts (or a transfer that touches none). The same rule as money_by_bucket."""
    into = bool(transfer.to_account and transfer.to_account.is_withholding_account)
    out_of = bool(transfer.from_account and transfer.from_account.is_withholding_account)
    if into and not out_of:
        return transfer.amount
    if out_of and not into:
        return -transfer.amount
    return ZERO


def _cents(amount):
    # SQLite sums decimals with stray digits (e.g. 2116.7800000000); round to cents.
    return Decimal(amount or 0).quantize(CENT)


def balances(bucket_ids=None):
    """{bucket id: balance today} for the given buckets (all of them if None); every asked-for bucket is included."""
    money = money_by_bucket(bucket_ids)
    ids = money.keys() if bucket_ids is None else bucket_ids
    return {bucket_id: money[bucket_id].net if bucket_id in money else ZERO for bucket_id in ids}


def balance(bucket):
    """One bucket's balance today."""
    return balances([bucket.id])[bucket.id]


def account_total(account):
    """What the buckets inside this account hold altogether."""
    ids = list(account.withholding_categories.values_list("id", flat=True))
    return sum(balances(ids).values(), ZERO)


@dataclass
class BucketMonth:
    """One bucket's balance and its activity in one month."""
    bucket: object
    balance: Decimal
    month: BucketMoney

    @property
    def deposited(self):
        """Money put into the bucket this month."""
        return self.month.paid_in

    @property
    def paid_out(self):
        """Money taken out of the bucket this month: transfers out and bills paid from it."""
        return self.month.paid_out

    def to_fund(self, monthly_target=None):
        """How much of this month's target is still to put in (never below 0). Defaults to the bucket's target."""
        target = self.bucket.monthly_target if monthly_target is None else monthly_target
        return max(ZERO, (target or ZERO) - self.deposited)

    @property
    def remaining_to_target(self):
        """How far the balance is below the bucket's overall target (negative when over it)."""
        return (self.bucket.target_amount or ZERO) - self.balance


def month_summary(buckets, month_start, month_end):
    """{bucket id: BucketMonth} for each bucket: its balance today and what it did between month_start and month_end."""
    buckets = list(buckets)
    ids = [b.id for b in buckets]
    all_time = balances(ids)
    month = money_by_bucket(ids, month_start, month_end)
    return {b.id: BucketMonth(b, all_time[b.id], month.get(b.id, BucketMoney())) for b in buckets}
