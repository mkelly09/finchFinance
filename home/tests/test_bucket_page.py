"""FF-44: the Buckets page shows what's still to fund and progress to each goal, and funds buckets in one click."""
from datetime import date, timedelta
from decimal import Decimal

from django.test import TestCase, override_settings

from home import bucket_funding, months
from home.models import MonthEndClose, Transfer
from home.tests.factories import (
    PLAIN_STORAGES, log_in, make_account, make_bucket, make_category, make_expense, make_transfer,
)

TODAY = date(2026, 12, 23)
DEC = date(2026, 12, 1)


def row(bucket, month=DEC, today=TODAY):
    return bucket_funding.rows([bucket], month, today)[0]


class RowTests(TestCase):
    def setUp(self):
        self.chequing = make_account("Chequing")
        self.savings = make_account("Savings", is_withholding_account=True)

    def put_in(self, bucket, amount, day):
        make_transfer(amount, self.chequing, self.savings, day=day, withholding_category=bucket)

    def test_no_goal(self):
        bucket = make_bucket(self.savings, "Vacation", monthly_target=500)
        self.put_in(bucket, 150, date(2026, 12, 5))
        r = row(bucket)
        self.assertFalse(r.has_goal)
        self.assertEqual((r.balance, r.deposited, r.to_fund), (Decimal("150"), Decimal("150"), Decimal("350")))
        self.assertFalse(r.month_met)

    def test_part_way_has_a_light_tip_for_this_month(self):
        bucket = make_bucket(self.savings, "Property tax", monthly_target=400, target_amount=4800)
        self.put_in(bucket, 2000, date(2026, 6, 1))
        self.put_in(bucket, 400, date(2026, 12, 2))
        r = row(bucket)
        self.assertEqual((r.percent, r.to_go), (50, Decimal("2400")))
        self.assertAlmostEqual(r.bar_before, 41.7)   # $2,000 of $4,800, saved before December
        self.assertAlmostEqual(r.bar_added, 8.3)     # December's $400
        self.assertTrue(r.month_met)

    def test_goal_passed_fills_the_bar_with_no_tip(self):
        bucket = make_bucket(self.savings, "Home insurance", monthly_target=300, target_amount=3000)
        self.put_in(bucket, 3000, date(2026, 6, 1))
        self.put_in(bucket, 300, date(2026, 12, 2))
        r = row(bucket)
        self.assertTrue(r.goal_reached)
        self.assertEqual((r.bar_before, r.bar_added, r.extra, r.percent), (100, 0, Decimal("300"), 100))

    def test_a_withdrawal_in_the_same_month(self):
        bucket = make_bucket(self.savings, "Dog", monthly_target=150, target_amount=2000)
        self.put_in(bucket, 900, date(2026, 6, 1))
        self.put_in(bucket, 150, date(2026, 12, 2))
        make_expense(400, category=make_category(), day=date(2026, 12, 10), withholding_category=bucket)
        r = row(bucket)
        self.assertEqual((r.balance, r.deposited, r.paid_out), (Decimal("650"), Decimal("150"), Decimal("400")))
        self.assertTrue(r.month_met)                 # the monthly amount went in
        self.assertAlmostEqual(r.bar_before, 25.0)   # $500 left from before December
        self.assertAlmostEqual(r.bar_added, 7.5)     # plus December's $150: the bar never passes the balance
        self.assertEqual(r.percent, 32)

    def test_past_due_only_when_empty_or_short(self):
        empty = make_bucket(self.savings, "Winter utils", monthly_target=300, next_due_date=date(2026, 12, 1))
        self.assertTrue(row(empty).past_due)
        self.assertEqual(row(empty).due_text, "December 1")
        short = make_bucket(self.savings, "Tax", target_amount=1000, next_due_date=date(2025, 4, 30))
        self.put_in(short, 600, date(2025, 1, 1))
        self.assertTrue(row(short).past_due)
        self.assertEqual(row(short).due_text, "April 30, 2025")
        full = make_bucket(self.savings, "Insurance", target_amount=500, next_due_date=date(2026, 12, 1))
        self.put_in(full, 500, date(2026, 1, 1))
        self.assertFalse(row(full).past_due)
        later = make_bucket(self.savings, "Later", monthly_target=100, next_due_date=date(2027, 1, 1))
        self.assertFalse(row(later).past_due)

    def test_no_monthly_amount_has_nothing_to_fund(self):
        bucket = make_bucket(self.savings, "Trip", target_amount=5000)
        r = row(bucket)
        self.assertFalse(r.has_monthly)
        self.assertEqual(r.to_fund, 0)
        self.assertFalse(r.month_met)

    def test_funding_date(self):
        self.assertEqual(bucket_funding.funding_date(DEC, TODAY), TODAY)
        self.assertEqual(bucket_funding.funding_date(date(2026, 11, 1), TODAY), date(2026, 11, 30))
        self.assertEqual(bucket_funding.funding_date(date(2027, 1, 1), TODAY), date(2027, 1, 1))


