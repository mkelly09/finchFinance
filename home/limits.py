"""A category's limit beside what it really costs (FF-63); FF-59 reads the same functions.

The average is over the last three finished months (the three calendar months before this one), counting
spending as Home does: without what a bucket paid, since that money was set aside earlier. A month with
nothing spent counts as $0, so the average is the total divided by three.
"""
from datetime import date
from decimal import ROUND_CEILING, Decimal

from django.db.models import Sum

from .models import Expense, Income
from .templatetags.finance_filters import format_money

MONTHS = 3
ZERO = Decimal("0.00")
CENT = Decimal("0.01")


def finished_months(today=None, count=MONTHS):
    """The first day of each of the `count` months before today's month, oldest first."""
    today = today or date.today()
    year, month = today.year, today.month
    out = []
    for _ in range(count):
        month -= 1
        if month == 0:
            year, month = year - 1, 12
        out.append(date(year, month, 1))
    return list(reversed(out))


def _span(today):
    months = finished_months(today)
    start = months[0]
    end = date(today.year, today.month, 1)  # up to, not including, this month
    return start, end


def _averages(queryset, field, today):
    start, end = _span(today)
    totals = (queryset.filter(date__gte=start, date__lt=end).values(field)
              .annotate(total=Sum("amount")).values_list(field, "total"))
    return {key: (Decimal(total or 0) / MONTHS).quantize(CENT) for key, total in totals if key}


def spending_averages(today=None):
    """{category id: average a month}, without bucket-paid expenses. Categories with none are left out ($0)."""
    return _averages(Expense.objects.filter(withholding_category__isnull=True), "category_id", today or date.today())


def income_averages(today=None):
    """{income category id: average received a month} over the same months."""
    return _averages(Income.objects.all(), "income_category_id", today or date.today())


def is_over(average, limit):
    """Red when the average is more than 1% over the limit, the same rule as Home (FF-46). No limit: never."""
    return bool(limit and limit > 0 and average > limit * Decimal("1.01"))


def is_under(average, limit):
    """Green when the average is below the limit. No limit: never."""
    return bool(limit and limit > 0 and average < limit)


def compare(average, limit):
    """("over", "$85 over your limit"), ("under", "$105 under your limit"), or ("", "") with no limit or
    within 1% over (the same allowance as Home)."""
    if is_over(average, limit):
        return "over", f"{format_money(average - limit, cents=False)} over your limit"
    if is_under(average, limit):
        return "under", f"{format_money(limit - average, cents=False)} under your limit"
    return "", ""


def suggested_limit(average):
    """The average rounded up to the next $5, for "Use the average"."""
    if not average or average <= 0:
        return ZERO
    return (average / 5).to_integral_value(rounding=ROUND_CEILING) * 5


def parse_amount(text):
    """A limit typed in the box: "$1,200", "1200.50" or empty (no limit, saved as 0). None when it isn't one."""
    cleaned = (text or "").replace("$", "").replace(",", "").strip()
    if cleaned == "":
        return ZERO
    try:
        value = Decimal(cleaned)
    except Exception:
        return None
    if not value.is_finite() or value < 0 or value >= Decimal("100000000"):
        return None
    return value.quantize(CENT)
