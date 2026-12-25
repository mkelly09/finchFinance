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


def changes(now, before):
    """What changed between two months: rows of (name, amount) that add up to the change in net worth."""
    rows = [("Cash saved", now.liquid - before.liquid),
            ("Investments", now.investments - before.investments),
            ("Mortgages paid down", before.mortgage - now.mortgage)]
    if now.home_value != before.home_value:
        rows.append(("Home values", now.home_value - before.home_value))
    if now.card_debt != before.card_debt:
        rows.append(("Card debt", before.card_debt - now.card_debt))
    rest = (now.total - before.total) - sum((amount for _, amount in rows), ZERO)
    if rest:
        rows.append(("Other", rest))
    return rows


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
    previous = months[-2] if len(months) > 1 else None
    if previous:
        page["change"] = latest.total - previous.total
        page["changes"] = changes(latest, previous)
    six = month_before(months, latest.month, 6)
    if six and six is not previous:
        page["six_change"] = latest.total - six.total
        apart = (latest.month.year - six.month.year) * 12 + latest.month.month - six.month.month
        page["six_label"] = "in six months" if apart == 6 else f"since {six.label}"
    page["rows"] = [{"m": m, "change": m.total - months[i - 1].total if i else None}
                    for i, m in enumerate(months)][::-1]
    page["chart"] = {
        "labels": [m.label for m in months],
        "total": [float(m.total) for m in months],
        "homes": [float(m.homes) for m in months],
        "cash": [float(m.cash) for m in months],
        "investments": [float(m.investments) for m in months],
        "other": [float(m.other) for m in months] if any(m.other for m in months) else None,
    }
    return page
