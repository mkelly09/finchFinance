"""
One list of transactions with search and filters (FF-50), shared by Activity and the account page (FF-55).

    tx = transaction_list.build(request.GET, month)       # month: the first of the selected month
    tx = transaction_list.build(request.GET, month, account=account)   # locked to one account (FF-55)
    tx.rows        the rows to show, sorted (a page of them when the range is long)
    tx.count       how many match;  tx.spent / tx.money_in: totals of what matches
    tx.filters     what was asked for, to draw the filter bar and its tags

Filtering runs in the database, so it works over all years, and everything lives in the address (?q=&type=...), so
Back, refresh and bookmarks work. Rows are expenses, income and transfers; a split transfer is one row (its parts
open in the edit pop-up). Transfers count in neither total, and Business Reimbursement stays out of money in, as on the
rest of the site (home/month_totals.py).

Locked to an account, amounts are signed by what they do to it, balance adjustments are listed too, and each row
gets the running balance after it (tx.balances), worked back from the live balance as home/account_ledger.py does.
A running balance only means something over every row in date order, so it's left out when sorted another way, or
when a search or any filter but the dates is on.
"""
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal, InvalidOperation

from django.db.models import Count, Q, Sum
from django.urls import reverse

from . import account_ledger, months
from .models import BalanceAdjustment, Expense, Income, Transfer
from .month_totals import BUSINESS_REIMBURSEMENT

ZERO = Decimal("0.00")
PAGE = 100

TYPES = {"all": "All", "spending": "Spending", "income": "Income", "transfers": "Transfers"}
WHEN = {"month": "Selected month", "3m": "Last 3 months", "year": "This year", "all": "All time",
        "custom": "Custom"}
SORTS = {"newest": "Newest", "oldest": "Oldest", "largest": "Largest", "name": "Name"}
RECEIPT = {"": "Any", "yes": "Has receipt", "no": "No receipt"}
ENTERED = {"": "Any", "imported": "Imported", "typed": "Typed in"}
TAXABLE = {"": "Any", "yes": "Taxable", "no": "Not taxable"}

# The ?query names this list reads. Other values on the page (month, added, ...) are left alone.
KEYS = ("q", "type", "when", "from", "to", "cat", "not", "acc", "min", "max", "unit", "bucket", "receipt",
        "entered", "taxable", "vendor", "sort", "show")


def _date(text):
    try:
        return date.fromisoformat((text or "").strip())
    except ValueError:
        return None


def _money(text):
    try:
        value = Decimal((text or "").replace("$", "").replace(",", "").strip())
    except InvalidOperation:
        return None
    return value if value.is_finite() else None


def _ids(values, prefix=""):
    """['e12', 'e3', 'x'] with prefix 'e' -> {12, 3}."""
    out = set()
    for v in values:
        if v.startswith(prefix) and v[len(prefix):].isdigit():
            out.add(int(v[len(prefix):]))
    return out


