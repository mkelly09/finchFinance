"""
Helpers that make test data. Each one needs only what a test cares about and fills in the rest.

The test database starts with what the data migrations load: the budget categories (Groceries, Foxview Hydro, ...),
Arnprior and Foxview with their units, the CRA categories and Foxview's allocation rules. Names here
use get_or_create where they might clash with that data.
"""
import itertools
from datetime import date
from decimal import Decimal

from django.contrib.auth import get_user_model

from home.models import (
    BankAccount, Category, CRARentalExpenseCategory, Expense, Income, IncomeCategory,
    PropertyExpenseAllocationRule, RentalProperty, RentalUnit, Transfer, WithholdingCategory,
)

# The production static storage needs collectstatic, which tests don't run.
PLAIN_STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
}

DAY = date(2026, 6, 15)
_numbers = itertools.count(1)


def _name(prefix):
    return f"{prefix} {next(_numbers)}"


def log_in(client, username="tester"):
    user = get_user_model().objects.create_user(username)
    client.force_login(user)
    return user


def make_account(name=None, **fields):
    return BankAccount.objects.create(name=name or _name("Account"), **fields)


def make_tracked_account(name=None, balance=1000, start=date(2026, 1, 1), **fields):
    """An account whose balance follows its transactions from `start` on."""
    return make_account(name, current_balance=balance, balance_tracking_enabled=True,
                        balance_tracking_start_date=start, **fields)


def make_category(name=None, monthly_limit=0, **fields):
    category, _ = Category.objects.get_or_create(
        name=name or _name("Category"), defaults={"monthly_limit": monthly_limit, **fields})
    return category


def make_income_category(name=None, **fields):
    category, _ = IncomeCategory.objects.get_or_create(name=name or _name("Income"), defaults=fields)
    return category


def make_bucket(account=None, name=None, **fields):
    """A withholding bucket, in a new withholding account unless one is given."""
    account = account or make_account(is_withholding_account=True)
    return WithholdingCategory.objects.create(account=account, name=name or _name("Bucket"), **fields)


def make_expense(amount=10, category=None, day=DAY, **fields):
    fields.setdefault("vendor_name", "Vendor")
    return Expense.objects.create(
        date=day, amount=Decimal(str(amount)), category=category or make_category(), **fields)


def make_income(amount=100, day=DAY, **fields):
    return Income.objects.create(date=day, amount=Decimal(str(amount)), **fields)


def make_transfer(amount, from_account=None, to_account=None, day=DAY, **fields):
    return Transfer.objects.create(date=day, amount=Decimal(str(amount)), from_account=from_account,
                                   to_account=to_account, **fields)


def make_property(name=None, **fields):
    return RentalProperty.objects.create(name=name or _name("Property"), **fields)


def make_unit(prop, name="Shared/Common", **fields):
    return RentalUnit.objects.create(property=prop, name=name, **fields)


def cra_category(name):
    """One of the CRA categories the migrations load (e.g. "Utilities", "Insurance")."""
    return CRARentalExpenseCategory.objects.get(name=name)


def make_rule(prop, jenna=0, rental_of_rest=50, cra=None, budget=None, **fields):
    """An allocation rule: `jenna`% business off the top, then `rental_of_rest`% of what's left is rental."""
    return PropertyExpenseAllocationRule.objects.create(
        property=prop, cra_category=cra, budget_category=budget,
        jenna_business_pct=Decimal(str(jenna)), rental_pct_of_remainder=Decimal(str(rental_of_rest)), **fields)
