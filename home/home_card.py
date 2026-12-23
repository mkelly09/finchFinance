"""
Home's top card (FF-42): the lists behind each part of "Left over".

category_progress (home/views.py) works out the totals, as before. While it does, it hands each category,
income category and bucket that counts to a Collector, so every list here adds up to its total. It does so
before pinned categories are filtered out, so pins never shorten a list.
"""
from dataclasses import dataclass, field
from decimal import Decimal

from django.urls import reverse

from home.templatetags.finance_filters import format_money

ZERO = Decimal("0.00")
FIRST = 6  # rows shown before "Show N more", so a list is about as tall as the card


@dataclass
class Line:
    name: str
    detail: str
    amount: Decimal
    url: str = ""
    category_id: int = 0   # Left to spend: the category that can be ticked as done (FF-43)
    done: bool = False     # ticked: amount is 0 and `freed` moved to Left over
    freed: Decimal = ZERO


@dataclass
class Part:
    key: str
    label: str
    total: Decimal
    note: str
    lines: list = field(default_factory=list)
    signed: bool = False  # Left over: lines are added and taken away

    # How the list is shown: the biggest open rows first, the rest behind "Show N more", and the
    # categories ticked as done (FF-43) folded into one row at the bottom. `lines` stays the whole list.
    @property
    def open_lines(self):
        return [l for l in self.lines if not l.done]

    @property
    def first_lines(self):
        return self.open_lines[:FIRST]

    @property
    def more_lines(self):
        return self.open_lines[FIRST:]

    @property
    def done_lines(self):
        return [l for l in self.lines if l.done]

    @property
    def done_total(self):
        return sum((l.freed for l in self.done_lines), ZERO)


class Collector:
    def __init__(self, month):
        self.month = f"{month:%Y-%m}"
        self.spent, self.to_spend, self.set_aside, self.to_set_aside = [], [], [], []
        self.received, self.expected = [], []

    def _url(self, name, *args):
        return reverse(name, args=args) + f"?month={self.month}"

    def category(self, category, limit, spent, from_buckets=ZERO, done=False):
        """A spending category as the totals count it: Business Expense and bucket-paid spending left out."""
        limit = limit or ZERO
        url = self._url("category_expense_list", category.name)
        if spent:
            detail = f"of {format_money(limit)}" if limit > 0 else "No limit set"
            if from_buckets:
                detail += f", and {format_money(from_buckets)} paid from a bucket, not counted"
            self.spent.append(Line(category.name, detail, spent, url))
        if spent < limit:
            detail = f"{format_money(spent)} spent of {format_money(limit)}" if spent else f"Nothing spent of {format_money(limit)}"
            room = limit - spent
            if done:
                self.to_spend.append(Line(category.name, detail, ZERO, url, category.id, True, room))
            else:
                self.to_spend.append(Line(category.name, detail, room, url, category.id))

    def income(self, income_category, target, received):
        url = self._url("income_category_income_list", income_category.id)
        if received:
            self.received.append(Line(income_category.name, "Received", received, url))
        if target > 0 and received < target:
            detail = f"{format_money(received)} of {format_money(target)} in" if received else "Expected, not in yet"
            self.expected.append(Line(income_category.name, detail, target - received, url))

    def jenna(self, received, expected):
        if received:
            self.received.append(Line("Jenna’s share", "Transfers from Jenna", received))
        if expected:
            self.expected.append(Line("Jenna’s share", "Expected, not in yet", expected))

    def bucket(self, bucket, monthly_target, deposited, to_fund):
        url = self._url("withholding_category_detail", bucket.id)
        if deposited:
            detail = "Fully funded" if deposited >= monthly_target else f"of {format_money(monthly_target)}"
            self.set_aside.append(Line(bucket.name, detail, deposited, url))
        if to_fund > 0:
            detail = f"{format_money(deposited)} already in" if deposited > 0 else "Nothing in yet"
            self.to_set_aside.append(Line(bucket.name, detail, to_fund, url))

    def parts(self, money_in, spent, to_spend, set_aside, to_set_aside, left_over):
        """The six parts, each with its list. The totals are the view's own, unchanged."""
        biggest = lambda lines: sorted(lines, key=lambda l: (l.done, -(l.amount + l.freed), l.name.lower()))
        return [
            Part("spent", "Spent", spent,
                 "Spending this month in categories with a limit, biggest first. Business Expense and bills paid "
                 "from a bucket are left out.", biggest(self.spent)),
            Part("to-spend", "Left to spend", to_spend,
                 "What each category's limit still allows this month. Tick a category when you're done with it "
                 "this month: its unspent money moves to Left over.", biggest(self.to_spend)),
            Part("set-aside", "Set aside", set_aside,
                 "Money already moved into buckets this month.", sorted(self.set_aside, key=lambda l: l.name.lower())),
            Part("to-set-aside", "Still to set aside", to_set_aside,
                 "What each bucket still needs this month.", biggest(self.to_set_aside)),
            Part("left-over", "Left over", left_over, "How the number is worked out.", [
                Line("Money in this month", "Received and still expected", money_in),
                Line("Spent", "", -spent),
                Line("Left to spend", "", -to_spend),
                Line("Set aside", "", -set_aside),
                Line("Still to set aside", "", -to_set_aside),
            ], signed=True),
            Part("money-in", "Money in this month", money_in,
                 "What has come in, then what is still expected.", biggest(self.received) + biggest(self.expected)),
        ]