@dataclass
class Filters:
    month: date
    q: str = ""
    type: str = "all"
    when: str = "month"
    start: date = None          # custom range
    end: date = None
    cats: list = field(default_factory=list)      # "e<id>" expense category, "i<id>" income source
    leave_out: bool = False                       # leave those categories out instead
    accounts: set = field(default_factory=set)
    min: Decimal = None
    max: Decimal = None
    units: list = field(default_factory=list)     # "p<id>" a whole property, "u<id>" one unit
    buckets: set = field(default_factory=set)
    receipt: str = ""
    entered: str = ""
    taxable: str = ""
    vendor: str = ""            # a vendor's name (FF-66): every spelling joined to it (FF-15)
    sort: str = "newest"
    show: int = PAGE
    account: object = None      # the account page's own account (FF-55): every row touches it
    bucket: object = None       # the bucket page's own bucket (FF-65): every row moves its money

    @classmethod
    def from_query(cls, query, month, account=None, bucket=None):
        def one(key, choices, default):
            value = (query.get(key) or "").strip()
            return value if value in choices else default
        start, end = _date(query.get("from")), _date(query.get("to"))
        when = one("when", WHEN, "month")
        if (start or end) and "when" not in query:
            when = "custom"
        try:
            show = max(PAGE, int(query.get("show") or PAGE))
        except ValueError:
            show = PAGE
        accounts = {account.pk} if account else _ids(query.getlist("acc"))
        return cls(account=account, bucket=bucket,
            month=month, q=(query.get("q") or "").strip()[:100], type=one("type", TYPES, "all"), when=when,
            start=start, end=end, cats=[c for c in query.getlist("cat") if c[:1] in "ei" and c[1:].isdigit()],
            leave_out=query.get("not") == "1", accounts=accounts,
            min=_money(query.get("min")), max=_money(query.get("max")),
            units=[u for u in query.getlist("unit") if u[:1] in "pu" and u[1:].isdigit()],
            buckets={bucket.pk} if bucket else _ids(query.getlist("bucket")), receipt=one("receipt", RECEIPT, ""),
            entered=one("entered", ENTERED, ""), taxable=one("taxable", TAXABLE, ""),
            vendor=" ".join((query.get("vendor") or "").split())[:100],
            sort=one("sort", SORTS, "newest"), show=show,
        )

    # ----- the date range -----
    @property
    def dates(self):
        """(first, last) day shown; either may be None for all time or an open custom range."""
        m = self.month
        if self.when == "month":
            return m, months.last_day(m)
        if self.when == "3m":
            return months.shift(m, -2), months.last_day(m)
        if self.when == "year":
            return date(m.year, 1, 1), date(m.year, 12, 31)
        if self.when == "custom":
            return self.start, self.end
        return None, None

    @property
    def is_one_month(self):
        return self.when == "month"

    # ----- which kinds of row can match -----
    def kinds(self):
        kinds = {"all": {"expense", "income", "transfer"}, "spending": {"expense"}, "income": {"income"},
                 "transfers": {"transfer"}}[self.type]
        if self.account and self.type == "all" and not (self.cats and not self.leave_out) and self.entered != "imported":
            kinds.add("adjustment")     # typed in by hand, and with no category, unit, bucket or receipt
        if self.cats and not self.leave_out:
            kinds &= {k for k, p in (("expense", "e"), ("income", "i")) if any(c[0] == p for c in self.cats)}
        if self.units:
            kinds &= {"expense", "income"}
        if self.buckets:
            kinds &= {"expense", "transfer"}
        if self.receipt:
            kinds &= {"expense"}
        if self.taxable:
            kinds &= {"income"}
        if self.vendor:
            kinds &= {"expense"}
        return kinds

    @property
    def active(self):
        """Is any filter on (besides the month, search and sort)? An account page's own account doesn't count."""
        return bool(self.when != "month" or self.narrows)

    @property
    def narrows(self):
        """Is a filter on that leaves some of the date range's rows out?"""
        return bool(self.type != "all" or self.cats or (self.accounts and not self.account) or self.min is not None
                    or self.max is not None or self.units or (self.buckets and not self.bucket) or self.receipt or self.entered
                    or self.taxable or self.vendor)

    @property
    def runs(self):
        """Can rows show a running balance? Only every row of the account, in date order."""
        return bool(self.account and account_ledger.is_tracked(self.account) and self.sort in ("newest", "oldest")
                    and not self.q and not self.narrows)


def _common(qs, f, account_q):
    first, last = f.dates
    if first:
        qs = qs.filter(date__gte=first)
    if last:
        qs = qs.filter(date__lte=last)
    if f.accounts:
        qs = qs.filter(account_q)
    if f.min is not None:
        qs = qs.filter(amount__gte=f.min)
    if f.max is not None:
        qs = qs.filter(amount__lte=f.max)
    if f.entered:
        qs = qs.filter(import_batch__isnull=(f.entered == "typed"))
    return qs


def _search_amount(q):
    value = _money(q)
    return value if value is not None and value >= 0 else None


def _units_q(f):
    q = Q()
    for u in f.units:
        q |= Q(rental_unit__property_id=int(u[1:])) if u[0] == "p" else Q(rental_unit_id=int(u[1:]))
    return q


