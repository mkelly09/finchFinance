"""
Rebuild property figures in past month-end closes using month-end mortgage balances (FF-11).

Closes used to record the mortgage on the day the month was closed, and per-property snapshots
only exist from August 2026. For every close this command:
- creates or corrects each property's snapshot, using the mortgage at month-end
- corrects the property, mortgage and total figures in the net worth snapshot

Bank and investment balances are never changed. Safe to run more than once.
Previews by default; pass --apply to save.
"""

from calendar import monthrange
from decimal import Decimal

from django.core.management.base import BaseCommand
from django.db import transaction

from home.models import MonthEndClose, NetWorthSnapshot, PropertyValueSnapshot, RentalProperty


def market_value_for(prop, close):
    """Value recorded at that close, else at the next one that has it, else today's value."""
    snapshot = (
        PropertyValueSnapshot.objects
        .filter(property=prop, month_close__month__gte=close.month)
        .order_by("month_close__month")
        .first()
    )
    return snapshot.market_value if snapshot else prop.estimated_value


class Command(BaseCommand):
    help = "Rebuild property equity in past month-end closes using month-end mortgage balances"

    def add_arguments(self, parser):
        parser.add_argument("--apply", action="store_true", help="Save the changes (default: preview)")

    @transaction.atomic
    def handle(self, *args, **options):
        properties = list(RentalProperty.objects.filter(is_active=True))

        for close in MonthEndClose.objects.order_by("month"):
            net_worth = NetWorthSnapshot.objects.filter(month_close=close).first()
            if net_worth is None:
                continue
            month_end = close.month.replace(day=monthrange(close.month.year, close.month.month)[1])
            self.stdout.write(f"\n{close.month_display}")

            value_total = mortgage_total = Decimal("0")
            for prop in properties:
                value = market_value_for(prop, close)
                mortgage = prop.mortgage_balance_as_of(month_end)
                if value is None or mortgage is None:
                    continue  # no value recorded, or not owned yet
                value_total += value
                mortgage_total += mortgage

                old = PropertyValueSnapshot.objects.filter(month_close=close, property=prop).first()
                self.line(f"{prop.name} equity", old and old.equity, value - mortgage)
                if options["apply"]:
                    PropertyValueSnapshot.objects.update_or_create(
                        month_close=close,
                        property=prop,
                        defaults={
                            "market_value": value,
                            "mortgage_balance": mortgage,
                            "equity": value - mortgage,
                        },
                    )

            liabilities = mortgage_total + net_worth.credit_card_debt
            total = net_worth.liquid_assets + net_worth.investment_assets + value_total - liabilities
            self.line("Property value", net_worth.property_value, value_total)
            self.line("Mortgages", net_worth.property_mortgage, mortgage_total)
            self.line("Net worth", net_worth.total_net_worth, total)
            if options["apply"]:
                net_worth.property_value = value_total
                net_worth.property_mortgage = mortgage_total
                net_worth.liabilities = liabilities
                net_worth.total_net_worth = total
                net_worth.save(update_fields=[
                    "property_value", "property_mortgage", "liabilities", "total_net_worth",
                ])

        if options["apply"]:
            self.stdout.write(self.style.SUCCESS("\nSaved."))
        else:
            self.stdout.write(self.style.WARNING("\nPreview only. Nothing saved. Add --apply to save."))

    def line(self, label, old, new):
        if old is None:
            note = "(new)"
        elif old == new:
            note = "(no change)"
        else:
            note = f"(was ${old:,.2f}, {new - old:+,.2f})"
        self.stdout.write(f"  {label:<18} ${new:>14,.2f}  {note}")
