"""FF-42: Home's top card. Each part's list adds up to the total the page already worked out, with and without pins."""
from datetime import date
from decimal import Decimal

from django.test import TestCase, override_settings

from home import months
from home.models import UserProfile
from home.tests.factories import (
    PLAIN_STORAGES, log_in, make_account, make_bucket, make_category, make_expense, make_income,
    make_income_category, make_transfer,
)


@override_settings(STORAGES=PLAIN_STORAGES)
class HomeCardTests(TestCase):
    def setUp(self):
        self.user = log_in(self.client)
        self.month = months.this_month()
        day = self.month
        self.groceries = make_category("Groceries", monthly_limit=900)
        self.gas = make_category("Gas", monthly_limit=120)
        self.phone = make_category("Cell phone", monthly_limit=75)
        self.business = make_category("Business Expense", monthly_limit=500)
        make_category("Hobbies")  # no limit: not counted, as before
        savings = make_account("Savings", is_withholding_account=True)
        self.tfsa = make_bucket(savings, "TFSA", monthly_target=1500)
        self.vacation = make_bucket(savings, "Vacation", monthly_target=500)
        make_bucket(savings, "Wedding", target_amount=40000)  # no monthly amount

        make_expense(310, self.groceries, day)
        make_expense(65, self.gas, day)
        make_expense(200, self.gas, day, withholding_category=self.vacation)  # paid from a bucket: left out
        make_expense(90, self.business, day)                                   # reimbursed: left out
        make_transfer(150, make_account("Chequing"), savings, day=day, withholding_category=self.vacation)
        pay = make_income_category("Pay", monthly_target=8000)
        rent = make_income_category("Rent", monthly_target=1800)
        refund = make_income_category("Business Reimbursement", monthly_target=0)
        make_income(4000, day, income_category=pay)
        make_income(1800, day, income_category=rent)
        make_income(90, day, income_category=refund)

    def card(self, **query):
        response = self.client.get("/", {"month": f"{self.month:%Y-%m}", **query})
        return response, {p.key: p for p in response.context["card_parts"]}

    def assert_lists_add_up(self, response, parts):
        c = response.context
        totals = {"spent": c["total_expenses_actual"], "to-spend": c["total_expenses_remaining"],
                  "set-aside": c["total_withholding_actual"], "to-set-aside": c["total_withholding_remaining"],
                  "money-in": c["total_projected_income"], "left-over": c["cash_flow_balance"]}
        for key, total in totals.items():
            self.assertEqual(parts[key].total, total, key)
            self.assertEqual(sum((l.amount for l in parts[key].lines), Decimal("0")), total, key)

    def test_each_list_adds_up_to_its_total(self):
        response, parts = self.card()
        self.assert_lists_add_up(response, parts)
        mine = {"Groceries", "Gas", "Cell phone", "Business Expense", "Hobbies", "TFSA", "Vacation", "Wedding",
                "Pay", "Rent", "Business Reimbursement"}  # the migrations add others
        names = lambda key: [l.name for l in parts[key].lines if l.name in mine]
        self.assertEqual(names("spent"), ["Groceries", "Gas"])                 # biggest first
        self.assertCountEqual(names("to-spend"), ["Groceries", "Cell phone", "Gas"])
        amounts = [l.amount for l in parts["to-spend"].lines]
        self.assertEqual(amounts, sorted(amounts, reverse=True))
        self.assertEqual(names("to-set-aside"), ["TFSA", "Vacation"])
        self.assertEqual(names("set-aside"), ["Vacation"])
        self.assertEqual(names("money-in"), ["Pay", "Rent", "Pay"])          # received, then still expected
        gas = next(l for l in parts["spent"].lines if l.name == "Gas")
        self.assertEqual(gas.amount, 65)
        self.assertIn("paid from a bucket", gas.detail)

    def test_pins_do_not_shorten_the_lists(self):
        profile, _ = UserProfile.objects.get_or_create(user=self.user)
        profile.pinned_categories.set([self.phone])
        profile.pinned_withholding_categories.set([self.tfsa])
        response, parts = self.card()
        self.assertTrue(response.context["pinned_only"])
        self.assert_lists_add_up(response, parts)
        self.assertEqual(len(response.context["expense_summaries"]), 1)        # the lists below are pinned
        self.assertGreater(len(parts["to-spend"].lines), 1)                     # the card's are not
        self.assertIn("Vacation", [l.name for l in parts["to-set-aside"].lines])

    def test_the_page_shows_the_card(self):
        response, _ = self.card()
        self.assertContains(response, "If the rest of the month goes to plan")
        self.assertContains(response, 'data-part-list="to-spend"')
        self.assertContains(response, 'class="ui-tag')
        self.assertNotContains(response, "Cash Flow Health")

    def test_a_good_month_is_on_track(self):
        make_income(100000, self.month, income_category=make_income_category("Pay"))
        response, parts = self.card()
        self.assertGreater(parts["left-over"].total, 0)
        self.assertContains(response, "On track")
        self.assertNotContains(response, 'class="ui-big ui-bad"')

    def test_short_month_is_red(self):
        make_expense(900000, self.groceries, self.month)
        response, parts = self.card()
        self.assertLess(parts["left-over"].total, 0)
        self.assertContains(response, "Short by")
        self.assertContains(response, 'class="ui-big ui-bad"')
        self.assert_lists_add_up(response, parts)

    def test_a_past_month(self):
        response = self.client.get("/", {"month": "2024-03"})
        self.assertContains(response, "March’s plan left you with")