def expenses(f):
    qs = _common(Expense.objects.all(), f, Q(bank_account_id__in=f.accounts))
    cats = _ids(f.cats, "e")
    if f.cats:
        qs = qs.exclude(category_id__in=cats) if f.leave_out else qs.filter(category_id__in=cats)
    if f.units:
        qs = qs.filter(_units_q(f))
    if f.buckets:
        qs = qs.filter(withholding_category_id__in=f.buckets)
    if f.vendor:
        qs = qs.filter(vendor__name__iexact=f.vendor)
    if f.receipt:
        qs = qs.annotate(receipts=Count("attachments")).filter(
            **({"receipts__gt": 0} if f.receipt == "yes" else {"receipts": 0}))
    if f.q:
        match = (Q(vendor_name__icontains=f.q) | Q(notes__icontains=f.q) | Q(category__name__icontains=f.q)
                 | Q(vendor__name__icontains=f.q))
        amount = _search_amount(f.q)
        if amount is not None:
            match |= Q(amount=amount)
        qs = qs.filter(match)
    return qs


def incomes(f):
    qs = _common(Income.objects.all(), f, Q(bank_account_id__in=f.accounts))
    sources = _ids(f.cats, "i")
    if f.cats:
        qs = qs.exclude(income_category_id__in=sources) if f.leave_out else qs.filter(income_category_id__in=sources)
    if f.units:
        qs = qs.filter(_units_q(f))
    if f.taxable:
        qs = qs.filter(taxable=(f.taxable == "yes"))
    if f.q:
        match = Q(notes__icontains=f.q) | Q(income_category__name__icontains=f.q) | Q(category__icontains=f.q)
        amount = _search_amount(f.q)
        if amount is not None:
            match |= Q(amount=amount)
        qs = qs.filter(match)
    return qs


def transfers(f):
    """Whole transfers: a split shows once, as its parent. Its parts may move other accounts, so they count too."""
    qs = _common(Transfer.objects.filter(parent_transfer__isnull=True), f,
                 Q(from_account_id__in=f.accounts) | Q(to_account_id__in=f.accounts)
                 | Q(splits__from_account_id__in=f.accounts) | Q(splits__to_account_id__in=f.accounts))
    if f.buckets:
        qs = qs.filter(Q(withholding_category_id__in=f.buckets) | Q(splits__withholding_category_id__in=f.buckets))
    if f.q:
        match = (Q(description__icontains=f.q) | Q(notes__icontains=f.q) | Q(from_account__name__icontains=f.q)
                 | Q(to_account__name__icontains=f.q) | Q(withholding_category__name__icontains=f.q))
        amount = _search_amount(f.q)
        if amount is not None:
            match |= Q(amount=amount)
        qs = qs.filter(match)
    return qs.distinct()


def adjustments(f):
    """The account's balance adjustments (account page only). Amount filters and search use the size, as for the rest."""
    from django.db.models.functions import Abs
    qs = BalanceAdjustment.objects.filter(bank_account=f.account).annotate(size=Abs("amount"))
    first, last = f.dates
    if first:
        qs = qs.filter(date__gte=first)
    if last:
        qs = qs.filter(date__lte=last)
    if f.min is not None:
        qs = qs.filter(size__gte=f.min)
    if f.max is not None:
        qs = qs.filter(size__lte=f.max)
    if f.q:
        match = Q(reason__icontains=f.q) | Q(notes__icontains=f.q)
        amount = _search_amount(f.q)
        if amount is not None:
            match |= Q(size=amount)
        qs = qs.filter(match)
    return qs


@dataclass
class Row:
    kind: str           # expense, income, transfer, adjustment (account page only)
    pk: int
    date: date
    name: str
    detail: str         # category, source or bucket
    account: str
    amount: Decimal     # always positive; the kind gives the sign
    obj: object = None
    unit: str = ""      # rental unit, and note: the wide-screen columns
    note: str = ""
    receipt: bool = False
    change: Decimal = None   # account page: what it does to the account's balance (+ in, − out)
    balance: Decimal = None  # account page: the balance after it, when the list shows them

    @property
    def edit_url(self):
        return reverse("edit_popup", args=[self.kind, self.pk])

    @property
    def sign(self):
        if self.change is not None:
            return "+" if self.change > 0 else ("−" if self.change < 0 else "")
        return {"expense": "−", "income": "+"}.get(self.kind, "")

    @property
    def is_in(self):
        return self.sign == "+"


def _short(account):
    """'TD CANADA TRUST – TD CHEQUINGS' reads as 'TD CHEQUINGS' in a narrow column."""
    if account is None:
        return ""
    name = account.name
    return name.split(" – ", 1)[1] if " – " in name else name


