"""
Home's spending categories in groups (FF-46), under the "Left over" card.

  Over limit         any category more than 1% over its limit ("$X over"); hidden when empty
  Everyday spending  Everyday categories with a limit or with spending (bars; "no limit" as text)
  Homes              one row per property: its Home categories added up, mortgage interest and principal together
  Bills not in yet   Bill and Home categories with a limit and nothing spent this month
  The rest           folded into "N more are paid or have nothing to show. Show all"

A category appears as a row once at most: one over its limit is in Over limit only. Home categories are not rows
of their own; they are added into their property's row (and may also be over limit, or a bill not in yet).

limit_state() is the one colour rule for spending against a limit; FF-53 uses it too.
"""
from dataclasses import dataclass, field
from decimal import Decimal

from django.urls import reverse

from home.models import Category
from home.templatetags.finance_filters import format_money

ZERO = Decimal("0.00")
OVER, CLOSE, OK = "over", "close", "ok"


def limit_state(spent, limit):
    """Red only when more than 1% over the limit, amber from 90%, green below. No limit: green."""
    if not limit or limit <= 0:
        return OK
    if spent > limit * Decimal("1.01"):
        return OVER
    if spent >= limit * Decimal("0.9"):
        return CLOSE
    return OK


def _percent(spent, limit):
    if not limit or limit <= 0:
        return 0
    return max(0, min(100, round(float(spent / limit * 100))))


def _whole(amount):
    return format_money(amount, cents=False)


@dataclass
class Row:
    name: str
    spent: Decimal
    limit: Decimal
    url: str = ""
    note: str = ""

    @property
    def state(self):
        return limit_state(self.spent, self.limit)

    @property
    def percent(self):
        return _percent(self.spent, self.limit)

    @property
    def has_limit(self):
        return bool(self.limit and self.limit > 0)

    @property
    def text(self):
        if not self.has_limit:
            return f"{_whole(self.spent)}, no limit"
        return f"{_whole(self.spent)} of {_whole(self.limit)}"

    @property
    def over_text(self):
        return f"{_whole(self.spent - self.limit)} over"


@dataclass
class Groups:
    over: list = field(default_factory=list)
    everyday: list = field(default_factory=list)
    homes: list = field(default_factory=list)
    bills: list = field(default_factory=list)
    rest: list = field(default_factory=list)
    all: list = field(default_factory=list)


def build(summaries, month):
    """Groups from the page's expense summaries (after pins), each with "category", "actual" and "target"."""
    month_query = f"?month={month:%Y-%m}"
    groups = Groups()
    homes = {}  # property -> [rows]
    for summary in summaries:
        category = summary["category"]
        spent, limit = summary["actual"] or ZERO, summary["target"] or ZERO
        row = Row(category.name, spent, limit, reverse("category_expense_list", args=[category.name]) + month_query)
        groups.all.append(row)
        if category.name == "Business Expense":
            groups.rest.append(row)  # paid back; left out of the totals too
            continue
        is_home = category.group == Category.HOME and category.home_property_id
        if is_home:
            homes.setdefault(category.home_property, []).append(row)
        if row.state == OVER:
            groups.over.append(row)
        elif category.group in (Category.BILL, Category.HOME) and row.has_limit and not spent:
            groups.bills.append(row)
        elif is_home:
            pass  # in its property's row
        elif category.group == Category.EVERYDAY and (spent or row.has_limit):
            groups.everyday.append(row)
        else:
            groups.rest.append(row)

    for prop, rows in sorted(homes.items(), key=lambda item: item[0].name):
        home = Row(prop.name, sum((r.spent for r in rows), ZERO), sum((r.limit for r in rows), ZERO),
                   reverse("rental_property_detail", args=[prop.pk]) + month_query)
        mortgage = [r for r in rows if "mortgage" in r.name.lower()]
        if mortgage:
            paid, due = sum((r.spent for r in mortgage), ZERO), sum((r.limit for r in mortgage), ZERO)
            home.note = f"{prop.name} mortgage paid: {_whole(paid)} of {_whole(due)}" + (" ✓" if due and paid >= due * Decimal("0.99") else "")
        groups.homes.append(home)

    groups.over.sort(key=lambda r: -(r.spent - r.limit))
    groups.everyday.sort(key=lambda r: (not r.has_limit, -r.spent, r.name.lower()))
    groups.bills.sort(key=lambda r: -r.limit)
    groups.all.sort(key=lambda r: r.name.lower())
    return groups
