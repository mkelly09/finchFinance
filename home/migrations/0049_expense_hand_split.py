# FF-39: an expense can carry its own business / personal / rental split. Replaces rental_business_use_pct, which
# could only say how much was rental, was ignored on properties with allocation rules, and was easy to erase.

import sys

from django.db import migrations, models

HUNDRED = 100


def carry_over(apps, schema_editor):
    """
    On a property without rules, an old value other than 100 becomes business 0 / rental that value (personal is the
    rest): what the report already did with it. On a property with rules it was ignored, so it's listed, not applied.
    """
    Expense = apps.get_model("home", "Expense")
    PropertyExpenseAllocationRule = apps.get_model("home", "PropertyExpenseAllocationRule")
    with_rules = set(PropertyExpenseAllocationRule.objects.filter(is_active=True).values_list("property_id", flat=True))
    ignored = []
    for expense in (Expense.objects.filter(rental_business_use_pct__isnull=False)
                    .exclude(rental_business_use_pct=HUNDRED).select_related("rental_unit")):
        prop = expense.rental_unit.property_id if expense.rental_unit_id else None
        if prop in with_rules:
            ignored.append(expense)
            continue
        expense.split_business_pct = 0
        expense.split_rental_pct = expense.rental_business_use_pct
        expense.save(update_fields=["split_business_pct", "split_rental_pct"])
    if ignored:
        sys.stdout.write("\n  Rental use % left out (the property's rules applied instead):\n")
        for expense in ignored:
            sys.stdout.write(f"    #{expense.pk} {expense.date} {expense.vendor_name} ${expense.amount}: "
                             f"{expense.rental_business_use_pct}%\n")


class Migration(migrations.Migration):

    dependencies = [
        ('home', '0048_account_labels_only'),
    ]

    operations = [
        migrations.AddField(
            model_name='expense',
            name='split_business_pct',
            field=models.DecimalField(blank=True, decimal_places=2, max_digits=5, null=True),
        ),
        migrations.AddField(
            model_name='expense',
            name='split_rental_pct',
            field=models.DecimalField(blank=True, decimal_places=2, max_digits=5, null=True),
        ),
        migrations.RunPython(carry_over, migrations.RunPython.noop),
        migrations.RemoveField(
            model_name='expense',
            name='rental_business_use_pct',
        ),
    ]
