"""
What each account counts as in net worth, and its balance at a month's end (FF-37).

One place decides, so the live Net worth page, the month-end close and its history agree:
  - Investments: TFSA and retirement accounts (RRSP etc.).
  - Credit card: money owed is a liability, never a negative Liquid balance.
  - Liquid: everything else (chequing, savings, other).
"""
from decimal import Decimal

from . import account_ledger
from .models import BankAccount, BankAccountType

ZERO = Decimal("0.00")

LIQUID = "liquid"
INVESTMENT = "investment"
CREDIT_CARD = "credit_card"

INVESTMENT_TYPES = {BankAccountType.TFSA, BankAccountType.RETIREMENT}


def kind(account):
    """LIQUID, INVESTMENT or CREDIT_CARD."""
    if account.account_type in INVESTMENT_TYPES:
        return INVESTMENT
    if account.account_type == BankAccountType.CREDIT_CARD:
        return CREDIT_CARD
    return LIQUID


def balance_on(account, day=None):
    """
    The account's balance at the end of `day` (today's balance when no day is given).

    Accounts that track their balance take off anything recorded after `day`, so a close run two
    weeks into the next month still records the month-end balance. Other accounts' balances are
    typed in by hand, so they're used as they are.
    """
    balance = account.current_balance or ZERO
    if day is None:
        return balance
    return balance - account_ledger.change_after(account, day)


class Totals:
    """Liquid, investment and credit card totals for a set of accounts on one day."""

    def __init__(self, day=None, accounts=None):
        if accounts is None:
            accounts = BankAccount.objects.filter(is_active=True).order_by("institution", "name")
        self.liquid = ZERO
        self.investment = ZERO
        self.credit_card_debt = ZERO
        self.rows = []  # (account, kind, balance)
        for account in accounts:
            balance = balance_on(account, day)
            what = kind(account)
            if what == CREDIT_CARD:
                if balance < 0:
                    self.credit_card_debt += -balance
                else:
                    self.liquid += balance  # a card in credit holds money that's yours
            elif what == INVESTMENT:
                self.investment += balance
            else:
                self.liquid += balance
            self.rows.append((account, what, balance))
