"""
FF-13, run once: record the moves of 2026-12-10.

  - Wealthsimple Cash -> Wealthsimple TFSA Savings (new)  $43,032.76  (the Wedding bucket)
  - Wealthsimple Cash -> Wealthsimple Savings (new)       $53,514.79  (every other Wealthsimple Cash bucket)
  - Sunlife Retirement -> Wealthsimple RRSP               $135,761.52

It adds the two new accounts (bucket accounts, balance tracking from 2026-12-10), records the three transfers and
points each Wealthsimple Cash bucket at its new account. Bucket balances don't change: a move between two bucket
accounts isn't a deposit or a withdrawal (home/buckets.py). It checks that, and undoes everything if not.

    python manage.py ff13_move_ws_cash            # shows what it would do, changes nothing
    python manage.py ff13_move_ws_cash --apply    # does it

Running it again after --apply changes nothing.
"""
from datetime import date
from decimal import Decimal

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from home import buckets as bucket_money
from home.models import BankAccount, BankAccountType, Transfer, WithholdingCategory

MOVE_DATE = date(2026, 12, 10)
WS_CASH = "Wealthsimple Cash"
TFSA_SAVINGS = "Wealthsimple TFSA Savings"
WS_SAVINGS = "Wealthsimple Savings"
WS_RRSP = "Wealthsimple RRSP"
SUNLIFE = "Sunlife Retirement"
WEDDING = "Wedding"

NEW_ACCOUNTS = {
    TFSA_SAVINGS: BankAccountType.TFSA,
    WS_SAVINGS: BankAccountType.SAVINGS,
}
# (from, to, amount, description)
MOVES = [
    (WS_CASH, TFSA_SAVINGS, Decimal("43032.76"), "Wedding savings moved to TFSA Savings"),
    (WS_CASH, WS_SAVINGS, Decimal("53514.79"), "Savings buckets moved to Wealthsimple Savings"),
    (SUNLIFE, WS_RRSP, Decimal("135761.52"), "Transfer from Sunlife to Wealthsimple RRSP"),
]


class Rollback(Exception):
    """Raised to undo a dry run."""


class Command(BaseCommand):
    help = "FF-13: record the 2026-12-10 Wealthsimple moves (dry run unless --apply)."

    def add_arguments(self, parser):
        parser.add_argument("--apply", action="store_true", help="Make the changes (otherwise only show them).")

    def handle(self, *args, apply=False, **options):
        try:
            with transaction.atomic():
                self.run()
                if not apply:
                    raise Rollback
        except Rollback:
            self.stdout.write(self.style.WARNING("\nDry run: nothing was changed. Run again with --apply to do it."))
        else:
            self.stdout.write(self.style.SUCCESS("\nDone."))

    def account(self, name):
        try:
            return BankAccount.objects.get(name=name)
        except BankAccount.DoesNotExist:
            raise CommandError(f'There is no account called "{name}".')

    def run(self):
        ws_cash = self.account(WS_CASH)
        for name in (WS_RRSP, SUNLIFE):
            self.account(name)
        buckets = list(WithholdingCategory.objects.select_related("account").order_by("name"))
        before = bucket_money.balances([b.id for b in buckets])
        moving = [b for b in buckets if b.account_id == ws_cash.id]

        self.stdout.write("Accounts")
        for name, account_type in NEW_ACCOUNTS.items():
            account, created = BankAccount.objects.get_or_create(name=name, defaults={
                "institution": "Wealthsimple",
                "account_type": account_type,
                "is_withholding_account": True,
                "balance_tracking_enabled": True,
                "balance_tracking_start_date": MOVE_DATE,
                "current_balance": Decimal("0.00"),
                "last_updated": MOVE_DATE,
            })
            self.stdout.write(f"  {name}: {'added' if created else 'already there'}")

        self.stdout.write(f"\nTransfers on {MOVE_DATE:%b %d, %Y}")
        for from_name, to_name, amount, description in MOVES:
            from_account, to_account = self.account(from_name), self.account(to_name)
            _, created = Transfer.objects.get_or_create(
                date=MOVE_DATE, amount=amount, from_account=from_account, to_account=to_account,
                defaults={"description": description})
            self.stdout.write(f"  {from_name} -> {to_name}  ${amount:,.2f}: {'added' if created else 'already there'}")

        self.stdout.write("\nBuckets")
        tfsa_savings, ws_savings = self.account(TFSA_SAVINGS), self.account(WS_SAVINGS)
        if not moving:
            self.stdout.write(f"  none left in {WS_CASH}")
        for bucket in moving:
            bucket.account = tfsa_savings if bucket.name == WEDDING else ws_savings
            bucket.save(update_fields=["account"])
            self.stdout.write(f"  {bucket.name} (${before[bucket.id]:,.2f}) -> {bucket.account.name}")

        after = bucket_money.balances([b.id for b in buckets])
        changed = [b.name for b in buckets if after[b.id] != before[b.id]]
        if changed:
            raise CommandError("These bucket balances would change, so nothing was done: " + ", ".join(changed))
        self.stdout.write(f"  Every bucket's balance is unchanged ({len(buckets)} checked).")

        self.stdout.write("\nAccount balances in the app now")
        for name in [WS_CASH, TFSA_SAVINGS, WS_SAVINGS, SUNLIFE, WS_RRSP]:
            account = self.account(name)
            line = f"  {name}: ${account.current_balance:,.2f}"
            if account.is_withholding_account:
                line += f" (in buckets ${bucket_money.account_total(account):,.2f}, unallocated ${account.unallocated_balance:,.2f})"
            self.stdout.write(line)