def _unit(unit):
    """'Arnprior – MAIN'; the shared part of a property reads as just 'Arnprior'."""
    if not unit:
        return ""
    return unit.property.name if unit.name == "Shared/Common" else f"{unit.property.name} – {unit.name}"


def _one_line(text):
    return " ".join((text or "").split())


def _expense_row(e):
    detail = e.category.name + (", from bucket" if e.withholding_category_id else "")
    return Row("expense", e.pk, e.date, e.vendor_name, detail, _short(e.bank_account), e.amount, e,
               unit=_unit(e.rental_unit), note=_one_line(e.notes), receipt=bool(e.receipt_n))


def _income_row(i):
    source = i.income_category.name if i.income_category else (i.category or "Income")
    lines = [line for line in i.notes.splitlines() if line.strip()]
    name = lines[0].strip()[:60] if lines else source
    # The note's first line is already the name; the Note column shows the rest
    rest = _one_line(" ".join(lines[1:]) if len(lines[0].strip()) <= 60 else i.notes) if lines else ""
    return Row("income", i.pk, i.date, name, source, _short(i.bank_account), i.amount, i,
               unit=_unit(i.rental_unit), note=rest)


def _transfer_row(t, account=None):
    ends = " to ".join(n for n in (_short(t.from_account) or "Outside", _short(t.to_account) or "Outside"))
    if account and t.from_account_id != t.to_account_id:
        # On the account page: where the money went or came from
        if t.to_account_id == account.pk:
            ends = "From " + (_short(t.from_account) or "outside")
        elif t.from_account_id == account.pk:
            ends = "To " + (_short(t.to_account) or "outside")
    if t.is_split_parent:
        detail = f"Split into {t.part_count} parts"
    elif t.withholding_category_id:
        detail = f"{t.withholding_category.name} bucket"
    else:
        detail = t.description or "Transfer"
    return Row("transfer", t.pk, t.date, ends, detail, _short(t.from_account or t.to_account), t.amount, t,
               note=_one_line(t.notes))


def _adjustment_row(a):
    return Row("adjustment", a.pk, a.date, "Balance adjustment", a.reason, _short(a.bank_account), abs(a.amount), a,
               note=_one_line(a.notes))


def _change(row, account):
    """What a row does to the account's balance."""
    if row.kind == "expense":
        return -row.amount
    if row.kind in ("income", "adjustment"):
        return row.amount if row.kind == "income" else row.obj.amount
    moves = list(row.obj.splits.all()) if row.obj.is_split_parent else [row.obj]
    return sum((m.amount if m.to_account_id == account.pk else ZERO)
               - (m.amount if m.from_account_id == account.pk else ZERO) for m in moves)


def _bucket_change(row, bucket):
    """What a row does to the bucket's balance (the same rule as home/buckets.py)."""
    from .buckets import transfer_effect
    if row.kind == "expense":
        return -row.amount
    moves = list(row.obj.splits.all()) if row.obj.is_split_parent else [row.obj]
    return sum((transfer_effect(m) for m in moves if m.withholding_category_id == bucket.pk), ZERO)


def _fill_balances(rows, f):
    """The balance after each row, newest row first, from the live balance (as account_ledger.fill_balances)."""
    account = f.account
    last = f.dates[1] or date.max
    balance = account.current_balance - account_ledger.change_after(account, last)
    for row in (rows if f.sort == "newest" else reversed(rows)):
        if account_ledger.counts(account, row.date):
            row.balance = balance
            balance -= row.change


@dataclass
class TransactionList:
    filters: Filters
    rows: list
    count: int
    spent: Decimal
    money_in: Decimal
    more: int           # rows not shown yet
    balances: bool = False   # rows carry a running balance (account page)

    @property
    def grouped(self):
        """[(day, [rows])] when sorted by date, else [(None, rows)]."""
        if self.filters.sort not in ("newest", "oldest"):
            return [(None, self.rows)]
        groups = []
        for row in self.rows:
            if not groups or groups[-1][0] != row.date:
                groups.append((row.date, []))
            groups[-1][1].append(row)
        return groups


def _total(qs):
    return Decimal(qs.order_by().aggregate(t=Sum("amount"))["t"] or 0).quantize(Decimal("0.01"))


