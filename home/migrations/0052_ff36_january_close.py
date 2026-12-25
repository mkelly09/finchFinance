"""FF-36: the January 2026 close left out Foxview.

Foxview's mortgage was entered as starting Feb 1, but it started Jan 30 (its amortization start), so the January close
treated Foxview as not owned yet. This data fix:

1. sets that mortgage's start to Jan 30;
2. adds every property a close left out although it was owned by the month's end (only Foxview in January) to that
   close's net worth, with the same figures a close works out today;
3. moves January's TFSA and retirement accounts from Liquid to Investments (closed before FF-37 split them);
4. rewrites each close's net worth notes from its saved property figures (some showed the next month's Arnprior figures;
   the totals were right).

It only touches data that looks exactly like this, so on any other database it does nothing.
"""
from calendar import monthrange
from datetime import date
from decimal import Decimal

from django.db import migrations
from django.db.models import Sum

OLD_START, NEW_START = date(2026, 2, 1), date(2026, 1, 30)
JANUARY = date(2026, 1, 1)
INVESTMENT_TYPES = {"TFSA", "RETIREMENT"}
ZERO = Decimal("0.00")


def month_end(month):
    return date(month.year, month.month, monthrange(month.year, month.month)[1])


def started(mortgage, day):
    start = mortgage.origination_date or mortgage.tracking_start_date
    return start is None or start <= day


def principal_balance(Expense, mortgage, day):
    """PropertyMortgage.principal_balance_as_of, on the migration's models."""
    base = mortgage.tracking_start_principal or mortgage.original_principal
    if base is None:
        return None
    categories = [c for c in (mortgage.principal_category_id, mortgage.prepayment_category_id) if c]
    paid = ZERO
    if categories:
        expenses = Expense.objects.filter(category_id__in=categories)
        before_tracking = mortgage.tracking_start_date and day < mortgage.tracking_start_date
        if before_tracking:
            expenses = expenses.filter(date__gt=day, date__lte=mortgage.tracking_start_date)
        else:
            expenses = expenses.filter(date__lte=day)
            if mortgage.tracking_start_date:
                expenses = expenses.filter(date__gt=mortgage.tracking_start_date)
        paid = expenses.aggregate(total=Sum("amount"))["total"] or ZERO
        if before_tracking:
            paid = -paid
    return base - paid + (mortgage.manual_adjustment or ZERO)


def notes_for(close):
    return "; ".join(
        f"{s.property.name}: value ${s.market_value:,.2f}, mortgage ${s.mortgage_balance:,.2f}, equity ${s.equity:,.2f}"
        for s in close.property_snapshots.select_related("property").order_by("property__name")
    )


def forwards(apps, schema_editor):
    Mortgage = apps.get_model("home", "PropertyMortgage")
    Property = apps.get_model("home", "RentalProperty")
    Close = apps.get_model("home", "MonthEndClose")
    PropertySnapshot = apps.get_model("home", "PropertyValueSnapshot")
    Expense = apps.get_model("home", "Expense")

    # 1. Foxview's mortgage started on its amortization start, Jan 30.
    Mortgage.objects.filter(
        owned_property__name="Foxview", origination_date=OLD_START, amortization_start_date=NEW_START
    ).update(origination_date=NEW_START)

    for close in Close.objects.order_by("month"):
        net_worth = close.net_worth_snapshot.first()
        if net_worth is None:
            continue
        last = month_end(close.month)
        changed = False

        # 2. A property owned by the month's end but missing from the close.
        saved = set(close.property_snapshots.values_list("property_id", flat=True))
        for prop in Property.objects.filter(is_active=True).exclude(pk__in=saved).exclude(estimated_value=None):
            mortgages = list(prop.mortgages.filter(is_active=True))
            owned = [m for m in mortgages if started(m, last)]
            if mortgages and not owned:
                continue  # not owned yet
            balances = [principal_balance(Expense, m, last) or ZERO for m in owned]
            mortgage = sum(balances, ZERO)
            value = prop.estimated_value
            PropertySnapshot.objects.create(
                month_close=close, property=prop, market_value=value, mortgage_balance=mortgage, equity=value - mortgage
            )
            net_worth.property_value += value
            net_worth.property_mortgage += mortgage
            net_worth.liabilities += mortgage
            net_worth.total_net_worth += value - mortgage
            changed = True

        # 3. January was closed before TFSA and retirement accounts counted as Investments.
        if close.month == JANUARY and net_worth.investment_assets == ZERO:
            investment = close.account_snapshots.filter(
                bank_account__account_type__in=INVESTMENT_TYPES
            ).aggregate(total=Sum("balance"))["total"] or ZERO
            if ZERO < investment <= net_worth.liquid_assets:
                net_worth.liquid_assets -= investment
                net_worth.investment_assets = investment
                changed = True

        # 4. Notes that match the saved figures.
        notes = notes_for(close)
        if notes and notes != net_worth.notes:
            net_worth.notes = notes
            changed = True

        if changed:
            net_worth.save()


class Migration(migrations.Migration):

    dependencies = [
        ("home", "0051_month_close_open_checks"),
    ]

    operations = [
        migrations.RunPython(forwards, migrations.RunPython.noop),
    ]
