"""The edit pages for an expense, an income and a transfer open and save (FF-56)."""
from decimal import Decimal

from django.test import TestCase, override_settings
from django.urls import reverse

from home.forms import ExpenseEditForm, IncomeEditForm, TransferEditForm
from home.tests.factories import (
    PLAIN_STORAGES, log_in, make_account, make_expense, make_income, make_income_category, make_transfer,
)


def form_data(form_class, instance, **changes):
    """What the browser would post if the page were saved as shown, with `changes` typed in."""
    form = form_class(instance=instance)
    data = {}
    for name, field in form.fields.items():
        value = form[name].value()
        if value is None or value is False:
            continue  # an empty field or an unticked box isn't posted
        data[name] = value
    data.update(changes)
    return data


@override_settings(STORAGES=PLAIN_STORAGES)
class EditPageTests(TestCase):
    def setUp(self):
        log_in(self.client)
        self.account = make_account()

    def check_opens_and_saves(self, url_name, form_class, obj):
        url = reverse(url_name, args=[obj.pk])
        self.assertEqual(self.client.get(url).status_code, 200)

        response = self.client.post(url, form_data(form_class, obj, amount="123.45"))
        self.assertEqual(response.status_code, 302)
        obj.refresh_from_db()
        self.assertEqual(obj.amount, Decimal("123.45"))

    def test_expense(self):
        self.check_opens_and_saves("expense_edit", ExpenseEditForm, make_expense(bank_account=self.account))

    def test_income(self):
        income = make_income(category="Employment Income", income_category=make_income_category(), bank_account=self.account)
        self.check_opens_and_saves("income_edit", IncomeEditForm, income)

    def test_income_without_category(self):
        self.check_opens_and_saves("income_edit", IncomeEditForm, make_income(bank_account=self.account))

    def test_transfer(self):
        transfer = make_transfer(50, from_account=self.account, to_account=make_account())
        self.check_opens_and_saves("transfer_edit", TransferEditForm, transfer)