def build(query, month, everything=False, account=None, bucket=None):
    """The list for these ?query values. everything=True returns every row (for the CSV), not just a page.
    With an account, the list is locked to it (the account page, FF-55); with a bucket, to that bucket (FF-65)."""
    f = Filters.from_query(query, month, account, bucket)
    kinds = f.kinds()
    e = expenses(f) if "expense" in kinds else Expense.objects.none()
    i = incomes(f) if "income" in kinds else Income.objects.none()
    t = transfers(f) if "transfer" in kinds else Transfer.objects.none()
    a = adjustments(f) if "adjustment" in kinds else BalanceAdjustment.objects.none()

    spent = _total(e)
    money_in = _total(i.exclude(income_category__name=BUSINESS_REIMBURSEMENT))
    count = e.count() + i.count() + t.count() + a.count()

    rows = ([_expense_row(x) for x in e.select_related("category", "bank_account", "rental_unit__property")
             .annotate(receipt_n=Count("attachments", distinct=True))]
            + [_income_row(x) for x in i.select_related("income_category", "bank_account", "rental_unit__property")]
            + [_transfer_row(x, account) for x in t.select_related("from_account", "to_account", "withholding_category")
               .annotate(part_count=Count("splits", distinct=True)).prefetch_related("splits")]
            + [_adjustment_row(x) for x in a.select_related("bank_account")])
    order = {"expense": 0, "income": 1, "transfer": 2, "adjustment": 3}
    if f.sort == "newest":
        rows.sort(key=lambda r: (r.date, -order[r.kind], r.pk), reverse=True)
    elif f.sort == "oldest":
        rows.sort(key=lambda r: (r.date, -order[r.kind], r.pk))     # exactly newest's order, backwards
    elif f.sort == "largest":
        rows.sort(key=lambda r: (-r.amount, r.date))
    else:
        rows.sort(key=lambda r: (r.name.lower(), r.date))

    if account:
        for row in rows:
            row.change = _change(row, account)
    elif bucket:
        for row in rows:
            row.change = _bucket_change(row, bucket)
            if row.kind == "expense":
                row.detail = row.obj.category.name
            elif not row.obj.is_split_parent:
                t = row.obj
                if row.change > 0:
                    row.name, row.detail = "From " + (_short(t.from_account) or "outside"), "Into the bucket"
                elif row.change < 0:
                    row.name, row.detail = "To " + (_short(t.to_account) or "outside"), "Out of the bucket"
                else:
                    row.detail = "Moved between bucket accounts"
    if f.runs:
        _fill_balances(rows, f)

    shown = rows if everything or f.is_one_month else rows[:f.show]
    return TransactionList(f, shown, count, spent, money_in, len(rows) - len(shown), balances=f.runs)


# ----- the filter bar -----

def _in_range(qs, f):
    first, last = f.dates
    if first:
        qs = qs.filter(date__gte=first)
    if last:
        qs = qs.filter(date__lte=last)
    return qs


def _counts(qs, key):
    return {r[key]: r["n"] for r in qs.order_by().values(key).annotate(n=Count("id"))}


def _with(query, drop=(), **values):
    """This address with some values taken out or replaced (for tags and links)."""
    q = query.copy()
    for key in ("show", "partial"):
        q.pop(key, None)
    for key, value in drop:
        if value is None:
            q.pop(key, None)
        else:
            q.setlist(key, [v for v in q.getlist(key) if v != value])
    for key, value in values.items():
        q[key] = value
    return "?" + q.urlencode()


