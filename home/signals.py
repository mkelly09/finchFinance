"""
Signal handlers for automatic bank account balance updates.

These signals update account balances in real-time when transactions are created, edited or deleted.
Only applies to accounts with balance_tracking_enabled=True and transactions on/after
the balance_tracking_start_date.
"""

from django.db import transaction
from django.db.models.signals import post_delete, post_save, pre_delete, pre_save
from django.dispatch import receiver
from django.utils import timezone
from decimal import Decimal
from datetime import date as dt_date

from django.contrib.auth.models import User
from .models import Income, Expense, Transfer, BalanceAdjustment, BankAccount, UserProfile


@receiver(pre_save, sender=Expense)
def set_vendor(sender, instance, raw=False, **kwargs):
    """Every expense points at the one vendor its spelling belongs to (FF-15, home/vendors.py)."""
    if not raw:
        from .vendors import vendor_for
        instance.vendor = vendor_for(instance.vendor_name)


@receiver(post_save, sender=User)
def create_user_profile(sender, instance, created, **kwargs):
    if created:
        UserProfile.objects.get_or_create(user=instance)


def should_update_balance(account, transaction_date):
    """
    Determine if a transaction should trigger a balance update.

    Args:
        account: BankAccount instance (or None)
        transaction_date: Date of the transaction

    Returns:
        bool: True if balance should be updated
    """
    if account is None:
        return False

    if not account.balance_tracking_enabled:
        return False

    if account.balance_tracking_start_date is None:
        return False

    # Only update for transactions on or after the tracking start date
    if transaction_date < account.balance_tracking_start_date:
        return False

    return True


def update_account_balance(account_id, amount_delta):
    """
    Update an account's balance by the given delta amount.

    Uses select_for_update() to prevent race conditions when multiple
    transactions are being processed concurrently.

    Args:
        account_id: ID of the BankAccount to update
        amount_delta: Amount to add to the current balance (can be negative)
    """
    with transaction.atomic():
        account = BankAccount.objects.select_for_update().get(pk=account_id)
        account.current_balance += Decimal(str(amount_delta))
        account.last_updated = dt_date.today()
        account.save(update_fields=['current_balance', 'last_updated'])


def balance_effects(sender, pk):
    """
    Return {account_id: signed amount} for what a saved transaction does to tracked balances.

    Reads the stored row rather than the in-memory instance, which may hold unconverted form
    strings or changes that were never saved (update_fields).
    """
    row = sender._base_manager.filter(pk=pk).first()
    if row is None:
        return {}

    if sender is Transfer and row.is_split_parent:
        entries = []  # the split's child transfers carry the amounts
    elif sender is Transfer:
        entries = [(row.from_account, -row.amount), (row.to_account, row.amount)]
    elif sender is Expense:
        entries = [(row.bank_account, -row.amount)]
    else:  # Income, BalanceAdjustment (adjustments are already signed)
        entries = [(row.bank_account, row.amount)]

    effects = {}
    for account, amount in entries:
        if should_update_balance(account, row.date):
            effects[account.id] = effects.get(account.id, Decimal("0")) + amount
    return effects


def apply_change(before, after):
    """Move each account's balance by the difference between two balance_effects() results."""
    for account_id in before.keys() | after.keys():
        delta = after.get(account_id, Decimal("0")) - before.get(account_id, Decimal("0"))
        if delta:
            update_account_balance(account_id, delta)


BALANCE_MODELS = (Income, Expense, Transfer, BalanceAdjustment)


@receiver([pre_save, pre_delete])
def remember_balance_effects(sender, instance, **kwargs):
    """Before a transaction is saved or deleted, note what it currently does to balances."""
    if sender in BALANCE_MODELS and not kwargs.get("raw"):
        instance._balance_before = balance_effects(sender, instance.pk) if instance.pk else {}


@receiver(post_save)
def apply_saved_transaction(sender, instance, raw=False, **kwargs):
    """Creating or editing a transaction applies the change in its effect (amount, date, account)."""
    if sender in BALANCE_MODELS and not raw:
        apply_change(instance.__dict__.pop("_balance_before", {}), balance_effects(sender, instance.pk))


@receiver(post_delete)
def reverse_deleted_transaction(sender, instance, **kwargs):
    """Deleting a transaction reverses its effect."""
    if sender in BALANCE_MODELS:
        apply_change(instance.__dict__.pop("_balance_before", {}), {})
