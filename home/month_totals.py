"""
A month's totals, worked out in one place (FF-41).

Each part is returned separately so each page can say what it includes:

  income                   Income rows, except Business Reimbursement (that pays back Business Expense)
  business_reimbursement   Income rows in Business Reimbursement
  jenna                    Jenna's share: transfers from the "Jenna (EXT)" account. Not income, but it pays
                           for shared bills that are counted in spending, so it counts as money in.
  spent                    every expense, Business Expense and bucket-paid bills included
  business_expense         expenses in Business Expense
  paid_from_buckets        expenses paid from a bucket (money set aside earlier)
  transfers                every transfer; a split transfer counts once (its parts, not the whole as well)

  money_in    = income + jenna
  net_savings = money_in - spent        (what the month-end close saves)

The month-end close (summary and saved record) uses this. Home and Activity read parts of it.
"""
from calendar import monthrange
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from django.db.models import Sum

JENNA_ACCOUNT = "Jenna (EXT)"
BUSINESS_EXPENSE = "Business Expense"
BUSINESS_REIMBURSEMENT = "Business Reimbursement"
ZERO = Decimal("0.00")
CENT = Decimal("0.01")


def _sum(qs):
    return Decimal(qs.aggregate(total=Sum("amount"))["total"] or 0).quantize(CENT)


@dataclass
class MonthTotals:
    start: date
    end: date
    income: Decimal = ZERO
    business_reimbursement: Decimal = ZERO
    jenna: Decimal = ZERO
    spent: Decimal = ZERO
    business_expense: Decimal = ZERO
    paid_from_buckets: Decimal = ZERO
    transfers: Decimal = ZERO
    income_count: int = 0
    expense_count: int = 0
    transfer_count: int = 0

    @property
    def money_in(self):
        return self.income + self.jenna

    @property
    def net_savings(self):
        return self.money_in - self.spent

    @property
    def transaction_count(self):
        return self.income_count + self.expense_count + self.transfer_count


def jenna_transfers(start, end):
    """Transfers from Jenna's account between start and end (inclusive). A split counts once."""
    from home.models import Transfer
    return Transfer.objects.filter(
        date__range=(start, end), from_account__name=JENNA_ACCOUNT, is_split_parent=False)


def jenna_total(start, end):
    """Jenna's share between start and end (inclusive)."""
    return _sum(jenna_transfers(start, end))


def for_dates(start, end):
    """MonthTotals for start..end (inclusive)."""
    from home.models import Expense, Income, Transfer

    incomes = Income.objects.filter(date__range=(start, end))
    reimbursements = incomes.filter(income_category__name=BUSINESS_REIMBURSEMENT)
    expenses = Expense.objects.filter(date__range=(start, end))
    transfers = Transfer.objects.filter(date__range=(start, end), is_split_parent=False)

    all_income = _sum(incomes)
    business_reimbursement = _sum(reimbursements)
    return MonthTotals(
        start=start,
        end=end,
        income=all_income - business_reimbursement,
        business_reimbursement=business_reimbursement,
        jenna=jenna_total(start, end),
        spent=_sum(expenses),
        business_expense=_sum(expenses.filter(category__name=BUSINESS_EXPENSE)),
        paid_from_buckets=_sum(expenses.filter(withholding_category__isnull=False)),
        transfers=_sum(transfers),
        income_count=incomes.count(),
        expense_count=expenses.count(),
        transfer_count=transfers.count(),
    )


def for_month(month):
    """MonthTotals for the calendar month containing `month` (a date)."""
    start = date(month.year, month.month, 1)
    end = date(month.year, month.month, monthrange(month.year, month.month)[1])
    return for_dates(start, end)
