"""
The first step of the month-end close (FF-53): what needs a look before the month is locked.

    found, fine = month_check.run(month)      # month: the first of the month being closed

`found` lists what needs a look, each with a button that goes straight there (mostly Activity, FF-50, with the right
filters on); `fine` names the checks that passed. Nothing here blocks a close: what's still open when the month is
closed is saved on it (MonthEndClose.open_checks).

Checks: pay not received, buckets not funded (FF-44), rental expenses without a receipt, Miscellaneous items over
$100, categories over their limit (Home's rule, each property's mortgage as one line), possible duplicates (same date
and amount), accounts not matched with the bank since the month ended (FF-55), and investment balances not typed in
for the month's end (step 2 is where they go).
"""
from collections import defaultdict
from dataclasses import dataclass
from decimal import Decimal
from urllib.parse import urlencode

from django.db.models import Count, Q, Sum
from django.urls import reverse

from . import account_ledger, bucket_funding, months, net_worth
from .category_groups import OVER, limit_state
from .models import BankAccount, Category, Expense, Income, IncomeCategory, WithholdingCategory
from .templatetags.finance_filters import format_day, format_money

ZERO = Decimal("0.00")
MISC = "Miscellaneous"
MISC_OVER = Decimal("100")
BUSINESS_EXPENSE = "Business Expense"


@dataclass
class Found:
    key: str
    title: str
    detail: str
    button: str
    url: str

    def as_saved(self):
        """What's kept on a closed month."""
        return {"key": self.key, "title": self.title, "detail": self.detail}


def _money(amount):
    return format_money(amount, cents=amount != amount.to_integral_value())


def _whole(amount):
    return format_money(amount, cents=False)


def _names(names, shown=3):
    """'A, B, C and 2 more'."""
    names = list(names)
    if len(names) <= shown:
        return ", ".join(names[:-1]) + (" and " if len(names) > 1 else "") + names[-1] if names else ""
    return ", ".join(names[:shown]) + f" and {len(names) - shown} more"


def _plural(n, one, many=None):
    return f"{n} {one if n == 1 else (many or one + 's')}"


def _activity(month, **query):
    """Activity (FF-50) for the month with filters set. Lists are repeated keys (cat=e1&cat=e2)."""
    return reverse("dashboard") + "?" + urlencode({"month": f"{month:%Y-%m}", **query}, doseq=True)


# ---------------------------------------------------------------- the checks
def pay(month, last):
    """Income categories with a monthly target that got less than it."""
    expected = received = ZERO
    short = []
    got = dict(Income.objects.filter(date__range=(month, last)).values("income_category")
               .annotate(total=Sum("amount")).values_list("income_category", "total"))
    for category in IncomeCategory.objects.filter(is_archived=False, monthly_target__gt=0).order_by("name"):
        came = Decimal(got.get(category.pk) or 0)
        expected += category.monthly_target
        received += min(came, category.monthly_target)
        if came < category.monthly_target:
            short.append((category, category.monthly_target - came))
    missing = expected - received
    if not short:
        return "All the income you expect arrived" if expected else None
    detail = f"{_whole(received)} of {_whole(expected)} received; " + _names(
        f"{c.name} {_whole(amount)}" for c, amount in short)
    return Found("pay", f"{_whole(missing)} of expected income hasn't arrived", detail, "Look at income",
                 _activity(month, type="income"))


def buckets(month, last):
    """FF-44's list: buckets with a monthly target that weren't fully funded this month."""
    targeted = list(WithholdingCategory.objects.filter(is_archived=False, monthly_target__gt=0)
                    .select_related("account").order_by("name"))
    if not targeted:
        return None
    rows = bucket_funding.rows(targeted, month)
    short = [r for r in rows if r.to_fund > 0]
    if not short:
        return "Every bucket got its monthly amount"
    done = len(rows) - len(short)
    detail = (_plural(done, "is done", "are done") if done else "None are done yet") + "; " + _names(
        r.bucket.name for r in short)
    return Found("buckets", f"{_plural(len(short), 'bucket')} not funded, {_whole(sum(r.to_fund for r in short))}",
                 detail, "Fund buckets", reverse("withholding_overview") + f"?month={month:%Y-%m}")


def receipts(month, last):
    """Expenses on a rental unit with no receipt attached."""
    rental = Expense.objects.filter(date__range=(month, last), rental_unit__isnull=False)
    if not rental.exists():
        return None
    missing = list(rental.annotate(n=Count("attachments")).filter(n=0)
                   .select_related("rental_unit").order_by("date", "id"))
    if not missing:
        return "Every rental expense has a receipt"
    properties = sorted({e.rental_unit.property_id for e in missing})
    return Found("receipts", f"{_plural(len(missing), 'rental expense')} without a receipt",
                 _names(dict.fromkeys(e.vendor_name for e in missing)), "Add receipts",
                 _activity(month, type="spending", receipt="no", unit=[f"p{p}" for p in properties]))


def miscellaneous(month, last):
    """Miscellaneous items over $100: they probably belong in a real category."""
    misc = Category.objects.filter(name=MISC).first()
    if not misc:
        return None
    items = list(Expense.objects.filter(date__range=(month, last), category=misc, amount__gt=MISC_OVER)
                 .order_by("-amount", "id"))
    if not items:
        return f"No {MISC} item over $100"
    total = sum((e.amount for e in items), ZERO)
    return Found("misc", f"{_plural(len(items), MISC + ' item', MISC + ' items')} over $100",
                 f"{_whole(total)}: " + _names(dict.fromkeys(e.vendor_name for e in items)), "Sort them",
                 _activity(month, cat=f"e{misc.pk}", min="100.01"))


