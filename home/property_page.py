"""The property page (FF-61): is the rental paying its way?

The Cash tab splits a year into Rent, Running costs and the Mortgage, so the answer on top is what's left over (or what
it took from you) after all three. Expenses ticked "One-time cost" (a roof) are shown apart, underneath.

Display only: the tax summary, its export and every other total count one-time costs and mortgage principal exactly
as before.
"""
from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal
from urllib.parse import urlencode

from django.db.models import Max, Min
from django.urls import reverse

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


def transactions_url(start, end, **filters):
    """The Activity list (FF-50) filtered to these transactions: cat=e<id>, unit=u<id> or p<id>, type."""
    query = [("from", start.isoformat()), ("to", end.isoformat())]
    for key, values in filters.items():
        query += [(key, v) for v in (values if isinstance(values, list) else [values])]
    return reverse("dashboard") + "?" + urlencode(query)


def _rows(totals, links):
    """[(name, amount, url)], biggest first."""
    return sorted(((n, a, links[n]) for n, a in totals.items() if a), key=lambda r: -r[1])


class Cash:
    """One property's year: rent, running costs, the mortgage, what's left over, and one-time costs apart."""

    def __init__(self, prop, start, end):
        self.prop = prop
        mortgage = mortgage_categories(prop)
        self.has_mortgage = bool(mortgage) or prop.mortgages.filter(is_active=True).exists()
        months = [date(start.year, m, 1) for m in range(start.month, end.month + 1)]
        self.by_month = {m: defaultdict(lambda: ZERO) for m in months}

        def link(**filters):
            return transactions_url(start, end, **filters)

        rent, rent_links = defaultdict(lambda: ZERO), {}
        for inc in Income.objects.filter(rental_unit__property=prop, date__range=(start, end)).select_related(
                "rental_unit"):
            rent[inc.rental_unit.name] += inc.amount
            rent_links[inc.rental_unit.name] = link(type="income", unit=f"u{inc.rental_unit_id}")
            self.by_month[inc.date.replace(day=1)]["rent"] += inc.amount

        running, running_links = defaultdict(lambda: ZERO), {}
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
            running_links[exp.category.name] = link(type="spending", cat=f"e{exp.category_id}", unit=f"p{prop.pk}")

        paid = defaultdict(lambda: ZERO)
        for exp in Expense.objects.filter(category_id__in=mortgage, date__range=(start, end)):
            paid[mortgage[exp.category_id]] += exp.amount
            self.by_month[exp.date.replace(day=1)]["mortgage"] += exp.amount
        part_cats = defaultdict(list)
        for cat_id, part in mortgage.items():
            part_cats[part].append(f"e{cat_id}")

        self.rent_rows = _rows(rent, rent_links)
        self.running_rows = _rows(running, running_links)
        self.mortgage_rows = [(part, paid[part], link(type="spending", cat=part_cats[part]))
                              for part in MORTGAGE_PARTS if paid[part]]
        self.rent = sum(rent.values(), ZERO)
        self.running = sum(running.values(), ZERO)
        self.mortgage = sum(paid.values(), ZERO)
        self.left = self.rent - self.running - self.mortgage
        self.one_time = [{"name": name, "amount": sum((e.amount for e in items), ZERO), "items": items,
                          "first": items[0].date, "last": items[-1].date, "url": running_links[name],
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


# ----- The mortgage tab: the balance so far and where it's going -----

PER_YEAR = {"MONTHLY": 12, "BIWEEKLY": 26, "ACCEL_BIWEEKLY": 26, "WEEKLY": 52}
COMPOUNDS = {"SEMI_ANNUAL": 2, "MONTHLY": 12, "ANNUAL": 1}


def period_rate(mortgage):
    """Interest per payment, from the yearly rate and how often it compounds (twice a year in Canada)."""
    rate = float(mortgage.interest_rate_percent or 0) / 100
    per_year = PER_YEAR.get(mortgage.payment_frequency, 12)
    compounds = COMPOUNDS.get(mortgage.compounding_frequency)
    return (1 + rate / compounds) ** (compounds / per_year) - 1 if compounds else rate / per_year


def next_payment(day, per_year):
    if per_year == 12:
        total = day.year * 12 + day.month   # the next month, on the same day (28th at most)
        return date(total // 12, total % 12 + 1, min(day.day, 28))
    return day + timedelta(days=365 // per_year)   # 14 days, or 7


def project(balance, rate, payment, per_year, last_paid, years=40):
    """
    Each payment after `last_paid` until the balance reaches 0: ([(date, balance after)], interest paid on the way).
    ([], None) when the payment doesn't cover the interest. Same sums as static/js/property-page.js.
    """
    if payment <= balance * rate:
        return [], None
    points, interest, day = [], 0.0, last_paid
    while balance > 0.005 and len(points) < years * per_year:
        day = next_payment(day, per_year)
        owed = balance * rate
        balance = max(0.0, balance - (payment - owed))
        interest += owed
        points.append((day, round(balance, 2)))
    return points, interest


def month_ends(points):
    """{first of the month: balance at its end} from dated balances."""
    ends = {}
    for day, balance in points:
        ends[day.replace(day=1)] = balance
    return ends


def _months_between(a, b):
    return (b.year - a.year) * 12 + b.month - a.month


def _span(n):
    """23 -> "1 year and 11 months"."""
    years, months = divmod(n, 12)
    parts = []
    if years:
        parts.append(f"{years} year{'s' if years != 1 else ''}")
    if months:
        parts.append(f"{months} month{'s' if months != 1 else ''}")
    return " and ".join(parts) or "under a month"


class MortgagePlan:
    """One mortgage's balance month by month since payments were recorded, and at today's payments until it's paid."""

    def __init__(self, mortgage, today):
        self.mortgage = mortgage
        self.per_year = PER_YEAR.get(mortgage.payment_frequency, 12)
        self.rate = period_rate(mortgage)
        self.payment = float(mortgage.regular_payment_amount or 0)
        self.balance = mortgage.principal_balance_as_of(today)
        cats = mortgage.principal_categories()
        paid = Expense.objects.filter(category__in=cats, date__lte=today).aggregate(first=Min("date"), last=Max("date"))
        first = paid["first"] or mortgage.tracking_start_date or mortgage.origination_date or today
        month = (first.replace(day=1) - timedelta(days=1)).replace(day=1)   # from the balance before the first payment
        if mortgage.origination_date:
            month = max(month, mortgage.origination_date.replace(day=1))

        self.history = []
        while month <= today.replace(day=1):
            total = month.year * 12 + month.month
            month_end = date(total // 12, total % 12 + 1, 1) - timedelta(days=1)
            balance = mortgage.principal_balance_as_of(min(month_end, today))
            if balance is not None:
                self.history.append((month, float(balance)))
            month = month_end + timedelta(days=1)

        self.points, self.interest_left = [], None
        if self.balance is not None and self.payment and mortgage.interest_rate_percent is not None:
            self.points, self.interest_left = project(float(self.balance), self.rate, self.payment, self.per_year,
                                                      paid["last"] or today)
        self.paid_off = self.points[-1][0] if self.points and self.points[-1][1] == 0 else None
        self.months_left = _months_between(today, self.paid_off) if self.paid_off else None
        self.left_words = _span(self.months_left) if self.months_left is not None else None
        self.last_paid = paid["last"] or today

        start = mortgage.amortization_start_date
        self.schedule_end = None
        if start and mortgage.amortization_years_total:
            total = start.year * 12 + start.month - 1 + mortgage.amortization_years_total * 12 \
                + (mortgage.amortization_months_extra or 0)
            self.schedule_end = date(total // 12, total % 12 + 1, 1)
        self.ahead = _months_between(self.paid_off, self.schedule_end) if self.paid_off and self.schedule_end else None
        self.ahead_words = _span(abs(self.ahead)) if self.ahead else None
        self.term_ends = mortgage.term_end_date if mortgage.term_end_date and mortgage.term_end_date > today else None

    def chart(self):
        """Labels for every month from the first recorded one to the payoff, the actual balance, and the expected one."""
        ends = month_ends(self.points)
        past = [m for m, _ in self.history]
        future = sorted(m for m in ends if not past or m > past[-1])
        labels = past + future
        actual = [b for _, b in self.history] + [None] * len(future)
        expected = [None] * len(past) + [ends[m] for m in future]
        if past and future:
            expected[len(past) - 1] = actual[len(past) - 1]   # the dashed line starts where the solid one ends
        return {"labels": [m.strftime("%b %Y") for m in labels], "actual": actual, "expected": expected,
                "past": len(past), "rate": self.rate, "per_year": self.per_year, "payment": self.payment,
                "balance": float(self.balance) if self.balance is not None else None,
                "last_paid": self.last_paid.isoformat(), "interest_left": self.interest_left,
                "paid_off": self.paid_off.isoformat() if self.paid_off else None}