def options(f):
    """What the dropdowns offer, with how many rows each has in the date range (on an account page, in that account)."""
    from .models import BankAccount, Category, IncomeCategory, RentalProperty, RentalUnit, WithholdingCategory

    exp, inc = _in_range(Expense.objects.all(), f), _in_range(Income.objects.all(), f)
    tr = _in_range(Transfer.objects.filter(parent_transfer__isnull=True), f)
    if f.account:
        exp, inc = exp.filter(bank_account=f.account), inc.filter(bank_account=f.account)
        tr = tr.filter(Q(from_account=f.account) | Q(to_account=f.account))
    cat_n, src_n = _counts(exp, "category_id"), _counts(inc, "income_category_id")
    chosen = set(f.cats)

    def opt(value, label, n):
        return {"value": value, "label": label, "n": n, "on": value in chosen or value in f.units}

    categories = [opt(f"e{c.pk}", c.name, cat_n.get(c.pk, 0)) for c in Category.objects.order_by("name")
                  if cat_n.get(c.pk) or f"e{c.pk}" in chosen or not c.is_archived]
    sources = [opt(f"i{c.pk}", c.name, src_n.get(c.pk, 0)) for c in IncomeCategory.objects.order_by("name")
               if src_n.get(c.pk) or f"i{c.pk}" in chosen or not c.is_archived]

    acc_n = {}
    for qs, key in ((exp, "bank_account_id"), (inc, "bank_account_id"), (tr, "from_account_id"),
                    (tr, "to_account_id")):
        for pk, n in _counts(qs, key).items():
            acc_n[pk] = acc_n.get(pk, 0) + n
    accounts = [{"value": str(a.pk), "label": a.name, "n": acc_n.get(a.pk, 0), "on": a.pk in f.accounts}
                for a in BankAccount.objects.order_by("name") if a.is_active or acc_n.get(a.pk) or a.pk in f.accounts]

    unit_n = {}
    for qs in (exp, inc):
        for pk, n in _counts(qs, "rental_unit_id").items():
            unit_n[pk] = unit_n.get(pk, 0) + n
    units = []
    for prop in RentalProperty.objects.order_by("name"):
        prop_units = list(RentalUnit.objects.filter(property=prop).order_by("name"))
        units.append(opt(f"p{prop.pk}", prop.name, sum(unit_n.get(u.pk, 0) for u in prop_units)))
        if len(prop_units) > 1:
            units += [dict(opt(f"u{u.pk}", u.name, unit_n.get(u.pk, 0)), sub=True) for u in prop_units]

    bucket_n = _counts(exp, "withholding_category_id")
    for pk, n in _counts(tr, "withholding_category_id").items():
        bucket_n[pk] = bucket_n.get(pk, 0) + n
    buckets = [{"value": str(b.pk), "label": b.name, "n": bucket_n.get(b.pk, 0), "on": b.pk in f.buckets}
               for b in WithholdingCategory.objects.order_by("name")
               if not b.is_archived or bucket_n.get(b.pk) or b.pk in f.buckets]
    from .models import Vendor
    vendor_names = list(Vendor.objects.filter(expenses__isnull=False).distinct().order_by("name")
                        .values_list("name", flat=True))
    return {"categories": categories, "sources": sources, "accounts": accounts, "units": units, "buckets": buckets,
            "vendors": vendor_names}


def tags(query, f, opts):
    """Each filter that's on, as (label, address without it)."""
    out = []
    if f.type != "all":
        out.append((TYPES[f.type], _with(query, [("type", None)])))
    if f.when == "custom":
        label = (f"{f.start.strftime('%b')} {f.start.day}, {f.start.year}" if f.start else "Start") + " to " + (
            f"{f.end.strftime('%b')} {f.end.day}, {f.end.year}" if f.end else "today")
        out.append((label, _with(query, [("when", None), ("from", None), ("to", None)])))
    elif f.when != "month":
        out.append((WHEN[f.when], _with(query, [("when", None)])))
    labels = {o["value"]: o["label"] for o in opts["categories"] + opts["sources"] + opts["units"]}
    for c in f.cats:
        out.append((("Not " if f.leave_out else "") + labels.get(c, "Category"), _with(query, [("cat", c)])))
    for kind, values, group in (("acc", set() if f.account else f.accounts, "accounts"),
                                ("bucket", set() if f.bucket else f.buckets, "buckets")):
        names = {o["value"]: o["label"] for o in opts[group]}
        for pk in sorted(values):
            label = names.get(str(pk), "?") + (" bucket" if kind == "bucket" else "")
            out.append((label, _with(query, [(kind, str(pk))])))
    for u in f.units:
        out.append((labels.get(u, "Rental"), _with(query, [("unit", u)])))
    if f.min is not None:
        out.append((f"At least ${f.min:,}", _with(query, [("min", None)])))
    if f.max is not None:
        out.append((f"At most ${f.max:,}", _with(query, [("max", None)])))
    if f.vendor:
        out.append((f.vendor, _with(query, [("vendor", None)])))
    for key, value, words in (("receipt", f.receipt, RECEIPT), ("entered", f.entered, ENTERED),
                              ("taxable", f.taxable, TAXABLE)):
        if value:
            out.append((words[value], _with(query, [(key, None)])))
    return out


