"""The property page (FF-61): is the rental paying its way?

The Cash tab splits a year into Rent, Running costs and the Mortgage, so the answer on top is what's left over (or what
it took from you) after all three. Expenses ticked "One-time cost" (a roof) are shown apart, underneath.

Display only: the tax summary, its export and every other total count one-time costs and mortgage principal exactly
as before.
"""
from collections import defaultdict
from datetime import date
from decimal import Decimal

from django.db.models import Min

from .models import Expense, Income, PropertyExpenseAllocationRule

ZERO = Decimal("0.00")
MORTGAGE_PARTS = ("Interest", "Principal", "Prepayment")


def year_range(year, today):
    """The year's first day and its last, or today for the current year."""
    return date(year, 1, 1), (today if year == today.year else date(year, 12, 31))


def year_label(year, today):
    return f"{year} so far" if year == today.year else str(year)


def year_options(prop, today, shown=None):
    """This year back to the first year with anything recorded for the property, and the year shown."""
    first = [d for d in (Income.objects.filter(rental_unit__property=prop).aggregate(d=Min("date"))["d"],
                         Expense.objects.filter(rental_unit__property=prop).aggregate(d=Min("date"))["d"]) if d]
    start = min([d.year for d in first] + [shown or today.year, today.year])
    return [(y, year_label(y, today)) for y in range(today.year, start - 1, -1)]


def mortgage_categories(prop):
    """{category id: "Interest" / "Principal" / "Prepayment"} for the property's active mortgages."""
    parts = {}
    for m in prop.mortgages.filter(is_active=True):
        for cat_id, part in ((m.interest_category_id, "Interest"), (m.principal_category_id, "Principal"),
                             (m.prepayment_category_id, "Prepayment")):
            if cat_id:
                parts[cat_id] = part
    return parts


def is_home(prop):
    """A property with allocation rules is lived in (Foxview): it costs you, it doesn't make a loss."""
    return PropertyExpenseAllocationRule.objects.filter(property=prop, is_active=True).exists()


def _rows(totals):
    """[(name, amount)], biggest first."""
    return sorted(((n, a) for n, a in totals.items() if a), key=lambda r: -r[1])


class Cash:
    """One property's year: rent, running costs, the mortgage, what's left over, and one-time costs apart."""

    def __init__(self, prop, start, end):
        self.prop = prop
        mortgage = mortgage_categories(prop)
        self.has_mortgage = bool(mortgage) or prop.mortgages.filter(is_active=True).exists()
        months = [date(start.year, m, 1) for m in range(start.month, end.month + 1)]
        self.by_month = {m: defaultdict(lambda: ZERO) for m in months}

        rent = defaultdict(lambda: ZERO)
        for inc in Income.objects.filter(rental_unit__property=prop, date__range=(start, end)).select_related(
                "rental_unit"):
            rent[inc.rental_unit.name] += inc.amount
            self.by_month[inc.date.replace(day=1)]["rent"] += inc.amount

        running = defaultdict(lambda: ZERO)
        one_time = {}
        for exp in Expense.objects.filter(rental_unit__property=prop, date__range=(start, end)).exclude(
                category_id__in=mortgage).select_related("category", "withholding_category").order_by("date", "id"):
            month = self.by_month[exp.date.replace(day=1)]
            if exp.is_one_time:
                one_time.setdefault(exp.category.name, []).append(exp)
                month["one_time"] += exp.amount
            else:
                running[exp.category.name] += exp.amount
                month["running"] += exp.amount

        paid = defaultdict(lambda: ZERO)
        for exp in Expense.objects.filter(category_id__in=mortgage, date__range=(start, end)):
            paid[mortgage[exp.category_id]] += exp.amount
            self.by_month[exp.date.replace(day=1)]["mortgage"] += exp.amount

        self.rent_rows = _rows(rent)
        self.running_rows = _rows(running)
        self.mortgage_rows = [(part, paid[part]) for part in MORTGAGE_PARTS if paid[part]]
        self.rent = sum(rent.values(), ZERO)
        self.running = sum(running.values(), ZERO)
        self.mortgage = sum(paid.values(), ZERO)
        self.left = self.rent - self.running - self.mortgage
        self.one_time = [{"name": name, "amount": sum((e.amount for e in items), ZERO), "items": items,
                          "first": items[0].date, "last": items[-1].date,
                          "buckets": sorted({e.withholding_category.name for e in items if e.withholding_category})}
                         for name, items in sorted(one_time.items())]
        self.one_time_total = sum((o["amount"] for o in self.one_time), ZERO)

    @property
    def costs(self):
        return self.running + self.mortgage

    @property
    def empty(self):
        return not (self.rent or self.running or self.mortgage or self.one_time)

    @property
    def covered(self):
        """Rent as a percent of running costs and the mortgage, or None with no costs."""
        return round(self.rent / self.costs * 100) if self.costs > 0 else None

    def headline(self, home):
        name = self.prop.name
        if self.left >= 0:
            return f"{name} paid for itself, with this left over"
        return f"{name} cost you this, after rent" if home else f"{name} needed this from you"

    def bars(self):
        """
        The four bars as a waterfall: Rent from 0 up, Running costs and the Mortgage coming down from there, and what's
        left over (or from you) from 0. Each has `left` and `width` in percent of one shared scale, so they line up.
        """
        after_running = self.rent - self.running
        points = (ZERO, self.rent, after_running, self.left)
        lo, hi = min(points), max(points)
        span = (hi - lo) or 1

        def seg(a, b):
            return {"left": round(float((min(a, b) - lo) / span * 100), 2),
                    "width": round(float(abs(b - a) / span * 100), 2)}

        bars = [{"key": "rent", "name": "Rent", "amount": self.rent, "rows": self.rent_rows, **seg(ZERO, self.rent)},
                {"key": "running", "name": "Running costs", "amount": -self.running, "rows": self.running_rows,
                 **seg(self.rent, after_running)}]
        if self.has_mortgage or self.mortgage:
            bars.append({"key": "mortgage", "name": "Mortgage", "amount": -self.mortgage, "rows": self.mortgage_rows,
                         **seg(after_running, self.left)})
        bars.append({"key": "left", "name": "Left over" if self.left >= 0 else "From you", "amount": self.left,
                     "rows": [], **seg(ZERO, self.left)})
        zero = round(float(-lo / span * 100), 2) if lo < 0 else None
        for bar in bars:
            bar["zero"] = zero
        return bars

    def months(self):
        """Each month's rent, running costs, mortgage, left over and one-time costs, newest first."""
        rows = []
        for month, t in self.by_month.items():
            rows.append({"month": month, "rent": t["rent"], "running": t["running"], "mortgage": t["mortgage"],
                         "left": t["rent"] - t["running"] - t["mortgage"], "one_time": t["one_time"]})
        return rows[::-1]

    def chart(self):
        months = self.months()[::-1]
        return {"labels": [m["month"].strftime("%b %Y") for m in months],
                "rent": [float(m["rent"]) for m in months],
                "costs": [float(m["running"] + m["mortgage"]) for m in months],
                "left": [float(m["left"]) for m in months]}


PAYMENT_WORDS = {"MONTHLY": "a month", "BIWEEKLY": "every two weeks", "ACCEL_BIWEEKLY": "every two weeks",
                 "WEEKLY": "a week"}


def payment_words(mortgage):
    return PAYMENT_WORDS.get(mortgage.payment_frequency, mortgage.get_payment_frequency_display().lower())
