"""The net worth page (FF-58): the number, the trend, and why.

Everything over time comes from the month-end closes (NetWorthSnapshot, AccountSnapshot, PropertyValueSnapshot), so the
page shows what each close saved. Homes count after their mortgages and card debt comes off cash, so cash, investments
and homes add up to net worth in every month.
"""
from datetime import date
from decimal import Decimal

from . import net_worth
from .models import AccountSnapshot, MonthEndClose, NetWorthSnapshot, PropertyValueSnapshot

ZERO = Decimal("0.00")


class Month:
    """One closed month's figures, split the way the page shows them."""

    def __init__(self, close, snapshot):
        self.close = close
        self.month = close.month
        self.label = close.month.strftime("%b %Y")
        self.total = snapshot.total_net_worth
        self.liquid = snapshot.liquid_assets
        self.card_debt = snapshot.credit_card_debt
        self.cash = snapshot.liquid_assets - snapshot.credit_card_debt
        self.investments = snapshot.investment_assets
        self.home_value = snapshot.property_value
        self.mortgage = snapshot.property_mortgage
        self.homes = snapshot.property_value - snapshot.property_mortgage
        # Anything the parts don't explain (there should be none); kept so the parts always add up.
        self.other = self.total - self.cash - self.investments - self.homes


def history():
    """Every locked close with its net worth figures, oldest first."""
    snapshots = {s.month_close_id: s for s in NetWorthSnapshot.objects.filter(month_close__is_locked=True)}
    return [Month(c, snapshots[c.pk]) for c in MonthEndClose.objects.filter(is_locked=True).order_by("month")
            if c.pk in snapshots]


