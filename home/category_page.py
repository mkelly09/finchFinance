"""The category page (FF-59): how much, month by month, and which vendors the money went to.
An income source's page (FF-65) is the same, with each payment listed instead of vendors: income has no payer.

One name per vendor comes from FF-15 (home/vendors.py). A bare e-transfer says nothing about where the money went,
so one with a note is listed by its note ("E-transfer: hedge trimming"). No AI and no made-up groups (Mike, 2026-12-23).
"""
from datetime import date
from decimal import Decimal

from django.db.models import Min

from . import edit_popup, months as month_tools, vendors
from .models import Expense, Income

ZERO = Decimal("0.00")
TOP = 8          # vendors shown before the rest fold into "N more vendors"


def _shift(month, n):
    total = month.year * 12 + month.month - 1 + n
    return date(total // 12, total % 12 + 1, 1)


def ranges(category, today, qs=None):
    """[(key, label)]: This year, Last 12 months, then each earlier year with spending in the category
    (or with anything in qs)."""
    qs = Expense.objects.filter(category=category) if qs is None else qs
    first = qs.aggregate(d=Min("date"))["d"]
    out = [("ytd", "This year"), ("12", "Last 12 months")]
    if first:
        out += [(str(y), str(y)) for y in range(today.year - 1, max(first.year, today.year - 6) - 1, -1)]
    return out


def months_in(key, today):
    """The months a range covers, oldest first (never past this month), and the words for it."""
    this = today.replace(day=1)
    if key == "12":
        return [_shift(this, -n) for n in range(11, -1, -1)], "in the last 12 months"
    if key.isdigit() and int(key) < today.year:
        return [date(int(key), m, 1) for m in range(1, 13)], f"in {key}"
    return [date(today.year, m, 1) for m in range(1, today.month + 1)], "this year so far"


def item_name(expense):
    """What the vendor list calls one expense: its vendor, or a bare e-transfer's note."""
    note = " ".join((expense.notes or "").split())
    if note and vendors.is_bare_e_transfer(expense.vendor_name):
        return f"E-transfer: {note[0].lower()}{note[1:]}"
    if expense.vendor_id:
        return expense.vendor.name
    return expense.vendor_name or "No vendor"


class Vendor:
    """One line of "Where it went": a vendor (or an e-transfer's note) with its expenses."""

    def __init__(self, name, vendor):
        self.name = name
        self.vendor = vendor          # the FF-15 vendor, for "Same as" and separating; None for an e-transfer note
        self.items = []
        self.total = ZERO

    @property
    def count(self):
        return len(self.items)


def _period(keys, today, range_key, month_key):
    """(range key, months shown, their words, the month picked on the graph or None)."""
    picked = month_tools.parse(month_key) if month_key else None
    if range_key not in keys:
        # Arriving from Home with ?month=: the range that holds that month
        range_key = "ytd" if not picked or picked.year == today.year else str(picked.year)
        if range_key not in keys:
            range_key = "ytd"
    shown, words = months_in(range_key, today)
    if picked not in shown:
        picked = None
    return range_key, shown, words, picked


def _months(items, shown, today):
    """Each month's total and count, and the average of the full months."""
    totals = {m: ZERO for m in shown}
    counts = {m: 0 for m in shown}
    for x in items:
        totals[x.date.replace(day=1)] += x.amount
        counts[x.date.replace(day=1)] += 1
    this_month = today.replace(day=1)
    full = [totals[m] for m in shown if m < this_month]
    average = (sum(full, ZERO) / len(full)).quantize(Decimal("0.01")) if full else None
    return totals, counts, average, this_month


def _chart(shown, totals, counts, this_month, picked, average, limit):
    return {"labels": [m.strftime("%b %Y") for m in shown], "totals": [float(totals[m]) for m in shown],
            "counts": [counts[m] for m in shown], "keys": [m.strftime("%Y-%m") for m in shown],
            "current": shown.index(this_month) if this_month in shown else -1,
            "picked": shown.index(picked) if picked else -1,
            "average": float(average) if average is not None else None,
            "limit": float(limit) if limit else None}


def build(category, today=None, range_key=None, month_key=None):
    today = today or date.today()
    keys = dict(ranges(category, today))
    range_key, shown, words, picked = _period(keys, today, range_key, month_key)
    start, end = shown[0], month_tools.last_day(shown[-1])

    expenses = list(Expense.objects.filter(category=category, date__range=(start, end))
                    .select_related("vendor").order_by("-date", "-id"))
    totals, counts, average, this_month = _months(expenses, shown, today)
    limit = category.monthly_limit if category.monthly_limit and category.monthly_limit > 0 else None

    # Where it went: the whole range, or only the month picked on the graph
    listed = [e for e in expenses if not picked or e.date.replace(day=1) == picked]
    groups = {}
    for e in listed:
        name = item_name(e)
        group = groups.get(name)
        if group is None:
            group = groups[name] = Vendor(name, e.vendor if not name.startswith("E-transfer: ") else None)
        group.items.append({"expense": e, "edit_url": edit_popup.url_for("expense", e)})
        group.total += e.amount
    rows = sorted(groups.values(), key=lambda g: (-g.total, g.name.lower()))
    widest = rows[0].total if rows and rows[0].total > 0 else None
    for g in rows:
        g.width = round(float(g.total / widest * 100), 1) if widest and g.total > 0 else 0
        g.spellings = []
        if g.vendor:
            by_key = vendors.spellings_by_key(g.vendor)
            if len(by_key) > 1:
                g.spellings = [{"key": key, "names": names} for key, names in by_key.items()]
    top, rest = (rows[:TOP], rows[TOP:]) if len(rows) > TOP + 1 else (rows, [])
    others = [g for g in rows if g.vendor]

    return {
        "range": range_key, "ranges": list(keys.items()), "words": words,
        "total": sum(totals.values(), ZERO), "average": average, "limit": limit,
        "months": [{"month": m, "total": totals[m], "count": counts[m], "current": m == this_month,
                    "key": m.strftime("%Y-%m")} for m in shown],
        "picked": picked, "listed_total": sum((e.amount for e in listed), ZERO),
        "vendors": top, "rest": rest, "rest_total": sum((g.total for g in rest), ZERO),
        "vendor_count": len(rows), "merge_targets": others,
        "chart": _chart(shown, totals, counts, this_month, picked, average, limit),
    }


def payment_name(income):
    """An income's own name: the first line of its note, else the rental unit it came from, else its source."""
    lines = [line.strip() for line in (income.notes or "").splitlines() if line.strip()]
    if lines:
        return lines[0][:60]
    unit = income.rental_unit
    if unit and unit.name != "Shared/Common":
        return f"Rent, {unit.name}"
    return income.income_category.name if income.income_category else "Income"


def build_income(source, today=None, range_key=None, month_key=None):
    """An income source's page (FF-65): month by month against its monthly target, then each payment."""
    today = today or date.today()
    qs = Income.objects.filter(income_category=source)
    keys = dict(ranges(None, today, qs))
    range_key, shown, words, picked = _period(keys, today, range_key, month_key)
    start, end = shown[0], month_tools.last_day(shown[-1])

    incomes = list(qs.filter(date__range=(start, end)).select_related("bank_account", "rental_unit")
                   .order_by("-date", "-id"))
    totals, counts, average, this_month = _months(incomes, shown, today)
    target = source.monthly_target if source.monthly_target and source.monthly_target > 0 else None
    listed = [i for i in incomes if not picked or i.date.replace(day=1) == picked]
    return {
        "range": range_key, "ranges": list(keys.items()), "words": words,
        "total": sum(totals.values(), ZERO), "average": average, "target": target,
        "months": [{"month": m, "total": totals[m], "key": m.strftime("%Y-%m")} for m in shown],
        "picked": picked, "listed_total": sum((i.amount for i in listed), ZERO),
        "payments": [{"income": i, "name": payment_name(i), "edit_url": edit_popup.url_for("income", i)}
                     for i in listed],
        "chart": {**_chart(shown, totals, counts, this_month, picked, average, target),
                  "name": "Received", "limit_name": "Target", "what": "Money in each month"},
    }
