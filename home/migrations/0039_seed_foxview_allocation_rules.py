from decimal import Decimal

from django.db import migrations


# (cra_category_name, budget_category_name, jenna_pct, rental_pct_of_remainder, note)
# Either key may be None; both None = the property default rule.
FOXVIEW_RULES = [
    (None, None, "0", "50",
     "Default for Foxview: no business share, remainder split 50/50 personal/rental."),
    ("Advertising", None, "0", "0",
     "No advertising for the rental unit — treated as fully personal."),
    ("Insurance", None, "70", "50",
     "70% business (stable), remainder split 50/50 personal/rental."),
    ("Interest & bank charges", None, "50", "50",
     "50% business, remainder split 50/50 personal/rental."),
    ("Maintenance & repairs", None, "0", "50",
     "0% business — business maintenance is claimed separately on the business return."),
    ("Property taxes", None, "70", "50",
     "70% business (stable), remainder split 50/50 personal/rental."),
    (None, "Foxview Internet", "50", "50",
     "Internet: 50% business, remainder split 50/50 personal/rental."),
    (None, "Foxview Hydro", "70", "50",
     "Hydro: 70% business (stable), remainder split 50/50 personal/rental."),
    (None, "Foxview Heat", "70", "50",
     "Heat (Stinson): 70% business (stable), remainder split 50/50 personal/rental."),
]


def seed_rules(apps, schema_editor):
    RentalProperty = apps.get_model("home", "RentalProperty")
    CRARentalExpenseCategory = apps.get_model("home", "CRARentalExpenseCategory")
    Category = apps.get_model("home", "Category")
    Rule = apps.get_model("home", "PropertyExpenseAllocationRule")

    prop = RentalProperty.objects.filter(name__icontains="Foxview").first()
    if prop is None:
        return

    for cra_name, budget_name, jenna, rental_of_remainder, note in FOXVIEW_RULES:
        cra_cat = None
        if cra_name:
            cra_cat = CRARentalExpenseCategory.objects.filter(name=cra_name).first()
            if cra_cat is None:
                continue

        budget_cat = None
        if budget_name:
            budget_cat = Category.objects.filter(name=budget_name).first()
            if budget_cat is None:
                continue

        Rule.objects.update_or_create(
            property=prop,
            cra_category=cra_cat,
            budget_category=budget_cat,
            defaults={
                "jenna_business_pct": Decimal(jenna),
                "rental_pct_of_remainder": Decimal(rental_of_remainder),
                "note": note,
                "is_active": True,
            },
        )


def unseed_rules(apps, schema_editor):
    RentalProperty = apps.get_model("home", "RentalProperty")
    Rule = apps.get_model("home", "PropertyExpenseAllocationRule")

    prop = RentalProperty.objects.filter(name__icontains="Foxview").first()
    if prop is None:
        return
    Rule.objects.filter(property=prop).delete()


class Migration(migrations.Migration):

    dependencies = [
        ("home", "0038_propertyexpenseallocationrule"),
    ]

    operations = [
        migrations.RunPython(seed_rules, unseed_rules),
    ]