def month_before(months, month, back):
    """The closed month `back` months before `month`, or the nearest one before that."""
    total = month.year * 12 + month.month - 1 - back
    target = date(total // 12, total % 12 + 1, 1)
    earlier = [m for m in months if m.month <= target]
    return earlier[-1] if earlier else None


class Parts:
    """What one close saved account by account and home by home."""

    def __init__(self):
        self.accounts = {}  # name -> (kind, balance)
        self.homes = {}     # name -> (market value, mortgage)


def parts_by_close(months):
    """Parts for each close in `months`, keyed by close id (two queries)."""
    parts = {m.close.pk: Parts() for m in months}
    for snap in AccountSnapshot.objects.filter(month_close__in=parts).select_related("bank_account"):
        parts[snap.month_close_id].accounts[snap.bank_account.name] = (net_worth.kind(snap.bank_account), snap.balance)
    for snap in PropertyValueSnapshot.objects.filter(month_close__in=parts).select_related("property"):
        parts[snap.month_close_id].homes[snap.property.name] = (snap.market_value, snap.mortgage_balance)
    return parts


def _by_size(rows, amount, rest_name):
    """Non-zero rows, biggest first, plus a row for whatever they don't explain so they add up to `amount`."""
    rows = sorted([(n, a) for n, a in rows if a], key=lambda r: -abs(r[1]))
    rest = amount - sum((a for _, a in rows), ZERO)
    if rest:
        rows.append((rest_name, rest))
    return rows


def changes(now, before, parts=None):
    """
    What changed between two months: rows of {name, amount, detail} that add up to the change in net worth.
    `detail` lists the accounts or homes behind each row, as (name, amount), adding up to the row.
    """
    n = parts[now.close.pk] if parts else Parts()
    b = parts[before.close.pk] if parts else Parts()

    def accounts(kind):
        names = {a for a, (k, _) in n.accounts.items() if k == kind} | {a for a, (k, _) in b.accounts.items() if k == kind}
        return [(a, n.accounts.get(a, (kind, ZERO))[1] - b.accounts.get(a, (kind, ZERO))[1]) for a in sorted(names)]

    def homes(pick, sign):
        names = sorted(set(n.homes) | set(b.homes))
        return [(h, sign * (pick(n.homes.get(h, (ZERO, ZERO))) - pick(b.homes.get(h, (ZERO, ZERO))))) for h in names]

    rows = [("Cash saved", now.liquid - before.liquid, accounts(net_worth.LIQUID), "Not tied to one account"),
            ("Investments", now.investments - before.investments, accounts(net_worth.INVESTMENT),
             "Not tied to one account"),
            ("Mortgages paid down", before.mortgage - now.mortgage, homes(lambda h: h[1], -1), "Not tied to one home")]
    if now.home_value != before.home_value:
        rows.append(("Home values", now.home_value - before.home_value, homes(lambda h: h[0], 1),
                     "Not tied to one home"))
    if now.card_debt != before.card_debt:
        rows.append(("Card debt", before.card_debt - now.card_debt, accounts(net_worth.CREDIT_CARD),
                     "Not tied to one card"))
    out = [{"name": name, "amount": amount, "detail": _by_size(detail, amount, rest) if parts else []}
           for name, amount, detail, rest in rows]
    rest = (now.total - before.total) - sum((r["amount"] for r in out), ZERO)
    if rest:
        out.append({"name": "Other", "amount": rest, "detail": []})
    return out


MOVER_NAMES = {"Mortgages paid down": "{} mortgage paid down", "Home values": "{} value"}


def movers(rows, top=5):
    """The biggest single moves behind a month's change, then everything else in one line."""
    flat = []
    for r in rows:
        for name, amount in (r["detail"] or [(r["name"], r["amount"])]):
            if name.startswith("Not tied to one"):
                flat.append((f"{r['name']}, n{name[1:]}", amount))
            else:
                flat.append((MOVER_NAMES.get(r["name"], "{}").format(name), amount))
    flat.sort(key=lambda m: -abs(m[1]))
    big = flat[:top]
    rest = sum((a for _, a in flat[top:]), ZERO)
    if rest:
        big.append(("Everything else", rest))
    return big


def owned(latest):
    """What you own at the last month-end: Homes, Investments and Cash, each with what is behind it."""
    accounts = {net_worth.LIQUID: [], net_worth.INVESTMENT: [], net_worth.CREDIT_CARD: []}
    for snap in AccountSnapshot.objects.filter(month_close=latest.close).select_related("bank_account"):
        if snap.balance:
            accounts[net_worth.kind(snap.bank_account)].append((snap.bank_account.name, snap.balance))
    cash_rows = accounts[net_worth.LIQUID] + accounts[net_worth.CREDIT_CARD]
    if latest.card_debt and not accounts[net_worth.CREDIT_CARD]:
        cash_rows.append(("Card debt", -latest.card_debt))
    homes = [(s.property.name, s.equity, s.market_value)
             for s in PropertyValueSnapshot.objects.filter(month_close=latest.close).select_related("property")
             .order_by("property__name")]
    rows = []
    if homes or latest.home_value:
        rows.append({"name": "Homes", "key": "homes", "after": latest.homes, "full": latest.home_value,
                     "behind": [{"name": n, "after": e, "full": v} for n, e, v in homes]})
    rows.append({"name": "Investments", "key": "investments", "after": latest.investments, "full": latest.investments,
                 "behind": [{"name": n, "after": b, "full": b} for n, b in sorted(accounts[net_worth.INVESTMENT],
                                                                                   key=lambda a: -a[1])]})
    rows.append({"name": "Cash", "key": "cash", "after": latest.cash, "full": latest.cash,
                 "behind": [{"name": n, "after": b, "full": b} for n, b in sorted(cash_rows, key=lambda a: -a[1])]})
    for mode in ("after", "full"):
        total = sum((max(r[mode], ZERO) for r in rows), ZERO)
        widest = max((r[mode] for r in rows), default=ZERO)
        for r in rows:
            r[mode + "_percent"] = round(r[mode] / total * 100) if total > 0 and r[mode] > 0 else 0
            r[mode + "_width"] = round(float(r[mode] / widest * 100), 1) if widest > 0 and r[mode] > 0 else 0
    return rows


DEFAULT_RANGE = 12
RANGES = {6: "in six months", 12: "in a year", 0: None}


def spans(months):
    """
    For each range on the page's switch (6, 12, 0 = all), the change in net worth across it: {n: {change, label}}.
    A range shorter than the history starts at the first close and says so ("since Jan 2026"). A range that would only
    repeat last month's change is left out.
    """
    latest = months[-1]
    out = {}
    for n, words in RANGES.items():
        start = month_before(months, latest.month, n) if n else months[0]
        start = start or months[0]
        if start is latest or (len(months) > 1 and start is months[-2]):
            continue
        apart = (latest.month.year - start.month.year) * 12 + latest.month.month - start.month.month
        out[n] = {"change": latest.total - start.total, "label": words if words and apart == n else f"since {start.label}"}
    return out


def month_name(month, today):
    return f"{month:%B}" if month.year == today.year else f"{month:%B %Y}"


def build(today=None):
    """The page's figures. `live` (today's total) is added by the view."""
    today = today or date.today()
    months = history()
    page = {"months": months, "latest": None}
    if not months:
        return page
    latest = months[-1]
    page.update(latest=latest, latest_name=month_name(latest.month, today), owned=owned(latest))
    parts = parts_by_close(months)
    previous = months[-2] if len(months) > 1 else None
    if previous:
        page["change"] = latest.total - previous.total
        page["changes"] = changes(latest, previous, parts)
    page["spans"] = spans(months)
    page["span"] = page["spans"].get(DEFAULT_RANGE)
    rows = []
    for i, m in enumerate(months):
        row = {"m": m, "change": None, "movers": []}
        if i:
            row["change"] = m.total - months[i - 1].total
            row["movers"] = movers(changes(m, months[i - 1], parts))
        rows.append(row)
    page["rows"] = rows[::-1]
    page["chart"] = {
        "labels": [m.label for m in months],
        "total": [float(m.total) for m in months],
        "homes": [float(m.homes) for m in months],
        "cash": [float(m.cash) for m in months],
        "investments": [float(m.investments) for m in months],
        "other": [float(m.other) for m in months] if any(m.other for m in months) else None,
    }
    return page