def over_limit(month, last):
    """Categories over their limit by Home's rule (more than 1%); a property's mortgage lines count as one."""
    spent = dict(Expense.objects.filter(date__range=(month, last)).values("category")
                 .annotate(total=Sum("amount")).values_list("category", "total"))
    lines = {}  # label -> [spent, limit, [category ids]]
    for category in (Category.objects.filter(is_archived=False, monthly_limit__gt=0)
                     .exclude(name=BUSINESS_EXPENSE).select_related("home_property")):
        label = category.name
        if category.group == Category.HOME and category.home_property_id and "mortgage" in category.name.lower():
            label = f"{category.home_property.name} mortgage"
        line = lines.setdefault(label, [ZERO, ZERO, []])
        line[0] += Decimal(spent.get(category.pk) or 0)
        line[1] += category.monthly_limit
        line[2].append(category.pk)
    if not lines:
        return None
    over = sorted(((label, s - limit, ids) for label, (s, limit, ids) in lines.items()
                   if limit_state(s, limit) == OVER), key=lambda o: -o[1])
    if not over:
        return "No category is over its limit"
    total = sum((o[1] for o in over), ZERO)
    return Found("over", f"{_plural(len(over), 'category', 'categories')} over limit, {_whole(total)}",
                 _names(f"{label} {_whole(amount)}" for label, amount, _ in over), "Look",
                 _activity(month, type="spending", cat=[f"e{i}" for _, _, ids in over for i in ids]))


def duplicates(month, last):
    """Two or more expenses, or two or more income rows, on the same day for the same amount."""
    pairs = []
    for model, kind, name_of in ((Expense, "expense", lambda e: e.vendor_name),
                                 (Income, "income", lambda i: i.income_category.name if i.income_category else "Income")):
        same = (model.objects.filter(date__range=(month, last)).values("date", "amount")
                .annotate(n=Count("id")).filter(n__gt=1).order_by("date", "amount"))
        for group in same:
            rows = model.objects.filter(date=group["date"], amount=group["amount"])
            if kind == "income":
                rows = rows.select_related("income_category")
            names = list(dict.fromkeys(name_of(r) for r in rows))
            pairs.append((group["date"], group["amount"], group["n"], names))
    if not pairs:
        return "No two transactions share a date and amount"
    pairs.sort(key=lambda p: (p[0], p[1]))
    times = {2: "twice", 3: "three times"}

    def say(p):
        day, amount, n, names = p
        return f"{' / '.join(names)}, {_money(amount)}, {times.get(n, f'{n} times')} on {format_day(day)}"

    detail = "; ".join(say(p) for p in pairs[:2]) + (f"; and {len(pairs) - 2} more" if len(pairs) > 2 else "")
    first_day, first_amount = pairs[0][0], pairs[0][1]
    url = _activity(month, q=str(first_amount)) if len(pairs) == 1 else _activity(
        month, when="custom", **{"from": first_day.isoformat(), "to": first_day.isoformat()})
    return Found("duplicates", _plural(len(pairs), "possible duplicate"), detail, "Compare", url)


def bank_match(month, last):
    """Accounts that follow their transactions but haven't been matched with the bank (Reconcile) since the month
    ended. A match on or after the last day means the books agreed with the bank by then. Investments are left to
    their own check: their month-end balance is typed in on the Totals step."""
    tracked = [a for a in BankAccount.objects.filter(is_active=True, labels_only=False,
                                                    balance_tracking_enabled=True).order_by("name")
               if a.balance_tracking_start_date and a.balance_tracking_start_date <= last
               and net_worth.kind(a) != net_worth.INVESTMENT]
    if not tracked:
        return None
    unmatched = [a for a in tracked if not a.last_matched_on or a.last_matched_on < last]
    if not unmatched:
        return "Account balances match the bank"
    detail = _names(f"{a.name} ({'matched ' + format_day(a.last_matched_on) if a.last_matched_on else 'never matched'})"
                    for a in unmatched)
    url = (reverse("bank_account_detail", args=[unmatched[0].pk]) if len(unmatched) == 1
           else reverse("bank_accounts"))
    return Found("bank", f"{_plural(len(unmatched), 'account')} not checked against the bank since "
                         f"{format_day(last)}", detail, "Reconcile", url)


def investment_up_to_date(account, last):
    """Was the balance checked on or after `last`: matched with the statement for an account that follows its
    transactions, typed in for one that doesn't?"""
    checked = account.last_matched_on if account_ledger.is_tracked(account) else account.last_updated
    return bool(checked and checked >= last)


def investments(month, last):
    """Investments move with the market, which no transaction shows: each one's month-end balance is typed in on the
    Totals step. Out of date until that's done (or the account was matched or updated after the month ended)."""
    accounts = [a for a in BankAccount.objects.filter(is_active=True, labels_only=False).order_by("name")
                if net_worth.kind(a) == net_worth.INVESTMENT]
    if not accounts:
        return None
    stale = [a for a in accounts if not investment_up_to_date(a, last)]
    if not stale:
        return f"Investment balances are up to date for {format_day(last)}"
    return Found("investments", f"{_plural(len(stale), 'investment balance')} to type in for {format_day(last)}",
                 _names(a.name for a in stale), "Type them in",
                 reverse("month_end_wizard") + f"?step=totals&month={month:%Y-%m}#investments")


CHECKS = (pay, buckets, receipts, miscellaneous, over_limit, duplicates, bank_match, investments)


def run(month):
    """(found, fine): what needs a look, and what passed. Checks with nothing to look at are left out."""
    last = months.last_day(month)
    found, fine = [], []
    for check in CHECKS:
        result = check(month, last)
        if isinstance(result, Found):
            found.append(result)
        elif result:
            fine.append(result)
    return found, fine
