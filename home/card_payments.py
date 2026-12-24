"""
Credit card payments in imports (FF-12).

Paying the card shows up twice: as "TFR-TO C/C" money out of chequing, and as "PAYMENT - THANK YOU"
money into the card. Either import now turns its row into one transfer from chequing to the card.
When both are imported, the second one matches the first and is marked "already entered"
(import_matching.mark_already_entered compares transfers on both accounts).
"""
from .models import BankAccount, BankAccountType

CHEQUING_SIDE = ("TFR-TO C/C",)
CARD_SIDE = ("PAYMENT - THANK YOU", "PAYMENT THANK YOU", "PAYMENT-THANK YOU")


def is_chequing_side(description):
    text = (description or "").upper()
    return any(word in text for word in CHEQUING_SIDE)


def is_card_side(description):
    text = (description or "").upper()
    return any(word in text for word in CARD_SIDE)


def is_card(account):
    return account is not None and account.account_type == BankAccountType.CREDIT_CARD


def the_card(paying_account=None):
    """The one active credit card account (not `paying_account`), or None when there are none or several."""
    cards = BankAccount.objects.filter(is_active=True, account_type=BankAccountType.CREDIT_CARD)
    if paying_account is not None:
        cards = cards.exclude(pk=paying_account.pk)
    cards = list(cards[:2])
    return cards[0] if len(cards) == 1 else None


def payer_for(card):
    """The account that paid this card last time, or None if it's never been paid."""
    last = (card.incoming_transfers.filter(from_account__isnull=False, from_account__is_active=True)
            .order_by("-date", "-id").first())
    return last.from_account if last else None


def make_transfer(row, from_account, to_account):
    """Turn an import review row into a card payment: a transfer from `from_account` to the card."""
    row.update({
        "entry_type": "transfer",
        "from_account": from_account.pk,
        "to_account": to_account.pk,
        "expense_category": None,
        "income_source": None,
        "expense_rental_unit": None,
        "income_rental_unit": None,
        "card_payment_from": from_account.name,
    })