def clear_all(query):
    """The address with every filter off; search, sort and the page's own values stay."""
    return _with(query, [(k, None) for k in KEYS if k not in ("q", "sort")])


def context(request, month, account=None, query=None, bucket=None):
    """Everything parts/transaction_list.html needs, as tx_* names. With an account: the account page's list;
    with a bucket: the bucket page's."""
    from .templatetags.finance_filters import MONTHS
    query = request.GET if query is None else query
    tx = build(query, month, account=account, bucket=bucket)
    f = tx.filters
    opts = options(f)
    return {
        "tx": tx, "tx_options": opts, "tx_tags": tags(query, f, opts), "tx_clear": clear_all(query),
        "tx_month": f"{month:%Y-%m}", "tx_month_name": f"{MONTHS[month.month - 1]} {month.year}",
        "tx_types": [(k, v) for k, v in TYPES.items() if not (bucket and k == "income")],   # buckets hold no income
        "tx_when": list(WHEN.items()), "tx_sorts": list(SORTS.items()),
        "tx_receipt": list(RECEIPT.items()), "tx_entered": list(ENTERED.items()), "tx_taxable": list(TAXABLE.items()),
        "tx_more_count": (len(f.units) + (0 if bucket else len(f.buckets)) + bool(f.receipt) + bool(f.entered) + bool(f.taxable)
                          + bool(f.vendor)),
        "tx_more_href": _with(query, show=str(f.show + PAGE)),
        "tx_csv_href": reverse("activity_csv") + "?" + _with(query, [("month", None)], month=f"{month:%Y-%m}",
                                                            **({"acc": str(account.pk)} if account else {}),
                                                            **({"bucket": str(bucket.pk)} if bucket else {}))[1:],
        "tx_account": account,
        "tx_bucket": bucket,
        "tx_views": [] if account or bucket else saved_views(request),
        "tx_save_query": query_to_save(query),
    }


# ----- CSV and saved views -----

CSV_HEADER = ["Date", "Type", "Name", "Category", "Account", "Amount", "Bucket", "Rental unit", "Note", "Imported"]


def csv_rows(tx):
    """The rows of exactly what the list shows (every page of it), for "Download CSV". Money out is negative."""
    kinds = {"expense": "Expense", "income": "Income", "transfer": "Transfer", "adjustment": "Balance adjustment"}
    for r in tx.rows:
        o = r.obj
        amount = -r.amount if r.kind == "expense" else r.amount
        bucket = getattr(o, "withholding_category", None)
        unit = getattr(o, "rental_unit", None)
        if r.kind == "transfer":
            account = " to ".join(a.name if a else "Outside" for a in (o.from_account, o.to_account))
        else:
            account = o.bank_account.name if o.bank_account else ""
        yield [r.date.isoformat(), kinds[r.kind], r.name, r.detail.removesuffix(", from bucket"), account,
               f"{amount:.2f}", bucket.name if bucket else "", str(unit) if unit else "", o.notes or "",
               "Yes" if getattr(o, "import_batch_id", None) else "No"]


SAVED_KEYS = tuple(k for k in KEYS if k != "show")


def query_to_save(query):
    """The filters to keep for a saved view: the list's own values, without the month or the page."""
    from django.http import QueryDict
    q = QueryDict(mutable=True)
    for key in SAVED_KEYS:
        values = [v for v in query.getlist(key) if v != ""]
        if values:
            q.setlist(key, values)
    return q.urlencode()


def saved_views(request):
    """This profile's saved views, each with its address on this page."""
    from .models import UserProfile
    user = getattr(request, "user", None)
    if not user or not user.is_authenticated:
        return []
    profile = UserProfile.objects.filter(user=user).first()
    if not profile:
        return []
    current = query_to_save(request.GET)
    month = request.GET.get("month")
    out = []
    for view in profile.saved_views.all():
        href = "?" + view.query + (f"&month={month}" if month else "")
        out.append({"view": view, "href": href, "current": view.query == current})
    return out
