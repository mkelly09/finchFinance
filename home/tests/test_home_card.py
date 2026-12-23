"""FF-42: Home's top card. Each part's list adds up to the total the page already worked out, with and without pins."""
from datetime import date
from decimal import Decimal

from django.test import TestCase, override_settings

from home import months
from home.models import CategoryMonthDone, MonthEndClose, UserProfile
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


@override_settings(STORAGES=PLAIN_STORAGES)
class CategoryDoneTests(TestCase):
    """FF-43: ticking a category as done moves its unspent limit from Left to spend to Left over."""

    def setUp(self):
        log_in(self.client)
        self.month = months.this_month()
        self.heat = make_category("Test Heat", monthly_limit=168)
        make_expense(137, self.heat, self.month)

    def card(self, month=None):
        response = self.client.get("/", {"month": f"{month or self.month:%Y-%m}"})
        return response.context

    def tick(self, done=True, month=None, ajax=True):
        headers = {"HTTP_X_REQUESTED_WITH": "XMLHttpRequest"} if ajax else {}
        return self.client.post("/", {"action": "category_done", "month": f"{month or self.month:%Y-%m}",
                                      "category": self.heat.pk, "done": "1" if done else "0"}, **headers)

    def heat_line(self, context):
        to_spend = next(p for p in context["card_parts"] if p.key == "to-spend")
        return next(l for l in to_spend.lines if l.name == "Test Heat")

    def test_tick_moves_the_unspent_limit_to_left_over(self):
        before = self.card()
        self.assertEqual(self.tick().json(), {"done": True})
        after = self.card()
        self.assertEqual(after["cash_flow_balance"] - before["cash_flow_balance"], Decimal("31.00"))
        self.assertEqual(before["total_expenses_remaining"] - after["total_expenses_remaining"], Decimal("31.00"))
        self.assertEqual(after["card_freed"], Decimal("31.00"))
        line = self.heat_line(after)
        self.assertTrue(line.done)
        self.assertEqual((line.amount, line.freed), (0, Decimal("31.00")))
        to_spend = next(p for p in after["card_parts"] if p.key == "to-spend")
        self.assertEqual(sum(l.amount for l in to_spend.lines), to_spend.total)  # still adds up

    def test_untick_puts_it_back(self):
        before = self.card()
        self.tick()
        self.tick(done=False)
        after = self.card()
        self.assertEqual(after["cash_flow_balance"], before["cash_flow_balance"])
        self.assertFalse(self.heat_line(after).done)
        self.assertFalse(CategoryMonthDone.objects.exists())

    def test_a_later_expense_still_counts(self):
        self.tick()
        ticked = self.card()["cash_flow_balance"]
        make_expense(20, self.heat, self.month)
        after = self.card()
        self.assertEqual(ticked - after["cash_flow_balance"], Decimal("20.00"))
        self.assertEqual(self.heat_line(after).freed, Decimal("11.00"))

    def test_each_month_starts_unticked(self):
        self.tick()
        next_month = months.shift(self.month, 1)
        make_expense(137, self.heat, next_month)
        context = self.card(next_month)
        self.assertFalse(self.heat_line(context).done)
        self.assertEqual(context["card_freed"], 0)

    def test_a_closed_month_cannot_change(self):
        last = months.shift(self.month, -1)
        MonthEndClose.objects.create(month=last, total_income=0, total_expenses=0, net_savings=0)
        response = self.tick(month=last)
        self.assertEqual(response.status_code, 400)
        self.assertFalse(CategoryMonthDone.objects.exists())
        page = self.client.get("/", {"month": f"{last:%Y-%m}"})
        self.assertContains(page, "is closed")  # the tick buttons are disabled

    def test_each_row_shows_once(self):
        html = self.client.get("/", {"month": f"{self.month:%Y-%m}"}).content.decode()
        start = html.index('data-part-list="to-spend"'); end = html.index('data-part-list="set-aside"')
        self.assertEqual(html[start:end].count(">Test Heat<"), 1)

    def test_without_javascript(self):
        response = self.tick(ajax=False)
        self.assertRedirects(response, f"/?month={self.month:%Y-%m}", fetch_redirect_response=False)
        self.assertTrue(CategoryMonthDone.objects.filter(category=self.heat, month=self.month).exists())


@override_settings(STORAGES=PLAIN_STORAGES)
class ShorterListTests(TestCase):
    """The lists beside the card: six rows, "Show N more", and ticked categories folded into one row."""

    def setUp(self):
        log_in(self.client)
        self.month = months.this_month()
        self.categories = [make_category(f"Short list {i}", monthly_limit=100 + i) for i in range(9)]

    def test_first_six_then_show_more(self):
        response = self.client.get("/", {"month": f"{self.month:%Y-%m}"})
        to_spend = next(p for p in response.context["card_parts"] if p.key == "to-spend")
        self.assertEqual(len(to_spend.first_lines), 6)
        self.assertEqual(len(to_spend.first_lines) + len(to_spend.more_lines), len(to_spend.lines))
        self.assertContains(response, f"Show {len(to_spend.more_lines)} more")

    def test_ticked_categories_fold_into_one_row(self):
        for category in self.categories[:3]:
            CategoryMonthDone.objects.create(category=category, month=self.month)
        response = self.client.get("/", {"month": f"{self.month:%Y-%m}"})
        to_spend = next(p for p in response.context["card_parts"] if p.key == "to-spend")
        self.assertEqual(len(to_spend.done_lines), 3)
        self.assertNotIn(True, [l.done for l in to_spend.first_lines + to_spend.more_lines])
        self.assertEqual(to_spend.done_total, Decimal("303.00"))  # 100 + 101 + 102
        self.assertContains(response, "3 done")
        self.assertEqual(response.context["card_freed"], to_spend.done_total)
