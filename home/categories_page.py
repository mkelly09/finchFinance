"""The "Categories and limits" page (FF-63): Spending, Income and Buckets tabs.

Spending is in FF-46's groups: Everyday, one group per property (its Home categories), Bills, Other. Each row
has the limit in a box and the 3-month average beside it (home/limits.py). Income rows have the monthly
target and the average received; bucket rows the monthly target and what's in the bucket now.
Archived ones sit in a folded card at the end of each tab.
"""
import json
from dataclasses import dataclass, field
from decimal import Decimal

from . import buckets, limits
from .models import Category, IncomeCategory, UserProfile, WithholdingCategory
from .templatetags.finance_filters import format_money

ZERO = Decimal("0.00")


def box_value(amount):
    """What the limit box shows: "$1,000", "$12.50", or empty for no limit."""
    if amount is None or amount <= 0:
        return ""
    return format_money(amount, cents=amount != amount.to_integral_value())


@dataclass
class Row:
    kind: str           # "expense", "income" or "bucket"
    item: object
    amount: Decimal     # the limit or target in the box (None for none)
    second: Decimal     # the average, or a bucket's balance
    pinned: bool = False

    @property
    def over(self):
        return self.kind == "expense" and limits.is_over(self.second, self.amount)

    @property
    def state(self):
        """"over", "under" or "" with its text, for spending rows (limits.compare)."""
        return limits.compare(self.second, self.amount) if self.kind == "expense" else ("", "")

    @property
    def box(self):
        return box_value(self.amount)

    @property
    def fields(self):
        """The edit pop-up's fields for this row, as JSON for the page's script."""
        item = self.item

        def text(value):
            return "" if value is None else str(value)

        out = {"id": item.pk, "name": item.name, "pinned": self.pinned}
        if self.kind == "expense":
            out.update(monthly_limit=text(item.monthly_limit), group=item.group,
                       home_property=text(item.home_property_id),
                       savings_target_per_paycheque=text(item.savings_target_per_paycheque))
        elif self.kind == "income":
            out.update(monthly_target=text(item.monthly_target), taxable_default=item.taxable_default,
                       default_rental_unit=text(item.default_rental_unit_id))
        else:
            out.update(account=text(item.account_id), monthly_target=text(item.monthly_target),
                       target_amount=text(item.target_amount),
                       next_due_date=item.next_due_date.isoformat() if item.next_due_date else "")
        return json.dumps(out)

    @property
    def suggestion(self):
        return limits.suggested_limit(self.second) if self.kind == "expense" else ZERO


@dataclass
class Group:
    key: str
    name: str
    rows: list = field(default_factory=list)
    open: bool = False

    @property
    def over_count(self):
        return sum(1 for r in self.rows if r.over)


def _pins(user):
    try:
        profile = user.profile
    except (UserProfile.DoesNotExist, AttributeError):
        return set(), set(), set()
    return (set(profile.pinned_categories.values_list("id", flat=True)),
            set(profile.pinned_income_categories.values_list("id", flat=True)),
            set(profile.pinned_withholding_categories.values_list("id", flat=True)))


def build(user, today=None):
    pinned_expense, pinned_income, pinned_bucket = _pins(user)
    spent = limits.spending_averages(today)
    received = limits.income_averages(today)

    # Spending, in FF-46's groups
    everyday = Group("everyday", "Everyday", open=True)
    bills, other = Group("bill", "Bills"), Group("other", "Other")
    homes = {}
    expense_archived = []
    for category in Category.objects.select_related("home_property").order_by("name"):
        row = Row("expense", category, category.monthly_limit, spent.get(category.pk, ZERO),
                  category.pk in pinned_expense)
        if category.is_archived:
            expense_archived.append(row)
        elif category.group == Category.HOME and category.home_property_id:
            prop = category.home_property
            homes.setdefault(prop.pk, Group(f"home-{prop.pk}", prop.name)).rows.append(row)
        elif category.group == Category.EVERYDAY:
            everyday.rows.append(row)
        elif category.group == Category.BILL:
            bills.rows.append(row)
        else:
            other.rows.append(row)
    spending = [everyday, *sorted(homes.values(), key=lambda g: g.name), bills, other]

    # Income
    income = Group("income", "Income", open=True)
    income_archived = []
    for category in IncomeCategory.objects.select_related("default_rental_unit__property").order_by("name"):
        row = Row("income", category, category.monthly_target, received.get(category.pk, ZERO),
                  category.pk in pinned_income)
        (income_archived if category.is_archived else income.rows).append(row)

    # Buckets, one group per account
    balances = buckets.balances()
    by_account, bucket_archived = {}, []
    for bucket in WithholdingCategory.objects.select_related("account").order_by("account__name", "name"):
        row = Row("bucket", bucket, bucket.monthly_target, balances.get(bucket.pk, ZERO), bucket.pk in pinned_bucket)
        if bucket.is_archived:
            bucket_archived.append(row)
        else:
            by_account.setdefault(bucket.account_id, Group(f"acct-{bucket.account_id}", bucket.account.name,
                                                           open=True)).rows.append(row)

    return {
        "spending": [g for g in spending if g.rows],
        "income": [income] if income.rows else [],
        "buckets": list(by_account.values()),
        "archived": {"expense": expense_archived, "income": income_archived, "bucket": bucket_archived},
        "months": limits.finished_months(today),
    }


def set_pin(user, kind, item, pinned):
    """Pin or unpin a category on this user's Home (pins show only those; none pinned shows all)."""
    profile, _ = UserProfile.objects.get_or_create(user=user)
    field_name = {"expense": "pinned_categories", "income": "pinned_income_categories",
                  "bucket": "pinned_withholding_categories"}[kind]
    getattr(profile, field_name).add(item) if pinned else getattr(profile, field_name).remove(item)
