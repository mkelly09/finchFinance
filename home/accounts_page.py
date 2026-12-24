"""
The Accounts page (FF-62): every account in three groups with totals, and the total of them all.

The total is the same as Net Worth's liquid money plus investments less what's owed on cards (home/net_worth.py):
  - Everyday: chequing, credit cards and other day-to-day accounts.
  - Savings: savings accounts, day-to-day accounts that hold buckets (e.g. Wealthsimple Cash), and a TFSA whose
    money is mostly in buckets (e.g. Wealthsimple TFSA Savings, holding the Wedding bucket).
  - Investments: TFSA and retirement accounts.
Closed accounts, and accounts that only label transfers (someone else's, like Jenna's), are left out of the groups
and totals, and listed under "Show them".
"""
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal

from . import net_worth
from .models import BankAccount, BankAccountType

ZERO = Decimal("0.00")
GROUPS = ("Everyday", "Savings", "Investments")


@dataclass
class Row:
    account: BankAccount
    balance: Decimal
    not_in_bucket: Decimal = None   # savings with buckets: money no bucket holds
    due: bool = False                # an investment not updated since the last month-end

    @property
    def is_card(self):
        return self.account.account_type == BankAccountType.CREDIT_CARD


@dataclass
class Group:
    name: str
    rows: list = field(default_factory=list)

    @property
    def total(self):
        return sum((r.balance for r in self.rows), ZERO)


def group_of(account):
    what = net_worth.kind(account)
    if account.account_type == BankAccountType.TFSA and _mostly_buckets(account):
        return "Savings"
    if what == net_worth.INVESTMENT:
        return "Investments"
    if what == net_worth.LIQUID and (account.account_type == BankAccountType.SAVINGS
                                     or account.is_withholding_account or account.withholding_categories.exists()):
        return "Savings"
    return "Everyday"


def _mostly_buckets(account):
    """Buckets hold at least half the balance: savings kept in a TFSA, not an investment with a contribution bucket."""
    balance = account.current_balance or ZERO
    return balance > 0 and account.withholding_categories.exists() and account.withholding_total * 2 >= balance


def build(today=None):
    """(groups, total, owes_on_card, hidden) for the page."""
    today = today or date.today()
    month_end = today.replace(day=1) - timedelta(days=1)
    shown, hidden = [], []
    for account in BankAccount.objects.order_by("name"):
        (shown if account.is_active and not account.labels_only else hidden).append(account)

    groups = {name: Group(name) for name in GROUPS}
    for account in shown:
        balance = account.current_balance or ZERO
        name = group_of(account)
        row = Row(account, balance)
        if name == "Savings" and account.withholding_categories.exists():  # what the Buckets page shows
            row.not_in_bucket = account.unallocated_balance
        if name == "Investments":
            row.due = account.last_updated is None or account.last_updated < month_end
        groups[name].rows.append(row)

    total = sum((g.total for g in groups.values()), ZERO)
    owes = any(r.is_card and r.balance < 0 for g in groups.values() for r in g.rows)
    closed = sum(1 for a in hidden if not a.is_active)
    return {
        "groups": [g for g in groups.values() if g.rows],
        "total": total,
        "owes_on_card": owes,
        "hidden": hidden,
        "hidden_closed": closed,
        "hidden_labels": len(hidden) - closed,
    }