@override_settings(STORAGES=PLAIN_STORAGES)
class FundingTests(TestCase):
    def setUp(self):
        log_in(self.client)
        self.month = months.this_month()
        self.chequing = make_account("Chequing", current_balance=5000)
        self.other = make_account("Joint chequing", current_balance=5000)
        self.savings = make_account("Savings", is_withholding_account=True, current_balance=0)
        self.rrsp = make_bucket(self.savings, "RRSP", monthly_target=1000)
        self.vacation = make_bucket(self.savings, "Vacation", monthly_target=500)
        self.dog = make_bucket(self.savings, "Dog", monthly_target=150)
        self.trip = make_bucket(self.savings, "Trip", target_amount=5000)  # no monthly amount
        make_transfer(150, self.other, self.savings, day=self.month, withholding_category=self.vacation)
        self.url = f"/withholdings/?month={self.month:%Y-%m}"

    def page(self):
        return self.client.get(self.url)

    def fund(self, ticks, amounts=None, sources=None, day=None):
        response = self.page()
        data = {"action": "fund_buckets", "month": f"{self.month:%Y-%m}", "fund_token": response.context["fund_token"],
                "fund": [b.pk for b in ticks]}
        if day:
            data["date"] = day.isoformat()
        for bucket in (self.rrsp, self.vacation, self.dog):
            data[f"amount_{bucket.pk}"] = (amounts or {}).get(bucket, str(row(bucket, self.month, date.today()).to_fund))
            data[f"from_{bucket.pk}"] = (sources or {}).get(bucket, self.chequing).pk
        return data, self.client.post(self.url, data, follow=True)

    def funding_transfers(self):
        return Transfer.objects.filter(description=bucket_funding.FUNDING_DESCRIPTION)

    def test_page_shows_what_is_left(self):
        response = self.page()
        self.assertEqual(response.context["to_fund_total"], Decimal("1500.00"))  # 1000 + 350 + 150
        sources = {r.bucket: r.source for r in response.context["to_fund"]}
        self.assertEqual(sources[self.vacation], self.other)  # what last funded that bucket
        html = response.content.decode()
        self.assertIn("Fund these 3, $1,500", html)
        self.assertIn("$150 of $500 so far", html)
        self.assertIn("No monthly amount", html)
        self.assertIn("$0 of $5,000", html)  # Trip's goal bar

    def test_fund_all(self):
        _, response = self.fund([self.rrsp, self.vacation, self.dog])
        transfers = self.funding_transfers()
        self.assertEqual(transfers.count(), 3)
        self.assertEqual(sorted(t.amount for t in transfers), [Decimal("150"), Decimal("350"), Decimal("1000")])
        self.assertTrue(all(t.from_account == self.chequing and t.to_account == self.savings
                            and t.date == date.today() for t in transfers))
        self.assertContains(response, "Move the money at the bank")
        self.assertContains(response, 'name="undo_ids"')
        self.assertContains(response, "Every bucket with a monthly amount is funded")
        self.assertContains(response, "3 funded: Dog, RRSP, Vacation")

    def test_each_bucket_from_its_own_account_and_date(self):
        day = self.month.replace(day=2)
        self.fund([self.rrsp, self.dog], sources={self.dog: self.other}, day=day)
        got = {t.withholding_category_id: (t.from_account, t.date) for t in self.funding_transfers()}
        self.assertEqual(got, {self.rrsp.pk: (self.chequing, day), self.dog.pk: (self.other, day)})

    def test_a_missing_or_wrong_source_records_nothing(self):
        _, response = self.fund([self.rrsp, self.dog], sources={self.dog: self.savings})  # a bucket account
        self.assertEqual(self.funding_transfers().count(), 0)
        self.assertContains(response, "Nothing was recorded")

    def test_undo_removes_the_batch(self):
        self.fund([self.rrsp, self.dog])
        ids = list(self.funding_transfers().values_list("pk", flat=True))
        response = self.client.post(self.url, {"action": "undo_funding", "undo_ids": ids}, follow=True)
        self.assertEqual(self.funding_transfers().count(), 0)
        self.assertContains(response, "Removed 2 transfers")
        response = self.client.post(self.url, {"action": "undo_funding", "undo_ids": ids}, follow=True)
        self.assertContains(response, "nothing to undo")

    def test_undo_only_touches_its_own_batch(self):
        other = make_transfer(10, self.chequing, self.savings, day=self.month, withholding_category=self.rrsp)
        self.fund([self.dog])
        self.client.post(self.url, {"action": "undo_funding", "undo_ids": [other.pk]})
        self.assertTrue(Transfer.objects.filter(pk=other.pk).exists())
        self.assertEqual(self.funding_transfers().count(), 1)

    def test_fund_some_with_an_edited_amount(self):
        self.fund([self.rrsp], amounts={self.rrsp: "600"})
        self.assertEqual(list(self.funding_transfers().values_list("withholding_category", "amount")),
                         [(self.rrsp.pk, Decimal("600.00"))])
        response = self.page()
        self.assertEqual(response.context["to_fund_total"], Decimal("900.00"))  # 400 + 350 + 150 still to go

    def test_a_bad_amount_records_nothing(self):
        _, response = self.fund([self.rrsp, self.dog], amounts={self.dog: "abc"})
        self.assertEqual(self.funding_transfers().count(), 0)
        self.assertContains(response, "Nothing was recorded")
        _, response = self.fund([self.rrsp], amounts={self.rrsp: "-5"})
        self.assertEqual(self.funding_transfers().count(), 0)

    def test_a_double_click_records_once(self):
        data, _ = self.fund([self.rrsp, self.dog])
        self.page()  # the page after recording
        response = self.client.post(self.url, data, follow=True)  # the same form sent again
        self.assertEqual(self.funding_transfers().count(), 2)
        self.assertContains(response, "already funded")

    def test_closed_month_has_no_button_and_refuses(self):
        last_month = months.shift(self.month, -1)
        make_bucket(self.savings, "Late", monthly_target=50)
        MonthEndClose.objects.create(month=last_month, total_income=0, total_expenses=0, net_savings=0)
        url = f"/withholdings/?month={last_month:%Y-%m}"
        response = self.client.get(url)
        self.assertNotContains(response, "data-fund-button>")
        self.assertContains(response, "is closed")
        self.client.post(url, {"action": "fund_buckets", "month": f"{last_month:%Y-%m}",
                               "fund_token": response.context["fund_token"], f"from_{self.rrsp.pk}": self.chequing.pk,
                               "fund": [self.rrsp.pk], f"amount_{self.rrsp.pk}": "1000"})
        self.assertEqual(self.funding_transfers().count(), 0)

    def test_past_due_is_red_on_the_page(self):
        make_bucket(self.savings, "Winter utilities", monthly_target=300,
                    next_due_date=date.today() - timedelta(days=3))
        self.assertContains(self.page(), "Was due")
