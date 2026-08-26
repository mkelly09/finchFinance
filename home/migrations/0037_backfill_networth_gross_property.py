"""
Data migration: convert existing NetWorthSnapshot rows from the old
equity-only representation to the new gross model.

Old model:  property_value = property EQUITY, liabilities = 0.
New model:  property_value = gross market value,
            property_mortgage = outstanding mortgage,
            liabilities = property_mortgage + credit_card_debt.

We reconstruct each closed month's mortgage balance from transactions
(mirroring PropertyMortgage.principal_balance_as_of, which is derived from
principal-category Expenses). Then:
    property_mortgage = reconstructed mortgage as of month-end
    property_value    = old equity + property_mortgage
    liabilities       = property_mortgage   (credit card history not stored -> 0)
    total_net_worth   = UNCHANGED (gross value - mortgage == old equity)
"""
from calendar import monthrange
from datetime import date
from decimal import Decimal

from django.db import migrations
from django.db.models import Sum
from django.db.models.functions import Coalesce


def _mortgage_balance_as_of(mortgage, as_of_date, Expense):
    """Reimplementation of PropertyMortgage.principal_balance_as_of using
    only fields available to historical models."""
    base = mortgage.tracking_start_principal or mortgage.original_principal
    if base is None:
        return Decimal('0.00')

    cat_ids = []
    if mortgage.principal_category_id:
        cat_ids.append(mortgage.principal_category_id)
    if mortgage.prepayment_category_id:
        cat_ids.append(mortgage.prepayment_category_id)
    if not cat_ids:
        return base + (mortgage.manual_adjustment or Decimal('0.00'))

    qs = Expense.objects.filter(category_id__in=cat_ids, date__lte=as_of_date)
    if mortgage.tracking_start_date:
        qs = qs.filter(date__gt=mortgage.tracking_start_date)

    principal_paid = qs.aggregate(
        total=Coalesce(Sum('amount'), Decimal('0.00'))
    )['total']

    return base - principal_paid + (mortgage.manual_adjustment or Decimal('0.00'))


def backfill_gross_property(apps, schema_editor):
    NetWorthSnapshot = apps.get_model('home', 'NetWorthSnapshot')
    PropertyMortgage = apps.get_model('home', 'PropertyMortgage')
    Expense = apps.get_model('home', 'Expense')

    for snap in NetWorthSnapshot.objects.select_related('month_close').all():
        first_day = snap.month_close.month
        last_day = date(
            first_day.year,
            first_day.month,
            monthrange(first_day.year, first_day.month)[1],
        )

        total_mortgage = Decimal('0.00')
        for m in PropertyMortgage.objects.filter(is_active=True):
            # Only count a mortgage if the property was owned by month-end
            # (origination on/before the close month). Avoids attributing a
            # later property's mortgage to earlier months.
            if m.origination_date and m.origination_date > last_day:
                continue
            total_mortgage += _mortgage_balance_as_of(m, last_day, Expense)

        old_equity = snap.property_value or Decimal('0.00')
        snap.property_mortgage = total_mortgage
        snap.property_value = old_equity + total_mortgage
        snap.credit_card_debt = Decimal('0.00')
        snap.liabilities = total_mortgage
        # total_net_worth intentionally left unchanged.
        snap.save(update_fields=[
            'property_mortgage', 'property_value',
            'credit_card_debt', 'liabilities',
        ])


def reverse_backfill(apps, schema_editor):
    """Restore equity into property_value and zero the new fields."""
    NetWorthSnapshot = apps.get_model('home', 'NetWorthSnapshot')
    for snap in NetWorthSnapshot.objects.all():
        gross = snap.property_value or Decimal('0.00')
        mortgage = snap.property_mortgage or Decimal('0.00')
        snap.property_value = gross - mortgage
        snap.property_mortgage = Decimal('0.00')
        snap.credit_card_debt = Decimal('0.00')
        snap.liabilities = Decimal('0.00')
        snap.save(update_fields=[
            'property_mortgage', 'property_value',
            'credit_card_debt', 'liabilities',
        ])


class Migration(migrations.Migration):

    dependencies = [
        ('home', '0036_networthsnapshot_credit_card_debt_and_more'),
    ]

    operations = [
        migrations.RunPython(backfill_gross_property, reverse_backfill),
    ]
